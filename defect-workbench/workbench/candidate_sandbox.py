"""Fixed build, test and serve operations for the isolated mock. No caller-supplied commands."""

import asyncio
import json
import os
import platform
import re
import shutil
import signal
import socket
import subprocess
import sys
from contextlib import asynccontextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx


class SandboxError(Exception):
    pass


def _quote(path):
    return json.dumps(str(path), ensure_ascii=False)


def _profile(checkout, scratch, read_dirs, executables, *, build=False, port=None):
    # No generic home, /tmp, network, Apple Events, shell, child or credentials access.
    # Executables and runtime roots are selected by the application profile, not the proposal.
    readable = {checkout, scratch, *read_dirs}
    literals = set(executables) | {Path(p) for p in ("/dev/urandom", "/dev/random", "/dev/null",
                                                       "/private/etc/localtime", "/private/etc/passwd")}
    for p in ("/System", "/usr/lib", "/usr/share/zoneinfo", "/Library/Apple/System",
              "/private/var/db/timezone"):
        readable.add(Path(p))
    parents = {par for path in readable | literals for par in path.parents}
    def rules(op, paths, test):
        return "(" + op + " " + " ".join(f"({test} {_quote(p)})" for p in sorted(paths)) + ")"
    ruleset = [
        "(version 1)", "(deny default)", '(import "dyld-support.sb")', '(allow file-read* (literal "/"))',
        "(allow sysctl-read)", "(allow signal (target self))",
        rules("allow file-read* file-map-executable", readable, "subpath"),
        rules("allow file-read* file-map-executable", literals, "literal"),
        rules("allow file-read-metadata file-test-existence", parents, "literal"),
        rules("allow process-exec", executables, "literal"),
        rules("allow file-write*", [scratch], "subpath"),
        '(allow file-write-data (literal "/dev/null"))',
    ]
    if build:
        ruleset.append("(allow process-fork)")
    if port is not None:
        ruleset.append(f'(allow network-inbound (local ip "localhost:{int(port)}"))')
    return "\n".join(ruleset)


def _runtime(repo, build=False):
    if platform.system() != "Darwin" or not Path("/usr/bin/sandbox-exec").is_file():
        raise SandboxError("This workbench needs its macOS candidate sandbox for verification. No code was run.")
    if build:
        binary = shutil.which("node")
        modules = repo / "frontend/node_modules"
        arch = {"arm64": "arm64", "x86_64": "x64"}.get(platform.machine())
        esbuild = modules / f"@esbuild/darwin-{arch}/bin/esbuild"
        if modules.resolve() != modules or not binary or not esbuild.is_file() or not (modules / "vite/bin/vite.js").is_file():
            raise SandboxError("Install the mock's existing frontend dependencies before verifying a repair.")
        node = Path(binary).resolve()
        return node, {modules.resolve()}, {node, esbuild.resolve()}
    venv = repo / ".venv"
    python = venv / "bin/python"
    if venv.resolve() != venv or not python.is_file():
        raise SandboxError("The mock Python environment is missing. Run make setup in Service Request Console.")
    # The existing macOS demo uses a Homebrew framework Python. Never grant read access to
    # the parent of an unknown Python binary (it might e.g. be in a user's home directory).
    real = python.resolve()
    prefix = next((p for p in real.parents if p.parent.name == "python@3.12" and p.parent.parent.name == "Cellar"), None)
    if prefix is None:
        raise SandboxError("The candidate sandbox requires the mock's Homebrew Python 3.12 runtime.")
    brew = prefix.parent.parent.parent
    dirs = {venv.resolve(), prefix}
    for name in ("python@3.12", "openssl@3", "sqlite", "readline", "mpdecimal", "xz", "zstd"):
        dep = brew / "opt" / name
        if dep.is_dir():
            dirs.update([dep, dep.resolve()])
    return python, dirs, {real, *(p.resolve() for p in prefix.glob("Frameworks/Python.framework/Versions/*/Resources/Python.app/Contents/MacOS/Python"))}


async def _spawn(checkout, scratch, repo, args, *, build=False, fd=None, port=None, output=None):
    executable, dirs, binaries = _runtime(repo, build)
    profile = _profile(checkout, scratch, dirs, binaries, build=build, port=port)
    env = {"HOME": str(scratch), "TMPDIR": str(scratch), "PATH": str(executable.parent),
           "LANG": "en_US.UTF-8", "PYTHONDONTWRITEBYTECODE": "1", "PYTHONNOUSERSITE": "1",
           "UVICORN_LOG_LEVEL": "warning", "NODE_ENV": "production"}
    if build:
        env["ESBUILD_BINARY_PATH"] = str(next(path for path in binaries if path.name == "esbuild"))
    try:
        # Apply OS caps in a tiny trusted launcher before exec, not preexec_fn in a
        # multithreaded server. The sandboxed child inherits only these explicit FDs/env.
        limit_and_exec = (
            "import os,resource,sys;"
            "resource.setrlimit(resource.RLIMIT_CORE,(0,0));"
            "resource.setrlimit(resource.RLIMIT_CPU,(35,40));"
            "resource.setrlimit(resource.RLIMIT_FSIZE,(33554432,33554432));"
            "os.execv(sys.argv[1],sys.argv[1:])")
        return await asyncio.create_subprocess_exec(
            sys.executable, "-I", "-S", "-c", limit_and_exec,
            "/usr/bin/sandbox-exec", "-p", profile, str(executable), *args,
            env=env, cwd=checkout, stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.STDOUT,
            start_new_session=True, pass_fds=() if fd is None else (fd,))
    except OSError:
        raise SandboxError("Could not start the sandboxed tool. No unsandboxed fallback was used.") from None


