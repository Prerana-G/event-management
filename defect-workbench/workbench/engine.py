"""Read-only browser experiments for functional and visual defects in the synthetic app."""

import asyncio
import json
import os
import re
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from playwright.async_api import Error as BrowserError, async_playwright

from .planner import PlannerError, propose
from . import screen_inspection as screen
from .screen_inspection import Inconclusive


def _origin(url):
    try:
        u = urlsplit(url)
        if (u.scheme == "http" and u.hostname in {"127.0.0.1", "localhost", "::1"}
                and u.port and not u.username and not u.password and "\\" not in url):
            return u.scheme, u.hostname, u.port
    except (TypeError, ValueError):
        pass
    return None


def _mentions(text, term):
    return re.search(r"(?<!\w)" + re.escape(term) + r"(?!\w)", text, re.I) is not None


def verify_plan(ticket, controls, headers, plan):
    if plan.get("state") != "ready":
        raise Inconclusive("The reported steps or expected result do not fit the available filter controls.")
    outlines = plan.get("selections")
    if not isinstance(outlines, list) or not 1 <= len(outlines) <= min(6, len(controls)):
        raise Inconclusive("No bounded, verifiable selection sequence was identified.")
    steps = ticket["steps"]
    actions = {}
    previous = -1
    for item in outlines:
        if not isinstance(item, dict):
            raise Inconclusive("The proposed filter action was not supported.")
        field, value = item.get("field"), item.get("value")
        if (not isinstance(field, str) or not isinstance(value, str) or field in actions or field not in headers
                or value not in controls.get(field, []) or not _mentions(steps, value)):
            raise Inconclusive("A proposed filter or value could not be grounded in both the report and the page.")
        position = steps.casefold().find(value.casefold(), previous + 1)
        if position < 0:
            raise Inconclusive("The planned order of selections does not match the reported steps.")
        previous = position
        actions[field] = value
    # Don't silently skip another named, reported selection.
    for field, options in controls.items():
        for value in options:
            if _mentions(steps, field) and _mentions(steps, value) and actions.get(field) != value:
                raise Inconclusive("The steps mention another option or an intermediate selection this runner cannot verify.")
    return actions


def judge(ticket, controls, headers, actions, rows):
    if not rows or any(len(row) != len(headers) for row in rows):
        raise Inconclusive("No populated, comparable result rows were available; an empty table is not proof.")
    cells = [dict(zip(headers, row, strict=True)) for row in rows]
    wrong = [r for r in cells if any(r[field] != value for field, value in actions.items())]
    conditions = ", ".join(f"{field} = {value}" for field, value in actions.items())
    if not wrong:
        return "not_reproduced", f"All {len(rows)} displayed rows matched {conditions}.", None
    # When the report names a particular unexpected option, a different violation
    # is not enough evidence of that specific observation.
    witness = wrong[0]
    for field, chosen in actions.items():
        for value in controls[field]:
            if value != chosen and _mentions(ticket["actual"], value):
                found = next((r for r in wrong if r[field] == value), None)
                if found is None:
                    raise Inconclusive("A filter mismatch was visible, but the particular result reported was not present.")
                witness = found
    identifier = re.search(r"[A-Z]{2,10}-\d+", witness.get("Request", ""))
    label = f"Request {identifier.group()}" if identifier else "One returned row"
    observed = ", ".join(f"{field} = {witness[field]}" for field in actions)
    return ("reproduced", f"{len(wrong)} of {len(rows)} displayed rows did not match {conditions}. "
            f"{label} showed {observed}.", cells.index(witness))


