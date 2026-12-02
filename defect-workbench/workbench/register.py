"""Read the Defects Excel table without modifying the workbook or its source."""

import os
from io import BytesIO
from pathlib import Path
from urllib.parse import quote, urlsplit
from zipfile import BadZipFile, ZipFile

import httpx
from openpyxl import load_workbook
from openpyxl.utils.cell import range_boundaries


class RegisterError(Exception):
    """A diagnostic suitable for showing in the workbench."""

    code = "register_unavailable"


class SignInRequired(RegisterError):
    code = "sharepoint_sign_in_required"


class AccessDenied(RegisterError):
    code = "sharepoint_access_denied"


_COLUMNS = {
    "Defect ID": "id",
    "Application": "application",
    "Reported Environment": "environment",
    "Title": "title",
    "Steps to Reproduce": "steps",
    "Expected Result": "expected",
    "Actual Result": "actual",
}
_MAX_BYTES = 8 * 1024 * 1024
_MAX_ROWS = 10_000


def _read_table(content: bytes) -> list[dict]:
    if len(content) > _MAX_BYTES:
        raise RegisterError("The register exceeds the 8 MiB file limit.")
    try:
        # Excel is a ZIP container. Bound its expanded size before parsing.
        with ZipFile(BytesIO(content)) as archive:
            if sum(entry.file_size for entry in archive.infolist()) > 32 * 1024 * 1024:
                raise RegisterError("The expanded workbook exceeds the 32 MiB limit.")
        # openpyxl's streaming mode does not expose named tables. We never save.
        book = load_workbook(BytesIO(content), data_only=True, keep_links=False)
    except (BadZipFile, ValueError, OSError, KeyError, SyntaxError, TypeError, RuntimeError):
        raise RegisterError("The register is not a readable, unencrypted .xlsx workbook.") from None
    try:
        for sheet in book.worksheets:
            if "Defects" not in sheet.tables:
                continue
            table = sheet.tables["Defects"]
            left, top, right, bottom = range_boundaries(table.ref)
            if right - left >= 128 or bottom - top > _MAX_ROWS:
                raise RegisterError("The Defects table exceeds the supported size.")
            headers = [str(sheet.cell(top, c).value or "").strip() for c in range(left, right + 1)]
            missing = [name for name in _COLUMNS if headers.count(name) != 1]
            if missing:
                raise RegisterError("Defects needs one column named: " + ", ".join(missing))
            positions = {key: headers.index(name) for name, key in _COLUMNS.items()}
            result, seen = [], set()
            for number in range(top + 1, bottom - int(table.totalsRowCount or 0) + 1):
                row = {}
                for key, index in positions.items():
                    value = sheet.cell(number, left + index).value
                    row[key] = "" if value is None else str(value).strip()
                if not any(row.values()):
                    continue
                identifier = row["id"].casefold()
                if not identifier or identifier in seen:
                    raise RegisterError(f"Defects row {number} needs a unique, nonempty Defect ID.")
                seen.add(identifier)
                result.append(row)
            return result
        raise RegisterError("No Excel table named Defects was found. A worksheet name is not a table name.")
    finally:
        book.close()


def _read_response(response: httpx.Response) -> bytes:
    if response.status_code != 200:
        raise RegisterError(f"Microsoft could not read the configured register (HTTP {response.status_code}).")
    data = bytearray()
    for chunk in response.iter_bytes():
        if len(data) + len(chunk) > _MAX_BYTES:
            raise RegisterError("The register exceeds the 8 MiB file limit.")
        data.extend(chunk)
    return bytes(data)


def _fetch_graph(client: httpx.Client, drive: str, item: str, token: str) -> bytes:
    url = f"https://graph.microsoft.com/v1.0/drives/{quote(drive, safe='')}/items/{quote(item, safe='')}/content"
    try:
        with client.stream("GET", url, headers={"Authorization": f"Bearer {token}"}) as response:
            if response.status_code != 302:
                return _read_response(response)
            location = response.headers.get("Location", "")
        target = urlsplit(location)
        hostname = target.hostname or ""
        if (target.scheme != "https" or target.username or target.password or target.port not in (None, 443)
                or not hostname.endswith((".sharepoint.com", ".sharepointonline.com", ".1drv.com"))):
            raise RegisterError("Microsoft returned an unsupported download location.")
        # This URL is preauthorized. Never forward the Graph bearer token.
        with client.stream("GET", location) as response:
            return _read_response(response)
    except (httpx.HTTPError, ValueError):
        raise RegisterError("Could not reach the configured Microsoft register.") from None


def fetch_online_workbook() -> bytes:
    from .sharepoint_online import fetch_online_workbook as download
    return download()


def _configured_sources():
    path = os.environ.get("DEFECT_REGISTER_PATH", "").strip()
    graph = [os.environ.get(key, "").strip() for key in (
        "DEFECT_GRAPH_DRIVE_ID", "DEFECT_GRAPH_ITEM_ID", "DEFECT_GRAPH_TOKEN"
    )]
    return path, graph


def browser_register_enabled() -> bool:
    path, graph = _configured_sources()
    return not path and not any(graph)


def read_register() -> dict:
    """Read the online workbook afresh, unless an alternate source is explicitly configured."""
    path, graph = _configured_sources()
    if path and any(graph):
        raise RegisterError("Configure only one register source: a workbook path or Microsoft Graph.")
    if path:
        try:
            with Path(path).expanduser().open("rb") as stream:
                content = stream.read(_MAX_BYTES + 1)
        except OSError:
            raise RegisterError("Could not open the configured local register. Check its path and permissions.") from None
        source = ("OneDrive synced file (sync freshness not verified)"
                  if os.environ.get("DEFECT_REGISTER_SYNCED") == "1" else "Local workbook snapshot")
    elif all(graph):
        with httpx.Client(timeout=12, follow_redirects=False) as client:
            content = _fetch_graph(client, *graph)
        source = "SharePoint via Microsoft Graph (live)"
    elif any(graph):
        raise RegisterError("Microsoft Graph requires DEFECT_GRAPH_DRIVE_ID, DEFECT_GRAPH_ITEM_ID and DEFECT_GRAPH_TOKEN.")
    else:
        content = fetch_online_workbook()
        source = "SharePoint Online (live)"
    return {"source": source, "defects": _read_table(content)}
