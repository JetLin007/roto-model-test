"""PYLON 派能 BMS 485 协议 — 业务封装层.

协议规范: PYLON BMS 通讯协议 V1.0.10 (YD/T 1363.3-2014).
    SOI=0x3E, VER=0x22, ADR=1~254, CID1=0x4A, EOI=0x0D
    通信: RS485 9600bps (可调 1.2~38.4k), 8N1

0x42 定点数遥测响应 DATAINFO 布局 (DATAFLAG + DATAI):
    偏移  字段              类型       倍率
    0     DATAFLAG          uint8
    1     SOC               uint16 BE   /100     (%)
    3     总电压            uint16 BE   /100     (V)
    5     电池数量 m         uint8
    6     单体电压 1~m       int16 BE ×m  /1000   (V)
    6+2m  环境温度          int16 BE   /10      (°C)
    +2    电池组温度        int16 BE   /10
    +4    PCBA温度(MOS)     int16 BE   /10
    +6    电池温度数量 n    uint8
    +7..  电池温度 1~n      int16 BE ×n  /10
    +7+2n  电流            int16 BE   /100     (A, 充电正)
    +2    内阻             uint16 BE
    +4    SOH              uint16 BE   ×1       (%)
    +6    用户数量 p         uint8
    +7..  用户字节           ×p×2
    +7+2p  满充容量         uint16 BE   /100     (AH)
    +2    剩余容量          uint16 BE   /100     (AH)
    +4    循环次数          uint16 BE   ×1
    +6..+37  各种 bitfield 状态 (电压/电流/温度/报警/FET/保护/均衡)
"""

import struct
import time
from dataclasses import dataclass, field
from typing import Optional

from .pylon_client import PylonClient


# ============================================================
# 数据类
# ============================================================

