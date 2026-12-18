"""局域网 MQTT 协议常量（v1.3 §3.2）.

Kiosk ↔ RK3588 内网 Broker（192.168.2.2:1883）.
6 个主题，Topic ACL 限制 Kiosk 仅能收发 local/*.
生产 broker 关闭匿名（allow_anonymous false），需 mosquitto_passwd 管理账号；
本文件不放任何账号口令，密码在 mosquitto 管理 + 运行时 env/arg 注入.
"""

from enum import Enum


class Topics:
    # 方向：RK → Kiosk（下行）
    CART_STATUS = "local/cart/status"     # QoS 0
    TASK_EVENT  = "local/task/event"      # QoS 1
    TIME_SYNC   = "local/time/sync"       # QoS 1
    # 方向：Kiosk → RK（上行）
    ORDER_START  = "local/order/start"    # QoS 1
    ORDER_CANCEL = "local/order/cancel"   # QoS 1
    UI_HEARTBEAT = "local/ui/heartbeat"   # QoS 0


# v1.3 §3 各主题 QoS
default_topic_qos = {
    Topics.CART_STATUS: 0,
    Topics.UI_HEARTBEAT: 0,
    Topics.TASK_EVENT:  1,
    Topics.TIME_SYNC:   1,
    Topics.ORDER_START:  1,
    Topics.ORDER_CANCEL: 1,
}


# ---------------------------------------------------------------------------
# 枚举（严格对齐 v1.3 §3.2 Schema）
# ---------------------------------------------------------------------------

class CartState(str, Enum):
    """整车状态（v1.3 §3.2.1）."""
    IDLE         = "IDLE"
    ORDERING     = "ORDERING"
    MAKING       = "MAKING"
    REMOTE_DRIVE = "REMOTE_DRIVE"
    FAULT        = "FAULT"
    INIT         = "INIT"     # USB/屏幕离线暂停屏幕下单，本地可重置
    OTA          = "OTA"


class TaskStatusLocal(str, Enum):
    """任务动作状态（v1.3 §3.2.2 action.status 枚举）."""
    QUEUED      = "QUEUED"       # 已下发但未开始
    EXECUTING   = "EXECUTING"    # 执行中（progress 0-100）
    MAKING      = "MAKING"       # 制作中（EXECUTING 的子态，progress 语义相同）
    PRODUCED    = "PRODUCED"     # 制作完成，可取餐
    UNLOCKED    = "UNLOCKED"     # 取餐口已解锁
    DOOR_CLOSED = "DOOR_CLOSED"  # 取餐口已关门
    PICKED_UP   = "PICKED_UP"    # 已取餐
    FAILED      = "FAILED"
    CANCELLED   = "CANCELLED"
    EXPIRED     = "EXPIRED"
    UNKNOWN     = "UNKNOWN"


class CancelReason(str, Enum):
    USER_CANCEL = "USER_CANCEL"
    TIMEOUT     = "TIMEOUT"


# ---------------------------------------------------------------------------
# 心跳 / 断线判定（v1.3 §3.2.5）
# ---------------------------------------------------------------------------

HEARTBEAT_PERIOD_SEC    = 2    # Kiosk 心跳周期
HEARTBEAT_MISSED_THRESH = 3    # 连续 3 次未收到 → 判定离线
HEARTBEAT_OFFLINE_SEC   = HEARTBEAT_PERIOD_SEC * HEARTBEAT_MISSED_THRESH  # 单一真相源，= 6s


# ---------------------------------------------------------------------------
# ACL 约束（v1.3 §1.2）
# ---------------------------------------------------------------------------

KIOSK_ALLOWED_TOPIC_PREFIXES = ("local/",)
