import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from workbench import screen_inspection as screen
from workbench.engine import Inconclusive, _origin, _permitted, investigate, judge, replay, verify_plan
from workbench.planner import PlannerError, propose


TICKET = {"title": "Combined filters return other owners",
          "steps": "Open Requests; select Finance in Team, then Maya in Owner.",
          "expected": "Only Finance requests owned by Maya are shown.",
          "actual": "Finance requests owned by Leo are also returned."}
CONTROLS = {"Team": ["Finance", "People"], "Owner": ["Leo", "Maya"], "Status": ["Open", "Closed"]}
HEADERS = ["Team", "Owner"]
PLAN = {"state": "ready", "selections": [{"field": "Team", "value": "Finance"}, {"field": "Owner", "value": "Maya"}]}


class EngineTests(unittest.TestCase):
    def test_filters_anchored_in_issue_and_page(self):
        self.assertEqual(verify_plan(TICKET, CONTROLS, HEADERS, PLAN), {"Team": "Finance", "Owner": "Maya"})
        for plan in ({"state": "unsupported"}, {"state": "ready", "selections": PLAN["selections"][:1]},
                     {"state": "ready", "selections": PLAN["selections"][::-1]},
                     {"state": "ready", "selections": [{"field": "Owner", "value": "Leo"}]}):
            with self.assertRaises(Inconclusive):
                verify_plan(TICKET, CONTROLS, HEADERS, plan)

    def test_observed_witness_and_passing_controls(self):
        chosen = {"Team": "Finance", "Owner": "Maya"}
        self.assertEqual(judge(TICKET, CONTROLS, HEADERS, chosen, [["Finance", "Leo"]])[0], "reproduced")
        self.assertEqual(judge(TICKET, CONTROLS, HEADERS, chosen, [["Finance", "Maya"]])[0], "not_reproduced")
        for rows in ([], [["People", "Maya"]], [["Finance"]]):
            with self.assertRaises(Inconclusive):
                judge(TICKET, CONTROLS, HEADERS, chosen, rows)

    def test_target_is_an_explicit_loopback_origin(self):
        self.assertEqual(_origin("http://127.0.0.1:8765/requests"), ("http", "127.0.0.1", 8765))
        for bad in ("https://example.com", "file:///etc/passwd", "http://localhost/", "http://user@localhost:123/a",
                    "http://127.0.0.1.ex.org:9000", "http://[::1]:wrong"):
            self.assertIsNone(_origin(bad))

    def test_model_output_cannot_choose_a_url_script_or_unprofiled_button(self):
        for op, target in (("goto", "http://localhost:8787"), ("script", "body")):
            with self.assertRaises(Inconclusive):
                screen.validate_plan(dict(state="ready", kind="screen", target="Page",
                    actions=[dict(op=op, target=target, value="")]), TICKET)
        self.assertNotIn("Delete",screen._safe_buttons({"buttons":[{"name":"Delete","enabled":True}]}))
        origin = _origin("http://localhost:8765/requests")
        for path in ("/api/runs", "/api/requests?url=http://elsewhere", "/assets/../config.js",
                     "/api/requests?owner=Maya&owner=Leo"):
            self.assertFalse(_permitted("http://localhost:8765" + path, origin))


class PlannerTests(unittest.IsolatedAsyncioTestCase):
    async def test_codex_is_default_even_with_an_api_key(self):
        for env in ({}, {"OPENAI_API_KEY": "unused-unit-test-key"}):
            with self.subTest(env_keys=list(env)), patch.dict(os.environ, env, clear=True), \
                 patch("workbench.planner.codex_plan", new_callable=AsyncMock, return_value=PLAN) as codex, \
                 patch("httpx.AsyncClient.post", new_callable=AsyncMock) as post:
                self.assertEqual(await propose(TICKET, CONTROLS, HEADERS), PLAN)
                codex.assert_awaited_once()
                post.assert_not_awaited()

    async def test_codex_failure_does_not_switch_to_api(self):
        with patch.dict(os.environ, {"OPENAI_API_KEY": "unused-unit-test-key"}, clear=True), \
             patch("workbench.planner.codex_plan", new_callable=AsyncMock, side_effect=PlannerError("unavailable")), \
             patch("httpx.AsyncClient.post", new_callable=AsyncMock) as post:
            with self.assertRaises(PlannerError):
                await propose(TICKET, CONTROLS, HEADERS)
            post.assert_not_awaited()

    async def test_explicit_api_mode_requires_a_key(self):
        with patch.dict(os.environ, {"DEFECT_PLANNER": "api"}, clear=True), \
             patch("workbench.planner.codex_plan", new_callable=AsyncMock) as codex, \
             patch("httpx.AsyncClient.post", new_callable=AsyncMock) as post:
            with self.assertRaises(PlannerError):
                await propose(TICKET, CONTROLS, HEADERS)
            codex.assert_not_awaited()
            post.assert_not_awaited()

    async def test_provider_must_be_tool_free_and_return_a_plan(self):
        from unittest.mock import Mock
        response = Mock(status_code=200)
        response.json.return_value = {"status": "completed", "output": [{"type": "function_call"}]}
        with patch.dict(os.environ, {"DEFECT_PLANNER": "api", "OPENAI_API_KEY": "fake-for-unit-test"}, clear=True), \
             patch("workbench.planner.codex_plan", new_callable=AsyncMock) as codex, \
             patch("httpx.AsyncClient.post", new_callable=AsyncMock, return_value=response) as post:
            with self.assertRaises(PlannerError):
                await propose(TICKET, CONTROLS, HEADERS)
            codex.assert_not_awaited()
            self.assertEqual(post.call_args.args[0], "https://api.openai.com/v1/responses")
            body = post.call_args.kwargs["json"]
            self.assertEqual((body["tools"], body["tool_choice"], body["store"]), ([], "none", False))


