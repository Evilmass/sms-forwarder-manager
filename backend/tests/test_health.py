from __future__ import annotations

from backend.tests.helpers import ApiTestCase


class HealthTests(ApiTestCase):
    def test_health(self) -> None:
        response = self.call("GET", "/health")
        self.assertTrue(response["ok"])
        self.assertTrue(response["database"]["ok"])
        self.assertNotIn("path", response["database"])
        self.assertIn("connected", response["mqtt"])
        self.assertNotIn("last_error", response["mqtt"])
        self.assertNotIn("delivery", response)
