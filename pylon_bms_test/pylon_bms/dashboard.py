"""PYLON BMS 终端实时监控面板.

不依赖第三方库，仅用 ANSI escape code 在终端渲染固定位置的 Dashboard。
"""

import sys
import time
from dataclasses import dataclass, field
from typing import Optional

from .bms_module import BmsAnalogData, BmsAlarmState

# ANSI escape code
_CLEAR = "\x1b[2J"
_HOME = "\x1b[H"
_RESET = "\x1b[0m"
_BOLD = "\x1b[1m"
_DIM = "\x1b[2m"

# 颜色
_RED = "\x1b[31m"
_GREEN = "\x1b[32m"
_YELLOW = "\x1b[33m"
_BLUE = "\x1b[34m"
_MAGENTA = "\x1b[35m"
_CYAN = "\x1b[36m"
_WHITE = "\x1b[37m"
_GRAY = "\x1b[90m"

# 背景
_BG_RED = "\x1b[41m"
_BG_GREEN = "\x1b[42m"
_BG_YELLOW = "\x1b[43m"


# ============================================================
# 渲染辅助
# ============================================================

def _bar(percent: float, width: int = 20, fill: str = "█", empty: str = "░") -> str:
    """生成一个进度条字符串."""
    pct = max(0.0, min(100.0, percent))
    filled = int(round(pct / 100.0 * width))
    return fill * filled + empty * (width - filled)


def _colored_bar(percent: float, width: int = 20) -> str:
    """带颜色的 SOC 进度条：<20% 红，20-50% 黄，>=50% 绿."""
    pct = max(0.0, min(100.0, percent))
    filled = int(round(pct / 100.0 * width))
    if pct < 20:
        color = _RED
    elif pct < 50:
        color = _YELLOW
    else:
        color = _GREEN
    return f"{color}{'█' * filled}{_DIM}{'░' * (width - filled)}{_RESET}"


def _center(s: str, width: int) -> str:
    if len(s) >= width:
        return s
    pad = width - len(s)
    left = pad // 2
    return " " * left + s + " " * (pad - left)


# ============================================================
# 面板宽度常量
# ============================================================

CARD_WIDTH = 72


# ============================================================
# 渲染单个电池卡片
# ============================================================