async def _read_controls(page):
    result = await page.locator("select:visible:enabled").evaluate_all("""nodes => nodes.map(el => ({
      field: (el.labels?.[0]?.textContent || el.getAttribute('aria-label') || '').trim(),
      values: Array.from(el.options).filter(o => o.value && !o.disabled).map(o => o.label.trim())
    }))""")
    controls = {row["field"]: row["values"] for row in result}
    if (not controls or len(controls) != len(result) or len(controls) > 12
            or any(not field or len(field) > 64 or not vals or len(vals) > 100 or len(set(vals)) != len(vals)
                   or any(not v or len(v) > 100 for v in vals) for field, vals in controls.items())):
        raise Inconclusive("The page did not expose an unambiguous set of supported dropdowns.")
    return controls


async def _read_table(page):
    tables = page.locator("table:visible")
    if await tables.count() != 1:
        raise Inconclusive("A single populated results table was not available.")
    headers, rows = await tables.evaluate("""el => {
      const text = cell => {
        const copy = cell.cloneNode(true);
        for (const item of copy.querySelectorAll('[aria-hidden="true"],[hidden]')) item.remove();
        return copy.textContent.replace(/\\s+/g, ' ').trim();
      };
      return [Array.from(el.querySelectorAll('thead th'), text),
        Array.from(el.querySelectorAll('tbody tr')).slice(0, 501).map(r => Array.from(r.cells, text))];
    }""")
    if (not headers or len(set(headers)) != len(headers) or len(headers) > 25 or len(rows) > 500
            or any(not h or len(h) > 64 for h in headers) or any(len(t) > 512 for r in rows for t in r)):
        raise Inconclusive("The visible result table exceeded the supported inspection limits.")
    return headers, rows


# This is an application route profile, not a defect list. Browser/model input cannot add destinations.
def _permitted(url, origin):
    if _origin(url) != origin:
        return False
    parsed = urlsplit(url)
    if parsed.path == "/api/requests":
        params = parse_qs(parsed.query, keep_blank_values=True)
        return (set(params) <= {"owner", "team", "status"} and len(parsed.query) < 400 and
                all(len(values) == 1 and re.fullmatch(r"[\w .'-]{0,64}", values[0]) for values in params.values()))
    return not parsed.query and (parsed.path in {"/requests", "/api/filters", "/console-mark.svg", "/favicon.ico"}
                                 or re.fullmatch(r"/assets/[A-Za-z0-9_-]+\.(js|css)", parsed.path) is not None)


