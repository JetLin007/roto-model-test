"""局域网 MQTT 消息构造 / 解析（v1.2 §3.2）.

所有 payload 必填字段自动填充 msg_id / timestamp，枚举值来自 local_protocol.
"""

from __future__ import annotations

import time
import uuid
from typing import Optional

from . import local_protocol as lp


def _msg_id() -> str:
    return str(uuid.uuid4())

def _ts() -> int:
    return int(time.time() * 1000)


# ===========================================================================
# RK → Kiosk（下行）
# ===========================================================================

# 3.2.1 local/cart/status
def make_cart_status(state: str, message: str = "") -> dict:
    return {
        "msg_id": _msg_id(),
        "timestamp": _ts(),
        "state": state,
        "message": message,
    }


# 3.2.2 local/task/event
def make_task_event(
    task_id: str,
    action_id: str,
    status: str,
    pickup_code: Optional[str] = None,
    message: str = "",
) -> dict:
    msg = {
        "msg_id": _msg_id(),
        "timestamp": _ts(),
        "task_id": task_id,
        "action_id": action_id,
        "status": status,
        "message": message,
    }
    if pickup_code is not None:
        msg["pickup_code"] = pickup_code
    return msg


# 3.2.6 local/time/sync
def make_time_sync(
    server_time_utc: Optional[int] = None,
    timezone_offset: str = "+08:00",
    timezone_id: str = "Asia/Shanghai",
) -> dict:
    now = _ts()
    return {
        "msg_id": _msg_id(),
        "timestamp": now,
        "server_time_utc": server_time_utc or now,
        "timezone_offset": timezone_offset,
        "timezone_id": timezone_id,
    }


# ===========================================================================
# Kiosk → RK（上行）
# ===========================================================================

# 3.2.3 local/order/start
def make_order_start(session_id: str) -> dict:
    return {
        "msg_id": _msg_id(),
        "timestamp": _ts(),
        "session_id": session_id,
    }


# 3.2.4 local/order/cancel
def make_order_cancel(
    session_id: str,
    reason: str = lp.CancelReason.USER_CANCEL.value,
    order_id: Optional[str] = None,
) -> dict:
    msg = {
        "msg_id": _msg_id(),
        "timestamp": _ts(),
        "session_id": session_id,
        "reason": reason,
    }
    # order_id 已支付则填，未支付为 null（对齐 Schema: ["string","null"]）
    msg["order_id"] = order_id  # None → JSON null
    return msg


# 3.2.5 local/ui/heartbeat
def make_heartbeat() -> dict:
    return {
        "msg_id": _msg_id(),
        "timestamp": _ts(),
        "status": "ALIVE",
    }


# ===========================================================================
# 上行最小必填校验
# ===========================================================================

_REQUIRED_ORDER_START  = ("msg_id", "timestamp", "session_id")
_REQUIRED_ORDER_CANCEL = ("msg_id", "timestamp", "session_id", "reason")
_REQUIRED_HEARTBEAT    = ("msg_id", "timestamp", "status")


def parse_order_start(payload: dict) -> Optional[dict]:
    return payload if all(k in payload for k in _REQUIRED_ORDER_START) else None

def parse_order_cancel(payload: dict) -> Optional[dict]:
    return payload if all(k in payload for k in _REQUIRED_ORDER_CANCEL) else None

def parse_heartbeat(payload: dict) -> Optional[dict]:
    return payload if all(k in payload for k in _REQUIRED_HEARTBEAT) else None