def _render_battery_card(
    addr: int,
    analog: Optional[BmsAnalogData],
    alarm: Optional[BmsAlarmState],
    sn: Optional[str] = None,
    error: Optional[str] = None,
    latency_ms: int = 0,
) -> str:
    """渲染一个电池卡片的多行文本（不含尾部换行）."""
    lines: list[str] = []

    # —— 卡片头 ——
    title = f" 电池 #{addr} (0x{addr:02X})"
    if addr == 2:
        title += " 主机"
    if sn:
        title += f"  {sn}"
    header = f"╔═{title}{'═' * (CARD_WIDTH - 4 - len(title))}╗"
    # 用 ANSI 计数修正宽度（ASCII header 不含 ANSI）
    lines.append(header)

    if error:
        # 错误卡片
        body = f"║  {_RED}❌ 通信失败: {error[:CARD_WIDTH - 16]}{_RESET}"
        # 补齐
        plain = f"║  ❌ 通信失败: {error[:CARD_WIDTH - 16]}"
        padding = CARD_WIDTH - len(plain) - 1
        body = body + " " * padding + "║"
        lines.append(body)
        lines.append(f"╚{'═' * (CARD_WIDTH - 2)}╝")
        return "\n".join(lines)

    if analog is None:
        lines.append(f"║  {_DIM}等待数据...{_RESET}" + " " * (CARD_WIDTH - 17) + "║")
        lines.append(f"╚{'═' * (CARD_WIDTH - 2)}╝")
        return "\n".join(lines)

    # —— SOC + SOH 进度条 ——
    soc_pct = analog.soc if analog.soc is not None else 0
    soh_pct = analog.soh if analog.soh is not None else 0
    soc_bar = _colored_bar(soc_pct)
    soh_bar = _colored_bar(soh_pct)
    soc_label = f"{soc_pct:5.1f}%" if analog.soc is not None else "  N/A "
    soh_label = f"{soh_pct:5.1f}%" if analog.soh is not None else "  N/A "

    line1 = f"║ SOC  {soc_bar} {soc_label}   SOH  {soh_bar} {soh_label}"
    plain_len_1 = len("║ SOC  ") + 20 + len(" ") + 6 + len("   SOH  ") + 20 + len(" ") + 6
    line1_pad = max(0, CARD_WIDTH - plain_len_1 - 1)
    lines.append(line1 + " " * line1_pad + "║")

    # —— 电压 / 电流 / 功率 / 容量 ——
    v = f"{analog.module_voltage:.2f}V" if analog.module_voltage is not None else "N/A"
    i_val = analog.module_current
    if i_val is None:
        i_str = "N/A"
        dir_str = ""
    elif i_val > 0:
        i_str = f"+{i_val:.2f}A"
        dir_str = f"{_GREEN}充电{_RESET}"
    elif i_val < 0:
        i_str = f"{i_val:.2f}A"
        dir_str = f"{_BLUE}放电{_RESET}"
    else:
        i_str = "0.00A"
        dir_str = f"{_GRAY}待机{_RESET}"

    p = f"{analog.power_w:+.1f}W" if analog.power_w is not None else "N/A"
    ah = f"{analog.remaining_capacity}Ah / {analog.total_capacity}Ah" if analog.remaining_capacity is not None else "N/A"
    cyc = analog.cycle_count if analog.cycle_count is not None else "N/A"

    line2 = (
        f"║ 电压 {v:>7}   电流 {i_str:>8} {dir_str}   功率 {p:>8}   循环 {cyc}"
    )
    # 粗略对齐（实际因 ANSI 长度不定，我们只保证右端闭合）
    plain_2 = f"║ 电压 {'':>7}   电流 {'':>8}    功率 {'':>8}   循环 {'':>5}"
    pad2 = max(0, CARD_WIDTH - len(plain_2) - 1)
    lines.append(line2 + " " * pad2 + "║")

    line3 = f"║ 容量 {ah:>15}    延迟 {latency_ms}ms"
    plain_3 = f"║ 容量 {'':>15}    延迟 {latency_ms}ms"
    pad3 = max(0, CARD_WIDTH - len(plain_3) - 1)
    lines.append(line3 + " " * pad3 + "║")

    # —— 温度 ——
    if analog.temperatures:
        ts = analog.temperatures
        t_min = min(ts)
        t_max = max(ts)
        t_avg = sum(ts) / len(ts)
        # 温度条：绿<40°C, 黄 40-55°C, 红>55°C
        def _temp_color(t: float) -> str:
            if t > 55:
                return _RED
            if t > 40:
                return _YELLOW
            return _GREEN

        temp_str = "  ".join(
            f"{_temp_color(t)}{t:>3.0f}°C{_RESET}" for t in ts
        )
        line4 = f"║ 温度 ({len(ts)}点)  最高{_temp_color(t_max)}{t_max:.0f}°C{_RESET}  平均{t_avg:.0f}°C  最低{_temp_color(t_min)}{t_min:.0f}°C{_RESET}"
        plain_4 = f"║ 温度 ({len(ts)}点)  最高{t_max:.0f}°C  平均{t_avg:.0f}°C  最低{t_min:.0f}°C"
        pad4 = max(0, CARD_WIDTH - len(plain_4) - 1)
        lines.append(line4 + " " * pad4 + "║")
        # 单体温度点
        # 如果点数 <= 5，每行 5 个；否则每行 10 个
        chunk = 10 if len(ts) > 5 else len(ts)
        for row_start in range(0, len(ts), chunk):
            row = ts[row_start : row_start + chunk]
            plain_row = "  ".join(f"{t:>3.0f}°C" for t in row)
            line5 = f"║           [{row_start + 1:02d}-{row_start + len(row):02d}]  {temp_str[row_start*6:(row_start+len(row))*6]}"
            # 简化：直接打印格式化版本
            fmt_row = "  ".join(
                f"{_temp_color(t)}{t:>3.0f}°C{_RESET}" for t in row
            )
            plain_row_len = len("║           [01-05]  ") + len(plain_row)
            pad5 = max(0, CARD_WIDTH - plain_row_len - 1)
            lines.append(f"║           [{row_start + 1:02d}-{row_start + len(row):02d}]  {fmt_row}" + " " * pad5 + "║")

    # —— 单体电压 ——
    if analog.cell_voltages:
        cvs = analog.cell_voltages
        cv_min = min(cvs)
        cv_max = max(cvs)
        imb_mv = analog.cell_imbalance_mv or 0
        # 电压着色：3.0 红, 3.1-3.4 绿, 3.6+ 红
        def _cv_color(v: float) -> str:
            if v <= 3.000 or v >= 3.600:
                return _RED
            if v <= 3.100 or v >= 3.500:
                return _YELLOW
            return _GREEN

        line6 = f"║ 单体 ({len(cvs)}串)  最高{_cv_color(cv_max)}{cv_max:.3f}V{_RESET}  最低{_cv_color(cv_min)}{cv_min:.3f}V{_RESET}  压差 {imb_mv:.0f}mV"
        plain_6 = f"║ 单体 ({len(cvs)}串)  最高{cv_max:.3f}V  最低{cv_min:.3f}V  压差 {imb_mv:.0f}mV"
        pad6 = max(0, CARD_WIDTH - len(plain_6) - 1)
        lines.append(line6 + " " * pad6 + "║")

        # 每行 8 个单体电压
        for row_start in range(0, len(cvs), 8):
            row = cvs[row_start : row_start + 8]
            parts = []
            plain_parts = []
            for v in row:
                parts.append(f"{_cv_color(v)}{v:.3f}{_RESET}")
                plain_parts.append(f"{v:.3f}")
            fmt = "  ".join(parts)
            plain = "  ".join(plain_parts)
            plain_line = f"║           [{row_start + 1:>2}-{row_start + len(row):>2}]  {plain}"
            fmt_line = f"║           [{row_start + 1:>2}-{row_start + len(row):>2}]  {fmt}"
            pad = max(0, CARD_WIDTH - len(plain_line) - 1)
            lines.append(fmt_line + " " * pad + "║")

    # —— 告警状态 ——
    if alarm is not None and alarm.has_alarm:
        alarm_text = "  ".join(f"{_RED}⚠{_RESET}{a}" for a in alarm.alarm_list[:4])
        line_a = f"║ {_RED}{_BOLD}⚠ 告警 ⚠{_RESET}  {alarm_text}"
        plain_a = f"║ ⚠ 告警 ⚠  " + "  ".join(alarm.alarm_list[:4])
        pad_a = max(0, CARD_WIDTH - len(plain_a) - 1)
        lines.append(line_a + " " * pad_a + "║")
        if len(alarm.alarm_list) > 4:
            more = alarm.alarm_list[4:]
            line_a2 = f"║            +{len(more)} 项: {' '.join(more[:3])}"
            plain_a2 = line_a2
            pad_a2 = max(0, CARD_WIDTH - len(plain_a2) - 1)
            lines.append(line_a2 + " " * pad_a2 + "║")
    else:
        green_ok = f"{_GREEN}✔{_RESET} 无告警"
        line_a = f"║ {green_ok}  State1=0x{alarm.state1:04X} State2=0x{alarm.state2:04X} State3=0x{alarm.state3:04X}"
        plain_a = f"║ ✔ 无告警  State1=0x{alarm.state1:04X} State2=0x{alarm.state2:04X} State3=0x{alarm.state3:04X}"
        pad_a = max(0, CARD_WIDTH - len(plain_a) - 1)
        lines.append(line_a + " " * pad_a + "║")

    # —— 卡片底 ——
    lines.append(f"╚{'═' * (CARD_WIDTH - 2)}╝")

    return "\n".join(lines)


