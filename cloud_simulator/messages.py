"""v1.3 协议消息构造 / 解析工具.

所有下行指令均在此定义，保证必填字段（msg_id / timestamp）自动填充。
上行消息只做最小字段校验，业务完整性由 cloud_simulator 层判断。

字段严格对齐《移动售卖车云端与端侧通信协议 v1.3》。
"""

from __future__ import annotations

import hashlib
import time
import uuid
from typing import Optional


def _msg_id() -> str:
    return str(uuid.uuid4())

def _ts() -> int:
    return int(time.time() * 1000)


# ===========================================================================
# 下行消息构造（云端 → 车端）
# ===========================================================================

# ---------------------------------------------------------------------------
# 2.2.1  支付成功履约指令   cmd/order
# ---------------------------------------------------------------------------

def make_order(
    order_id: str,
    task_id: str,
    actions: list[dict],
    expire_at: Optional[int] = None,
    pickup_code: str = "0088",
) -> dict:
    """构造履约指令.

    actions 结构见协议 §2.2.1；每个 action 必填：
        action_id, order_item_id, sku, target, action_type, params(qty)
    咖啡 MAKE：还需 module_id + params(recipe_version, pickup_code, sugar, ice)
    柜体 UNLOCK：还需 cabinet_id + params(duration_sec, transaction_id)
    """
    ts = _ts()
    expire_at = expire_at or (ts + 300_000)   # 默认 5 分钟过期
    return {
        "msg_id": _msg_id(),
        "timestamp": ts,
        "order_id": order_id,
        "task_id": task_id,
        "actions": actions,
        "expire_at": expire_at,
        "pickup_code": pickup_code,
    }


# ---------------------------------------------------------------------------
# 2.2.2  任务取消请求   cmd/cancel
# ---------------------------------------------------------------------------

def make_cancel(
    task_id: str,
    action_ids: Optional[list[str]] = None,
    reason: str = "CLOUD_CANCEL",
) -> dict:
    """取消任务：action_ids=None 或 [] 表示取消整任务."""
    return {
        "msg_id": _msg_id(),
        "timestamp": _ts(),
        "task_id": task_id,
        "action_ids": action_ids or [],
        "reason": reason,
    }


# ---------------------------------------------------------------------------
# 2.2.3  任务查询   cmd/query
# ---------------------------------------------------------------------------

def make_query(task_id: str) -> dict:
    return {
        "msg_id": _msg_id(),
        "timestamp": _ts(),
        "task_id": task_id,
    }


# ---------------------------------------------------------------------------
# 2.2.4  运动控制（速度帧，QoS 0）   cmd/motion
# ---------------------------------------------------------------------------

def make_motion(
    control_session_id: str,
    seq: int,
    linear_x: float,
    angular_z: float,
    enable: bool = True,
    expire_ms: int = 1500,
) -> dict:
    ts = _ts()
    return {
        "msg_id": _msg_id(),
        "timestamp": ts,
        "control_session_id": control_session_id,
        "seq": seq,
        "expire_at": ts + expire_ms,
        "linear_x": linear_x,
        "angular_z": angular_z,
        "enable": enable,
    }


# ---------------------------------------------------------------------------
# 2.2.5  远程设备控制   cmd/device
# ---------------------------------------------------------------------------

def make_device_control(
    target: str,
    module_id: str,
    command: str,
    operator_id: str = "cloud_admin",
    params: Optional[dict] = None,
    expire_at: Optional[int] = None,
) -> dict:
    msg: dict = {
        "msg_id": _msg_id(),
        "timestamp": _ts(),
        "operator_id": operator_id,
        "target": target,
        "module_id": module_id,
        "command": command,
    }
    if params is not None:
        msg["params"] = params
    if expire_at is not None:
        msg["expire_at"] = expire_at
    return msg


# ---------------------------------------------------------------------------
# 2.2.6  自定义语音播报   cmd/voice
# 车端 bridge 订阅后转 ROS /voice_play（robot_msgs），driver_audio 节点播放；
# 云端只下发文本与可选参数，播报优先级由车端节点内裁决（防撞告警最高）。
# ---------------------------------------------------------------------------

