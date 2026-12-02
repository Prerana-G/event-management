"""Real portal and API; a controllable SharePoint stand-in never touches a user's session."""

import asyncio
import os
import socket
import unittest
from contextlib import asynccontextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import uvicorn
from playwright.async_api import async_playwright, expect

from workbench.app import create_app
from workbench.register import AccessDenied, RegisterError, SignInRequired


@asynccontextmanager
async def local_portal(app):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        url = f"http://127.0.0.1:{sock.getsockname()[1]}"
        server = uvicorn.Server(uvicorn.Config(app, log_level="warning"))
        task = asyncio.create_task(server.serve(sockets=[sock]))
        try:
            async with asyncio.timeout(10):
                while not server.started:
                    await asyncio.sleep(.02)
            yield url
        finally:
            server.should_exit = True
            await task


@unittest.skipUnless(os.environ.get("DEFECT_BROWSER_TEST") == "1", "opt-in: disposable Chrome required")
class SharePointPortalTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.read_error = SignInRequired("Sign-in required.")
        self.login_result = None
        self.finish = asyncio.Event()
        self.opens = 0

        def read():
            if self.read_error:
                raise self.read_error
            return {"source": "SharePoint Online (live)", "defects": [{"id": "D1", "title": "Portal test defect"}]}

        async def connect():
            self.opens += 1
            await self.finish.wait()
            if self.login_result:
                raise self.login_result
            self.read_error = None

        self.enterContext(patch.dict(os.environ, dict.fromkeys(
            ("DEFECT_REGISTER_PATH", "DEFECT_GRAPH_DRIVE_ID", "DEFECT_GRAPH_ITEM_ID", "DEFECT_GRAPH_TOKEN"), ""
        )))
        runs = self.enterContext(TemporaryDirectory())
        app = create_app(Path(runs), register=read, sharepoint_connect=connect)
        self.url = await self.enterAsyncContext(local_portal(app))
        pw = await self.enterAsyncContext(async_playwright())
        browser = await pw.chromium.launch(channel="chrome")
        self.addAsyncCleanup(browser.close)
        self.page = await browser.new_page()
        self.posts, self.errors = [], []
        self.page.on("request", lambda request: self.posts.append(request.url) if request.method == "POST" else None)
        self.page.on("pageerror", lambda error: self.errors.append(str(error)))
        self.signin = self.page.get_by_role("button", name="Sign in to SharePoint", exact=True)
        self.title = self.page.locator("#sharepoint-title")
        self.defect = self.page.locator("#defect-title")

    async def asyncTearDown(self):
        self.finish.set()
        self.assertEqual(self.errors, [])

    async def test_first_use_rejoins_pending_signin_and_loads_defects_without_another_click(self):
        await self.page.set_viewport_size({"width": 390, "height": 844})
        await self.page.goto(self.url)
        await expect(self.title).to_have_text("Sign in to SharePoint to load the defect register")
        await expect(self.page.locator("#investigate")).to_be_disabled()
        self.assertTrue(await self.page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"))
        await self.page.locator("#reload").click()
        await expect(self.signin).to_be_visible()
        self.assertEqual((self.posts, self.opens), ([], 0))
        await self.signin.focus()
        await self.page.keyboard.press("Enter")
        await expect(self.title).to_have_text("Finish signing in to SharePoint")
        await self.page.reload()
        await expect(self.title).to_have_text("Finish signing in to SharePoint")
        self.finish.set()
        await expect(self.defect).to_have_text("Portal test defect")
        await expect(self.signin).to_be_hidden()
        await expect(self.page.locator("#investigate")).to_be_enabled()
        self.assertEqual((self.posts, self.opens), ([self.url + "/api/sharepoint/connect"], 1))

    async def test_expiry_while_investigating_and_canceled_signin_require_explicit_actions(self):
        self.read_error = None
        await self.page.goto(self.url)
        await expect(self.defect).to_have_text("Portal test defect")
        await expect(self.signin).to_be_hidden()
        self.assertEqual(self.posts, [])
        self.read_error = SignInRequired("Your session expired.")
        await self.page.locator("#investigate").click()
        await expect(self.signin).to_be_enabled()
        self.login_result = SignInRequired("Sign-in canceled.")
        await self.signin.click()
        await expect(self.title).to_have_text("Finish signing in to SharePoint")
        self.finish.set()
        await expect(self.signin).to_be_visible()
        self.assertEqual(self.opens, 1)
        self.login_result = None
        await self.signin.click()
        await expect(self.defect).to_have_text("Portal test defect")
        self.assertEqual(self.opens, 2)
        self.assertEqual(self.posts, [self.url + "/api/runs"] + [self.url + "/api/sharepoint/connect"] * 2)

    async def test_network_and_workbook_permission_failures_offer_reload_not_signin(self):
        for error in (AccessDenied("Workbook access denied."), RegisterError("SharePoint unreachable.")):
            self.read_error = error
            await self.page.goto(self.url)
            await expect(self.page.locator("#source-error")).to_contain_text(str(error))
            await expect(self.signin).to_be_hidden()
            await expect(self.page.locator("#reload")).to_be_enabled()
        self.read_error = None
        await self.page.locator("#reload").click()
        await expect(self.defect).to_have_text("Portal test defect")
        self.assertEqual((self.posts, self.opens), ([], 0))
