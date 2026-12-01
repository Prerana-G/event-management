"""Run a frozen plan against one disposable checkout on macOS."""

import asyncio
import contextlib
import json
import os
import platform
import re
import socket
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from playwright.async_api import async_playwright

from .agent import stop
from .store import atomic, inside, scrub


def loopback(url, ports):
    u = urlsplit(url)
    return (
        u.scheme in {"http", "ws"}
        and u.hostname == "127.0.0.1"
        and u.port in ports
        and not u.username
    )


def free_ports(count):
    with contextlib.ExitStack() as stack:
        sockets = [stack.enter_context(socket.socket()) for _ in range(count)]
        for s in sockets:
            s.bind(("127.0.0.1", 0))
        return [s.getsockname()[1] for s in sockets]


def sandbox_prefix(area, install):
    if platform.system() != "Darwin" or not Path("/usr/bin/sandbox-exec").exists():
        raise ValueError("Native check isolation requires macOS with sandbox-exec")
    roots = [
        "/System",
        "/usr",
        "/bin",
        "/sbin",
        "/Library",
        "/opt/homebrew",
        "/dev",
        "/private/etc",
        "/private/var/db/timezone",
        str(area.resolve()),
        str(Path(sys.base_prefix).resolve()),
        str(Path(sys.prefix).resolve()),
    ]
    allowed = " ".join("(subpath " + json.dumps(p) + ")" for p in roots)
    network = (
        "(allow network*)"
        if install
        else """
      (allow network-bind (local ip "localhost:*"))
      (allow network-inbound (local ip "localhost:*"))
      (allow network-outbound (remote ip "localhost:*"))"""
    )
    profile = f"""(version 1)
      (deny default) (allow process*) (allow signal (target same-sandbox))
      (allow sysctl-read) (allow mach-lookup) (allow ipc-posix*) (allow file-read-metadata)
      (allow file-read* {allowed}) (allow file-read* (literal "/"))
      (allow file-write* (subpath {json.dumps(str(area.resolve()))}) (literal "/dev/null") (literal "/dev/tty"))
      {network}"""
    return ["/usr/bin/sandbox-exec", "-p", profile]