async def _experiment(page, ticket, profile, directory, emit, replay, guard_ok):
    await screen.settle(page)
    guard_ok()
    initial = await screen.inventory(page)
    completed = []
    if replay is not None and replay.get("version") == 2:
        check = replay.get("check", {})
        if not isinstance(check, dict) or check.get("expected") != ticket["expected"] or check.get("reported") != ticket["actual"]:
            raise Inconclusive("The recorded check does not match this defect's expected and reported results.")
        raw = dict(state="ready", actions=replay.get("actions"), kind=check.get("kind"), target=check.get("target"))
        emit("Replaying the original browser actions and checking the same expectation.")
    elif replay is not None or os.environ.get("DEFECT_PLANNER", "codex").strip().lower() == "api":
        # Explicit alternative API planner and older saved scenarios have the narrower filter-only contract.
        controls, (headers, _) = await _read_controls(page), await _read_table(page)
        old = (await propose(ticket, controls, headers) if replay is None else
               {"state": "ready", "selections": [{"field": f, "value": v} for f, v in replay.items()]})
        choices = verify_plan(ticket, controls, headers, old)
        raw = dict(state="ready", kind="rows_match", target="Page",
                   actions=[dict(op="select", target=f, value=v) for f, v in choices.items()])
    else:
        if os.environ.get("DEFECT_PLANNER", "codex").strip().lower() != "codex":
            raise Inconclusive("Unsupported planner configuration.")
        emit("Inspecting the initial screenshot and visible controls to design an experiment.")
        current = initial
        for turn in range(3):
            guard_ok()
            captured = await page.screenshot(path=directory / "screenshot.png", animations="disabled", scale="css")
            guard_ok()
            raw = await screen.design(ticket, dict(current, completedActions=list(completed)), captured)
            upcoming, _ = screen.validate_plan(raw, ticket)
            if len(completed) + len(upcoming) > 8:
                raise Inconclusive("The reported scenario needs more than eight browser actions.")
            if raw["state"] == "ready":
                break
            if not upcoming or turn == 2:
                raise Inconclusive("The run reached its observation limit without a checkable expectation.")
            for action in upcoming:
                guard_ok()
                await screen.act(page, action, emit)
            completed.extend(upcoming)
            await screen.settle(page)
            current = await screen.inventory(page)
            emit("Inspecting the changed screen before choosing the remaining steps.")
    remaining, check = screen.validate_plan(raw, ticket)
    actions = [*completed, *remaining]
    if check["kind"] == "rows_match":
        controls, (headers, _) = await _read_controls(page), await _read_table(page)
        if not actions or any(a["op"] != "select" for a in actions):
            raise Inconclusive("The recorded interactions are not an exclusively filter-row experiment.")
        choices = verify_plan(ticket, controls, headers, {"state": "ready", "selections": [
            {"field": a["target"], "value": a["value"]} for a in actions]})
    for action in remaining:
        guard_ok()
        await screen.act(page, action, emit)
    await screen.settle(page)
    guard_ok()
    if check["kind"] == "rows_match" and await page.get_by_role("alert").count():
        raise Inconclusive("The application shows a load error; this run cannot establish the reported result.")
    snapshot = dict(await screen.inventory(page), completedActions=actions)
    path = directory / ("after.png" if replay is not None else "screenshot.png")
    image = await page.screenshot(path=path, animations="disabled", scale="css")
    guard_ok()
    evidence = dict(version=2, revision=profile.get("revision"), actions=actions, check=check, snapshot=snapshot)
    suggestion = ""
    if check["kind"] == "rows_match":
        emit("Checking the actual table rows against the selected filters.")
        final, rows = await _read_table(page)
        if headers != final:
            raise Inconclusive("The result table changed shape during the experiment.")
        status, observation, index = judge(ticket, controls, headers, choices, rows)
        witness = " | ".join(rows[index]) if index is not None else observation
        evidence.update(headers=headers, rows=rows)
    else:
        label, crop = check["target"], None
        if label != "Page":
            node = screen.target_node(label, snapshot)
            if not node:
                raise Inconclusive("The named visual target is unavailable; a missing target is not evidence of a fix.")
            x, y, w, h = node["box"]
            snapshot["targetMeasurement"] = {"width": w, "height": h, "viewportWidth": snapshot["width"],
                                             "viewportWidthPercent": round(100 * w / snapshot["width"], 1)}
            left, top = max(0, x - 8), max(0, y - 8)
            right, bottom = min(snapshot["width"], x + w + 8), min(snapshot["height"], y + h + 8)
            if right <= left or bottom <= top:
                raise Inconclusive("The reported visual target is outside the captured viewport.")
            # With full_page=False Playwright expects viewport-relative CSS pixels,
            # including when a preceding scroll_to action moved the document.
            crop_path = directory / ("after-target.png" if replay is not None else "target.png")
            crop = await page.screenshot(path=crop_path, clip=dict(x=left, y=top, width=right-left, height=bottom-top),
                                         animations="disabled", scale="device")
        emit("Examining the rendered pixels and measured layout against the reported expectation.")
        guard_ok()
        verdict = await screen.assess(ticket, check, snapshot, image, crop)
        status, observation, witness = (verdict[k] for k in ("status", "observation", "witness"))
        suggestion = verdict.get("suggestion", "").strip()
        observation += " " + witness
    guard_ok()
    evidence.update(status=status, observation=observation, witness=witness, suggestion=suggestion)
    (directory / ("after.json" if replay is not None else "scenario.json")).write_text(
        json.dumps(evidence, ensure_ascii=False), encoding="utf-8")
    return {"status": status, "observation": observation, "screenshot": True, "suggestion": suggestion}


