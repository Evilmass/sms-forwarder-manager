"""认证模块：JWT 令牌签发/验证、密码哈希、登录限流防护、FastAPI 依赖注入。

@module auth
@summary SMS Cluster Manager 后端用户名密码认证与 JWT 会话管理
@version 1.2
@date 2026-05-24
"""

from __future__ import annotations

import hmac
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Annotated

import bcrypt
import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt.exceptions import PyJWTError

from .config import Settings

BCRYPT_MAX_PASSWORD_BYTES = 72
ALLOWED_JWT_ALGORITHMS = frozenset({"HS256", "HS384", "HS512"})
MAX_RATE_LIMIT_ENTRIES = 10_000

# Bearer Token 提取器
_bearer = HTTPBearer(auto_error=False)


# ==================== 登录限流器 ====================


class LoginRateLimiter:
    """基于内存的登录限流器，按 (ip, username) 组合追踪失败尝试。

    当某个组合在 login_window_seconds 内失败达到 login_max_attempts 次后，
    该组合将被封禁 login_block_seconds 秒，期间任何登录请求直接拒绝。
    """

    def __init__(self, settings: Settings) -> None:
        self._lock = threading.Lock()
        self._max_attempts = settings.login_max_attempts
        self._window = settings.login_window_seconds
        self._block = settings.login_block_seconds
        self._max_entries = MAX_RATE_LIMIT_ENTRIES
        # {(ip, username): [timestamp, timestamp, ...]}
        self._failures: dict[tuple[str, str], list[float]] = {}
        # {(ip, username): blocked_until_timestamp}
        self._blocked: dict[tuple[str, str], float] = {}
        # {ip: [timestamp, ...]} 防止同一 IP 喷洒不同用户名绕过限制或占满内存
        self._ip_failures: dict[str, list[float]] = {}
        self._ip_blocked: dict[str, float] = {}

    def _key(self, ip: str, username: str) -> tuple[str, str]:
        return (ip, username)

    def _evict_if_needed(self) -> None:
        while len(self._failures) >= self._max_entries:
            oldest = next(iter(self._failures))
            del self._failures[oldest]
        while len(self._ip_failures) >= self._max_entries:
            oldest_ip = next(iter(self._ip_failures))
            del self._ip_failures[oldest_ip]

    def _cleanup(self) -> None:
        """清理过期的失败记录和封禁。"""
        now = time.time()
        # 清理过期失败记录
        stale_keys = [
            k
            for k, ts_list in self._failures.items()
            if not ts_list or ts_list[-1] < now - self._window
        ]
        for k in stale_keys:
            del self._failures[k]
        stale_ips = [
            ip
            for ip, ts_list in self._ip_failures.items()
            if not ts_list or ts_list[-1] < now - self._window
        ]
        for ip in stale_ips:
            del self._ip_failures[ip]
        # 清理过期封禁
        expired_blocks = [k for k, until in self._blocked.items() if now >= until]
        for k in expired_blocks:
            del self._blocked[k]
        expired_ip_blocks = [ip for ip, until in self._ip_blocked.items() if now >= until]
        for ip in expired_ip_blocks:
            del self._ip_blocked[ip]

    def is_blocked(self, ip: str, username: str) -> bool:
        """检查该 (ip, username) 或该 ip 是否处于封禁状态。"""
        with self._lock:
            self._cleanup()
            now = time.time()
            key = self._key(ip, username)
            if key in self._blocked and now < self._blocked[key]:
                return True
            if ip in self._ip_blocked and now < self._ip_blocked[ip]:
                return True
            return False

    def blocking_remaining(self, ip: str, username: str) -> int:
        """返回剩余封禁秒数，未封禁时返回 0。"""
        with self._lock:
            now = time.time()
            key = self._key(ip, username)
            remaining = 0
            if key in self._blocked:
                remaining = max(remaining, int(self._blocked[key] - now))
            if ip in self._ip_blocked:
                remaining = max(remaining, int(self._ip_blocked[ip] - now))
            return max(remaining, 0)

    def record_failure(self, ip: str, username: str) -> None:
        """记录一次失败尝试，达到阈值后触发封禁。"""
        with self._lock:
            self._cleanup()
            self._evict_if_needed()
            key = self._key(ip, username)
            now = time.time()
            cutoff = now - self._window

            attempts = [ts for ts in self._failures.get(key, []) if ts > cutoff]
            attempts.append(now)
            self._failures[key] = attempts

            if len(attempts) >= self._max_attempts:
                self._blocked[key] = now + self._block

            ip_attempts = [ts for ts in self._ip_failures.get(ip, []) if ts > cutoff]
            ip_attempts.append(now)
            self._ip_failures[ip] = ip_attempts
            ip_limit = max(self._max_attempts * 3, 15)
            if len(ip_attempts) >= ip_limit:
                self._ip_blocked[ip] = now + self._block

    def record_success(self, ip: str, username: str) -> None:
        """登录成功后清除失败计数。"""
        with self._lock:
            key = self._key(ip, username)
            self._failures.pop(key, None)
            self._blocked.pop(key, None)
            self._ip_failures.pop(ip, None)
            self._ip_blocked.pop(ip, None)