@dataclass
class BmsAnalogData:
    """电池模块模拟量数据快照（来自 CID2=0x42 定点数响应）."""

    # 头部
    dataflag: int = 0          # DATAFLAG 1字节 (bit0=告警变化, bit4=开关变化)
    cell_count: int = 0        # 单体电池数量 m（协议 byte@5）
    temp_probe_count: int = 0  # 电池温度数量 n（协议 byte@6+2m+6）

    # 模块级模拟量（协议固定位置）
    module_voltage: Optional[float] = None          # 总电压 V (uint16 BE /100)
    module_current: Optional[float] = None          # 电流 A (int16 BE /100, 正=充电)
    soc: Optional[float] = None                     # SOC % (uint16 BE /100)
    soh: Optional[int] = None                       # SOH % (uint16 BE ×1)
    full_charge_capacity_ah: Optional[float] = None  # 满充容量 AH (uint16 BE /100)
    remaining_capacity_ah: Optional[float] = None    # 剩余容量 AH (uint16 BE /100)
    cycle_count: Optional[int] = None               # 循环次数 (uint16 BE)
    internal_resistance: Optional[int] = None        # 内阻 (uint16 BE)
    env_temp: Optional[float] = None                 # 环境温度 °C (int16 BE /10)
    pack_temp: Optional[float] = None               # 电池组温度 °C
    pcba_temp: Optional[float] = None               # PCBA/MOS 温度 °C

    # 单体数组
    cell_voltages: list[float] = field(default_factory=list)  # 每个 int16 BE /1000 → V
    cell_temperatures: list[float] = field(default_factory=list)  # 每个 int16 BE /10 → °C

    # bitfield 状态（可选解析）
    voltage_state: int = 0   # uint16 BE
    current_state: int = 0
    temperature_state: int = 0
    alarm_state: int = 0
    fet_state: int = 0
    state_machine: int = 0   # uint8

    # 辅助
    read_time: float = field(default_factory=time.time)

    @property
    def command(self) -> int:
        """兼容旧字段名 — 用 DATAFLAG 代替."""
        return self.dataflag

    @property
    def temp_count(self) -> int:
        """兼容旧字段名."""
        return self.temp_probe_count

    @property
    def remaining_capacity(self) -> Optional[float]:
        """兼容旧字段名（int → 改成 float）."""
        return self.remaining_capacity_ah

    @property
    def total_capacity(self) -> Optional[float]:
        """兼容旧字段名（int → 改成 float）."""
        return self.full_charge_capacity_ah

    @property
    def power_w(self) -> Optional[float]:
        """充放电功率估算：电压 × 电流（正=充电/负=放电）."""
        if self.module_voltage is None or self.module_current is None:
            return None
        return round(self.module_voltage * self.module_current, 1)

    @property
    def run_state(self) -> int:
        """兼容旧字段名 — 返回状态机."""
        return self.state_machine

    @property
    def charge_power_w(self) -> float:
        return max(self.power_w or 0.0, 0.0)

    @property
    def discharge_power_w(self) -> float:
        return abs(min(self.power_w or 0.0, 0.0))

    @property
    def max_cell_voltage(self) -> Optional[float]:
        return max(self.cell_voltages) if self.cell_voltages else None

    @property
    def min_cell_voltage(self) -> Optional[float]:
        return min(self.cell_voltages) if self.cell_voltages else None

    @property
    def cell_imbalance_mv(self) -> Optional[float]:
        mx, mn = self.max_cell_voltage, self.min_cell_voltage
        if mx is None or mn is None:
            return None
        return round((mx - mn) * 1000.0, 1)

    @property
    def max_temperature(self) -> Optional[float]:
        all_t = [t for t in [self.env_temp, self.pack_temp, self.pcba_temp] if t is not None]
        all_t.extend(self.cell_temperatures)
        return max(all_t) if all_t else None

    @property
    def min_temperature(self) -> Optional[float]:
        all_t = [t for t in [self.env_temp, self.pack_temp, self.pcba_temp] if t is not None]
        all_t.extend(self.cell_temperatures)
        return min(all_t) if all_t else None

    @property
    def temperatures(self) -> list[float]:
        """兼容旧字段名：返回所有电池温度探头的值."""
        return self.cell_temperatures

    @property
    def is_charging(self) -> Optional[bool]:
        if self.module_current is None:
            return None
        return self.module_current > 0

    @property
    def is_discharging(self) -> Optional[bool]:
        if self.module_current is None:
            return None
        return self.module_current < 0

    def _decode_current_state(self) -> dict:
        """解析电流状态 bitfield."""
        s = self.current_state
        return {
            "charging": bool(s & 0x01),
            "discharging": bool(s & 0x02),
            "charge_overcurrent_prot": bool(s & 0x04),
            "short_circuit_prot": bool(s & 0x08),
            "discharge_overcurrent1_prot": bool(s & 0x10),
            "discharge_overcurrent2_prot": bool(s & 0x20),
            "charge_current_alarm": bool(s & 0x40),
            "discharge_current_alarm": bool(s & 0x80),
            "current_multiplier": 10 if (s & 0x400) else 100,
            "battery_state": (s >> 12) & 0x0F,  # 0=放电/1=充电/2=负载在位/3=充电在位/4=空载
        }

    def _decode_voltage_state(self) -> dict:
        s = self.voltage_state
        return {
            "cell_overvoltage_prot": bool(s & 0x01),
            "cell_undervoltage_prot": bool(s & 0x02),
            "pack_overvoltage_prot": bool(s & 0x04),
            "pack_undervoltage_prot": bool(s & 0x08),
            "cell_overvoltage_alarm": bool(s & 0x10),
            "cell_undervoltage_alarm": bool(s & 0x20),
            "pack_overvoltage_alarm": bool(s & 0x40),
            "pack_undervoltage_alarm": bool(s & 0x80),
            "imbalance_alarm": bool(s & 0x100),
            "temp_diff_alarm": bool(s & 0x800),
            "cell_failure": bool(s & 0x1000),
            "fuse_blown": bool(s & 0x2000),
        }

    def _decode_alarm_state(self) -> list[str]:
        """报警状态 bitfield 解析."""
        s = self.alarm_state
        alarms = []
        mapping = [
            (0x02, "充电FET损坏"),
            (0x04, "外部SD卡失效"),
            (0x08, "SPI通信失效"),
            (0x10, "EEPROM失效"),
            (0x20, "LED报警"),
            (0x40, "Buzzer报警"),
            (0x80, "低电量报警"),
            (0x100, "MOS高温保护"),
            (0x200, "加热膜故障"),
            (0x400, "限流板故障"),
            (0x800, "采样故障"),
            (0x1000, "电芯故障"),
            (0x2000, "NTC故障"),
            (0x4000, "充电MOS故障"),
            (0x8000, "放电MOS故障"),
        ]
        for bit, desc in mapping:
            if s & bit:
                alarms.append(desc)
        return alarms

    def _decode_state_machine(self) -> list[str]:
        m = self.state_machine
        states = {
            0x01: "初始化",
            0x02: "自检",
            0x04: "就绪",
            0x08: "放电",
            0x10: "充电",
            0x20: "故障",
            0x40: "下电",
            0x80: "工装模式",
        }
        return [name for bit, name in states.items() if m & bit]

    def to_dict(self) -> dict:
        cur = self._decode_current_state()
        vol = self._decode_voltage_state()
        alarms = self._decode_alarm_state()
        return {
            "dataflag": f"0x{self.dataflag:02X}",
            "cell_count": self.cell_count,
            "temp_probe_count": self.temp_probe_count,
            "module_voltage": self.module_voltage,
            "module_current": self.module_current,
            "current_direction": (
                "充电" if self.is_charging else ("放电" if self.is_discharging else "待机")
            ) if self.module_current is not None else None,
            "soc": self.soc,
            "soh": self.soh,
            "full_charge_capacity_ah": self.full_charge_capacity_ah,
            "remaining_capacity_ah": self.remaining_capacity_ah,
            "cycle_count": self.cycle_count,
            "power_w": self.power_w,
            "internal_resistance": self.internal_resistance,
            "env_temp": self.env_temp,
            "pack_temp": self.pack_temp,
            "pcba_temp": self.pcba_temp,
            "cell_voltages": self.cell_voltages,
            "cell_temperatures": self.cell_temperatures,
            "max_cell_voltage": self.max_cell_voltage,
            "min_cell_voltage": self.min_cell_voltage,
            "cell_imbalance_mv": self.cell_imbalance_mv,
            "max_temperature": self.max_temperature,
            "min_temperature": self.min_temperature,
            "alarm_list": alarms,
            "current_state_decoded": cur,
            "voltage_state_decoded": vol,
            "state_machine": self._decode_state_machine(),
            "read_time": self.read_time,
        }


