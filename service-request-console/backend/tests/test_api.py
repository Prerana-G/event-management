import unittest

from fastapi.testclient import TestClient

from backend.app import app


class RequestApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app)
        cls.client.__enter__()
        cls.addClassCleanup(cls.client.__exit__, None, None, None)

    def test_filter_options_cover_the_queue(self):
        queue = self.client.get("/api/requests").json()
        self.assertGreater(queue["total"], 0)
        self.assertEqual(queue["total"], len(queue["items"]))
        options = self.client.get("/api/filters").json()
        for field in ("team", "owner", "status"):
            with self.subTest(field=field):
                key = "statuses" if field == "status" else field + "s"
                self.assertEqual(set(options[key]), {r[field] for r in queue["items"]})

    def test_each_filter_narrows_the_queue(self):
        for key, value in (("team", "Finance"), ("owner", "Maya"), ("status", "Closed")):
            with self.subTest(key=key):
                response = self.client.get("/api/requests", params={key: value})
                self.assertEqual(response.status_code, 200)
                self.assertEqual({r[key] for r in response.json()["items"]}, {value})

    def test_no_matches_is_a_valid_empty_queue(self):
        result = self.client.get("/api/requests", params={"owner": "Unassigned"})
        self.assertEqual(result.json(), {"items": [], "total": 0})