@unittest.skipUnless(os.environ.get("DEFECT_BROWSER_TEST") == "1", "opt-in: dedicated Chrome and running mock required")
class BrowserSmokeTest(unittest.IsolatedAsyncioTestCase):
    async def test_reset_report_under_another_id_checks_the_actual_button_and_resulting_state(self):
        ticket = dict(id="FLOW-852", title="Reset leaves Status applied", steps="Choose Open in Status. Click Reset filters.",
                      expected="Status goes back to All statuses.", actual="Status still shows Open.")
        proposal = dict(state="ready", kind="screen", target="Status", actions=[
            dict(op="select", target="Status", value="Open"), dict(op="click", target="Reset filters", value="")])
        async def assess(_, check, snapshot, image, crop):
            actual = snapshot["controls"]["Status"]["selected"]
            self.assertEqual(actual, "All statuses")
            self.assertGreater(len(crop), 100)
            return dict(status="not_reproduced", observation="The status selection reset correctly.",
                        witness=f"The captured dropdown now reads {actual}.", suggestion="")
        with tempfile.TemporaryDirectory() as tmp, patch.object(screen, "design", AsyncMock(return_value=proposal)), \
                patch.object(screen, "assess", side_effect=assess):
            outcome = await investigate(ticket, {"url": "http://127.0.0.1:8765/requests"}, Path(tmp), lambda _: None)
            self.assertEqual(outcome["status"], "not_reproduced", outcome)
            self.assertIn("All statuses", outcome["observation"])

    async def test_real_filters_with_fixture_plan_not_live_inference(self):
        plan = dict(state="ready", reason="", kind="rows_match", target="Page", actions=[
            dict(op="select", target=p["field"], value=p["value"]) for p in PLAN["selections"]])
        with tempfile.TemporaryDirectory() as tmp, patch.object(screen, "design", AsyncMock(return_value=plan)):
            result = await investigate(dict(TICKET,id="UNRELATED-734"), {"url": "http://127.0.0.1:8765/requests"}, Path(tmp), lambda _: None)
            self.assertEqual(result["status"], "reproduced", result)
            self.assertIn("2 of 5", result["observation"])
            self.assertRegex(result["observation"], r"Request SR-\d+ showed Team = Finance, Owner = Leo")
            self.assertTrue((Path(tmp) / "screenshot.png").is_file())

    async def test_visual_observation_reinspects_mobile_and_replays_the_identical_experiment(self):
        # This defect has no dropdown selections or table-row oracle. The model is substituted; Chrome is real.
        ticket = dict(id="LOOK-93", title="Header spacing", steps="Open Requests on mobile.",
                      expected="A smaller heading leaves some space.", actual="The heading takes too much space.")
        profile = dict(url="http://127.0.0.1:8765/requests", revision="testrev")
        png = b"\x89PNG\r\n\x1a\n"
        plans = [dict(state="inspect", kind="screen", target="Page", actions=[dict(op="viewport",target="",value="390x844")]),
                 dict(state="ready", kind="screen", target="Requests", actions=[])]
        async def judge_pixels(report, check, snapshot, image, crop):
            self.assertTrue(image.startswith(png) and crop.startswith(png))
            self.assertEqual((snapshot["width"],check["target"]),(390,"Requests"))
            self.assertNotEqual(len(image),len(crop))
            return dict(status="needs_input", observation="No measurable spacing expectation was supplied.",
                        witness="The Requests heading is visible at the mobile width.")
        with tempfile.TemporaryDirectory() as tmp, patch.object(screen, "design", AsyncMock(side_effect=plans)) as design, \
                patch.object(screen, "assess", side_effect=judge_pixels):
            folder=Path(tmp)
            result=await investigate(ticket,profile,folder,lambda _:None)
            self.assertEqual(result["status"], "needs_input", result)
            self.assertTrue(result["screenshot"])
            capture=json.loads((folder/"scenario.json").read_text())
            self.assertEqual(capture["actions"],plans[0]["actions"])
            self.assertEqual(design.await_count,2)
            self.assertEqual(design.await_args_list[1].args[1]["completedActions"],plans[0]["actions"])
            replayed=await replay(ticket,profile,folder,lambda _:None,capture)
            self.assertEqual(replayed["status"], "needs_input")
            self.assertEqual(design.await_count,2)
            self.assertTrue((folder/"after.png").is_file())