# ============================================================
# 解析函数 —— 严格按协议固定 offset
# ============================================================

def dump_info_raw(info_raw: bytes, *, context: str = "") -> None:
    """诊断用：把 INFO 原始字节按协议 offset 表格打印出来。"""
    print(f"\n🔍 INFO RAW DUMP (len={len(info_raw)}) {context}")
    print("─" * 72)
    for i in range(0, len(info_raw), 16):
        chunk = info_raw[i:i + 16]
        hex_part = " ".join(f"{b:02X}" for b in chunk)
        asc_part = "".join(chr(b) if 32 <= b < 127 else "." for b in chunk)
        print(f"  {i:4d}: {hex_part:<48s} {asc_part}")
    print("─" * 72)
    # 按协议 offset 尝试解释头部
    if len(info_raw) >= 6:
        flag = info_raw[0]
        soc_h = info_raw[1:3]
        volt_h = info_raw[3:5]
        m = info_raw[5]
        print(f"  @0 DATAFLAG = 0x{flag:02X}")
        print(f"  @1 SOC      raw=0x{soc_h.hex()} = {int.from_bytes(soc_h, 'big')} → "
              f"假设 /100 = {int.from_bytes(soc_h, 'big') / 100}%")
        print(f"  @3 总电压   raw=0x{volt_h.hex()} = {int.from_bytes(volt_h, 'big')} → "
              f"假设 /100 = {int.from_bytes(volt_h, 'big') / 100}V")
        print(f"  @5 m        = {m}")
        # 单体数组前几个
        for i in range(min(4, m)):
            off = 6 + i * 2
            if off + 2 <= len(info_raw):
                v = struct.unpack_from(">h", info_raw, off)[0]
                print(f"  @{off:3d} cell[{i}] = {v} /1000 = {v / 1000:.3f} V")
    print()


