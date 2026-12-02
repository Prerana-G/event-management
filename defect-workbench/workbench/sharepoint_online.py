"""Read the pilot workbook via its ordinary, user-authorized SharePoint download."""

import asyncio
import fcntl
import os
import re
import stat
import sys
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import parse_qs, urljoin, urlsplit
from uuid import UUID, uuid4

from playwright.async_api import BrowserContext, Download, Error as BrowserError, TimeoutError as BrowserTimeout, async_playwright

from .register import AccessDenied, RegisterError, SignInRequired, _MAX_BYTES, _read_table


PROFILE = Path(__file__).resolve().parents[1] / ".local" / "sharepoint-profile"
SIGN_IN = "Sign in to SharePoint to load the defect register."
NO_ACCESS = "SharePoint did not permit the workbook download. Check your account's read/download access."


@dataclass(frozen=True)
class WorkbookTarget:
    host: str
    folder: str
    file_id: str

    @property
    def download_path(self):
        return self.folder + "download.aspx"

    @property
    def view_url(self):
        return f"https://{self.host}{self.folder}doc.aspx?sourcedoc=%7B{self.file_id}%7D&action=view"


def _workbook() -> WorkbookTarget:
    """Accept the workbook's address, not a credential, sharing token or arbitrary download URL."""
    raw = os.environ.get("DEFECT_SHAREPOINT_WORKBOOK_URL", "").strip()
    if not raw:
        raise RegisterError("Set DEFECT_SHAREPOINT_WORKBOOK_URL to your workbook's SharePoint address, "
                            "or start the local demo instead.")
    try:
        parts = urlsplit(raw)
        host = parts.netloc.lower().removesuffix(":443")
        path = parts.path.removeprefix("/:x:/r")
        if (parts.scheme != "https" or not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.sharepoint\.com", host)
                or not re.fullmatch(r"/(?:(?:sites|teams|personal)/(?:[a-z0-9._~-]|%20)+/)?_layouts/15/doc\.aspx", path, re.I)
                or any(part in (".", "..") for part in path.split("/"))):
            raise ValueError
        ids = [v for k, values in parse_qs(parts.query).items() if k.casefold() == "sourcedoc" for v in values]
        if len(ids) != 1:
            raise ValueError
        return WorkbookTarget(host, path[:path.rindex("/") + 1], str(UUID(ids[0])))
    except ValueError:
        raise RegisterError("Use the HTTPS address from Excel for the web ending in Doc.aspx?sourcedoc=…, "
                            "not a shortened sharing link.") from None


def _is_workbook(url: str) -> bool:
    book = _workbook()
    try:
        target = urlsplit(url)
        ids = [v.strip("{}").lower() for k, values in parse_qs(target.query).items()
               if k.lower() == "uniqueid" for v in values]
        return (target.scheme == "https" and target.netloc.lower() in (book.host, book.host + ":443")
                and target.path.casefold() == book.download_path.casefold() and ids == [book.file_id])
    except ValueError:
        return False


def _redirect_error(target: str) -> RegisterError | None:
    """Classify known sign-in/access routes. Never expose redirect URLs or follow them to read a file."""
    book = _workbook()
    try:
        parts = urlsplit(urljoin(book.view_url, target))
        if not target or parts.scheme != "https":
            return None
        host = parts.netloc.lower().removesuffix(":443")
        if host in ("login.microsoftonline.com", "login.windows.net", "login.microsoft.com"):
            return SignInRequired(SIGN_IN)
        if host == book.host:
            path = parts.path.lower()
            if path.endswith(("/_layouts/15/authenticate.aspx", "/_forms/default.aspx")):
                return SignInRequired(SIGN_IN)
            if path.endswith("/_layouts/15/accessdenied.aspx"):
                return AccessDenied(NO_ACCESS)
    except ValueError:
        pass
    return None


def _status_error(status: int) -> RegisterError | None:
    if status == 401:
        return SignInRequired(SIGN_IN)
    if status == 403:
        return AccessDenied(NO_ACCESS)
    if status == 404:
        return RegisterError("The online Defect Register could not be found. Check access to the shared workbook.")
    if status >= 400:
        return RegisterError(f"SharePoint could not load the register (HTTP {status}). Try reloading it later.")
    return None


