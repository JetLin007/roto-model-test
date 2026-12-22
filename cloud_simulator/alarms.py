"""告警码表与模拟告警构造（协议 v1.3 alarm/notify）.

车端 alarm/notify 上行 JSON 的 ``code`` 字段按下表区分语义。
PC 端模拟器收到时按 code 解析展示；也可主动注入模拟告警验证链路。

码表按 code 数值范围分三类：
  * 1xxx — BMS 电池类（driver_rs485_dev）
  * 2xxx — 底盘/传感器类
  * 9xxx — 模拟自检/周期告警（联调专用，真实硬件不会发，PC 端可标记为模拟）

level 严重度：INFO(0) / WARNING(1) / CRITICAL(2)。
状态码：ACTIVE=0（新触发）、CLEARED=1（已恢复）。
"""

from __future__ import annotations

import time
import uuid
from typing import Optional

# ---------------------------------------------------------------------------
# alarm.status 状态码
# ---------------------------------------------------------------------------
ALARM_STATUS_ACTIVE = 0     # 新触发
ALARM_STATUS_CLEARED = 1    # 已恢复

ALARM_STATUS_NAME = {0: "ACTIVE", 1: "CLEARED"}

# ---------------------------------------------------------------------------
# 告警码表：code -> {category, semantic, level, level_value, module_id, trigger, protection}
#   category: BMS / CHASSIS / SIM（SIM 为联调模拟，真实硬件不会发）
# ---------------------------------------------------------------------------
ALARM_CODES: dict[str, dict] = {
    # --- 1xxx — BMS 电池类（旧数字码，向后兼容保留） ---
    "1001": {"category": "BMS", "semantic": "低电量提醒（非保护）", "level": "WARNING",  "level_value": 1,
             "module_id": "driver_rs485_dev", "trigger": "SOC ∈ [5%, 20%)",        "protection": False},
    "1002": {"category": "BMS", "semantic": "过温保护",             "level": "CRITICAL", "level_value": 2,
             "module_id": "driver_rs485_dev", "trigger": "temperature > 60°C",      "protection": True},
    "1003": {"category": "BMS", "semantic": "低压保护",             "level": "CRITICAL", "level_value": 2,
             "module_id": "driver_rs485_dev", "trigger": "voltage < 42.0V",        "protection": True},
    "1004": {"category": "BMS", "semantic": "过充/过压保护",        "level": "CRITICAL", "level_value": 2,
             "module_id": "driver_rs485_dev", "trigger": "voltage > 52.0V",        "protection": True},
    "1005": {"category": "BMS", "semantic": "过放保护",             "level": "CRITICAL", "level_value": 2,
             "module_id": "driver_rs485_dev", "trigger": "SOC < 5%",               "protection": True},
    "1006": {"category": "BMS", "semantic": "过流保护",             "level": "CRITICAL", "level_value": 2,
             "module_id": "driver_rs485_dev", "trigger": "|current| ∈ [30A, 100A)", "protection": True},
    "1007": {"category": "BMS", "semantic": "短路保护",             "level": "CRITICAL", "level_value": 2,
             "module_id": "driver_rs485_dev", "trigger": "|current| ≥ 100A",        "protection": True},
    # --- BMS 字符串码（RK 车端升级后使用，旧硬件仍发数字） ---
    "BMS_VOLT_CELL_UVP": {"category": "BMS", "semantic": "单体电芯欠压保护", "level": "CRITICAL", "level_value": 2,
             "module_id": "driver_rs485_dev", "trigger": "单体 cell voltage < 保护阈值", "protection": True},
    "BMS_VOLT_CELL_OVP": {"category": "BMS", "semantic": "单体电芯过压保护", "level": "CRITICAL", "level_value": 2,
             "module_id": "driver_rs485_dev", "trigger": "单体 cell voltage > 保护阈值", "protection": True},
    "BMS_SYS_CHARGE_FET_FAULT": {"category": "BMS", "semantic": "充电 MOS 管故障", "level": "CRITICAL", "level_value": 2,
             "module_id": "driver_rs485_dev", "trigger": "charge FET / MOS fault", "protection": True},
    "BMS_SYS_DISCHG_FET_FAULT": {"category": "BMS", "semantic": "放电 MOS 管故障", "level": "CRITICAL", "level_value": 2,
             "module_id": "driver_rs485_dev", "trigger": "discharge FET / MOS fault", "protection": True},
    "BMS_SYS_LED_ALARM": {"category": "BMS", "semantic": "BMS 指示灯告警（需硬件联调确认具体语义）", "level": "INFO", "level_value": 0,
             "module_id": "driver_rs485_dev", "trigger": "LED indicator alarm", "protection": False},
    "BMS_SYS_LOW_SOC": {"category": "BMS", "semantic": "低电量告警（SOC 低于工作阈值）", "level": "WARNING", "level_value": 1,
             "module_id": "driver_rs485_dev", "trigger": "SOC≤10% ACTIVE / SOC≥12% CLEARED（迟滞 2%）", "protection": False},
    # --- 2xxx — 底盘/传感器类 ---
    "2001": {"category": "CHASSIS", "semantic": "超声波障碍物告警", "level": "WARNING",  "level_value": 1,
             "module_id": "driver_ultrasonic_dev", "trigger": "超声波检测到障碍物", "protection": False},
    "2002": {"category": "CHASSIS", "semantic": "摄像头信号丢失",   "level": "WARNING",  "level_value": 1,
             "module_id": "driver_camera_dev",     "trigger": "摄像头无视频流",     "protection": False},
    "2003": {"category": "CHASSIS", "semantic": "底盘驱动失连",     "level": "CRITICAL", "level_value": 2,
             "module_id": "driver_chassis_rs485_dev", "trigger": "chassis_online=false", "protection": True},
    # --- 9xxx — 模拟自检/周期告警（联调专用，真实硬件不发） ---
    "9001": {"category": "SIM", "semantic": "低库存提醒：COLA-330 库存不足，建议补货", "level": "INFO", "level_value": 0,
             "module_id": "MERCH-01", "trigger": "周期自检：库存低于阈值", "protection": False},
    "9002": {"category": "SIM", "semantic": "定期自检完成：全车外设在线，状态正常",   "level": "INFO", "level_value": 0,
             "module_id": "cart",     "trigger": "周期自检完成",         "protection": False},
    "9003": {"category": "SIM", "semantic": "模拟告警：语音模块-02 通信中断（联调模拟）", "level": "WARNING", "level_value": 1,
             "module_id": "VOICE-02", "trigger": "联调模拟注入",         "protection": False},
    "9004": {"category": "SIM", "semantic": "补货建议：咖啡豆余量偏低", "level": "INFO", "level_value": 0,
             "module_id": "COFFEE-01", "trigger": "周期自检：原料余量偏低", "protection": False},
}

