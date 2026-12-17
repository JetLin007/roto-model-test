"""协议常量定义（基于 v1.3 云端与端侧通信协议）.

集中维护：
- MQTT 主题目录（前缀 cart/{cart_id}/）
- 各主题 QoS
- 状态 / 目标 / 动作 枚举
- 错误码字典
"""

from enum import Enum


# ---------------------------------------------------------------------------
# MQTT 主题目录
# ---------------------------------------------------------------------------

class Topics:
    # --- 下行：云端 → 车端 ---
    CMD_ORDER       = "cmd/order"
    CMD_CANCEL      = "cmd/cancel"
    CMD_QUERY       = "cmd/query"
    CMD_MOTION      = "cmd/motion"        # QoS 0，速度帧
    CMD_DEVICE      = "cmd/device"
    CMD_VOICE       = "cmd/voice"       # 云端自定义语音播报下发（车端 bridge 转 ROS /voice_play）
    CMD_VOICE_CONFIG = "cmd/voice_config"  # 语音库 CRUD + 设备管理（8 种大写 action）
    CONFIG_UPDATE   = "config/update"
    TIME_SYNC_RESP  = "cmd/time_sync_resp"
    OTA_APP_VER     = "ota/app/version"
    OTA_CHASSIS_VER = "ota/chassis/version"

    # --- 上行：车端 → 云端 ---
    CMD_ACK        = "cmd/ack"
    TASK_EVENT     = "task/event"
    STATE_REPORT   = "state/report"
    RFID_INVENTORY = "rfid/inventory"
    ALARM_NOTIFY   = "alarm/notify"
    OTA_STATUS     = "ota/status"
    TIME_SYNC_REQ  = "cmd/time_sync_req"
    VOICE_LIBRARY  = "voice/library"    # 车端全量上报语音库（响应 QUERY 或变更后自动推）

    # --- 局域网主题（Kiosk ↔ 主控，云端模拟器只做观测） ---
    LOCAL_CART_STATUS  = "local/cart/status"
    LOCAL_TASK_EVENT   = "local/task/event"
    LOCAL_ORDER_START  = "local/order/start"
    LOCAL_ORDER_CANCEL = "local/order/cancel"
    LOCAL_UI_HB        = "local/ui/heartbeat"
    LOCAL_TIME_SYNC    = "local/time/sync"


# ---------------------------------------------------------------------------
# 主题 QoS（协议 §1.2：除 motion / 屏幕心跳 QoS0 外，其余 QoS1）
# ---------------------------------------------------------------------------

TOPIC_QOS = {
    Topics.CMD_ORDER: 1,
    Topics.CMD_CANCEL: 1,
    Topics.CMD_QUERY: 1,
    Topics.CMD_MOTION: 0,
    Topics.CMD_DEVICE: 1,
    Topics.CMD_VOICE: 1,
    Topics.CMD_VOICE_CONFIG: 1,
    Topics.CONFIG_UPDATE: 1,
    Topics.TIME_SYNC_RESP: 1,
    Topics.OTA_APP_VER: 1,
    Topics.OTA_CHASSIS_VER: 1,
    Topics.CMD_ACK: 1,
    Topics.TASK_EVENT: 1,
    Topics.STATE_REPORT: 1,
    Topics.RFID_INVENTORY: 1,
    Topics.ALARM_NOTIFY: 1,
    Topics.OTA_STATUS: 1,
    Topics.TIME_SYNC_REQ: 1,
    Topics.VOICE_LIBRARY: 1,
}


# ---------------------------------------------------------------------------
# 目标设备
# ---------------------------------------------------------------------------

class Target(str, Enum):
    COFFEE_MACHINE    = "COFFEE_MACHINE"
    MERCH_CABINET     = "MERCHANDISE_CABINET"
    ICE_CREAM_CABINET = "ICE_CREAM_CABINET"
    DRINK_FRIDGE      = "DRINK_FRIDGE"
    CHASSIS           = "CHASSIS"


# ---------------------------------------------------------------------------
# Action 类型
# ---------------------------------------------------------------------------

class ActionType(str, Enum):
    MAKE   = "MAKE"
    UNLOCK = "UNLOCK"


# ---------------------------------------------------------------------------
# 整车状态（state/report.system_state）
# ---------------------------------------------------------------------------

class SystemState(str, Enum):
    INIT         = "INIT"
    IDLE         = "IDLE"
    ORDERING     = "ORDERING"
    MAKING       = "MAKING"
    REMOTE_DRIVE = "REMOTE_DRIVE"
    OTA          = "OTA"
    FAULT        = "FAULT"
    OFFLINE      = "OFFLINE"   # LWT 断线通知


