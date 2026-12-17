from __future__ import annotations

import asyncio

from backend.tests.helpers import ApiTestCase


class DataManagementTests(ApiTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.emit(
            "air8000/dev-data/up/status",
            {"event": "status", "device_id": "dev-data", "ts": 1779288000},
        )
        self.emit(
            "air8000/dev-data/up/sms_received",
            {
                "event": "sms_received",
                "device_id": "dev-data",
                "message_id": "sms-data-1",
                "direction": "inbound",
                "sender": "+100",
                "content": "export me",
                "status": "received",
                "ts": 1779288001,
            },
        )

    def test_filtered_csv_exports(self) -> None:
        sms = self.call(
            "GET", "/api/data/export/{dataset}", dataset="sms", device_id="dev-data"
        )

        async def read_body():
            return b"".join([chunk async for chunk in sms.body_iterator])

        self.assertIn("export me", asyncio.run(read_body()).decode("utf-8-sig"))
        self.assertIn("text/csv", sms.headers["content-type"])

    def test_removed_data_endpoints_are_absent(self) -> None:
        for method, path in (
            ("GET", "/api/data/stats"),
            ("POST", "/api/data/cleanup/{dataset}"),
            ("GET", "/api/data/config/export"),
            ("POST", "/api/data/config/import/preview"),
            ("POST", "/api/data/import"),
        ):
            with self.assertRaises(AssertionError):
                self.call(method, path)
