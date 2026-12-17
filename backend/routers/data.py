"""Filtered CSV export endpoints for SMS records."""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, Response
from fastapi.responses import StreamingResponse

from ..api_utils import (
    dataset as normalize_dataset,
)
from ..api_utils import record_filters, time_filter
from ..auth import get_current_user
from ..db import ASIA_SHANGHAI, Database


def build_router(db: Database) -> APIRouter:
    router = APIRouter(dependencies=[Depends(get_current_user)])

    @router.get("/api/data/export/{dataset}")
    def export_records(
        dataset: str,
        device_id: str | None = None,
        start_time: str | None = None,
        end_time: str | None = None,
        phone: str | None = None,
        carrier: str | None = None,
        status: str | None = None,
        content: str | None = None,
    ) -> Response:
        dataset_name = normalize_dataset(dataset)
        filters = record_filters(
            dataset_name,
            {
                "device_id": device_id,
                "start_time": time_filter(start_time),
                "end_time": time_filter(end_time),
                "phone": phone,
                "carrier": carrier,
                "status": status,
                "content": content,
            },
        )

        def stream():
            yield b"\xef\xbb\xbf"
            for chunk in db.iter_records_csv(dataset_name, filters):
                yield chunk.encode("utf-8")

        timestamp = datetime.now(ASIA_SHANGHAI).strftime("%Y%m%d_%H%M%S")
        return StreamingResponse(
            content=stream(),
            media_type="text/csv; charset=utf-8",
            headers={
                "Content-Disposition": (
                    f'attachment; filename="{dataset_name}-{timestamp}.csv"'
                )
            },
        )

    return router