def _password_bytes(password: str) -> bytes:
    data = password.encode("utf-8")
    if len(data) > BCRYPT_MAX_PASSWORD_BYTES:
        raise ValueError("bcrypt passwords must be 72 bytes or fewer")
    return data


def verify_password(plain: str, hashed: str) -> bool:
    """验证明文密码与 bcrypt 哈希是否匹配。"""
    try:
        return bcrypt.checkpw(_password_bytes(plain), hashed.encode("utf-8"))
    except (TypeError, ValueError):
        return False


def create_auth_token(
    username: str,
    secret: str,
    algorithm: str = "HS256",
    expires_minutes: int = 480,
) -> str:
    """签发 JWT auth token.

    Args:
        username: 用户名（存入 sub 字段）
        secret: JWT 签名密钥
        algorithm: 签名算法，默认 HS256
        expires_minutes: 过期分钟数，默认 480（8 小时）

    Returns:
        str: 编码后的 JWT 字符串
    """
    if algorithm not in ALLOWED_JWT_ALGORITHMS:
        raise ValueError(f"unsupported JWT algorithm: {algorithm}")
    now = datetime.now(timezone.utc)
    expire = now + timedelta(minutes=expires_minutes)
    payload = {
        "sub": username,
        "iat": now,
        "exp": expire,
    }
    return jwt.encode(payload, secret, algorithm=algorithm)


def decode_auth_token(
    token: str,
    secret: str,
    algorithm: str = "HS256",
) -> dict | None:
    """解码并验证 JWT token，返回 payload 或 None。"""
    if algorithm not in ALLOWED_JWT_ALGORITHMS:
        return None
    try:
        return jwt.decode(token, secret, algorithms=[algorithm])
    except PyJWTError:
        return None


def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> str:
    """从请求的 Authorization: Bearer <token> 头中提取并验证当前用户。

    在所有受保护的路由中作为 Depends 依赖注入使用。
    验证失败时抛出 401。

    当 AUTH_ENABLED=false（内网免登录模式）时，直接返回默认用户，
    无需提供 token。
    """
    if _settings is not None and not _settings.auth_enabled:
        # 内网免登录模式：返回配置中的管理员用户名
        return _settings.auth_username

    if credentials is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing authentication token",
            headers={"WWW-Authenticate": "Bearer"},
        )

    token = credentials.credentials
    payload = _decode_with_settings(token)
    if payload is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
            headers={"WWW-Authenticate": "Bearer"},
        )

    username: str | None = payload.get("sub")
    if not username:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token payload",
            headers={"WWW-Authenticate": "Bearer"},
        )

    return username


# 模块级变量，在 create_app 中设置
_settings: Settings | None = None

# 受保护路由统一使用的依赖别名
CurrentUser = Annotated[str, Depends(get_current_user)]


def _set_settings(settings: Settings) -> None:
    global _settings
    _settings = settings


def _decode_with_settings(token: str) -> dict | None:
    """使用当前 Settings 解码 token。"""
    if _settings is None:
        return None
    return decode_auth_token(token, _settings.jwt_secret, _settings.jwt_algorithm)


def verify_admin(plain: str, settings: Settings) -> bool:
    """验证给定的明文密码是否与配置中的管理员密码匹配。

    生产环境仅接受 bcrypt 哈希；本地开发/测试可通过
    ALLOW_INSECURE_DEFAULTS=true 临时保留明文兼容。
    """
    stored = settings.auth_password
    if stored.startswith(("$2a$", "$2b$", "$2y$")):
        return verify_password(plain, stored)
    if settings.allow_insecure_defaults:
        return hmac.compare_digest(plain, stored)
    return False
