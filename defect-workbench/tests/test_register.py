import os
import unittest
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import httpx
from openpyxl import Workbook
from openpyxl.worksheet.table import Table

from workbench.register import RegisterError, _fetch_graph, read_register


def make_book(*, duplicate=False, table_name="Defects", missing_header=False):
    wb = Workbook()
    sheet = wb.active
    sheet.title = "Issues"
    # The table need not start at A1, and unrelated worksheet rows are not issues.
    sheet.append(["Workbook instructions"])
    headers = ["Actual Result", "Application", "Title", "Steps to Reproduce",
               "Defect ID", "Expected Result", "Reported Environment"]
    if missing_header:
        headers[-1] = "Different"
    sheet.append([None, *headers])
    row = ["All rows", "Service Request Console", "Filter", "1. Open\n2. Select",
           "BUG-100", "Matching rows", "LOCAL"]
    sheet.append([None, *row])
    if duplicate:
        sheet.append([None, *row])
    sheet.add_table(Table(displayName=table_name, ref=f"B2:H{sheet.max_row}"))
    sheet.append(["Do not import this row"])
    stream = BytesIO()
    wb.save(stream)
    wb.close()
    return stream.getvalue()


class RegisterTests(unittest.TestCase):
    def from_file(self, content, **extra):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "register.xlsx"
            path.write_bytes(content)
            with patch.dict(os.environ, {"DEFECT_REGISTER_PATH": str(path), **extra}, clear=True):
                result = read_register()
            self.assertEqual(path.read_bytes(), content)
            return result

    def test_reads_the_table_in_order_by_headers_without_editing(self):
        result = self.from_file(make_book())
        self.assertEqual(result, {"source": "Local workbook snapshot", "defects": [{
            "id": "BUG-100", "application": "Service Request Console", "environment": "LOCAL",
            "title": "Filter", "steps": "1. Open\n2. Select", "expected": "Matching rows", "actual": "All rows",
        }]})
        self.assertIn("sync freshness not verified", self.from_file(make_book(), DEFECT_REGISTER_SYNCED="1")["source"])

    def test_rejects_invalid_tables(self):
        for data, expected in [(b"Not an excel file", "readable, unencrypted"), (make_book(table_name="Wrong"), "named Defects"),
                               (make_book(duplicate=True), "unique"), (make_book(missing_header=True), "Reported Environment")]:
            with self.subTest(expected=expected), self.assertRaisesRegex(RegisterError, expected):
                self.from_file(data)

    def test_never_substitutes_sample_data_or_ambiguous_sources(self):
        for env in [{"DEFECT_GRAPH_DRIVE_ID": "incomplete"}, {"DEFECT_REGISTER_PATH": "nonexistent.xlsx"},
                    {"DEFECT_REGISTER_PATH": "file.xlsx", "DEFECT_GRAPH_ITEM_ID": "also-set"}]:
            with self.subTest(env=list(env)), patch.dict(os.environ, env, clear=True), self.assertRaises(RegisterError):
                read_register()

    def test_graph_reads_live_workbook_without_forwarding_bearer(self):
        requests = []
        workbook = make_book()

        def respond(request):
            requests.append(request)
            if len(requests) == 1:
                return httpx.Response(302, headers={"Location": "https://tenant.sharepoint.com/download?id=test"})
            return httpx.Response(200, content=workbook)

        client = httpx.Client(transport=httpx.MockTransport(respond))
        with patch("workbench.register.httpx.Client", return_value=client), patch.dict(os.environ, {
            "DEFECT_GRAPH_DRIVE_ID": "drive", "DEFECT_GRAPH_ITEM_ID": "file", "DEFECT_GRAPH_TOKEN": "test",
        }, clear=True):
            result = read_register()
        self.assertIn("live", result["source"])
        self.assertEqual(len(result["defects"]), 1)
        self.assertEqual(requests[0].headers["Authorization"], "Bearer test")
        self.assertNotIn("Authorization", requests[1].headers)

    def test_graph_failures_do_not_disclose_tokens_or_download_locations(self):
        for code, headers in [(403, {}), (302, {"Location": "https://untrusted.example/download?sig=secret-value"})]:
            with self.subTest(code=code), httpx.Client(transport=httpx.MockTransport(
                lambda _: httpx.Response(code, headers=headers, text="secret-value")
            )) as client, self.assertRaises(RegisterError) as caught:
                _fetch_graph(client, "drive", "item", "secret-value")
            self.assertNotIn("secret-value", str(caught.exception))
