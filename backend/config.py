from __future__ import annotations

import base64
import hashlib
import os
from dataclasses import dataclass, field
from pathlib import Path


def _bool(value: str | None, default: bool = False) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _is_bcrypt_hash(value: str) -> bool:
    return (
        value.startswith("$2a$") or value.startswith("$2b$") or value.startswith("$2y$")
    )


def _is_fernet_key(value: str) -> bool:
    try:
        return len(base64.urlsafe_b64decode(value.encode("ascii"))) == 32
    except (ValueError, UnicodeEncodeError):
        return False


def _dev_notification_encryption_key() -> str:
    """仅本地开发/测试使用的回退密钥。

    当 ALLOW_INSECURE_DEFAULTS=true 且未配置 NOTIFICATION_ENCRYPTION_KEY 时
    使用固定值，保证加密链路可用且多次启动之间数据可重复解密。
    """
    return base64.urlsafe_b64encode(
        hashlib.sha256(b"sms-forwarder-manager-local-dev").digest()
    ).decode("ascii")


@dataclass(frozen=True)
class Settings:
    db_path: Path
    mqtt_enabled: bool
    mqtt_host: str
    mqtt_port: int
    mqtt_username: str
    mqtt_password: str
    mqtt_client_id: str
    mqtt_tls: bool
    mqtt_qos: int
    default_device_model: str  # 未知设备型号时的 MQTT 主题前缀回退值
    command_token: str
    public_base_url: str
    # 认证配置
    auth_enabled: bool = True  # 是否启用登录认证，false 时内网免登录
    auth_username: str = "admin"
    auth_password: str = "admin"
    jwt_secret: str = "change-me-jwt-secret"
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 480  # 8 小时
    # 登录暴力破解防护
    login_max_attempts: int = 5  # 窗口内最大失败次数
    login_window_seconds: int = 300  # 失败计数窗口（秒），默认 5 分钟
    login_block_seconds: int = 900  # 触发封禁后的冷却时间（秒），默认 15 分钟
    # 本地开发/测试显式放行弱默认值；生产保持 false
    allow_insecure_defaults: bool = False
    # 本地排障开关；false 时日志脱敏 token/password/webhook 等敏感值
    log_sensitive_values: bool = False
    # 默认禁止通知渠道请求私网/回环/云元数据地址；仅在自建局域网服务场景按需开启
    notify_allow_private_urls: bool = False
    # 受信任反向代理 IP/CIDR 白名单；留空时仅信任 loopback 与私有代理网段中的显式代理
    trusted_proxy_ips: tuple[str, ...] = ()
    # Backend application/Uvicorn logs. Relative paths resolve from the process cwd.
    log_dir: Path = Path("logs")
    # Notification defaults are copied from the environment only when creating a channel.
    notification_encryption_key: str = ""
    notification_defaults: dict[str, str] = field(default_factory=dict)

    @classmethod
    def from_env(cls) -> "Settings":
        allow_insecure_defaults = _bool(os.getenv("ALLOW_INSECURE_DEFAULTS"), False)
        notification_encryption_key = os.getenv("NOTIFICATION_ENCRYPTION_KEY", "")
        if allow_insecure_defaults and not notification_encryption_key.strip():
            # 本地开发/测试：未配置密钥时使用固定回退密钥
            notification_encryption_key = _dev_notification_encryption_key()
        return cls(
            db_path=Path(os.getenv("DB_PATH", "data/cluster.db")),
            mqtt_enabled=_bool(os.getenv("MQTT_ENABLED"), True),
            mqtt_host=os.getenv("MQTT_HOST", "127.0.0.1"),
            mqtt_port=int(os.getenv("MQTT_PORT", "2883")),
            mqtt_username=os.getenv("MQTT_USERNAME", ""),
            mqtt_password=os.getenv("MQTT_PASSWORD", ""),
            mqtt_client_id=os.getenv("MQTT_CLIENT_ID", "sms-cluster-backend"),
            mqtt_tls=_bool(os.getenv("MQTT_TLS"), False),
            mqtt_qos=int(os.getenv("MQTT_QOS", "1")),
            default_device_model=os.getenv("DEFAULT_DEVICE_MODEL", "air8000"),
            command_token=os.getenv("COMMAND_TOKEN", "change-me"),
            public_base_url=os.getenv("PUBLIC_BASE_URL", "http://127.0.0.1:8008"),
            auth_enabled=_bool(os.getenv("AUTH_ENABLED"), True),
            auth_username=os.getenv("AUTH_USERNAME", "admin"),
            auth_password=os.getenv("AUTH_PASSWORD", "admin"),
            jwt_secret=os.getenv("JWT_SECRET", "change-me-jwt-secret"),
            jwt_algorithm=os.getenv("JWT_ALGORITHM", "HS256"),
            jwt_expire_minutes=int(os.getenv("JWT_EXPIRE_MINUTES", "480")),
            login_max_attempts=int(os.getenv("LOGIN_MAX_ATTEMPTS", "5")),
            login_window_seconds=int(os.getenv("LOGIN_WINDOW_SECONDS", "300")),
            login_block_seconds=int(os.getenv("LOGIN_BLOCK_SECONDS", "900")),
            allow_insecure_defaults=allow_insecure_defaults,
            log_sensitive_values=_bool(os.getenv("LOG_SENSITIVE_VALUES"), False),
            notify_allow_private_urls=_bool(
                os.getenv("NOTIFY_ALLOW_PRIVATE_URLS"), False
            ),
            trusted_proxy_ips=tuple(
                item.strip()
                for item in os.getenv("TRUSTED_PROXY_IPS", "").split(",")
                if item.strip()
            ),
            log_dir=Path(os.getenv("LOG_DIR", "logs")),
            notification_encryption_key=notification_encryption_key,
            notification_defaults={
                key: value
                for key, value in os.environ.items()
                if key.startswith("NOTIFY_")
            },
        )

    def security_issues(self) -> list[str]:
        """Return blocking security issues for production-like startup."""
        if self.allow_insecure_defaults:
            # 本地开发/测试显式放行弱默认值检查（含通知加密密钥）
            return []

        issues: list[str] = []
        if not _is_fernet_key(self.notification_encryption_key.strip()):
            issues.append(
                "NOTIFICATION_ENCRYPTION_KEY must be a urlsafe-base64 Fernet key"
            )

        weak_values = {
            "",
            "admin",
            "public",
            "change-me",
            "change-me-strong-token",
            "change-me-jwt-secret",
        }
        allowed_jwt_algorithms = {"HS256", "HS384", "HS512"}

        def is_placeholder(value: str) -> bool:
            stripped = value.strip().lower()
            return stripped.startswith(
                ("<replace-with-", "change-me", "your-", "example-", "replace-with")
            )

        if self.command_token.strip() in weak_values:
            issues.append("COMMAND_TOKEN must be set to a non-default secret")
        if is_placeholder(self.command_token):
            issues.append("COMMAND_TOKEN placeholder must be replaced")
        if self.jwt_algorithm.strip() not in allowed_jwt_algorithms:
            issues.append(
                "JWT_ALGORITHM must be one of HS256, HS384, HS512"
            )
        if (
            self.jwt_secret.strip() in weak_values
            or is_placeholder(self.jwt_secret)
            or len(self.jwt_secret.strip()) < 32
        ):
            issues.append(
                "JWT_SECRET must be a non-default value with at least 32 characters"
            )
        if self.auth_enabled:
            if self.auth_password.strip() in weak_values:
                issues.append("AUTH_PASSWORD must not use a default/plain weak value")
            if is_placeholder(self.auth_password) or not _is_bcrypt_hash(
                self.auth_password
            ):
                issues.append("AUTH_PASSWORD must be a bcrypt hash in production")

        if self.mqtt_enabled and (
            self.mqtt_password.strip() in weak_values
            or is_placeholder(self.mqtt_password)
        ):
            issues.append("MQTT_PASSWORD must be set to a non-default secret when MQTT is enabled")

        emqx_dashboard_password = os.getenv("EMQX_ADMIN_PASSWORD", "")
        if emqx_dashboard_password and (
            emqx_dashboard_password.strip() in weak_values
            or is_placeholder(emqx_dashboard_password)
        ):
            issues.append("EMQX_ADMIN_PASSWORD must not use a default weak value")

        emqx_node_cookie = os.getenv("EMQX_NODE__COOKIE", "")
        if emqx_node_cookie and (
            emqx_node_cookie.strip() in weak_values
            or is_placeholder(emqx_node_cookie)
        ):
            issues.append("EMQX_NODE__COOKIE must not use a default/placeholder value")

        return issues

    def validate_security(self) -> None:
        issues = self.security_issues()
        if issues:
            joined = "; ".join(issues)
            raise RuntimeError(
                joined
                + "; set ALLOW_INSECURE_DEFAULTS=true only for local development/testing"
            )
