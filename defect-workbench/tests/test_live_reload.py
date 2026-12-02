"""Exercise reloads through the real API and Excel parser; only remote downloads are stubbed."""

import os
import unittest
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from fastapi.testclient import TestClient
from openpyxl import Workbook
from openpyxl.worksheet.table import Table

from workbench.app import create_app
from workbench.register import RegisterError


def workbook(*rows):
    book = Workbook()
    sheet = book.active
    sheet.append(["Defect ID", "Application", "Reported Environment", "Title",
                  "Steps to Reproduce", "Expected Result", "Actual Result"])
    for defect_id, title in rows:
        sheet.append([defect_id, "Service Request Console", "Local", title, "Steps", "Expected", "Actual"])
    sheet.add_table(Table(displayName="Defects", ref=f"A1:G{sheet.max_row}"))
    stream = BytesIO()
    book.save(stream)
    book.close()
    return stream.getvalue()


class LiveReloadTests(unittest.TestCase):
    def test_reload_observes_added_edited_removed_rows_and_never_reuses_failed_download(self):
        snapshots = [workbook(("D1", "Original")),
                     workbook(("D1", "Edited"), ("D2", "New defect")),
                     workbook(("D2", "New defect")),
                     RegisterError("SharePoint is unavailable.")]
        with TemporaryDirectory() as temp, patch.dict(os.environ, {}, clear=True), \
                patch("workbench.register.fetch_online_workbook", side_effect=snapshots) as download, \
                TestClient(create_app(Path(temp)), base_url="http://localhost") as client:
            for expected in [[("D1", "Original")], [("D1", "Edited"), ("D2", "New defect")], [("D2", "New defect")]]:
                response = client.get("/api/defects")
                self.assertEqual(response.status_code, 200, response.text)
                self.assertIn("live", response.json()["source"].lower())
                self.assertEqual(response.headers["cache-control"], "no-store")
                self.assertEqual([(r["id"], r["title"]) for r in response.json()["defects"]], expected)
            unavailable = client.get("/api/defects")
            self.assertEqual(unavailable.status_code, 503)
            self.assertNotIn("defects", unavailable.json())
            self.assertEqual(download.call_count, len(snapshots))

    def test_investigation_rereads_current_source_instead_of_trusting_the_selected_row(self):
        with TemporaryDirectory() as temp, patch.dict(os.environ, {}, clear=True), \
                patch("workbench.register.fetch_online_workbook", side_effect=[
                    workbook(("D1", "Previously visible")), workbook(("D2", "Replacement"))
                ]), TestClient(create_app(Path(temp)), base_url="http://localhost") as client:
            shown = client.get("/api/defects").json()
            self.assertEqual(shown["defects"][0]["id"], "D1")
            refused = client.post("/api/runs", json={"defectId": "D1", "reportVersion": shown["versions"]["D1"]}, headers={"Origin": "http://localhost"})
            self.assertEqual(refused.status_code, 404)
            self.assertIn("no longer", refused.json()["detail"])
            self.assertEqual(list(Path(temp).iterdir()), [])
