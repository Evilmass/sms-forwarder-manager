"""SMS record listing endpoint."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query, Response

from ..api_utils import page_response, pagination, time_filter
from ..auth import get_current_user
from ..db import Database


def build_router(db: Database) -> APIRouter:
    router = APIRouter(dependencies=[Depends(get_current_user)])

    @router.get("/api/sms/updates")
    def sms_updates(
        response: Response,
        after_id: int | None = Query(default=None, ge=0, le=9223372036854775807),
    ) -> dict[str, int]:
        response.headers["Cache-Control"] = "no-store"
        return db.sms_updates(after_id)

    @router.get("/api/sms")
    def list_sms(
        page: int = 1,
        page_size: int = 20,
        device_id: str | None = None,
        start_time: str | None = None,
        end_time: str | None = None,
        phone: str | None = None,
        carrier: str | None = None,
        status: str | None = None,
        content: str | None = None,
    ) -> dict[str, Any]:
        page, page_size = pagination(page, page_size)
        items, total = db.list_sms(
            page_size=page_size,
            page=page,
            device_id=device_id,
            start_time=time_filter(start_time),
            end_time=time_filter(end_time),
            phone=phone,
            carrier=carrier,
            status=status,
            content_search=content,
        )
        return page_response(items, total, page, page_size)

    return router