async def _session(defect, profile, evidence_dir, emit, *, replay_actions=None):
    url = profile["url"]
    allowed = _origin(url)
    if not allowed:
        raise Inconclusive("The application profile must point to an explicit local HTTP port.")
    ticket = {key: defect.get(key) or "" for key in ("title", "steps", "expected", "actual")}
    if any(not isinstance(v, str) or (key != "steps" and not v.strip()) or len(v) > 4000 for key, v in ticket.items()):
        raise Inconclusive("The report needs a title, expected result and actual result (up to 4,000 characters each).")
    async with async_playwright() as pw:
        emit("Opening a separate Chrome window for the local application.")
        browser_env = {k: os.environ[k] for k in ("HOME", "PATH", "TMPDIR", "LANG", "LC_ALL", "DISPLAY",
                                                  "XAUTHORITY", "XDG_RUNTIME_DIR", "WAYLAND_DISPLAY")
                       if k in os.environ}
        browser = await pw.chromium.launch(channel="chrome", headless=False, env=browser_env,
                                            args=["--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
                                                  "--dns-prefetch-disable"])
        try:
            ctx = await browser.new_context(service_workers="block", accept_downloads=False, device_scale_factor=2,
                                            viewport={"width": 1280, "height": 840})
            blocked = []

            async def guard(route):
                req = route.request
                if req.method not in {"GET", "HEAD"} or not _permitted(req.url, allowed):
                    blocked.append(True)
                    return await route.abort()
                # Playwright's continue_ follows redirects; do not let an uninspected
                # Location through, even to another local port.
                try:
                    response = await route.fetch(max_redirects=0, timeout=6000)
                    if 300 <= response.status < 400:
                        blocked.append(True)
                        return await route.abort()
                    headers = dict(response.headers)
                    if "text/html" in headers.get("content-type", ""):
                        headers["content-security-policy"] = (
                            "default-src 'self'; connect-src 'self'; form-action 'none'; object-src 'none'; "
                            "frame-src 'none'; base-uri 'none'; style-src 'self' 'unsafe-inline'; img-src 'self' data:")
                    await route.fulfill(response=response, headers=headers)
                except BrowserError:
                    blocked.append(True)
                    try:
                        await route.abort()
                    except BrowserError:
                        pass

            async def no_socket(ws):
                blocked.append(True)
                await ws.close()

            await ctx.route("**/*", guard)
            await ctx.route_web_socket("**/*", no_socket)
            page = await ctx.new_page()
            page.set_default_timeout(6500)
            await page.goto(url, wait_until="networkidle")
            def guard_ok():
                if blocked or len(ctx.pages) != 1 or page.url != url:
                    raise Inconclusive("The page attempted an operation outside this local, read-only profile.")
            return await _experiment(page, ticket, profile, evidence_dir, emit, replay_actions, guard_ok)
        finally:
            await browser.close()


async def replay(defect: dict, profile: dict, evidence_dir: Path, emit, actions: dict) -> dict:
    """Use the same guarded browser, evidence and oracle; never request a new plan."""
    try:
        async with asyncio.timeout(100):
            return await _session(defect, profile, evidence_dir, emit, replay_actions=actions)
    except BrowserError:
        raise Inconclusive("Chrome could not replay the scenario on the isolated copy. Check Chrome and retry.") from None


async def investigate(defect: dict, profile: dict, evidence_dir: Path, emit) -> dict:
    """One report; no source access, fixes, commits, or tracker writes."""
    try:
        async with asyncio.timeout(340):
            return await _session(defect, profile, evidence_dir, emit)
    except (Inconclusive, PlannerError) as exc:
        message = str(exc)
    except TimeoutError:
        message = "The investigation reached its time limit without verifiable evidence."
    except BrowserError:
        message = "Chrome could not finish the local scenario. Check that Chrome is installed and the application is ready."
    return {"status": "needs_input", "observation": message, "screenshot": (evidence_dir / "screenshot.png").is_file()}
