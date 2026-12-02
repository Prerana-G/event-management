"""Rehearse the live portal on a chosen report, without applying changes to the original checkout."""

import argparse
import asyncio
import json
import os
import socket
import sys
from pathlib import Path
from tempfile import mkdtemp

import uvicorn
from playwright.async_api import async_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from workbench.app import create_app


async def check_repair(page, evidence):
    async with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/repair")) as started:
        await page.get_by_role("button", name="Prepare and verify fix", exact=True).click()
    response = await started.value
    assert response.status == 202
    run_id = (await response.json())["id"]
    await page.locator('#repair-status:is([data-state="verified"],[data-state="needs_input"])').wait_for(timeout=620000)
    state = (await (await page.request.get(f"/api/runs/{run_id}")).json())["repair"]
    print("Repair:", state["status"], "|", state.get("observation"), flush=True)
    if state["status"] != "verified":
        raise RuntimeError("Not verified; see the saved run and evidence: " + str(evidence))
    assert await page.locator("#repair-status").inner_text() == "Verified — ready for review"
    assert await page.locator("#run-status").inner_text() == "Reproduced"
    assert state["verification"]["before"] and state["verification"]["after"] and state["patchSha256"]
    for selector in ("#before-evidence", "#after-evidence", "#patch"):
        assert await page.locator(selector).is_visible()
        href = await page.locator(selector).get_attribute("href")
        artifact = await page.request.get(href)
        assert artifact.ok
        content = await artifact.body()
        assert content.startswith(b"\x89PNG") if selector != "#patch" else b"@@ " in content
    assert await page.locator("#test-evidence a").count() == 3
    for link in state["testLogUrls"].values():
        log = await page.request.get(link)
        assert log.ok and (await log.text()).strip()
    attempt = Path(state["checkoutPath"]).parent
    before = json.loads((evidence / run_id / "scenario.json").read_text())
    after = json.loads((attempt / "after.json").read_text())
    assert (after["actions"], after["check"]) == (before["actions"], before["check"])
    await page.reload()
    await page.locator('#repair-status[data-state="verified"]').wait_for()
    await page.locator("#repair").screenshot(path=evidence / "portal-repair.png", animations="disabled")
    print("Proposed patch:", attempt / "patch.diff", flush=True)


async def main(defect, repair=False):
    out = ROOT / ".local" / "browser-smoke"
    out.mkdir(parents=True, exist_ok=True)
    evidence = Path(mkdtemp(prefix="model-", dir=out))
    print("Evidence:", evidence, flush=True)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(create_app(evidence), log_level="warning"))
        serve = asyncio.create_task(server.serve(sockets=[sock]))
        try:
            async with asyncio.timeout(10):
                while not server.started:
                    await asyncio.sleep(0.05)
            async with async_playwright() as pw:
                browser = await pw.chromium.launch(channel="chrome", env={
                    k: v for k, v in os.environ.items() if k not in ("OPENAI_API_KEY", "DEFECT_GRAPH_TOKEN")})
                try:
                    page = await browser.new_page(base_url=f"http://127.0.0.1:{port}", viewport={"width": 1440, "height": 980})
                    await page.goto(f"http://127.0.0.1:{port}/")
                    await page.locator("#defects").select_option(defect, timeout=45000)
                    await page.get_by_role("button", name="Investigate defect").click()
                    await page.locator('#run-status:is([data-state="reproduced"],[data-state="needs_input"],[data-state="not_reproduced"])').wait_for(timeout=375000)
                    result = await page.locator("#run-status").inner_text()
                    observation = await page.locator("#observation").inner_text()
                    print(f"Live model | {defect} | {result}: {observation}", flush=True)
                    if result == "Needs input" or (repair and result != "Reproduced"):
                        raise RuntimeError("No verified reproduction available for the requested rehearsal.")
                    screenshot = await page.locator("#evidence").get_attribute("href")
                    assert screenshot and (await page.request.get(screenshot)).ok
                    await page.screenshot(path=evidence / "portal.png", full_page=True)
                    if repair:
                        await check_repair(page, evidence)
                    print("Evidence:", evidence, flush=True)
                finally:
                    await browser.close()
        finally:
            server.should_exit = True
            await serve


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", required=True, help="confirm use of the configured model on this report")
    parser.add_argument("--defect", required=True, help="ID of the report to investigate")
    parser.add_argument("--repair", action="store_true", help="also exercise live repair, regression and browser replay")
    args = parser.parse_args()
    asyncio.run(main(args.defect, args.repair))