async def _stop(proc):
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    await proc.wait()


async def _logged(checkout, scratch, repo, args, logfile, *, build=False):
    proc = await _spawn(checkout, scratch, repo, args, build=build, output=asyncio.subprocess.PIPE)
    try:
        async with asyncio.timeout(45):
            with logfile.open("xb") as log:
                while data := await proc.stdout.read(8192):
                    if log.tell() + len(data) > 256_000:
                        raise SandboxError("The candidate exceeded its verification output budget.")
                    log.write(data)
            if await proc.wait() != 0:
                raise SandboxError(f"Candidate verification failed. Inspect {logfile.name}; no fix was verified.")
    finally:
        await _stop(proc)


async def build(checkout: Path, repo: Path, output_dir: Path):
    # Writable build root is disposable, outside the verified source tree. Only copy ordinary
    # static inputs and keep the installed toolchain read-only. No package install or hooks.
    with TemporaryDirectory(prefix="candidate-build-") as temp:
        scratch = Path(temp).resolve()
        buildroot = scratch / "frontend"
        buildroot.mkdir()
        names = ("index.html", "src/main.jsx", "src/styles.css", "public/console-mark.svg",
                 "vite.config.js", "package.json")
        for name in names:
            src = checkout / "frontend" / name
            if src.resolve() != src or not src.is_file() or src.stat().st_size > 256_000:
                raise SandboxError("A candidate build input is missing or exceeds the application profile.")
            dst = buildroot / name
            dst.parent.mkdir(exist_ok=True)
            dst.write_bytes(src.read_bytes())
        modules = repo / "frontend/node_modules"
        (buildroot / "node_modules").symlink_to(modules.resolve(), target_is_directory=True)
        await _logged(buildroot, scratch, repo,
                      [str(modules / "vite/bin/vite.js"), "build", "--configLoader", "runner"],
                      output_dir / "build.txt", build=True)
        dist = buildroot / "dist"
        if not (dist / "index.html").is_file():
            raise SandboxError("The candidate frontend did not produce a usable page.")
        total = 0
        for path in dist.rglob("*"):
            if path.is_symlink() or path.resolve() != path:
                raise SandboxError("The candidate build contained an unexpected link.")
            if path.is_file():
                total += path.stat().st_size
                if total > 8 * 1024 * 1024:
                    raise SandboxError("The candidate frontend exceeded the build size budget.")
                dst = checkout / "frontend/dist" / path.relative_to(dist)
                if dst.resolve() != dst:
                    raise SandboxError("The candidate output directory contains a link.")
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(path, dst)


async def suite(checkout: Path, repo: Path, output_dir: Path) -> str:
    with TemporaryDirectory(prefix="candidate-tests-") as temp:
        log = output_dir / "tests-suite.txt"
        await _logged(checkout, Path(temp).resolve(), repo,
                      ["-B", "-s", "-m", "unittest", "discover", "-s", "backend/tests", "-v"], log)
        contents = log.read_text(errors="replace")
        count = re.search(r"^Ran (\d+) tests? in ", contents, re.M)
        if not count or int(count[1]) == 0 or not contents.rstrip().endswith("OK"):
            raise SandboxError("No passing application test suite could be confirmed.")
        return f"{count[1]} existing application tests passed."


@asynccontextmanager
async def serve(checkout: Path, repo: Path):
    # Inherit one prebound loopback socket. Candidate cannot connect out, bind another
    # listener, or inspect/modify other workbench runs, source files, credentials or tests.
    with TemporaryDirectory(prefix="candidate-server-") as temp, socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        sock.listen()
        port = sock.getsockname()[1]
        origin = f"http://127.0.0.1:{port}"
        proc = await _spawn(checkout, Path(temp).resolve(), repo,
                            ["-B", "-s", "-m", "uvicorn", "backend.app:app", "--fd", str(sock.fileno()),
                             "--no-access-log"], fd=sock.fileno(), port=port, output=subprocess.DEVNULL)
        try:
            async with httpx.AsyncClient(trust_env=False, timeout=.5) as client:
                async with asyncio.timeout(10):
                    while proc.returncode is None:
                        try:
                            r = await client.get(origin + "/api/health")
                            if r.status_code == 200 and r.json() == {"status": "ok", "version": "1.2.0"}:
                                break
                        except httpx.TransportError:
                            pass
                        await asyncio.sleep(.08)
                    else:
                        raise SandboxError("The disposable application could not start in its sandbox.")
            yield origin + "/requests"
        finally:
            await _stop(proc)