def parse_analog_info(info_raw: bytes, *, debug: bool = False) -> BmsAnalogData:
    """解析 CID2=0x42 定点数遥测响应 DATAINFO.

    协议定义的固定布局 (DATAFLAG + DATAI):
        0   DATAFLAG      uint8
        1   SOC           uint16 BE /100  (%)
        3   总电压        uint16 BE /100  (V)
        5   电池数量 m     uint8
        6   单体电压 1~m   int16 BE ×m /1000  (V)
        ...

    Args:
        info_raw: INFO 原始二进制（已 HEX 解码）。

    Returns:
        BmsAnalogData。
    """
    data = BmsAnalogData()

    if len(info_raw) < 7:
        return data

    # ---- 0. DATAFLAG ----
    data.dataflag = info_raw[0]

    # ---- 自动检测 header_extra (0=协议文档 / 1=真实固件) ----
    # PYLON US3000 在 DATAFLAG 后多 1 字节 (COMMAND GROUP 回显)
    def _score(hx: int) -> int:
        soc = struct.unpack_from(">H", info_raw, 1 + hx)[0]
        volt = struct.unpack_from(">H", info_raw, 3 + hx)[0]
        m = info_raw[5 + hx]
        score = 0
        if 0 < soc < 10000:      # SOC 0~100% 合理
            score += 10
        else:
            score -= 5
        if 2000 < volt < 15000:  # 总电压 20~150V 合理
            score += 10
        else:
            score -= 5
        if 1 <= m <= 64:         # 1~64 串
            score += 10
        else:
            score -= 10
        # 长度匹配
        if len(info_raw) >= 5 + hx + m * 2 + 20:
            score += 5
        return score

    hx = 1 if _score(1) >= _score(0) else 0
    if debug:
        print(f"  auto header_extra={hx} (0={_score(0)}, 1={_score(1)})")

    # ---- 1. SOC ----
    data.soc = struct.unpack_from(">H", info_raw, 1 + hx)[0] * 0.01
    # ---- 2. 总电压 ----
    data.module_voltage = struct.unpack_from(">H", info_raw, 3 + hx)[0] * 0.01
    # ---- 3. m ----
    m = info_raw[5 + hx]
    data.cell_count = m
    # ---- 4. 单体 ----
    cell_start = 6 + hx
    for i in range(m):
        off = cell_start + i * 2
        if off + 2 > len(info_raw):
            break
        data.cell_voltages.append(
            struct.unpack_from(">h", info_raw, off)[0] * 0.001
        )
    # ---- 5. 温度区 ----
    temp_base = cell_start + m * 2

    # 环境温度 (int16 BE /10)
    if temp_base + 2 <= len(info_raw):
        data.env_temp = struct.unpack_from(">h", info_raw, temp_base)[0] * 0.1
    # 电池组温度
    if temp_base + 4 <= len(info_raw):
        data.pack_temp = struct.unpack_from(">h", info_raw, temp_base + 2)[0] * 0.1
    # PCBA 温度
    if temp_base + 6 <= len(info_raw):
        data.pcba_temp = struct.unpack_from(">h", info_raw, temp_base + 4)[0] * 0.1

    # 电池温度数量 n (uint8)
    n_off = temp_base + 6
    n = 0
    if n_off < len(info_raw):
        n = info_raw[n_off]
    data.temp_probe_count = n

    # 电池温度数组 (int16 BE /10)
    for i in range(n):
        off = n_off + 1 + i * 2
        if off + 2 > len(info_raw):
            break
        data.cell_temperatures.append(
            struct.unpack_from(">h", info_raw, off)[0] * 0.1
        )

    # ---- 6. 模拟量区 ----
    analog_base = n_off + 1 + n * 2

    # 电流 (int16 BE /100, 充电正)
    if analog_base + 2 <= len(info_raw):
        data.module_current = struct.unpack_from(">h", info_raw, analog_base)[0] * 0.01

    # 内阻 (uint16 BE)
    if analog_base + 4 <= len(info_raw):
        data.internal_resistance = struct.unpack_from(">H", info_raw, analog_base + 2)[0]

    # SOH (uint16 BE ×1)
    if analog_base + 6 <= len(info_raw):
        data.soh = struct.unpack_from(">H", info_raw, analog_base + 4)[0]

    # 用户数量 p (uint8)
    p_off = analog_base + 6
    p = 0
    if p_off < len(info_raw):
        p = info_raw[p_off]

    # 满充容量 (uint16 BE /100 AH)
    cap_base = p_off + 1 + p * 2
    if cap_base + 2 <= len(info_raw):
        data.full_charge_capacity_ah = struct.unpack_from(">H", info_raw, cap_base)[0] * 0.01

    # 剩余容量 (uint16 BE /100 AH)
    if cap_base + 4 <= len(info_raw):
        data.remaining_capacity_ah = struct.unpack_from(">H", info_raw, cap_base + 2)[0] * 0.01

    # 循环次数 (uint16 BE ×1)
    if cap_base + 6 <= len(info_raw):
        data.cycle_count = struct.unpack_from(">H", info_raw, cap_base + 4)[0]

    # ---- 7. bitfield 状态 ----
    state_base = cap_base + 6

    # 电压状态
    if state_base + 2 <= len(info_raw):
        data.voltage_state = struct.unpack_from(">H", info_raw, state_base)[0]
    # 电流状态
    if state_base + 4 <= len(info_raw):
        data.current_state = struct.unpack_from(">H", info_raw, state_base + 2)[0]
    # 温度状态
    if state_base + 6 <= len(info_raw):
        data.temperature_state = struct.unpack_from(">H", info_raw, state_base + 4)[0]
    # 报警状态
    if state_base + 8 <= len(info_raw):
        data.alarm_state = struct.unpack_from(">H", info_raw, state_base + 6)[0]
    # FET 状态
    if state_base + 10 <= len(info_raw):
        data.fet_state = struct.unpack_from(">H", info_raw, state_base + 8)[0]

    # 后面还有大量 per-cell 保护/均衡 bitfield（过压/欠压/高压/低压/均衡 ×2），
    # 这些对单组 16 串 BMS 用不上，且 info_raw 长度不一定够，省略。

    # 状态机 (uint8) — 在 +30 位置（FET + 10 + per-cell × 20 ≈ state_base + 30）
    # 为了稳健，这里只取最后一个状态位（如果有）
    # 协议说在 +31 位置，但有些固件省略了 per-cell bitfield，所以这值可能没有
    # 我们从 info_raw 尾部向前找最可能的 uint8

    return data


