import asyncio
import os
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import AsyncMock, patch

from openpyxl import Workbook
from openpyxl.worksheet.table import Table
from playwright.async_api import async_playwright

from workbench import sharepoint_online as online
from workbench.register import AccessDenied, RegisterError, SignInRequired, _COLUMNS, _read_table, browser_register_enabled


TEST_URL = "https://demo.sharepoint.com/sites/qa/_layouts/15/Doc.aspx?sourcedoc=%7B00000000-0000-4000-8000-000000000001%7D"


def book(ids):
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(list(_COLUMNS))
    for identifier in ids:
        sheet.append([identifier, "Pilot", "Local", "Report", "Steps", "Expected", "Actual"])
    sheet.add_table(Table(displayName="Defects", ref=f"A1:G{sheet.max_row}"))
    out = BytesIO()
    workbook.save(out)
    workbook.close()
    return out.getvalue()


class ConnectionTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {"DEFECT_SHAREPOINT_WORKBOOK_URL": TEST_URL}))
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.profile = Path(tmp).resolve() / "sharepoint"
        self.enterContext(patch.object(online, "PROFILE", self.profile))
        self.browser = self.enterContext(patch.object(online, "_browser_read", new_callable=AsyncMock))

    def test_unconnected_never_reads_or_opens_login_on_reload(self):
        with self.assertRaisesRegex(SignInRequired, "Sign in to SharePoint"):
            online.fetch_online_workbook()
        self.browser.assert_not_called()
        self.assertFalse(self.profile.exists())

    def test_connect_checks_persistent_sign_in_and_reload_reads_new_data(self):
        initial, changed = book(["ONE"]), book(["ONE", "TWO"])
        self.browser.side_effect = [initial, initial, changed, RegisterError("Access expired")]
        asyncio.run(online.connect_online())
        self.assertEqual(online.fetch_online_workbook(), changed)
        with self.assertRaisesRegex(RegisterError, "Access expired"):
            online.fetch_online_workbook()
        self.assertEqual([c.args for c in self.browser.await_args_list], [(True,), (False,), (False,), (False,)])
        self.assertEqual(self.profile.stat().st_mode & 0o777, 0o700)
        self.assertFalse(list(self.profile.glob("*.xlsx")))

    def test_failed_connect_and_concurrent_access_do_not_launch_background_chrome(self):
        self.browser.side_effect = [book(["ONE"]), SignInRequired("Fresh sign-in required")]
        with self.assertRaisesRegex(RegisterError, "did not keep the session") as failed:
            asyncio.run(online.connect_online())
        self.assertEqual(failed.exception.code, "register_unavailable")
        with self.assertRaises(SignInRequired):
            online.fetch_online_workbook()
        with online._profile_lock(connecting=True), self.assertRaisesRegex(RegisterError, "already in progress"):
            online.fetch_online_workbook()
        self.assertEqual(self.browser.await_count, 2)

    def test_graph_and_offline_sources_never_require_the_chrome_connector(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertTrue(browser_register_enabled())
            for key in ("DEFECT_REGISTER_PATH", "DEFECT_GRAPH_ITEM_ID", "DEFECT_GRAPH_DRIVE_ID", "DEFECT_GRAPH_TOKEN"):
                with patch.dict(os.environ, {key: "configured"}):
                    self.assertFalse(browser_register_enabled())

    def test_recognizes_only_known_auth_and_access_redirects(self):
        for url in ("https://login.microsoftonline.com/common/oauth2/authorize", "/_layouts/15/Authenticate.aspx",
                    "/_forms/default.aspx"):
            self.assertIsInstance(online._redirect_error(url), SignInRequired)
        self.assertIsInstance(online._redirect_error("/_layouts/15/AccessDenied.aspx"), AccessDenied)
        for url in ("https://login.microsoftonline.com.example/signin", "http://login.microsoftonline.com/login",
                    "https://demo.sharepoint.com@example.com/_forms/default.aspx", "/other.aspx", ""):
            self.assertIsNone(online._redirect_error(url))

    def test_download_target_is_scoped_to_one_file_on_our_tenant(self):
        book = online._workbook()
        url = f"https://{book.host}{book.download_path}?UniqueId={book.file_id}"
        self.assertTrue(online._is_workbook(url))
        for variant in [url.replace("https:", "http:"), url.replace(book.host, book.host + ".example"),
                        url.replace(book.file_id, "other"), url.replace(book.host, "someone@" + book.host),
                        url + "&UniqueId=other", url.replace(book.download_path, "/different")]:
            self.assertFalse(online._is_workbook(variant))

    def test_configured_workbook_is_validated_before_signin_and_not_echoed(self):
        for url in ("", TEST_URL.replace("https:", "http:"), TEST_URL.replace("demo.", "wrong@demo."),
                    TEST_URL.replace("sharepoint.com", "sharepoint.com.example"),
                    TEST_URL.replace("sites/qa", "sites/.."), TEST_URL.replace("sourcedoc", "other"),
                    TEST_URL + "&sourcedoc=invalid", "https://demo.sharepoint.com/:x:/s/qa/signed-link"):
            with self.subTest(url=url), patch.dict(os.environ, {"DEFECT_SHAREPOINT_WORKBOOK_URL": url}):
                with self.assertRaises(RegisterError) as caught:
                    asyncio.run(online.connect_online())
                self.assertNotIsInstance(caught.exception, SignInRequired)
                self.assertNotIn("signed-link", str(caught.exception))
                self.browser.assert_not_called()
        with patch.dict(os.environ, {"DEFECT_SHAREPOINT_WORKBOOK_URL": TEST_URL.replace("/sites/", "/:x:/r/sites/") + "&e=private"}):
            self.assertNotIn("private", online._workbook().view_url)
            self.assertNotIn("/:x:/r", online._workbook().view_url)


@unittest.skipUnless(os.environ.get("DEFECT_BROWSER_TEST") == "1", "opt-in real Chrome, simulated SharePoint responses")
class DownloadTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {"DEFECT_SHAREPOINT_WORKBOOK_URL": TEST_URL}))

    async def test_sign_in_window_ready_denied_and_closed(self):
        async with async_playwright() as pw:
            browser = await pw.chromium.launch(channel="chrome", headless=True,
                                               args=["--host-resolver-rules=MAP * ~NOTFOUND"])
            try:
                for outcome in ("ready", "denied", "closed"):
                    ctx = await browser.new_context(service_workers="block")
                    page = await ctx.new_page()
                    await ctx.route("**/*", lambda route: route.fulfill(
                        status=403 if outcome == "denied" else 200, content_type="text/html",
                        body="<iframe id='WacFrame'></iframe>" if outcome == "ready" else "<p>test page</p>"))
                    if outcome == "closed":
                        async with page.expect_event("domcontentloaded"):
                            waiting = asyncio.create_task(online._wait_for_sign_in(ctx))
                        await page.close()
                        with self.assertRaisesRegex(SignInRequired, "window was closed"):
                            await waiting
                    elif outcome == "denied":
                        with self.assertRaises(AccessDenied):
                            await online._wait_for_sign_in(ctx)
                    else:
                        await online._wait_for_sign_in(ctx)
                    await ctx.close()
            finally:
                await browser.close()

    async def test_expired_auth_and_other_redirects_are_distinct_without_following_them(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            async with async_playwright() as pw:
                browser = await pw.chromium.launch(channel="chrome", headless=True,
                                                   args=["--host-resolver-rules=MAP * ~NOTFOUND"])
                ctx = await browser.new_context(service_workers="block", java_script_enabled=False)
                try:
                    replies = iter([(302, "https://login.microsoftonline.com/common/oauth2/authorize"),
                                    (302, "https://example.invalid/not-the-workbook"), (401, None), (503, None)])
                    seen = []
                    responses = []
                    ctx.on("response", lambda response: responses.append(online._is_workbook(response.url)))

                    async def respond(route):
                        seen.append(online._is_workbook(route.request.url))
                        if not seen[-1]:
                            await route.abort()  # No navigation to any redirected site is allowed.
                            return
                        status, target = next(replies)
                        await route.fulfill(status=status, headers={"Location": target} if target else {},
                                            content_type="text/html", body="Synthetic response")

                    await ctx.route("**/*", respond)
                    for code in ("sharepoint_sign_in_required", "register_unavailable",
                                 "sharepoint_sign_in_required", "register_unavailable"):
                        with self.assertRaises(RegisterError) as error:
                            await online._download(ctx, folder)
                        self.assertEqual(error.exception.code, code, f"read {len(seen)}: {error.exception}")
                    self.assertEqual(seen, [True] * 4)
                    self.assertTrue(all(responses))
                finally:
                    await browser.close()

    async def test_fresh_downloads_and_access_denial_in_chrome(self):
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as profile:
            folder = Path(tmp)
            async with async_playwright() as pw:
                ctx = await pw.chromium.launch_persistent_context(profile, channel="chrome", headless=True,
                                                                   downloads_path=folder, service_workers="block",
                                                                   java_script_enabled=False)
                try:
                    urls = []
                    async def respond(route):
                        urls.append(route.request.url)
                        if len(urls) < 3 and online._is_workbook(route.request.url):
                            ids = ["ONE"] if len(urls) == 1 else ["ONE", "TWO"]
                            await route.fulfill(status=200, headers={
                                "Content-Disposition": 'attachment; filename="Defect Register.xlsx"',
                                "Content-Type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                            }, body=book(ids))
                        else:
                            await route.fulfill(status=403, content_type="text/html", body="Access denied (synthetic)")
                    # All requests intercepted. No tenant, live data or existing profile is accessed.
                    await ctx.route("**/*", respond)
                    async with asyncio.timeout(30):
                        for ids in (["ONE"], ["ONE", "TWO"]):
                            content = await online._download(ctx, folder)
                            self.assertEqual([r["id"] for r in _read_table(content)], ids)
                        with self.assertRaisesRegex(AccessDenied, "read/download access"):
                            await online._download(ctx, folder)
                    self.assertEqual(len(set(urls)), 3)
                finally:
                    await ctx.close()
