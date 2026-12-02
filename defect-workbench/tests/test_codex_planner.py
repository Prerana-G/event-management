import asyncio
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

from workbench.codex_planner import PlannerError, codex_plan, _restricted_turn


class CodexTransportTests(unittest.IsolatedAsyncioTestCase):
    async def run_events(self, events, exitcode=0):
        output = asyncio.StreamReader()
        for event in events:
            output.feed_data(json.dumps(event).encode() + b"\n")
        output.feed_eof()
        proc = Mock(stdout=output, returncode=exitcode, wait=AsyncMock(return_value=exitcode))
        proc.stdin.drain = AsyncMock()
        async def spawn(*args, cwd, env, **kwargs):
            self.assertEqual(list(Path(cwd).iterdir()), [Path(cwd) / "plan.schema.json"])
            self.assertNotIn("OPENAI_API_KEY", env)
            self.assertNotIn("CODEX_API_KEY", env)
            self.assertNotIn("DEFECT_GRAPH_TOKEN", env)
            self.assertNotIn("test payload", args)
            self.assertIn('forced_login_method="chatgpt"', args)
            return proc
        with patch.dict(os.environ, {k: "test-only" for k in ("OPENAI_API_KEY", "CODEX_API_KEY", "DEFECT_GRAPH_TOKEN")}), \
             patch("workbench.codex_planner._cli", return_value="codex"), \
             patch("asyncio.create_subprocess_exec", side_effect=spawn):
            return await codex_plan("Planning only", "test payload", {})

    async def test_only_a_finished_turn_supplies_a_plan(self):
        plan = {"state": "unsupported", "selections": []}
        message = {"type": "item.completed", "item": {"type": "agent_message", "text": json.dumps(plan)}}
        self.assertEqual(await self.run_events([message, {"type": "turn.completed"}]), plan)
        with self.assertRaises(PlannerError):
            await self.run_events([message])

    async def test_tool_activity_is_not_a_valid_plan(self):
        with self.assertRaisesRegex(PlannerError, "outside the planning contract"):
            await self.run_events([{"type": "item.started", "item": {"type": "command_execution"}}])

    async def test_attachments_are_bounded_screenshots_not_report_supplied_paths(self):
        with patch("asyncio.create_subprocess_exec", new_callable=AsyncMock) as spawn:
            for images in [(b"plain text",), ("arbitrary-file",), (b"x",) * 7]:
                with self.assertRaises(PlannerError):
                    await _restricted_turn("Read image", "Synthetic report", {}, set(), images=images)
            spawn.assert_not_called()
