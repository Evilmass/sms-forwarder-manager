"""Login and token verification endpoints."""

from __future__ import annotations

import asyncio
import hmac
from typing import Any

from fastapi import APIRouter, HTTPException, Request

from ..api_utils import get_client_ip, token_response
from ..auth import CurrentUser, LoginRateLimiter, verify_admin
from ..config import Settings
from ..db import Database
from ..schemas import LoginRequest


def build_router(
    settings: Settings, db: Database, rate_limiter: LoginRateLimiter
) -> APIRouter:
    router = APIRouter()

    @router.post("/api/auth/login")
    async def login(req: LoginRequest, request: Request) -> dict[str, Any]:
        client_ip = get_client_ip(request, settings.trusted_proxy_ips)
        username = req.username.strip()
        if not settings.auth_enabled:
            return token_response(settings.auth_username, settings, auth_disabled=True)
        if rate_limiter.is_blocked(client_ip, username):
            remaining = rate_limiter.blocking_remaining(client_ip, username)
            db.record_login_attempt(
                username, client_ip, success=False, reason="blocked"
            )
            raise HTTPException(
                status_code=429,
                detail=f"Too many login attempts. Please try again in {remaining} seconds.",
            )
        username_ok = hmac.compare_digest(username, settings.auth_username)
        password_ok = await asyncio.to_thread(verify_admin, req.password, settings)
        if not (username_ok and password_ok):
            rate_limiter.record_failure(client_ip, username)
            reason = "invalid_username" if not username_ok else "invalid_password"
            db.record_login_attempt(username, client_ip, success=False, reason=reason)
            await asyncio.sleep(1)
            raise HTTPException(status_code=401, detail="Invalid username or password")
        rate_limiter.record_success(client_ip, username)
        db.record_login_attempt(username, client_ip, success=True)
        return token_response(username, settings)

    @router.get("/api/auth/verify")
    def verify_token(current_user: CurrentUser = "") -> dict[str, Any]:
        return {"ok": True, "username": current_user}

    return router
