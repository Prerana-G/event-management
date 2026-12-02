import hashlib
import json
import tempfile
import unittest
from contextlib import asynccontextmanager
from pathlib import Path
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from workbench.engine import Inconclusive
from workbench.repair import MOCK, REVISION, _confirm_rows, _expected_rows, prepare_fix


class RepairTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.run_dir = root / str(uuid4())
        self.attempt = self.run_dir / f"repair-{uuid4()}"
        self.attempt.mkdir(parents=True)
        self.png = b"\x89PNG\r\n\x1a\n"
        self.scenario = dict(version=2, revision=REVISION[:12], status="reproduced", actions=[],
                             check={"kind": "screen", "expected": "Readable text", "target": "Open status"})
        (self.run_dir / "scenario.json").write_text(json.dumps(self.scenario))
        (self.run_dir / "screenshot.png").write_bytes(self.png + b"original")
        self.report = dict(id="UI-972", application="Service Request Console", environment="Local")
        self.run = dict(status="reproduced", report=self.report)
        self.profile = dict(repo=MOCK, tag="v1.2.0", revision=REVISION[:12])

    async def trial(self, statuses=("reproduced", "not_reproduced"), pictures=(b"bad", b"good")):
        seen = []
        @asynccontextmanager
        async def serve(checkout, repo):
            yield "http://127.0.0.1:4761/requests"

        async def browser(report, profile, directory, emit, scenario):
            self.assertEqual(scenario, self.scenario)
            n = len(seen)
            seen.append(scenario)
            status, observation = statuses[n], "Baseline contrast insufficient." if n == 0 else "Text is legible."
            (directory / "after.png").write_bytes(self.png + pictures[n])
            (directory / "after.json").write_text(json.dumps({**scenario, "status": status, "observation": observation}))
            return {"status": status, "observation": observation, "screenshot": True}

        async def proposal(checkout, report, scenario, screenshot):
            name = "frontend/src/styles.css"
            text = (checkout / name).read_text()
            return {"cause": "Text and background lack contrast.", "file": name,
                    "line": text[:text.index("color: #295573;")].count("\n") + 1, "edits": [
                        {"file": name, "original": "color: #295573;", "replacement": "color: #122128;"}]}

        with patch("workbench.candidate_sandbox.serve", new=serve), patch("workbench.candidate_sandbox.build", new_callable=AsyncMock), \
             patch("workbench.candidate_sandbox.suite", new=AsyncMock(return_value="3 tests passed.")), \
             patch("workbench.repair.replay", side_effect=browser), patch("workbench.repair.propose_repair", side_effect=proposal):
            return await prepare_fix(self.run, self.profile, self.attempt, lambda _: None)

    async def test_verified_patch_is_bound_to_two_observations_and_its_digest(self):
        result = await self.trial()
        self.assertEqual(result["status"], "verified", result)
        diff = (self.attempt / "patch.diff").read_bytes()
        self.assertEqual(result["patchSha256"], hashlib.sha256(diff).hexdigest())
        self.assertEqual(set(result["verification"]), {"before", "after"})
        self.assertIn(b"+++ b/frontend/src/styles.css", diff)
        self.assertNotIn("#122128", (MOCK / "frontend/src/styles.css").read_text())

    async def test_baseline_must_reproduce_without_a_patch(self):
        result = await self.trial(statuses=("not_reproduced", "not_reproduced"))
        self.assertEqual(result["status"], "needs_input")
        self.assertFalse((self.attempt / "patch.diff").exists())

    async def test_unchanged_screen_not_verified_even_if_oracle_says_ok(self):
        result = await self.trial(pictures=(b"identical", b"identical"))
        self.assertEqual(result["status"], "needs_input")
        self.assertIn("identical", result["observation"])

    async def test_legacy_evidence_requires_new_investigation(self):
        (self.run_dir / "scenario.json").write_text('{"rows": [], "actions": {}}')
        result = await self.trial()
        self.assertEqual(result["status"], "needs_input")
        self.assertIn("Investigate again", result["observation"])

    def test_filtered_result_must_not_drop_or_duplicate_matching_requests(self):
        expected = _expected_rows(MOCK, {"check": {"kind": "rows_match"}, "actions": [
            {"op": "select", "target": "Owner", "value": "Maya"}]})
        ids = list(expected)
        self.assertGreater(len(ids), 1)
        for incorrect in [ids[:-1], ids[1:] + ids[1:2]]:
            with self.assertRaisesRegex(Inconclusive, "exactly once"):
                _confirm_rows({"headers": ["Request"], "rows": [[rid] for rid in incorrect]}, expected)
        _confirm_rows({"headers": ["Request"], "rows": [[rid] for rid in ids]}, expected)