# ============================================================
# 渲染整个 Dashboard
# ============================================================

@dataclass
class BatterySnapshot:
    addr: int
    analog: Optional[BmsAnalogData] = None
    alarm: Optional[BmsAlarmState] = None
    sn: Optional[str] = None
    last_error: Optional[str] = None
    latency_ms: int = 0
    last_ok_ts: float = 0.0


def render_dashboard(
    snapshots: list[BatterySnapshot],
    port: str,
    baudrate: int,
    interval: float,
    scan_attempts: int = 0,
    errors_total: int = 0,
    started_at: float = 0.0,
) -> str:
    """渲染完整的 Dashboard 字符串（不负责清屏）."""
    now = time.strftime("%Y-%m-%d %H:%M:%S")
    elapsed = int(time.time() - started_at) if started_at else 0
    err_rate = (errors_total / max(1, scan_attempts * len(snapshots))) * 100

    # 顶部标题栏
    online = [s for s in snapshots if s.analog is not None or s.last_ok_ts > 0]
    header_line = (
        f"╔═ PYLON BMS 实时监控 {'═' * (CARD_WIDTH - 18)}╗\n"
        f"║  时间 {now}   运行 {elapsed}s   端口 {port}  @ {baudrate}\n"
        f"║  电池在线 {len(online)}/{len(snapshots)}   轮询间隔 {interval}s   错误率 {err_rate:.1f}%\n"
        f"╚{'═' * (CARD_WIDTH - 2)}╝"
    )

    cards = []
    for snap in snapshots:
        cards.append(
            _render_battery_card(
                addr=snap.addr,
                analog=snap.analog,
                alarm=snap.alarm,
                sn=snap.sn,
                error=snap.last_error,
                latency_ms=snap.latency_ms,
            )
        )

    footer = (
        f"\n{_DIM}  Ctrl+C 退出 · q 退出 · r 重新扫描 · 方向键上/下切换重点电池{_RESET}\n"
    )

    return header_line + "\n\n" + "\n\n".join(cards) + footer