# ---------------------------------------------------------------------------
# Action 执行状态（task/event.actions[].status）
# ---------------------------------------------------------------------------

class ActionStatus(str, Enum):
    QUEUED      = "QUEUED"
    EXECUTING   = "EXECUTING"
    PRODUCED    = "PRODUCED"
    UNLOCKED    = "UNLOCKED"
    DOOR_CLOSED = "DOOR_CLOSED"
    PICKED_UP   = "PICKED_UP"
    FAILED      = "FAILED"
    CANCELLED   = "CANCELLED"
    EXPIRED     = "EXPIRED"
    UNKNOWN     = "UNKNOWN"


# ---------------------------------------------------------------------------
# ACK 状态（cmd/ack.status）
# ---------------------------------------------------------------------------

class AckStatus(str, Enum):
    RECEIVED  = "RECEIVED"
    EXECUTING = "EXECUTING"
    SUCCESS   = "SUCCESS"
    FAILED    = "FAILED"


# ---------------------------------------------------------------------------
# 查询结果（cmd/ack.query_result）
# ---------------------------------------------------------------------------

class QueryResult(str, Enum):
    FOUND       = "FOUND"
    NOT_FOUND   = "NOT_FOUND"
    UNAVAILABLE = "UNAVAILABLE"


# ---------------------------------------------------------------------------
# 取消结果（cmd/ack.cancel_results[].result）
# ---------------------------------------------------------------------------

class CancelResult(str, Enum):
    CANCELLED         = "CANCELLED"
    ALREADY_CANCELLED = "ALREADY_CANCELLED"
    TOO_LATE          = "TOO_LATE"
    UNKNOWN           = "UNKNOWN"
    TOMBSTONED        = "TOMBSTONED"


# ---------------------------------------------------------------------------
# 设备控制命令（cmd/device.command）
# ---------------------------------------------------------------------------

class DeviceCommand(str, Enum):
    SET_TEMPERATURE = "SET_TEMPERATURE"
    FORCE_UNLOCK    = "FORCE_UNLOCK"
    STOP            = "STOP"
    ENTER_REMOTE    = "ENTER_REMOTE"
    EXIT_REMOTE     = "EXIT_REMOTE"


# 模拟控制命令（cmd/device.command，数值型，车端 sim_alarm_control_node 消费）
# 与 DeviceCommand 字符串枚举并存：现有字符串命令不变，新增数值命令
# 对齐车端 DeviceCommand.msg：5=SIM_ALARM_ON / 6=SIM_ALARM_OFF，开/关靠 command 本身，无 enable 字段
CMD_SIM_ALARM_ON  = 5   # 开启模拟告警（BMS 告警 burst + sim_alarm_enabled）
CMD_SIM_ALARM_OFF = 6   # 关闭模拟告警


# ---------------------------------------------------------------------------
# 取消原因
# ---------------------------------------------------------------------------

class CancelReason(str, Enum):
    CLOUD_CANCEL = "CLOUD_CANCEL"
    USER_CANCEL  = "USER_CANCEL"


# ---------------------------------------------------------------------------
# 错误码字典（v1.3 §4.7）
# ---------------------------------------------------------------------------

ERROR_CODES = {
    # --- 任务类 ---
    "TASK_NOT_FOUND":        "任务不存在",
    "TASK_EXPIRED":          "任务已过期",
    "TASK_ALREADY_CANCELLED":"任务已取消",
    "TASK_TOMBSTONED":       "任务已保存墓碑，拒绝迟到指令",
    "ACTION_TOO_LATE":       "动作已执行，取消过晚",

    # --- 设备类 ---
    "HARDWARE_FAULT":        "硬件故障",
    "SENSOR_ERROR":          "传感器异常",
    "DOOR_STUCK":            "门体卡死",
    "LOW_BATTERY":           "电量不足",
    "BLOCKED":               "运动被阻塞/急停",

    # --- 权限/状态类 ---
    "NOT_IDLE":              "设备非空闲",
    "INVALID_STATE":         "非法状态",
    "DRIVE_UNAUTHORIZED":    "远控权限未通过",

    # --- OTA ---
    "OTA_REJECT":            "OTA 条件不满足（非空闲/电量低）",
    "OTA_DOWNLOAD_FAIL":     "下载失败",
    "OTA_VERIFY_FAIL":       "校验失败",
}