# 向后兼容别名（旧代码可能引用 BMS_ALARM_CODES）
BMS_ALARM_CODES = ALARM_CODES


def get_alarm_def(code) -> Optional[dict]:
    """按 code 查告警定义（code 可为 int/str）."""
    return ALARM_CODES.get(str(code))


def list_alarm_codes() -> list[dict]:
    """供 UI 下拉展示：按 code 排序（数字码升序，字符串码按字典序接在后面）."""
    def _sort_key(c):
        try:
            return (0, int(c), "")   # 数字码优先
        except ValueError:
            return (1, 0, c)          # 字符串码其次
    out = []
    for code in sorted(ALARM_CODES, key=_sort_key):
        d = ALARM_CODES[code]
        out.append({"code": code, **d})
    return out


def make_alarm(
    code,
    status: int = ALARM_STATUS_ACTIVE,
    cart_id: str = "cart-0000001",
    module_id: Optional[str] = None,
    message: Optional[str] = None,
) -> dict:
    """构造一条 alarm/notify 模拟 payload（对齐车端真实格式）.

    字段：msg_id / timestamp / alarm_id / code / level / status / module_id / message
    """
    info = get_alarm_def(code)
    ts = int(time.time() * 1000)
    code_s = str(code)
    mid = module_id or (info["module_id"] if info else "driver_rs485_dev")
    sem = info["semantic"] if info else f"未知告警({code_s})"
    lvl = info["level"] if info else "WARNING"
    if message is None:
        tag = "触发" if status == ALARM_STATUS_ACTIVE else "恢复"
        message = f"[模拟] {sem} {tag}"
    return {
        "msg_id": f"{cart_id}-alarm-{ts}-{uuid.uuid4().hex[:6]}",
        "timestamp": ts,
        "alarm_id": f"{code_s}_{ts}",
        "code": code_s,
        "level": lvl,
        "status": status,
        "module_id": mid,
        "message": message,
    }


def _normalize_status(st) -> Optional[int]:
    """把车端上报的 status 归一化为 int（ACTIVE=0 / CLEARED=1）.

    兼容 int / 数字字符串 / 语义字符串（"ACTIVE"/"CLEARED"/"RECOVERED"...）。
    无法识别时返回 None（上层按未知状态处理，不参与恢复匹配）。
    """
    if isinstance(st, bool):
        return None
    if isinstance(st, int):
        return st
    if isinstance(st, str):
        s = st.strip().upper()
        if s in ("0", "ACTIVE", "TRIGGER", "TRIGGERED", "NEW", "FIRE", "ALARM"):
            return ALARM_STATUS_ACTIVE
        if s in ("1", "CLEARED", "CLEAR", "RECOVER", "RECOVERED", "RESOLVED", "OK", "NORMAL"):
            return ALARM_STATUS_CLEARED
        try:
            return int(s)
        except ValueError:
            return None
    return None


def enrich_alarm(payload: dict) -> dict:
    """给收到的告警 payload 补全展示字段（不破坏原字段）.

    补 semantic / level_value / protection / status_name；
    若 code 不在码表，semantic 标注"未登记"。
    """
    enriched = dict(payload)
    code = str(payload.get("code", ""))
    info = get_alarm_def(code)
    if info:
        enriched.setdefault("semantic", info["semantic"])
        enriched.setdefault("level_value", info["level_value"])
        enriched.setdefault("protection", info["protection"])
        enriched.setdefault("module_id", info["module_id"])
        enriched.setdefault("trigger", info["trigger"])
        enriched.setdefault("category", info.get("category"))
        enriched.setdefault("simulated", info.get("category") == "SIM")
    else:
        enriched.setdefault("semantic", f"未登记告警({code})")
        enriched.setdefault("protection", None)
    st_raw = payload.get("status")
    st_norm = _normalize_status(st_raw)
    if st_norm is not None:
        enriched["status"] = st_norm              # 归一化为 int，便于上层 == 比较与恢复匹配
        enriched["status_name"] = ALARM_STATUS_NAME.get(st_norm, str(st_norm))
    elif isinstance(st_raw, str):
        enriched.setdefault("status_name", st_raw)
    return enriched
