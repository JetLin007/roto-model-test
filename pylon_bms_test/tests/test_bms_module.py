"""bms_module.py 单元测试.

协议规范: PYLON BMS V1.0.10 (YD/T 1363.3-2014).
"""

import struct
from unittest.mock import MagicMock

import pytest

from pylon_bms.bms_module import (
    BmsAlarmState,
    BmsModule,
    BmsAnalogData,
    parse_alarm_info,
    parse_analog_info,
)


def build_analog_info(
    *,
    dataflag: int = 0x00,
    soc_raw: int = 8000,          # SOC 80.00%  (uint16 BE /100)
    voltage_raw: int = 4800,      # 总电压 48.00V (uint16 BE /100)
    m: int = 3,                   # 电池数量
    cell_voltages_raw: list[int] | None = None,  # 每个 int16 BE /1000 → V
    env_temp_raw: int = 250,      # 环境温度 25.0°C (int16 BE /10)
    pack_temp_raw: int = 260,     # 电池组温度 26.0°C
    pcba_temp_raw: int = 240,     # PCBA 温度 24.0°C
    n: int = 2,                   # 电池温度数量
    cell_temps_raw: list[int] | None = None,     # 每个 int16 BE /10 → °C
    current_raw: int = 500,       # 电流 5.00A (int16 BE /100, 正=充电)
    resistance: int = 100,        # 内阻 uint16 BE
    soh: int = 100,               # SOH 100% (uint16 BE ×1)
    p: int = 0,                   # 用户数量
    full_cap_raw: int = 10000,    # 满充容量 100.00AH (uint16 BE /100)
    remain_cap_raw: int = 10000,  # 剩余容量 100.00AH
    cycles: int = 42,             # 循环次数 uint16 BE
    voltage_state: int = 0x0000,
    current_state: int = 0x0001,  # bit0=充电
    temperature_state: int = 0,
    alarm_state: int = 0,
    fet_state: int = 0,
) -> bytes:
    """构造 PYLON 协议正确布局的 0x42 DATAINFO 二进制.

    布局:
        0    DATAFLAG        uint8
        1    SOC             uint16 BE /100
        3    总电压          uint16 BE /100
        5    m               uint8
        6    单体电压[m]     int16 BE × m /1000
        6+2m 环境温度        int16 BE /10
        +2   电池组温度      int16 BE /10
        +4   PCBA温度        int16 BE /10
        +6   n               uint8
        +7   电池温度[n]     int16 BE × n /10
        +7+2n 电流           int16 BE /100
        +2   内阻            uint16 BE
        +4   SOH             uint16 BE
        +6   p               uint8
        +7   用户字节         p×2
        +7+2p 满充容量        uint16 BE /100
        +2   剩余容量        uint16 BE /100
        +4   循环次数        uint16 BE
        +6   电压状态        uint16 BE
        +8   电流状态        uint16 BE
        +10  温度状态        uint16 BE
        +12  报警状态        uint16 BE
        +14  FET状态         uint16 BE
    """
    buf = bytearray()
    buf.append(dataflag)                                       # offset 0
    buf.extend(struct.pack(">H", soc_raw))                     # 1~2
    buf.extend(struct.pack(">H", voltage_raw))                 # 3~4
    buf.append(m)                                              # 5

    cvs = cell_voltages_raw if cell_voltages_raw is not None else [3200, 3210, 3190]
    assert len(cvs) == m, f"cell_voltages_raw count mismatch: expect {m}, got {len(cvs)}"
    for v in cvs:
        buf.extend(struct.pack(">h", v))                       # 6 ~ 6+2m-1

    base = 6 + 2 * m
    buf.extend(struct.pack(">h", env_temp_raw))                # +0, +1
    buf.extend(struct.pack(">h", pack_temp_raw))               # +2, +3
    buf.extend(struct.pack(">h", pcba_temp_raw))                # +4, +5
    buf.append(n)                                              # +6

    ts = cell_temps_raw if cell_temps_raw is not None else [250, 260]
    assert len(ts) == n
    for t in ts:
        buf.extend(struct.pack(">h", t))                       # +7..

    base = base + 7 + 2 * n
    buf.extend(struct.pack(">h", current_raw))                 # 电流
    buf.extend(struct.pack(">H", resistance))                   # 内阻
    buf.extend(struct.pack(">H", soh))                          # SOH
    buf.append(p)                                               # 用户数量
    buf.extend(b"\x00\x00" * p)                                # 用户字节
    buf.extend(struct.pack(">H", full_cap_raw))                # 满充容量
    buf.extend(struct.pack(">H", remain_cap_raw))              # 剩余容量
    buf.extend(struct.pack(">H", cycles))                       # 循环次数
    buf.extend(struct.pack(">H", voltage_state))                # 电压状态
    buf.extend(struct.pack(">H", current_state))                # 电流状态
    buf.extend(struct.pack(">H", temperature_state))            # 温度状态
    buf.extend(struct.pack(">H", alarm_state))                  # 报警状态
    buf.extend(struct.pack(">H", fet_state))                    # FET 状态

    return bytes(buf)


