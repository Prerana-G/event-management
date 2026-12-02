import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from workbench import repair_proposal as repair
from workbench.codex_planner import PlannerError
from workbench.repair import _checkout


class RepairProposalTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.checkout = root / str(uuid4()) / f"repair-{uuid4()}" / "checkout"
        self.checkout.parent.mkdir(parents=True)
        _checkout(repair.MOCK, self.checkout)
        self.report = dict(id="VISUAL-131", title="Open badge contrast", steps="Look at an open request.",
                           expected="The label is legible.", actual="The label blends into the fill.")
        self.screen = root / "before.png"
        self.screen.write_bytes(b"\x89PNG\r\n\x1a\nfixture")
        self.edit = {"file": "frontend/src/styles.css", "original": "color: #295573;", "replacement": "color: #122128;"}
        self.turn = self.enterContext(patch.object(repair, "_restricted_turn", new_callable=AsyncMock))
        self.answer = dict(state="proposed", cause="The open badge text color lacks contrast.", edits=[self.edit])
        self.turn.return_value = self.answer

    async def propose(self, report=None):
        return await repair.propose_repair(self.checkout, report or self.report, {"actions": []}, self.screen)

    async def test_unseen_visual_report_uses_pixels_and_can_edit_styles_or_app_logic(self):
        self.answer["edits"].append({"file": "frontend/src/main.jsx", "original": "Operations workspace",
                                     "replacement": "Service operations"})
        proposal = await self.propose({**self.report, "private": "not-for-transmission"})
        packet = json.loads(self.turn.await_args.args[1])
        self.assertEqual(self.turn.await_args.kwargs["images"], (self.screen,))
        self.assertNotIn("not-for-transmission", str(packet))
        self.assertNotIn("id", packet["report"])
        self.assertEqual(proposal["file"], self.edit["file"])
        repair.apply_proposal(self.checkout, proposal)
        self.assertIn(self.edit["replacement"], (self.checkout / proposal["file"]).read_text())
        self.assertIn("Service operations", (self.checkout / "frontend/src/main.jsx").read_text())
        self.assertNotIn(self.edit["replacement"], (repair.MOCK / proposal["file"]).read_text())

    async def test_unknown_ticket_can_propose_backend_repair(self):
        self.answer.update(cause="An exclusive branch skips Owner when Team is set.", edits=[
            {"file": "backend/store.py", "original": "        elif owner:", "replacement": "        if owner:"}])
        proposal = await self.propose({**self.report, "id": "UNSEEN-777", "title": "Combined filtering"})
        repair.apply_proposal(self.checkout, proposal)
        self.assertIn("        if owner:", (self.checkout / "backend/store.py").read_text())

    async def test_invalid_or_overlapping_edits_are_refused_before_writes(self):
        for invalid in ([{**self.edit, "file": "../.env"}], [{**self.edit, "original": "missing"}],
                        [{**self.edit, "file": "backend/tests/test_api.py"}], [self.edit, self.edit]):
            self.answer["edits"] = invalid
            with self.assertRaises(PlannerError):
                await self.propose()
        self.assertIn(self.edit["original"], (self.checkout / self.edit["file"]).read_text())

    async def test_tampered_source_not_sent_and_operator_checkout_never_written(self):
        proposal = await self.propose()
        with self.assertRaisesRegex(PlannerError, "private repair checkout"):
            repair.apply_proposal(repair.MOCK, proposal)
        path = self.checkout / self.edit["file"]
        path.unlink()
        path.symlink_to(repair.MOCK / self.edit["file"])
        self.turn.reset_mock()
        with self.assertRaisesRegex(PlannerError, "pinned application"):
            await self.propose()
        self.turn.assert_not_awaited()
        path.unlink()
        os.link(repair.MOCK / self.edit["file"], path)
        repair.apply_proposal(self.checkout, proposal)
        self.assertNotIn(self.edit["replacement"], (repair.MOCK / self.edit["file"]).read_text())
