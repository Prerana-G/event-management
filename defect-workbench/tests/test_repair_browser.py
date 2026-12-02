"""Real Chrome + candidate sandbox. Substitute only model answers; never patch the operator checkout."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from workbench.engine import investigate
from workbench.repair import MOCK, REVISION, prepare_fix


@unittest.skipUnless(os.environ.get("DEFECT_BROWSER_TEST") == "1", "opt-in: Chrome, local mock and candidate sandbox")
class GeneralRepairBrowserTests(unittest.IsolatedAsyncioTestCase):
    async def test_unseen_functional_report_without_an_id_or_fixture_specific_repair(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        run_dir = root / str(uuid4())
        attempt = run_dir / f"repair-{uuid4()}"
        attempt.mkdir(parents=True)
        profile = dict(repo=MOCK, tag="v1.2.0", revision=REVISION[:12], url="http://127.0.0.1:8765/requests")
        report = dict(id="FLOW-9842", application="Service Request Console", environment="Local",
                      title="Technology results include the wrong owner", steps="Select Team Technology, then Owner Zara.",
                      expected="Only Technology requests owned by Zara appear.", actual="Maya also appears.")
        actions = [{"op": "select", "target": field, "value": value} for field, value in (("Team","Technology"), ("Owner","Zara"))]
        plan = {"state": "ready", "reason": "", "actions": actions, "kind": "rows_match", "target": "Page"}
        answer = {"state": "proposed", "cause": "The exclusive branch prevents applying both filters.", "edits": [
            {"file": "backend/store.py", "original": "        elif owner:", "replacement": "        if owner:"}]}
        source = (MOCK / "backend/store.py").read_bytes()
        with patch.dict(os.environ, {"DEFECT_PLANNER": "codex"}), \
                patch("workbench.screen_inspection.design", new=AsyncMock(return_value=plan)), \
                patch("workbench.repair_proposal._restricted_turn", new=AsyncMock(return_value=answer)):
            reproduced = await investigate(report, profile, run_dir, lambda _: None)
            self.assertEqual(reproduced["status"], "reproduced", reproduced)
            repaired = await prepare_fix({"report": report, **reproduced}, profile, attempt, lambda _: None)
        self.assertEqual(repaired["status"], "verified", repaired)
        self.assertTrue((attempt / "baseline/after.png").is_file())
        self.assertTrue((attempt / "after.png").is_file())
        self.assertIn("3 tests", (attempt / "tests-suite.txt").read_text())
        self.assertEqual((MOCK / "backend/store.py").read_bytes(), source)