class TestParseAnalog:
    def test_basic(self):
        info = build_analog_info()
        data = parse_analog_info(info)
        # 头部
        assert data.dataflag == 0x00
        assert data.cell_count == 3
        assert data.temp_probe_count == 2
        # 模块模拟量
        assert abs(data.module_voltage - 48.00) < 0.01
        assert abs(data.module_current - 5.00) < 0.01  # 正 → 充电
        assert abs(data.soc - 80.00) < 0.01
        assert data.soh == 100
        assert data.full_charge_capacity_ah == 100.00
        assert data.remaining_capacity_ah == 100.00
        assert data.cycle_count == 42
        # 单体
        assert len(data.cell_voltages) == 3
        assert abs(data.cell_voltages[0] - 3.200) < 0.001
        assert abs(data.cell_voltages[1] - 3.210) < 0.001
        # 温度
        assert data.env_temp == 25.0
        assert data.pack_temp == 26.0
        assert data.pcba_temp == 24.0
        assert data.cell_temperatures == [25.0, 26.0]
        # 兼容旧字段
        assert data.command == 0x00
        assert abs(data.module_voltage - 48.00) < 0.01
        assert data.is_charging is True

    def test_discharging(self):
        info = build_analog_info(current_raw=-1000, current_state=0x0002)
        data = parse_analog_info(info)
        assert abs(data.module_current - (-10.00)) < 0.01
        assert data.is_discharging is True
        assert data.is_charging is False

    def test_cell_imbalance(self):
        info = build_analog_info(cell_voltages_raw=[3300, 3200, 3100])
        data = parse_analog_info(info)
        assert abs(data.max_cell_voltage - 3.300) < 0.001
        assert abs(data.min_cell_voltage - 3.100) < 0.001
        assert abs(data.cell_imbalance_mv - 200.0) < 0.1

    def test_negative_temperature(self):
        info = build_analog_info(env_temp_raw=-50, cell_temps_raw=[-50, 0])
        data = parse_analog_info(info)
        assert data.env_temp == -5.0
        assert data.cell_temperatures == [-5.0, 0.0]

    def test_16_cells(self):
        """真实固件 16 串场景."""
        m = 16
        cvs = [3303] * m
        info = build_analog_info(m=m, cell_voltages_raw=cvs)
        data = parse_analog_info(info)
        assert data.cell_count == 16
        assert len(data.cell_voltages) == 16
        assert abs(data.cell_voltages[0] - 3.303) < 0.001

    def test_short_info(self):
        """太短的 INFO → 返回空数据."""
        data = parse_analog_info(b"\x00")
        assert data.cell_count == 0
        assert data.cell_voltages == []

    def test_to_dict(self):
        info = build_analog_info()
        data = parse_analog_info(info)
        d = data.to_dict()
        assert "module_voltage" in d
        assert "cell_voltages" in d
        assert d["current_direction"] == "充电"


class TestParseAlarm:
    def test_no_alarm(self):
        info = b"\x00" + b"\x00\x00" * 5   # command=0 + 全 0
        alarm = parse_alarm_info(info)
        assert alarm.alarm_state == 0
        assert not alarm.has_alarm
        assert alarm.alarm_list == []

    def test_with_overvoltage(self):
        info = b"\x02" + struct.pack(">H", 0x0001) + b"\x00\x00" * 4
        alarm = parse_alarm_info(info)
        assert alarm.alarm_state & 0x0001
        assert alarm.has_alarm

    def test_short_info(self):
        alarm = parse_alarm_info(b"")
        assert not alarm.has_alarm


class TestBmsModule:
    def test_get_analog_delegates_to_client(self):
        client = MagicMock()
        from pylon_bms.pylon_client import RTN_OK, CID1_BATTERY_DATA, build_frame, parse_frame

        info = build_analog_info()
        frame = build_frame(0x22, 2, CID1_BATTERY_DATA, RTN_OK, info)
        parsed = parse_frame(frame)

        client.get_analog.return_value = parsed
        mod = BmsModule(client)
        data = mod.get_analog(slave_id=2, target=0xFF)
        assert isinstance(data, BmsAnalogData)
        assert abs(data.module_voltage - 48.00) < 0.01
        assert abs(data.module_current - 5.00) < 0.01

    def test_get_alarm_fallback(self):
        client = MagicMock()
        from pylon_bms.pylon_client import RTN_OK, CID1_BATTERY_DATA, build_frame, parse_frame

        info = b"\x02" + struct.pack(">H", 0x0001) + b"\x00\x00" * 4
        frame = build_frame(0x22, 2, CID1_BATTERY_DATA, RTN_OK, info)
        parsed = parse_frame(frame)

        client.get_alarm.return_value = parsed
        mod = BmsModule(client)
        alarm = mod.get_alarm()
        assert isinstance(alarm, BmsAlarmState)
        assert alarm.has_alarm

    def test_scan_empty(self):
        client = MagicMock()
        client.get_protocol_version.side_effect = Exception("timeout")
        mod = BmsModule(client)
        assert mod.scan_batteries(2, 4) == []

    def test_scan_found(self):
        client = MagicMock()
        ok_resp = {"info_raw": b"\x20\x05"}
        client.get_protocol_version.side_effect = [
            ok_resp, Exception("timeout"), ok_resp
        ]
        mod = BmsModule(client)
        assert mod.scan_batteries(2, 4) == [2, 4]
