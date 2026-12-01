import asyncio

import httpx
import pytest

from backend.api import application
from backend.models import Import
from backend.store import Run, inside, scrub


def test_intake_restart_and_artifact_boundaries(tmp_path):
    async def scenario():
        root = tmp_path / "runs"
        app = application(root, tmp_path / "config.json")
        async with app.router.lifespan_context(app):
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://localhost"
            ) as c:
                response = await c.post(
                    "/api/runs",
                    json={"title": "Save returns to start", "steps": "Press Save"},
                )
                assert response.status_code == 201
                id = response.json()["id"]
                assert (await c.get("/api/runs")).json()[0]["ticket"][
                    "steps"
                ] == "Press Save"
                assert (
                    await c.get(f"/api/runs/{id}/artifacts/metadata.json")
                ).status_code == 404
                assert (
                    await c.post(
                        "/api/runs",
                        json={"title": "x"},
                        headers={"Origin": "https://elsewhere.test"},
                    )
                ).status_code == 403
                Run(root, id).status("Reproducing")
        async with app.router.lifespan_context(app):
            assert Run(root, id).meta["status"] == "Interrupted"
            assert len((root / id / "events.jsonl").read_text().splitlines()) >= 3

    asyncio.run(scenario())


def test_traversal_and_redaction(tmp_path, monkeypatch):
    monkeypatch.setenv("JIRA_TOKEN", "test-credential-value")
    assert scrub({"line": "log test-credential-value"}) == {"line": "log [redacted]"}
    with pytest.raises(ValueError):
        inside(tmp_path, "../outside")


@pytest.mark.parametrize("source", ["jira", "sharepoint", "bugzilla"])
def test_tracker_imports_use_configured_field_names(monkeypatch, source):
    from backend.trackers import import_ticket

    monkeypatch.setenv("TRACKER_TOKEN", "example-token")
    config = {
        "trackers": {
            source: {
                "base_url": "https://issues.example.org",
                "site_id": "site",
                "list_id": "list",
                "token_env": "TRACKER_TOKEN",
                "fields": {"steps": "stepsField", "expected": "expectedField"},
            }
        }
    }
    rows = {
        "summary": "Checkout",
        "Title": "Checkout",
        "id": 17,
        "stepsField": "Open dialog",
        "expectedField": "Visible total",
    }

    def serve(req):
        assert req.url.scheme == "https" and "example-token" not in str(req.url)
        if source == "bugzilla":
            assert req.headers["X-BUGZILLA-API-KEY"] == "example-token"
            return httpx.Response(
                200,
                json={"bugs": {"17": {"comments": [{"text": "original report"}]}}}
                if req.url.path.endswith("/comment")
                else {"bugs": [rows]},
            )
        assert req.headers["Authorization"] == "Bearer example-token"
        return httpx.Response(
            200,
            json={
                "fields": rows
                | {
                    "description": {
                        "content": [{"type": "text", "text": "original report"}]
                    }
                }
            },
        )

    ticket = asyncio.run(
        import_ticket(
            Import(source=source, key="17"), config, httpx.MockTransport(serve)
        )
    )
    assert (ticket.title, ticket.steps, ticket.expected) == (
        "Checkout",
        "Open dialog",
        "Visible total",
    )


def test_browser_plan_requires_two_distinct_observations():
    from backend.models import Browser

    with pytest.raises(ValueError):
        Browser(
            servers=[{"argv": ["service"], "ready": "http://127.0.0.1:{port0}/"}],
            steps=[{"action": "goto", "value": "http://127.0.0.1:{port0}/"}],
            selector="output",
            property="text",
            expected="one",
            reported="one",
        )