def make_voice_play(
    text: str,
    volume: Optional[int] = None,
    priority: Optional[str] = None,
    speaker: Optional[int] = None,
    device_index: Optional[int] = None,
    operator_id: str = "cloud_admin",
) -> dict:
    """构造语音播报下行消息（cmd/voice）.

    text:         要播报的文本内容（必填，车端 TTS 合成）
    volume:       可选音量 0-10，None 表示用车端默认
    priority:     可选优先级 NORMAL / HIGH，None 表示默认；防撞等安全优先级由车端安全节点接管
    speaker:      可选发音人编号（BY-E001 [m*]: 3晓玲/51尹小坚/52易小强/53田蓓蓓/54唐老鸭/55小燕子），None 表示车端默认
    device_index: 可选目标 TTS 设备（0=第一路，1=第二路），None/不传=走设备 0
    """
    msg: dict = {
        "msg_id": _msg_id(),
        "timestamp": _ts(),
        "operator_id": operator_id,
        "text": text,
    }
    if volume is not None:
        msg["volume"] = volume
    if priority is not None:
        msg["priority"] = priority
    if speaker is not None:
        msg["speaker"] = speaker
    if device_index is not None:
        msg["device_index"] = device_index
    return msg


# ---------------------------------------------------------------------------
# 2.2.7  语音库 CRUD / 设备管理   cmd/voice_config  ↔  voice/library
# 云端下发 8 种大写 action，车端改库后自动上报 voice/library（全量）。
# ACK 走 cmd/ack，按 ack_topic="cmd/voice_config" 过滤。
# ---------------------------------------------------------------------------

_VOICE_CONFIG_ACTIONS = {
    "QUERY", "ADD", "UPDATE", "DELETE", "REPLACE",
    "UPDATE_DEVICE",
}


def make_voice_config(
    action: str,
    item: Optional[dict] = None,
    device: Optional[dict] = None,
    items: Optional[list] = None,
    device_index: Optional[int] = None,
    operator_id: str = "cloud_admin",
) -> dict:
    """构造语音库 CRUD / 设备管理下行消息（cmd/voice_config）.

    action:        必须为大写（会自动转大写校验）：
                   QUERY / ADD / UPDATE / DELETE / REPLACE / UPDATE_DEVICE
                   （设备固定两套 dev0/dev1，由车端硬编码，不支持新增/删除设备）
    item:          ADD / UPDATE / DELETE 的语音条目
    device:        UPDATE_DEVICE 的设备条目（只改默认参数）
    items:         REPLACE 的条目数组（清空也要传 []）
    device_index:  REPLACE 必填（255=清全库；0/1=只清该路）；其余 action 可选，默认 0
    """
    action = action.upper()
    if action not in _VOICE_CONFIG_ACTIONS:
        raise ValueError(
            f"invalid voice_config action: {action!r} "
            f"(must be one of {sorted(_VOICE_CONFIG_ACTIONS)})"
        )
    payload: dict = {
        "msg_id": _msg_id(),
        "timestamp": _ts(),
        "action": action,
        "operator_id": operator_id,
    }
    if device_index is not None:
        payload["device_index"] = device_index
    if action in ("ADD", "UPDATE", "DELETE") and item is not None:
        payload["item"] = item
    if action == "UPDATE_DEVICE" and device is not None:
        payload["device"] = device
    if action == "REPLACE" and items is not None:
        payload["items"] = items
    return payload


def make_sim_alarm(
    enable: bool,
    operator_id: str = "cloud_admin",
) -> dict:
    """构造模拟告警开/关下行消息（cmd/device）.

    对齐车端 DeviceCommand.msg：command=5 开启 / command=6 关闭。
    车端 sim_alarm_control_node 订阅 /device/command，按 command 数值切换
    sim_bms_burst 与 sim_alarm_enabled；开/关靠 command 本身区分，不携带 enable
    字段（bridge 的 DeviceCommand 消息无此字段，会被丢弃）。
    """
    from .protocol_constants import CMD_SIM_ALARM_ON, CMD_SIM_ALARM_OFF
    command = CMD_SIM_ALARM_ON if enable else CMD_SIM_ALARM_OFF
    return {
        "msg_id": _msg_id(),
        "timestamp": _ts(),
        "operator_id": operator_id,
        "target": "SIMULATOR",
        "module_id": "ALL",
        "command": command,
    }