@contextmanager
def _profile_lock(*, connecting: bool):
    if connecting:
        PROFILE.parent.mkdir(exist_ok=True, mode=0o700)
        PROFILE.mkdir(exist_ok=True, mode=0o700)
    if not PROFILE.exists():
        raise SignInRequired(SIGN_IN)
    info = PROFILE.lstat()
    if (PROFILE.resolve() != PROFILE or not stat.S_ISDIR(info.st_mode)
            or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700):
        raise RegisterError("The dedicated SharePoint profile must be a private, owner-only directory.")
    with os.fdopen(os.open(PROFILE / ".reader-lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600), "rb+") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RegisterError("A SharePoint read or sign-in is already in progress. Reload after it finishes.") from None
        if not connecting and not (PROFILE / ".connected").is_file():
            raise SignInRequired(SIGN_IN)
        yield


async def _contents(download: Download, folder: Path) -> bytes:
    if not _is_workbook(download.url) or download.suggested_filename.casefold() != "defect register.xlsx":
        await download.cancel()
        raise RegisterError("SharePoint did not return the configured Defect Register workbook.")
    pending = asyncio.create_task(download.path())
    try:
        while not pending.done():
            await asyncio.wait({pending}, timeout=0.2)
            # Bound the temporary Chrome transfer too, not just the returned bytes.
            for item in folder.iterdir():
                try:
                    size = item.stat().st_size
                except FileNotFoundError:  # Chromium renames partial downloads.
                    continue
                if size > _MAX_BYTES:
                    await download.cancel()
                    raise RegisterError("The register exceeds the 8 MiB file limit.")
        path = await pending
        if path is None or path.parent.resolve() != folder.resolve() or not path.is_file():
            raise RegisterError("The SharePoint download did not finish.")
        with path.open("rb") as stream:
            content = stream.read(_MAX_BYTES + 1)
        if len(content) > _MAX_BYTES:
            raise RegisterError("The register exceeds the 8 MiB file limit.")
        return content
    finally:
        pending.cancel()
        await asyncio.gather(pending, return_exceptions=True)


async def _download(ctx: BrowserContext, folder: Path) -> bytes:
    book = _workbook()
    page = await ctx.new_page()
    # Intercept the response *before* Chrome follows redirects. Only the
    # separate user-initiated sign-in page can navigate an identity-provider flow.
    session = await ctx.new_cdp_session(page)
    refused = None

    async def guard_response(event):
        nonlocal refused
        status = event.get("responseStatusCode", 0)
        if 300 <= status < 400:
            location = next((h["value"] for h in event.get("responseHeaders", [])
                             if h["name"].lower() == "location"), "")
            refused = (_redirect_error(location) or
                       RegisterError("SharePoint redirected away from the configured workbook download."))
        elif error := _status_error(status):
            refused = error
        elif any(h["name"].lower() == "content-type" and h["value"].lower().startswith("text/html")
                 for h in event.get("responseHeaders", [])):
            # Do not render an unexpected HTML page or load any of its subresources.
            refused = RegisterError("SharePoint returned a web page instead of the configured workbook.")
        if refused:
            await session.send("Fetch.failRequest", {"requestId": event["requestId"], "errorReason": "BlockedByClient"})
        else:
            await session.send("Fetch.continueRequest", {"requestId": event["requestId"]})

    session.on("Fetch.requestPaused", guard_response)
    await session.send("Fetch.enable", {"patterns": [
        {"urlPattern": f"https://{book.host}{book.download_path}*", "requestStage": "Response"}]})
    await session.send("Network.enable")
    await session.send("Network.setCacheDisabled", {"cacheDisabled": True})
    await session.send("Network.setBlockedURLs", {
        "urlPatterns": [{"urlPattern": f"https://{book.host}{book.download_path}", "block": False},
                        {"urlPattern": "*://*/*", "block": True}],
    })
    # This is the normal SharePoint MS-FILESYNC download URL, not a signed link.
    # Unique per navigation: Reload register must not reuse a cached workbook.
    url = f"https://{book.host}{book.download_path}?UniqueId={book.file_id}&wbread={uuid4().hex}"
    async with page.expect_download(timeout=16_000) as event:
        try:
            response = await page.goto(url, wait_until="commit", timeout=15_000)
        except BrowserError as exc:
            # Chromium reports an aborted document navigation when it becomes a download.
            if refused:
                raise refused from None
            if "net::ERR_BLOCKED_BY_CLIENT" in str(exc):
                raise RegisterError("SharePoint redirected away from the configured workbook download.") from None
            if not any(msg in str(exc) for msg in ("Download is starting", "net::ERR_ABORTED")):
                raise
        else:
            if response:
                # A real download has no committed HTML document. Do not automate an SSO challenge.
                raise RegisterError("SharePoint returned a web page instead of the configured workbook.")
    return await _contents(await event.value, folder)


async def _wait_for_sign_in(ctx: BrowserContext):
    book = _workbook()
    page = ctx.pages[0] if ctx.pages else await ctx.new_page()
    problem = asyncio.get_running_loop().create_future()

    def workbook_response(response):
        # Only observe top-level responses from SharePoint. Never inspect Microsoft/MFA form contents.
        if (not problem.done() and response.request.is_navigation_request()
                and response.frame == page.main_frame and response.url.startswith(f"https://{book.host}/")):
            error = _redirect_error(response.url) or _status_error(response.status)
            if error and not isinstance(error, SignInRequired):
                problem.set_result(error)

    page.on("response", workbook_response)
    try:
        await page.goto(book.view_url, wait_until="commit", timeout=25_000)
        loaded = asyncio.create_task(page.locator("iframe[id^='WacFrame'], iframe[name^='WacFrame'], "
                                                  "iframe[title='Office on the web Frame']").first.wait_for(
                                                      state="attached", timeout=285_000))
        try:
            await asyncio.wait({problem, loaded}, return_when=asyncio.FIRST_COMPLETED)
            if problem.done():
                raise problem.result()
            try:
                await loaded
            except BrowserTimeout:
                if page.url.startswith(f"https://{book.host}/") and not isinstance(_redirect_error(page.url), SignInRequired):
                    raise RegisterError("SharePoint did not finish opening the workbook. Check your access and try reloading it.") from None
                raise SignInRequired("Sign-in timed out. Select Sign in to SharePoint to try again.") from None
        finally:
            loaded.cancel()
            await asyncio.gather(loaded, return_exceptions=True)
    except BrowserError:
        if page.is_closed():
            raise SignInRequired("The sign-in window was closed. Select Sign in to SharePoint to try again.") from None
        raise
    finally:
        page.remove_listener("response", workbook_response)
        problem.cancel()


async def _browser_read(interactive: bool) -> bytes:
    try:
        async with asyncio.timeout(310 if interactive else 20), async_playwright() as pw:
            with TemporaryDirectory(prefix="defect-register-") as temp:
                env = {k: os.environ[k] for k in ("PATH", "HOME", "TMPDIR", "LANG", "LC_ALL", "DISPLAY",
                                                  "XAUTHORITY", "XDG_RUNTIME_DIR", "WAYLAND_DISPLAY") if k in os.environ}
                ctx = await pw.chromium.launch_persistent_context(
                    PROFILE, channel="chrome", headless=not interactive, accept_downloads=True,
                    downloads_path=temp, service_workers="block", java_script_enabled=interactive, env=env,
                    ignore_default_args=["--use-mock-keychain", "--password-store=basic"], timeout=8000)
                try:
                    if interactive:
                        await _wait_for_sign_in(ctx)
                    return await _download(ctx, Path(temp))
                finally:
                    await ctx.close()
    except (TimeoutError, BrowserError, OSError):
        raise RegisterError("Chrome could not finish loading the online register. Check the network and Chrome installation.") from None


async def _read(connecting: bool) -> bytes:
    _workbook()  # Reject missing/invalid configuration before asking anyone to sign in.
    try:
        with _profile_lock(connecting=connecting):
            if connecting:
                # The operator handles sign-in/MFA directly in the visible browser.
                # Test again *after* closing it: some tenants disallow persistent sessions.
                _read_table(await _browser_read(True))
            try:
                content = await _browser_read(False)
            except SignInRequired:
                if connecting:
                    raise RegisterError("Sign-in finished, but SharePoint did not keep the session. "
                                        "Check whether your organization allows persistent browser sessions.") from None
                raise
            if connecting:
                _read_table(content)
                (PROFILE / ".connected").touch(mode=0o600)
            return content
    except OSError:
        raise RegisterError("The workbench could not access its private SharePoint browser profile.") from None


def fetch_online_workbook() -> bytes:
    """Always issue a new online read. No stored workbook is a fallback."""
    return asyncio.run(_read(False))


async def connect_online() -> bytes:
    """Open the dedicated browser only at the operator's request and verify the saved session."""
    return await _read(True)


def main() -> int:
    print("Sign in to your work Microsoft account in the separate Chrome window. "
          "The workbench will close it and verify that it can reload Defect Register.xlsx.", flush=True)
    try:
        content = asyncio.run(connect_online())
    except RegisterError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print(f"Connected to the online Defect Register ({len(_read_table(content))} defects).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
