"""订单异常错误码识别清单（PC 端模拟器用）.

覆盖两类来源（字符串取值统一、互不冲突）：
- cmd/ack 的 ``error_code``（命令级拒绝，同步响应）
- task/event 里 ``OrderAction.error_code`` + ``status``（动作级，异步上报）

另含：
- 动作状态数值枚举（0-9）映射
- CancelResult 数值枚举（0-4）映射

``action.status`` 兼容**数值**与**字符串**两种上报格式（车端可能发 6 或 "FAILED"）。
"""

from __future__ import annotations

from typing import Any, Optional


# ---------------------------------------------------------------------------
# 动作状态数值 -> 枚举名（协议 OrderAction.status，0-9）
# ---------------------------------------------------------------------------

ACTION_STATUS_NUM: dict[int, str] = {
    0: "QUEUED",
    1: "EXECUTING",
    2: "PRODUCED",
    3: "UNLOCKED",
    4: "DOOR_CLOSED",
    5: "PICKED_UP",
    6: "FAILED",
    7: "CANCELLED",
    8: "EXPIRED",
    9: "UNKNOWN",
}

# 枚举名 -> 中文
ACTION_STATUS_CN: dict[str, str] = {
    "QUEUED":      "排队中",
    "EXECUTING":   "执行中",
    "PRODUCED":    "已生产",
    "UNLOCKED":    "已解锁",
    "DOOR_CLOSED": "柜门已关",
    "PICKED_UP":   "已取走",
    "FAILED":      "失败",
    "CANCELLED":   "已取消",
    "EXPIRED":     "已过期",
    "UNKNOWN":     "未知",
}


# ---------------------------------------------------------------------------
# cmd/ack error_code（命令级拒绝）
# ---------------------------------------------------------------------------

ACK_ERROR_CODES: dict[str, dict] = {
    "BUSY":           {"cn": "车端忙，暂不接单（非 IDLE/ORDERING 态）", "retryable": True,  "level": "WARNING",  "level_value": 1},
    "DUPLICATE":      {"cn": "重复命令（幂等，已受理/执行中）",         "retryable": False, "level": "INFO",     "level_value": 0},
    "CANCELLED":      {"cn": "该 task 已取消（已有 cancel 墓碑）",       "retryable": False, "level": "WARNING",  "level_value": 1},
    "EXPIRED":        {"cn": "整单已过期（expire_at_ms 已过）",          "retryable": False, "level": "WARNING",  "level_value": 1},
    "TASK_NOT_FOUND": {"cn": "task_id 不存在",                           "retryable": False, "level": "WARNING",  "level_value": 1},
}


# ---------------------------------------------------------------------------
# CancelResult 数值（cmd/ack.cancel_results[].result）
# ---------------------------------------------------------------------------

CANCEL_RESULT_NUM: dict[int, tuple[str, str]] = {
    0: ("RESULT_UNKNOWN",           "未知 / task_id 不存在"),
    1: ("RESULT_CANCELLED",         "动作未启动，已成功取消"),
    2: ("RESULT_TOO_LATE",          "动作已启动/完成，取消过晚"),
    3: ("RESULT_ALREADY_CANCELLED", "动作已取消过"),
    4: ("RESULT_TOMBSTONED",        "task_id 已有墓碑，拒绝本次取消"),
}

# 动作级特殊错误码：联调模拟故障（非真硬件）
ACTION_ERROR_SIMULATED = "SIMULATED_FAILURE"


# ---------------------------------------------------------------------------
# 解析辅助
# ---------------------------------------------------------------------------

def normalize_action_status(status: Any) -> str:
    """把 action.status（数值或字符串）归一化为大写枚举名."""
    if isinstance(status, bool):
        return "UNKNOWN"
    if isinstance(status, int):
        return ACTION_STATUS_NUM.get(status, "UNKNOWN")
    if isinstance(status, str):
        s = status.strip().upper()
        if s.isdigit():
            return ACTION_STATUS_NUM.get(int(s), "UNKNOWN")
        if s in ACTION_STATUS_CN:
            return s
        return s
    return "UNKNOWN"


def action_status_cn(status: Any) -> str:
    return ACTION_STATUS_CN.get(normalize_action_status(status), str(status))


def describe_action(status: Any, error_code: Any) -> dict:
    """解析单个 action 的 status + error_code.

    返回字段：
        name / cn / summary      语义摘要
        abnormal                 是否需要告警提示
        level / level_value      告警等级（INFO=0/WARNING=1/CRITICAL=2）
        is_simulated             是否为联调模拟故障
        raw_error                原始 error_code 字符串
    """
    name = normalize_action_status(status)
    cn = ACTION_STATUS_CN.get(name, str(status))
    err = error_code if isinstance(error_code, str) else (str(error_code) if error_code is not None else "")
    result: dict = {
        "name": name,
        "cn": cn,
        "abnormal": False,
        "level": "INFO",
        "level_value": 0,
        "is_simulated": False,
        "raw_error": err,
        "summary": cn,
    }
    if name == "FAILED":
        result["abnormal"] = True
        if err == ACTION_ERROR_SIMULATED:
            result["is_simulated"] = True
            result["level"] = "WARNING"
            result["level_value"] = 1
            result["summary"] = "模拟失败（联调注入）"
        elif err == "":
            result["level"] = "CRITICAL"
            result["level_value"] = 2
            result["summary"] = "失败（无错误码）"
        else:
            result["level"] = "CRITICAL"
            result["level_value"] = 2
            result["summary"] = f"真实硬件故障：{err}"
    elif name in ("CANCELLED", "EXPIRED"):
        result["abnormal"] = True
        result["level"] = "WARNING"
        result["level_value"] = 1
        result["summary"] = f"{cn}" + (f"（{err}）" if err else "")
    return result


def describe_ack_error(code: Any) -> dict:
    """解析 cmd/ack error_code.

    返回 {cn, retryable, level, level_value, known, raw}；known=False 表示未登记码。
    """
    if code is None or code == "":
        return {"cn": "", "retryable": False, "level": "INFO", "level_value": 0,
                "known": False, "raw": ""}
    c = code if isinstance(code, str) else str(code)
    info = ACK_ERROR_CODES.get(c)
    if info:
        return {"cn": info["cn"], "retryable": info["retryable"], "level": info["level"],
                "level_value": info["level_value"], "known": True, "raw": c}
    return {"cn": f"未登记错误({c})", "retryable": False, "level": "WARNING",
            "level_value": 1, "known": False, "raw": c}


def cancel_result_cn(value: Any) -> str:
    if isinstance(value, int):
        pair = CANCEL_RESULT_NUM.get(value)
        return pair[1] if pair else str(value)
    if isinstance(value, str):
        up = value.strip().upper()
        for _num, (name, cn) in CANCEL_RESULT_NUM.items():
            if up == name:
                return cn
    return str(value)


def list_ack_error_codes() -> list[dict]:
    """供 UI 展示的 ack 错误码清单（按 retryable/语义排序）."""
    out = []
    for code, info in ACK_ERROR_CODES.items():
        out.append({"code": code, "cn": info["cn"], "retryable": info["retryable"],
                    "level": info["level"], "level_value": info["level_value"]})
    return out