def make_enter_remote(
    control_session_id: str,
    auth_ref: str,
    target: str = "CHASSIS",
    module_id: str = "CHASSIS-01",
    duration_sec: int = 600,
) -> dict:
    """进入远控：必须先收到 cmd/ack SUCCESS，再发速度帧."""
    ts = _ts()
    return {
        "msg_id": _msg_id(),
        "timestamp": ts,
        "operator_id": "cloud_drive",
        "target": target,
        "module_id": module_id,
        "command": "ENTER_REMOTE",
        "params": {
            "control_session_id": control_session_id,
            "auth_ref": auth_ref,
        },
        "expire_at": ts + duration_sec * 1000,
    }


def make_exit_remote(
    control_session_id: str,
    target: str = "CHASSIS",
    module_id: str = "CHASSIS-01",
) -> dict:
    return {
        "msg_id": _msg_id(),
        "timestamp": _ts(),
        "operator_id": "cloud_drive",
        "target": target,
        "module_id": module_id,
        "command": "EXIT_REMOTE",
        "params": {"control_session_id": control_session_id},
    }


# ---------------------------------------------------------------------------
# 2.2.6  动态配置   config/update
# ---------------------------------------------------------------------------

def make_config_update(
    config_id: str,
    version: str,
    payload: dict,
    action: str = "UPDATE",
) -> dict:
    checksum = hashlib.sha256(
        str(sorted(payload.items())).encode("utf-8")
    ).hexdigest()
    return {
        "msg_id": _msg_id(),
        "timestamp": _ts(),
        "config_id": config_id,
        "version": version,
        "action": action,
        "payload": payload,
        "checksum": f"sha256-{checksum[:12]}",
    }


# ---------------------------------------------------------------------------
# 2.2.8  时间同步响应   cmd/time_sync_resp
# ---------------------------------------------------------------------------

def make_time_sync_resp(req_msg: dict) -> dict:
    """车端发 req(t1)，云端回复 resp；车端按四时间戳计算 offset/delay.

        offset = ((t2 - t1) + (t3 - t4)) / 2
        delay  = (t4 - t1) - (t3 - t2)
    """
    now = _ts()
    t1 = req_msg.get("t1", now)
    return {
        "msg_id": req_msg.get("msg_id", _msg_id()),
        "t1": t1,
        "t2": now,
        "t3": now,
        "server_time_utc": now,
        "timezone_offset": "+08:00",
        "timezone_id": "Asia/Shanghai",
    }


# ---------------------------------------------------------------------------
# 2.2.9  应用层 OTA   ota/app/version
# ---------------------------------------------------------------------------

def make_app_ota(
    ota_task_id: str,
    target_version: str,
    image_url: str,
    sha256: str,
    signature: str,
    delivery: str = "tar",
    min_battery_soc: int = 30,
) -> dict:
    return {
        "msg_id": _msg_id(),
        "timestamp": _ts(),
        "ota_task_id": ota_task_id,
        "target_module": "APP",
        "target_version": target_version,
        "image_url": image_url,
        "sha256": sha256,
        "signature": signature,
        "delivery": delivery,
        "min_battery_soc": min_battery_soc,
    }


# ---------------------------------------------------------------------------
# 2.2.10  底盘 OTA   ota/chassis/version
# ---------------------------------------------------------------------------

def make_chassis_ota(
    ota_task_id: str,
    target_model: str,
    target_version: str,
    firmware_url: str,
    sha256: str,
    signature: str,
) -> dict:
    return {
        "msg_id": _msg_id(),
        "timestamp": _ts(),
        "ota_task_id": ota_task_id,
        "target_module": "CHASSIS",
        "target_model": target_model,
        "target_version": target_version,
        "firmware_url": firmware_url,
        "sha256": sha256,
        "signature": signature,
    }


# ===========================================================================
# 上行消息解析（最小必填字段校验）
# ===========================================================================

_REQUIRED_ACK   = ("msg_id", "timestamp", "ack_msg_id", "ack_topic", "status")
_REQUIRED_EVENT = ("msg_id", "timestamp", "task_id", "event_version", "actions")
_REQUIRED_STATE = ("msg_id", "timestamp", "cart_id", "system_state", "battery", "inventory")


def parse_ack(payload: dict) -> Optional[dict]:
    if not all(k in payload for k in _REQUIRED_ACK):
        return None
    return payload


def parse_task_event(payload: dict) -> Optional[dict]:
    if not all(k in payload for k in _REQUIRED_EVENT):
        return None
    return payload


def parse_state_report(payload: dict) -> Optional[dict]:
    if not all(k in payload for k in _REQUIRED_STATE):
        return None
    return payload