# ============================================================
# 告警解析
# ============================================================

@dataclass
class BmsAlarmState:
    """电池告警状态（来自 0x42 的 alarm_state bitfield 或独立告警命令）."""

    alarm_state: int = 0
    alarm_list: list[str] = field(default_factory=list)
    # 旧版独立告警命令（0x44）的原始 5 个 state —— 新版固件只用 alarm_state
    state1: int = 0
    state2: int = 0
    state3: int = 0
    state4: int = 0
    state5: int = 0
    # 旧版兼容字段
    command: int = 0

    @property
    def has_alarm(self) -> bool:
        if self.alarm_state != 0 or len(self.alarm_list) > 0:
            return True
        return (self.state1 | self.state2 | self.state3 | self.state4 | self.state5) != 0

    def to_dict(self) -> dict:
        return {
            "alarm_state": f"0x{self.alarm_state:04X}",
            "state1": f"0x{self.state1:04X}",
            "state2": f"0x{self.state2:04X}",
            "state3": f"0x{self.state3:04X}",
            "state4": f"0x{self.state4:04X}",
            "state5": f"0x{self.state5:04X}",
            "alarm_list": self.alarm_list,
            "has_alarm": self.has_alarm,
        }


# 独立告警命令（0x44）— 旧版固件用这个，新版固件把告警放进 0x42 的 bitfield
_ALARM_BITS_LEGACY = [
    (0x01, "PACK 过压保护"),
    (0x02, "PACK 欠压保护"),
    (0x04, "PACK 过流保护"),
    (0x08, "PACK 短路保护"),
    (0x10, "PACK 过温保护"),
    (0x20, "PACK 欠温保护"),
]


def parse_alarm_info(info_raw: bytes) -> BmsAlarmState:
    """解析独立告警 INFO（旧版 0x44 命令）.

    新版固件已把告警放进 0x42 响应的 alarm_state bitfield（见上），
    但旧版固件可能还支持 0x44 命令。

    INFO 布局: Command(1) + State1(2) + State2(2) + State3(2) + State4(2) + State5(2) = 11 字节
    """
    alarm = BmsAlarmState()
    if len(info_raw) < 1:
        return alarm

    alarm.command = info_raw[0]
    alarm.state1 = struct.unpack_from(">H", info_raw, 1)[0] if len(info_raw) >= 3 else 0
    alarm.state2 = struct.unpack_from(">H", info_raw, 3)[0] if len(info_raw) >= 5 else 0
    alarm.state3 = struct.unpack_from(">H", info_raw, 5)[0] if len(info_raw) >= 7 else 0
    alarm.state4 = struct.unpack_from(">H", info_raw, 7)[0] if len(info_raw) >= 9 else 0
    alarm.state5 = struct.unpack_from(">H", info_raw, 9)[0] if len(info_raw) >= 11 else 0

    # alarm_state 设为 state1（兼容新旧字段）
    alarm.alarm_state = alarm.state1

    # 解析常见告警位
    for bit, desc in _ALARM_BITS_LEGACY:
        if desc and alarm.state1 & bit:
            alarm.alarm_list.append(desc)

    return alarm


