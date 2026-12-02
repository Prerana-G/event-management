import asyncio
import os
import threading
import unittest
from unittest.mock import AsyncMock, Mock, patch

from fastapi.testclient import TestClient

from workbench.app import create_app
from workbench.register import RegisterError, SignInRequired


class SharePointConnectionTests(unittest.TestCase):
    path = "/api/sharepoint/connect"
    origin = {"Origin": "http://localhost"}

    def test_connection_requires_an_auth_challenge_and_a_same_origin_click(self):
        connector = AsyncMock()
        reader = Mock(side_effect=[RegisterError("Network unavailable."), SignInRequired("Sign in.")])
        with patch.dict(os.environ, {}, clear=True), TestClient(
            create_app(register=reader, sharepoint_connect=connector), base_url="http://localhost"
        ) as client:
            self.assertEqual(client.get(self.path).json(), {"status": "idle"})
            self.assertEqual(client.get("/api/defects").json()["code"], "register_unavailable")
            self.assertEqual(client.post(self.path, json={}, headers=self.origin).status_code, 409)
            self.assertEqual(client.get("/api/defects").json()["code"], "sharepoint_sign_in_required")
            self.assertEqual(client.post(self.path, json={}).status_code, 403)
            self.assertEqual(client.post(self.path, json={"url": "other"}, headers=self.origin).status_code, 422)
            with patch.dict(os.environ, {"DEFECT_REGISTER_PATH": "offline.xlsx"}):
                self.assertEqual(client.post(self.path, json={}, headers=self.origin).status_code, 409)
        connector.assert_not_called()

    def test_two_tabs_share_one_sign_in_and_shutdown_releases_it(self):
        closed = threading.Event()

        async def wait_for_user():
            try:
                await asyncio.Event().wait()
            finally:
                closed.set()

        connector = AsyncMock(side_effect=wait_for_user)
        reader = Mock(side_effect=SignInRequired("Sign in."))
        with patch.dict(os.environ, {}, clear=True), TestClient(
            create_app(register=reader, sharepoint_connect=connector), base_url="http://localhost"
        ) as client:
            client.get("/api/defects")
            for _ in range(2):
                self.assertEqual(client.post(self.path, json={}, headers=self.origin).json(), {"status": "connecting"})
            self.assertEqual(client.get("/api/defects").json()["code"], "sharepoint_connecting")
            self.assertEqual(client.get(self.path).json(), {"status": "connecting"})
        self.assertTrue(closed.is_set())
        connector.assert_awaited_once()
        reader.assert_called_once()
