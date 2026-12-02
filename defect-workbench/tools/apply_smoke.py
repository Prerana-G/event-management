"""Rehearse the portal's Apply changes action in a throwaway clone, not the demo checkout.

Uses the evidence from a previous browser_smoke.py --live --repair run. No model
calls, workbook access, or running Service Request Console instance required.
"""

import asyncio
import json
import os
import shutil
import socket
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory, mkdtemp
from urllib.parse import urlsplit

import uvicorn
from playwright.async_api import async_playwright, expect

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from workbench.app import create_app
from workbench.repair import MOCK, REVISION
from workbench.patch_apply import SOURCE_FILES

START = "smoke/original"
BRANCH = "smoke/review"


def git(cwd, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    return subprocess.check_output(["git", "-c", "core.hooksPath=/dev/null", *args],
                                   cwd=cwd, env=env, timeout=15)


def copy_evidence(runs):
    for file in sorted((ROOT / ".local/browser-smoke").glob("model-*/*/run.json"), key=lambda p:p.stat().st_mtime, reverse=True):
        run = json.loads(file.read_text())
        repair = run.get("repair", {})
        if not repair.get("verification") or not repair.get("patchSha256") or repair.get("status") != "verified" or repair.get("applied"):
            continue
        directory = runs / run["id"]
        shutil.copytree(file.parent, directory, symlinks=True)
        attempt = directory / ("repair-" + repair["attemptId"])
        repair["checkoutPath"] = str(attempt / "checkout")
        (directory / "run.json").write_text(json.dumps(run))
        return run, attempt
    sys.exit("First run tools/browser_smoke.py --live --defect <id> --repair to create verified evidence.")


async def exercise(page, repo, run, attempt, captures):
    await page.goto("/")
    await page.evaluate("(v) => sessionStorage.setItem('defect-workbench/current-run', JSON.stringify(v))",
                        {"id": run["id"], "defectId": run["defectId"]})
    await page.reload()
    submit = page.get_by_role("button", name="Apply changes", exact=True)
    picker = page.get_by_role("combobox", name="Target branch")
    refresh = page.locator("#refresh-target")
    await expect(submit).to_be_enabled()
    await expect(page.locator("#apply-repo")).to_have_text(str(repo))
    await expect(picker).to_have_value(START)
    choices = await picker.locator("option").evaluate_all("options => options.map(o => o.value).filter(Boolean)")
    assert set(choices) == set(git(repo, "for-each-ref", "--format=%(refname:lstrip=2)", "refs/heads/").decode().splitlines())
    patch = await page.request.get(await page.locator("#patch").get_attribute("href"))
    assert patch.ok and (await patch.body()) == (attempt / "patch.diff").read_bytes()

    changed = [name for name in SOURCE_FILES if (repo / name).read_bytes() != (attempt / "checkout" / name).read_bytes()]
    assert changed
    baseline = {name:(repo / name).read_bytes() for name in changed}
    git(repo, "branch", BRANCH, REVISION)
    async with page.expect_response(lambda r: r.request.method == "GET" and r.url.endswith("/apply-target")):
        await refresh.click()
    await picker.select_option(BRANCH)
    await expect(submit).to_be_enabled()
    assert git(repo, "branch", "--show-current").decode().strip() == START
    assert git(repo, "status", "--porcelain") == b""
    git(repo, "branch", "-m", BRANCH, BRANCH + "-renamed")
    await refresh.click()
    await expect(picker).to_have_value("")
    await expect(submit).to_be_disabled()
    git(repo, "branch", "-m", BRANCH + "-renamed", BRANCH)
    await refresh.click()
    await picker.select_option(BRANCH)
    await expect(submit).to_be_enabled()
    await page.locator("#apply-panel").screenshot(path=captures / "target.png")

    # A local edit made after preview must prevent switching or writing any hunk.
    conflict = repo / "unrelated-review-note.txt"
    sentinel = b"Staged on the original branch by the engineer.\n"
    conflict.write_bytes(sentinel)
    git(repo, "add", "--", conflict.name)
    dirty_index = git(repo, "ls-files", "--stage")
    async with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/apply")) as refusal:
        await submit.click()
    assert (await refusal.value).status == 409
    await expect(page.locator("#apply-error")).to_be_visible()
    await page.locator("#apply-panel").screenshot(path=captures / "conflict.png")
    assert conflict.read_bytes() == sentinel and all((repo / name).read_bytes() == baseline[name] for name in changed)
    assert git(repo, "ls-files", "--stage") == dirty_index
    assert git(repo, "branch", "--show-current").decode().strip() == START
    git(repo, "restore", "--staged", "--", conflict.name)
    conflict.unlink()  # Only our test-created file in the temporary clone.
    index = git(repo, "ls-files", "--stage")

    async with page.expect_response(lambda r: r.request.method == "GET" and r.url.endswith("/apply-target")):
        await refresh.click()
    await picker.select_option(BRANCH)
    await expect(submit).to_be_enabled()
    await submit.focus()
    async with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/apply")) as success:
        await page.keyboard.press("Enter")
    result = await success.value
    assert result.ok, (result.status, await result.text())
    receipt = (await result.json())["repair"]["applied"]
    assert receipt["branch"] == BRANCH and receipt["repo"] == str(repo)
    applied = page.get_by_role("button", name="Applied", exact=True)
    await expect(applied).to_be_disabled()
    for file in changed:
        assert (repo / file).read_bytes() == (attempt / "checkout" / file).read_bytes()
    assert git(repo, "ls-files", "--stage") == index
    assert git(repo, "rev-parse", "HEAD").decode().strip() == REVISION
    assert git(repo, "branch", "--show-current").decode().strip() == BRANCH
    assert set(git(repo, "status", "--porcelain").decode().splitlines()) == {" M " + name for name in changed}
    await page.set_viewport_size({"width": 390, "height": 844})
    await page.reload()
    await expect(applied).to_be_visible()
    await expect(applied).to_be_disabled()
    await expect(page.locator("#applied-branch")).to_have_text(BRANCH)
    assert await page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    await page.locator("#apply-panel").screenshot(path=captures / "applied-mobile.png")


async def main():
    with TemporaryDirectory(prefix="apply-smoke-") as tmp, socket.socket() as sock:
        folder = Path(tmp).resolve()
        repo, runs = folder / "service-request-console", folder / "runs"
        git(folder, "clone", "--quiet", "--no-local", "--no-checkout", str(MOCK), str(repo))
        git(repo, "switch", "--quiet", "-c", START, REVISION)
        run, attempt = copy_evidence(runs)
        captures = Path(mkdtemp(prefix="apply-", dir=ROOT / ".local/browser-smoke"))
        app = create_app(runs_dir=runs, apply_repo=repo,
                         register=lambda: {"source": "Saved synthetic run", "defects": [run["report"]]})
        sock.bind(("127.0.0.1", 0))
        server = uvicorn.Server(uvicorn.Config(app, log_level="warning"))
        serve = asyncio.create_task(server.serve(sockets=[sock]))
        try:
            async with asyncio.timeout(10):
                while not server.started:
                    await asyncio.sleep(.05)
            async with async_playwright() as pw:
                browser = await pw.chromium.launch(channel="chrome")
                try:
                    page = await browser.new_page(base_url=f"http://127.0.0.1:{sock.getsockname()[1]}")
                    errors, statuses, posts = [], [], []
                    page.on("pageerror", lambda e: errors.append(str(e)))
                    def log_error(message):
                        path = urlsplit(message.location.get("url", "")).path
                        # Browsers try /favicon.ico even though this portal declares no icon.
                        if message.type == "error" and not (
                            (path == "/favicon.ico" and "status of 404" in message.text) or
                            (path.endswith("/apply") and "status of 409" in message.text)
                        ):
                            errors.append((message.text, path))
                    page.on("console", log_error)
                    page.on("response", lambda r: statuses.append((r.status, r.url)) if r.status >= 400
                            and not (r.status == 404 and urlsplit(r.url).path == "/favicon.ico") else None)
                    page.on("request", lambda r: posts.append(r.url) if r.method == "POST" else None)
                    await exercise(page, repo, run, attempt, captures)
                    assert not errors, errors
                    assert len(statuses) == 1 and statuses[0][0] == 409 and statuses[0][1].endswith("/apply"), statuses
                    assert len(posts) == 2 and len(set(posts)) == 1, posts
                finally:
                    await browser.close()
        finally:
            server.should_exit = True
            await serve
    print("PASS: local-only branch list and refresh; read-only selection; refused dirty switch; "
          "selected branch checked out only on Apply, exact unstaged patch, unchanged index and commit; "
          "persistent branch receipt and mobile layout. Original repository untouched.")
    print("Evidence:", captures)


if __name__ == "__main__":
    asyncio.run(main())