# ============================================================
# 业务封装
# ============================================================

class BmsModule:
    """PYLON 电池模块高层 API.

    Args:
        client: 已打开的 PylonClient 实例。
    """

    def __init__(self, client: PylonClient) -> None:
        self.client = client

    def get_analog(
        self,
        slave_id: Optional[int] = None,
        target: int = 0xFF,
    ) -> BmsAnalogData:
        """获取模拟量数据快照（CID2=0x42 定点数遥测）."""
        resp = self.client.get_analog(target=target, slave_id=slave_id)
        return parse_analog_info(resp["info_raw"])

    def get_alarm(
        self,
        slave_id: Optional[int] = None,
        target: int = 0xFF,
    ) -> BmsAlarmState:
        """获取告警状态.

        先尝试从 0x42 的 alarm_state bitfield 拿，
        拿不到再 fallback 到独立 0x44 告警命令。
        """
        try:
            analog = self.get_analog(slave_id=slave_id, target=target)
            if analog.alarm_state != 0:
                list_of_alarms = analog._decode_alarm_state()
                return BmsAlarmState(
                    alarm_state=analog.alarm_state,
                    alarm_list=list_of_alarms,
                )
        except Exception:
            pass

        # Fallback: 独立告警命令
        try:
            resp = self.client.get_alarm(target=target, slave_id=slave_id)
            return parse_alarm_info(resp["info_raw"])
        except Exception:
            return BmsAlarmState()

    def get_protocol_version(self, slave_id: Optional[int] = None) -> str:
        """获取协议版本号."""
        resp = self.client.get_protocol_version(slave_id)
        raw = resp["info_raw"]
        if len(raw) >= 2:
            major = raw[0]
            minor = raw[1]
            return f"{major}.{minor}"
        return raw.decode("ascii", errors="replace").strip() if raw else ""

    def get_manufacturer(self, slave_id: Optional[int] = None) -> str:
        resp = self.client.get_manufacturer(slave_id)
        return resp["info_raw"].decode("ascii", errors="replace").strip()

    def get_sn(self, slave_id: Optional[int] = None) -> str:
        resp = self.client.get_sn(slave_id)
        return resp["info_raw"].decode("ascii", errors="replace").strip()

    def get_firmware(self, slave_id: Optional[int] = None) -> str:
        resp = self.client.get_firmware(slave_id)
        raw = resp["info_raw"]
        if len(raw) >= 2:
            return f"{raw[0]}.{raw[1]}"
        return raw.decode("ascii", errors="replace").strip() if raw else ""

    def scan_batteries(self, start: int = 1, end: int = 15) -> list[int]:
        """扫描指定地址范围内存在的电池.

        策略：对每个地址发 0x4F（协议版本）命令，收到正常响应即为在线。
        """
        found = []
        for addr in range(start, end + 1):
            try:
                self.client.get_protocol_version(slave_id=addr)
                found.append(addr)
            except Exception:
                continue
        return found

    def read_all(self, slave_id: Optional[int] = None) -> dict:
        """批量读取常用字段."""
        result: dict = {}
        try:
            result["analog"] = self.get_analog(slave_id=slave_id).to_dict()
        except Exception as e:
            result["analog_error"] = str(e)
        try:
            result["alarm"] = self.get_alarm(slave_id=slave_id).to_dict()
        except Exception as e:
            result["alarm_error"] = str(e)
        try:
            result["sn"] = self.get_sn(slave_id=slave_id)
        except Exception as e:
            result["sn_error"] = str(e)
        try:
            result["firmware"] = self.get_firmware(slave_id=slave_id)
        except Exception as e:
            result["firmware_error"] = str(e)
        return result
