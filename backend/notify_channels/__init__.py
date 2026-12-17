"""通知渠道发送器注册表。

每个渠道模块通过 ``@register("<type>")`` 注册发送函数，签名统一为
``send(manager, config, event_type, payload) -> None``。
新增渠道只需新建模块并在 ``CHANNEL_MODULES`` 中登记，无需修改分发逻辑。
"""

from __future__ import annotations

from typing import Any, Callable

# 渠道发送函数签名
ChannelSender = Callable[[Any, dict[str, Any], str, dict[str, Any]], None]

_REGISTRY: dict[str, ChannelSender] = {}

CHANNEL_MODULES = (
    "feishu",
    "group_robot",
    "gotify",
    "telegram",
    "bark",
    "smtp",
    "vocechat",
)


def register(type_name: str) -> Callable[[ChannelSender], ChannelSender]:
    """注册渠道发送器。"""

    def decorator(func: ChannelSender) -> ChannelSender:
        _REGISTRY[type_name] = func
        return func

    return decorator


def get_sender(type_name: str) -> ChannelSender | None:
    """按渠道类型查找已注册的发送器。"""
    return _REGISTRY.get(type_name)


def register_all() -> None:
    """导入全部渠道模块，触发注册。

    必须在 notifications 模块其余部分定义完成后调用，避免循环导入。
    """
    from . import (  # noqa: F401 - 导入即注册
        bark,
        feishu,
        gotify,
        group_robot,
        smtp,
        telegram,
        vocechat,
    )
