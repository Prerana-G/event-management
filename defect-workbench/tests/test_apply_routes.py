import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient

from workbench.app import create_app
from workbench.patch_apply import ApplyError


class ApplyRoutes(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.run, self.attempt = str(uuid4()), str(uuid4())
        self.directory = root / self.run
        self.directory.mkdir()
        self.repo = root / "checkout"
        self.target = dict(repo=str(self.repo.resolve()), branch="fix/selected", revision="a" * 40,
                           mode="switch", reason="", targetToken="1" * 64)
        self.inventory = dict(repo=str(self.repo), currentBranch="main", branches=[
            self.target | dict(branch="main", mode="current", targetToken="2" * 64), self.target
        ])
        self.digest = "b" * 64
        self.payload = dict(branch=self.target["branch"], revision=self.target["revision"], patchSha256=self.digest,
                            targetToken=self.target["targetToken"])
        self.url = f"/api/runs/{self.run}/repair/{self.attempt}/apply"
        self.headers = {"Origin": "http://localhost"}
        self.seed()
        self.client = TestClient(create_app(root, apply_repo=self.repo), base_url="http://localhost")
        self.client.__enter__()
        self.addCleanup(self.client.__exit__, None, None, None)
        for name, value in (("inspect_branches", self.inventory), ("verified_digest", self.digest), ("apply_verified", None)):
            mock = self.enterContext(patch("workbench.patch_apply." + name, return_value=value))
            setattr(self, name, mock)

    def seed(self, **repair_fields):
        self.state = dict(id=self.run, defectId="other-report", status="reproduced", baselineRevision="a"*12,
                          repair=dict(status="verified", patchSha256=self.digest, attemptId=self.attempt, events=[]) | repair_fields)
        (self.directory / "run.json").write_text(json.dumps(self.state))

    def post(self, **fields):
        return self.client.post(self.url, json=self.payload | fields, headers=self.headers)

    def test_verified_run_preview_and_idempotent_receipt(self):
        self.assertEqual(self.client.get(self.url + "-target").json(), self.inventory | {"patchSha256": self.digest})
        self.apply_verified.assert_not_called()
        first = self.post()
        self.assertEqual(first.status_code, 200)
        receipt = first.json()["repair"]["applied"]
        for key in ("repo", "branch", "revision", "targetToken"):
            self.assertEqual(receipt[key], self.target[key])
        self.inspect_branches.side_effect = ApplyError("Branch was changed after apply.")
        self.assertEqual(self.post().json()["repair"]["applied"], receipt)
        self.assertEqual(self.post(branch="main").status_code, 409)
        self.assertEqual(self.client.get(f"/api/runs/{self.run}").json()["repair"]["applied"], receipt)
        self.assertEqual(self.apply_verified.call_args.args[-1], self.target)
        self.apply_verified.assert_called_once()

    def test_no_unverified_or_stale_attempt_no_client_repo_or_patch(self):
        self.seed(status="needs_input")
        self.assertEqual(self.post().status_code, 409)
        self.seed()
        self.assertEqual(self.client.post(self.url.replace(self.attempt, str(uuid4())), json=self.payload,
                                          headers=self.headers).status_code, 404)
        self.assertEqual(self.client.post(self.url, json=self.payload).status_code, 403)
        self.assertEqual(self.post(repo="/elsewhere").status_code, 422)
        for change in ({"branch": "other"}, {"branch": "main"}, {"targetToken": "3" * 64},
                       {"revision": "c"*40}, {"patchSha256": "d"*64}):
            self.assertEqual(self.post(**change).status_code, 409)
        self.seed(patchSha256="c"*64)
        self.assertEqual(self.client.get(self.url+"-target").status_code, 409)
        self.assertEqual(self.post().status_code, 409)
        self.apply_verified.assert_not_called()

    def test_unavailable_branch_refuses_apply_without_marking_intent(self):
        self.target["reason"] = "Cannot switch branches while the current checkout has local changes."
        denied = self.post()
        self.assertEqual(denied.status_code, 409)
        self.assertEqual(denied.json()["detail"], self.target["reason"])
        self.assertNotIn("applyPending", self.client.get(f"/api/runs/{self.run}").json()["repair"])
        self.apply_verified.assert_not_called()

    def test_conflict_is_retryable_but_interrupted_apply_cannot_replay(self):
        self.apply_verified.side_effect = ApplyError("Conflict: backend/store.py")
        self.assertIn("backend/store.py", self.post().json()["detail"])
        self.apply_verified.side_effect = None
        self.assertEqual(self.post().status_code, 200)
        self.seed(applyPending=True)
        self.assertIn("not confirmed", self.post().json()["detail"])
        self.assertEqual(self.apply_verified.call_count, 2)
