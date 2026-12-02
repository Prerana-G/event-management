"""Disposable synthetic drawer: verify an actual rendered width, not a ticket-specific answer."""

import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock, patch

from fastapi import FastAPI
from fastapi.responses import HTMLResponse, Response

from tests.test_sharepoint_portal import local_portal
from workbench import screen_inspection as screen
from workbench.engine import investigate


DRAWER = {"id": "DESIGN-201", "title": "Request details drawer is too wide", "steps": "Click View request.",
          "expected": "On desktop, the drawer should use at most half the viewport so the queue stays visible.",
          "actual": "The opened drawer covers almost the whole queue."}


def drawer_fixture_app():
    app = FastAPI()

    @app.get("/requests", response_class=HTMLResponse)
    def screen_page():
        return """<!doctype html><html><head><title>Request Queue</title><style>
          * {box-sizing:border-box} body {font:18px system-ui;background:#f5f6f2;margin:48px}
          button {padding:10px 18px} section {padding:20px;background:white;}
          aside {position:fixed;right:0;top:0;height:100vh;width:85vw;background:white;
                 border-left:2px solid #bbb;box-shadow:-10px 0 30px #0002;padding:32px}
          </style><script src="/assets/drawer.js" defer></script></head><body>
          <h1>Request queue</h1><section>Request #76 · Waiting for owner
          <button type="button" aria-haspopup="dialog" aria-controls="details">View request</button></section>
          <aside id="details" role="dialog" aria-label="Request details" hidden>
          <h2>Request details</h2><p>Owner: Finance team</p>
          <button type="button">Close</button></aside></body></html>"""

    @app.get("/assets/drawer.js")
    def open_drawer():
        return Response("""const p=document.getElementById('details');
          document.querySelector('[aria-controls]').onclick=()=>p.hidden=false;
          p.querySelector('button').onclick=()=>p.hidden=true;""",media_type="text/javascript")

    return app


@unittest.skipUnless(os.environ.get("DEFECT_BROWSER_TEST") == "1", "opt-in: disposable real Chrome")
class DrawerExperimentTests(unittest.IsolatedAsyncioTestCase):
    async def test_separate_dialog_report_captures_real_measurement_and_a_suggestion(self):
        proposal = {"state":"ready", "kind":"screen", "target":"Request details",
                    "actions":[{"op":"click","target":"View request","value":""}]}
        # Replace the model only. A genuine click, actual rendered panel and screenshot are required.
        async def assess(report, check, shot, pixels, crop):
            size=shot["targetMeasurement"]
            self.assertEqual(size["viewportWidthPercent"],85.0)
            self.assertEqual(size["width"],1088)
            self.assertGreater(len(crop),1000)
            return dict(status="reproduced",observation="The drawer exceeds the reported half-screen limit.",
                        witness=f"The drawer is {size['width']} of {size['viewportWidth']} px.",
                        suggestion="Limit desktop panel width while keeping a full-width mobile layout.")
        async with local_portal(drawer_fixture_app()) as url:
            with TemporaryDirectory() as tmp, patch.object(screen,"design",AsyncMock(return_value=proposal)), \
                    patch.object(screen,"assess",side_effect=assess):
                out=await investigate(DRAWER,{"url":url+"/requests"},Path(tmp),lambda _:None)
                self.assertEqual(out["status"],"reproduced",out)
                self.assertIn("1088",out["observation"])
                self.assertIn("mobile",out["suggestion"])
                self.assertTrue((Path(tmp)/"screenshot.png").is_file())