class Checks:
    def __init__(self, run, phase, project, settings, results):
        self.run, self.phase, self.project = run, phase, project
        self.area = project.parent
        self.data = self.area / "data"
        self.data.mkdir()
        self.settings, self.results = settings, results
        self.ports = []
        self.timeout = int(settings.get("check_timeout", 180))

    def substitute(self, s):
        s = s.replace("{root}", str(self.project)).replace("{data}", str(self.data))
        for i, port in enumerate(self.ports):
            s = s.replace("{port" + str(i) + "}", str(port))
        return s

    async def spawn(self, cmd, install=False):
        cwd = inside(self.project, cmd.cwd)
        # Set a private HOME/cache/temp. Only public dependency installation gets outbound network.
        env = {
            "HOME": str(self.data),
            "TMPDIR": str(self.data),
            "CI": "1",
            "LANG": "en_US.UTF-8",
            "PATH": os.defpath
            + ":/usr/local/bin:/opt/homebrew/bin:"
            + str(Path(sys.executable).parent),
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_TERMINAL_PROMPT": "0",
            "NO_PROXY": "localhost,127.0.0.1",
        }
        for k, v in cmd.env.items():
            if k.upper() in env or re.search(
                r"PROXY|TOKEN|PASSWORD|SECRET|API_KEY|^DYLD|^LD_|NODE_OPTIONS|^GIT_",
                k,
                re.IGNORECASE,
            ):
                raise ValueError("Reserved command environment variable: " + k)
            env[k] = self.substitute(v)
        if install:
            registry = self.settings.get("npm_registry")
            if registry:
                u = urlsplit(registry)
                if (
                    u.scheme != "https"
                    or not u.hostname
                    or u.username
                    or u.password
                    or u.query
                ):
                    raise ValueError(
                        "Package registry must be a public HTTPS URL without credentials"
                    )
                env.update(
                    npm_config_registry=registry,
                    npm_config_replace_registry_host="always",
                )
            for k in ("HTTPS_PROXY", "HTTP_PROXY", "NODE_USE_SYSTEM_CA"):
                if k in os.environ and not urlsplit(os.environ[k]).username:
                    env[k] = os.environ[k]
        argv = [self.substitute(arg) for arg in cmd.argv]
        proc = await asyncio.create_subprocess_exec(
            *sandbox_prefix(self.area, install),
            *argv,
            cwd=cwd,
            env=env,
            start_new_session=True,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
        return proc, argv

    async def capture(self, proc):
        tail = bytearray()
        while chunk := await proc.stdout.read(16384):
            tail.extend(chunk)
            if len(tail) > 512000:
                del tail[:-512000]
        return scrub(tail.decode(errors="replace"))

    def record(self, check, outcome, **info):
        row = dict(phase=self.phase, check=check, outcome=outcome, **info)
        self.results["checks"].append(row)
        from .store import save

        save(self.run.dir / "results.json", self.results)
        self.run.event("check", f"{check} · {outcome}", **row)
        return row

    def log(self, check, output):
        name = f"logs/{self.phase}-{check}.txt"
        atomic(self.run.dir / name, scrub(output).encode())
        return name

    async def command(self, name, cmd, install=False, signature=None):
        proc, argv = await self.spawn(cmd, install)
        reader = asyncio.create_task(self.capture(proc))
        try:
            try:
                await asyncio.wait_for(proc.wait(), self.timeout)
                code = proc.returncode
            except TimeoutError:
                code = None
        finally:
            await stop(proc)
        output = await reader
        outcome = "passed" if code == 0 else "failed"
        setup_error = re.search(
            r"command not found|module not found|ModuleNotFoundError:|ERR_MODULE_NOT_FOUND|npm error Missing script|No tests (found|collected)",
            output,
            re.IGNORECASE,
        )
        if code is None or (
            code
            and (
                code in {126, 127}
                or setup_error
                or (signature and signature not in output)
            )
        ):
            outcome = "blocked"
        return self.record(
            name,
            outcome,
            argv=argv,
            cwd=cmd.cwd,
            exit_code=code,
            log=self.log(name, output),
            detail=output[-1800:],
        )

    async def browser(self, spec):
        self.ports = free_ports(len(spec.servers))
        services = []
        evidence = {}
        outcome, detail, observed = "blocked", "", None
        try:
            async with httpx.AsyncClient(trust_env=False, timeout=1) as client:
                for i, server in enumerate(spec.servers):
                    url = self.substitute(server.ready)
                    if not loopback(url, {self.ports[i]}):
                        raise ValueError(
                            "Service readiness URL must use its assigned loopback port"
                        )
                    proc, argv = await self.spawn(server)
                    services.append(
                        (proc, asyncio.create_task(self.capture(proc)), argv)
                    )
                    deadline = time.monotonic() + min(self.timeout, 45)
                    while time.monotonic() < deadline:
                        if proc.returncode is not None:
                            raise ValueError(f"Service {i + 1} exited during startup")
                        try:
                            if (await client.get(url)).is_success:
                                break
                        except httpx.HTTPError:
                            pass
                        await asyncio.sleep(0.25)
                    else:
                        raise ValueError(f"Service {i + 1} readiness timed out")
            outcome, detail, observed = await self.scenario(spec, evidence)
        except Exception as exc:
            detail = str(exc) or type(exc).__name__
        finally:
            info = []
            for i, (proc, reader, argv) in enumerate(services):
                await stop(proc)
                log = self.log(f"service-{i}", await reader)
                info.append(dict(argv=argv, log=log, exit_code=proc.returncode))
        return self.record(
            "browser",
            outcome,
            detail=detail,
            observed=observed,
            expected=spec.expected,
            reported=spec.reported,
            services=info,
            **evidence,
        )

    async def scenario(self, spec, evidence):
        async with async_playwright() as p:
            browser = await p.chromium.launch(
                channel=self.settings.get("browser_channel") or None
            )
            try:
                context = await browser.new_context(service_workers="block")
                await context.route(
                    "**/*",
                    lambda r: (
                        r.continue_()
                        if loopback(r.request.url, self.ports)
                        else r.abort()
                    ),
                )
                await context.route_web_socket("**/*", lambda ws: ws.close())
                await context.tracing.start(
                    screenshots=True, snapshots=True, sources=False
                )
                page = await context.new_page()
                page.set_default_timeout(8000)
                try:
                    for action in spec.steps:
                        locator = (
                            page.locator(action.selector) if action.selector else None
                        )
                        if action.action == "goto":
                            url = self.substitute(action.value)
                            if not loopback(url, self.ports):
                                raise ValueError(
                                    "Browser destinations must belong to this run"
                                )
                            response = await page.goto(url)
                            if not response or not response.ok:
                                raise ValueError("Page did not load successfully")
                        elif action.action == "wait":
                            await locator.wait_for(state="visible")
                        elif action.action == "click":
                            await locator.click()
                        elif action.action == "fill":
                            await locator.fill(action.value)
                        elif action.action == "select":
                            await locator.select_option(action.value)
                        else:
                            await locator.press(action.value)
                    target = page.locator(spec.selector)
                    getter = {
                        "text": target.inner_text,
                        "value": target.input_value,
                        "count": target.count,
                        "enabled": target.is_enabled,
                        "visible": target.is_visible,
                    }[spec.property]
                    # Allow asynchronous UI updates to settle before classifying a mismatch.
                    deadline = time.monotonic() + 3
                    while True:
                        value = await getter()
                        actual = (
                            str(value).lower()
                            if isinstance(value, bool)
                            else str(value).strip()
                        )
                        if actual == spec.expected or time.monotonic() >= deadline:
                            break
                        await asyncio.sleep(0.15)
                    if actual == spec.expected:
                        return "passed", "Visible assertion matched", actual
                    if actual == spec.reported:
                        return (
                            "failed",
                            "Observed the specific reported mismatch",
                            actual,
                        )
                    return (
                        "blocked",
                        "Observed a different result from the report",
                        actual,
                    )
                finally:
                    shot = f"screenshots/{self.phase}.png"
                    trace = f"traces/{self.phase}.zip"
                    for path in (shot, trace):
                        (self.run.dir / path).parent.mkdir(exist_ok=True)
                    await page.screenshot(path=self.run.dir / shot)
                    evidence["screenshot"] = shot
                    await context.tracing.stop(path=self.run.dir / trace)
                    evidence["trace"] = trace
            finally:
                await browser.close()
