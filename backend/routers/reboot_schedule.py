"""Authenticated device reboot schedule configuration."""

import logging

from fastapi import APIRouter, Depends

from ..auth import get_current_user
from ..config import Settings
from ..db import Database
from ..mqtt_service import MqttService
from ..reboot_schedule_service import get_reboot_schedule, sync_reboot_schedule, update_reboot_schedule
from ..schemas import RebootScheduleRequest

logger = logging.getLogger(__name__)


def build_router(db: Database, mqtt: MqttService, settings: Settings) -> APIRouter:
    router = APIRouter(dependencies=[Depends(get_current_user)])

    def try_sync(device_id: str) -> dict:
        try:
            sync_reboot_schedule(db, mqtt, settings, device_id, force=True)
        except Exception:
            # The definition is already committed; status/boot retries its sync.
            logger.exception("reboot schedule sync deferred for %s", device_id)
        return get_reboot_schedule(db, device_id)

    @router.get("/api/devices/{device_id}/reboot-schedule")
    def get_schedule(device_id: str) -> dict:
        return get_reboot_schedule(db, device_id)

    @router.put("/api/devices/{device_id}/reboot-schedule")
    def put_schedule(device_id: str, req: RebootScheduleRequest) -> dict:
        update_reboot_schedule(db, device_id, req)
        return try_sync(device_id)

    @router.post("/api/devices/{device_id}/reboot-schedule/sync")
    def sync_schedule(device_id: str) -> dict:
        get_reboot_schedule(db, device_id)
        return try_sync(device_id)

    return router
