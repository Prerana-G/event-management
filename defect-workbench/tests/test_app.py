import asyncio
import tempfile
import time
import unittest
from pathlib import Path

from fastapi.testclient import TestClient
from workbench.app import create_app, report_version


class CoordinatorTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.row = dict(id="D1", application="Service Request Console", environment="Local",
                        title="Example", steps="Select filter", actual="Wrong rows", expected="Filtered rows")
        self.screenshot = False
        self.delay = 0

        async def probe(_, __, directory, emit):
            emit("Read the test table.")
            await asyncio.sleep(self.delay)
            if self.screenshot:
                (directory / "screenshot.png").write_bytes(b"test image")
            return dict(status="reproduced", observation="Observed inconsistent rows.", screenshot=True)

        self.client = TestClient(create_app(Path(tmp.name),
                                 lambda: dict(source="test fixture", defects=[self.row]),
                                 probe, lambda _: "a1b2c3"), base_url="http://localhost")
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)

    def start(self):
        return self.client.post("/api/runs", json={"defectId": "D1", "reportVersion": report_version(self.row)},
                                headers={"Origin": "http://localhost"})

    def test_changed_report_requires_fresh_review(self):
        version = self.client.get("/api/defects").json()["versions"]["D1"]
        self.row["actual"] = "A different report"
        reply = self.client.post("/api/runs", json={"defectId": "D1", "reportVersion": version},
                                 headers={"Origin": "http://localhost"})
        self.assertEqual(reply.status_code, 409)

    def finish(self, run_id):
        for _ in range(100):
            state = self.client.get("/api/runs/" + run_id).json()
            if state["status"] != "running":
                return state
            time.sleep(0.01)
        self.fail("test run did not finish")

    def test_report_snapshot_and_evidence(self):
        self.screenshot = True
        self.assertEqual(self.client.get("/api/defects").json()["defects"], [self.row])
        state = self.finish(self.start().json()["id"])
        self.assertEqual((state["status"], state["report"]), ("reproduced", self.row))
        self.assertEqual(self.client.get(state["screenshotUrl"]).content, b"test image")

    def test_cannot_claim_reproduction_without_evidence(self):
        state = self.finish(self.start().json()["id"])
        self.assertEqual((state["status"], state["screenshotUrl"]), ("needs_input", None))

    def test_origin_unsupported_target_and_busy_run(self):
        self.assertEqual(self.client.post("/api/runs", json={"defectId": "D1"}).status_code, 403)
        self.row["environment"] = "Production"
        self.assertEqual(self.finish(self.start().json()["id"])["status"], "needs_input")
        self.row["environment"] = "Local"
        self.delay = 0.25
        run = self.start()
        self.assertEqual(run.status_code, 202)
        self.assertEqual(self.start().status_code, 409)
        self.finish(run.json()["id"])
