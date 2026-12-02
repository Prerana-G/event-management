import asyncio
import hashlib
import json
import tempfile
import time
import unittest
from pathlib import Path
from uuid import uuid4

from fastapi.testclient import TestClient

from workbench.app import create_app


class RepairRoutes(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.run_id = str(uuid4())
        self.directory = self.root / self.run_id
        self.directory.mkdir()
        self.url = "/api/runs/" + self.run_id
        self.headers = {"Origin": "http://localhost"}
        self.calls = 0
        self.omit_patch = False
        self.seed()

        async def prepare(state, profile, directory, emit):
            self.calls += 1
            emit("Running regression checks.")
            await asyncio.sleep(.08)
            (directory / "checkout").mkdir()
            for name in ("after.png", "tests-red.txt", "tests-green.txt", "tests-suite.txt", "patch.diff"):
                if name != "patch.diff" or not self.omit_patch:
                    (directory / name).write_bytes(name.encode())
            return dict(status="verified", observation="Exact rows matched.", file="backend/store.py",
                        line=47, cause="Mutually exclusive filter branches.",
                        verification={"before":"Unexpected rows", "after":"Expected rows"},
                        patchSha256=hashlib.sha256(b"patch.diff").hexdigest(),
                        tests=dict(red="failed as expected", green="passed", suite="passed"))

        app = create_app(self.root, preflight=lambda _: "baseline", repairer=prepare)
        self.client = TestClient(app, base_url="http://localhost")
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)

    def seed(self, **extra):
        state = dict(id=self.run_id, defectId="DEF-014", status="reproduced", report={}, events=[],
                     screenshotUrl=self.url + "/screenshot", baselineRevision="baseline")
        (self.directory / "run.json").write_text(json.dumps(state | extra))
        (self.directory / "screenshot.png").write_bytes(b"original")

    def start(self):
        return self.client.post(self.url + "/repair", json={}, headers=self.headers)

    def finish(self):
        for _ in range(150):
            repair = self.client.get(self.url).json()["repair"]
            if repair["status"] != "running":
                return repair
            time.sleep(.01)
        self.fail("Repair timed out")

    def test_repair_requires_reproduction_and_same_origin_and_has_no_user_command(self):
        for status in ("needs_input", "not_reproduced"):
            self.seed(status=status)
            self.assertEqual(self.start().status_code, 409)
        self.seed()
        self.assertEqual(self.client.post(self.url + "/repair", json={}).status_code, 403)
        self.assertEqual(self.client.post(self.url + "/repair", json={"command": "extra"}, headers=self.headers).status_code, 422)
        (self.directory / "screenshot.png").unlink()
        self.assertEqual(self.start().status_code, 409)
        self.assertEqual(self.calls, 0)

    def test_one_attempt_preserves_baseline_and_serves_only_its_evidence(self):
        first = self.start()
        self.assertEqual(first.status_code, 202)
        attempt = first.json()["repair"]["attemptId"]
        self.assertEqual(self.start().json()["repair"]["attemptId"], attempt)
        self.assertEqual(self.client.post("/api/runs", json={"defectId": "DEF-014", "reportVersion": "0"*64}, headers=self.headers).status_code, 409)
        repair = self.finish()
        self.assertEqual(repair["status"], "verified")
        self.assertEqual(self.client.get(repair["beforeScreenshotUrl"]).content, b"original")
        self.assertEqual(self.client.get(repair["afterScreenshotUrl"]).content, b"after.png")
        self.assertEqual(self.client.get(repair["patchUrl"]).text, "patch.diff")
        self.assertEqual(set(repair["testLogUrls"]), {"red", "green", "suite"})
        self.assertEqual(self.client.get(repair["patchUrl"].replace(attempt, str(uuid4()))).status_code, 404)
        self.assertEqual(self.client.get(repair["patchUrl"].replace("/patch", "/checkout")).status_code, 404)
        self.assertEqual(self.start().json()["repair"]["attemptId"], attempt)
        self.assertEqual(self.calls, 1)

    def test_missing_artifacts_and_changed_baseline_never_verify(self):
        self.omit_patch = True
        self.start()
        self.assertEqual(self.finish()["status"], "needs_input")
        self.seed(baselineRevision="different")
        self.start()
        self.assertIn("baseline has changed", self.finish()["observation"])
        self.assertEqual(self.calls, 1)

    def test_restart_does_not_leave_repair_stuck(self):
        interrupted = str(uuid4())
        self.seed(repair=dict(status="running", attemptId=interrupted))
        self.assertEqual(self.client.get(self.url).json()["repair"]["status"], "needs_input")
        self.assertNotEqual(self.start().json()["repair"]["attemptId"], interrupted)
        self.assertEqual(self.finish()["status"], "verified")
