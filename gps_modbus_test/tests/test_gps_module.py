"""GpsModule 高层 API 单元测试（Mock ModbusRtuClient）."""

import struct
from datetime import timezone
from unittest.mock import MagicMock

import pytest

from gps_modbus.gps_module import (
    BAUDRATE_MAP,
    GpsData,
    GpsModule,
    SerialConfig,
)


def _regs_to_bytes(regs):
    return b"".join(v.to_bytes(2, "big") for v in regs)


class TestGpsModuleReads:
    def setup_method(self):
        self.client = MagicMock()
        self.mod = GpsModule(self.client)

    def test_get_latitude(self):
        raw = struct.pack(">f", 29.5466)
        self.client.read_registers_as_bytes.return_value = raw
        assert round(self.mod.get_latitude(), 4) == 29.5466
        self.client.read_registers_as_bytes.assert_called_once_with(
            GpsModule.REG_LAT, 2
        )

    def test_get_longitude(self):
        raw = struct.pack(">f", 106.2276)
        self.client.read_registers_as_bytes.return_value = raw
        assert round(self.mod.get_longitude(), 4) == 106.2276

    def test_get_altitude(self):
        raw = struct.pack(">f", 298.6)
        self.client.read_registers_as_bytes.return_value = raw
        assert round(self.mod.get_altitude(), 1) == 298.6

    def test_get_fix(self):
        self.client.read_holding_registers.return_value = [1]
        assert self.mod.get_fix() == 1

    def test_get_visible_satellites(self):
        self.client.read_holding_registers.return_value = [12]
        assert self.mod.get_visible_satellites() == 12

    def test_get_position_mode_3d(self):
        self.client.read_holding_registers.return_value = [3]
        assert self.mod.get_position_mode() == 3

    def test_get_utc_timestamp(self):
        raw = struct.pack(">I", 1700000000)
        self.client.read_registers_as_bytes.return_value = raw
        assert self.mod.get_utc_timestamp() == 1700000000

    def test_get_heading(self):
        raw = struct.pack(">f", 135.5)
        self.client.read_registers_as_bytes.return_value = raw
        assert round(self.mod.get_heading(), 1) == 135.5

    def test_get_latitude_double(self):
        raw = struct.pack(">d", 29.546612345678)
        self.client.read_registers_as_bytes.return_value = raw
        assert round(self.mod.get_latitude_double(), 12) == 29.546612345678

    def test_get_baudrate(self):
        self.client.read_holding_registers.return_value = [2]
        assert self.mod.get_baudrate() == 9600

    def test_get_serial_config(self):
        # 波特率寄存器 2, 数据位 1, 停止位 0, 校验 0
        self.client.read_holding_registers.side_effect = [[2], [1], [0], [0]]
        cfg = self.mod.get_serial_config()
        assert cfg.baudrate == 9600
        assert cfg.bytesize == 8
        assert cfg.parity == "N"
        assert cfg.stopbits == 1
        assert str(cfg) == "9600,8N1"


class TestGpsModuleWrites:
    def setup_method(self):
        self.client = MagicMock()
        self.mod = GpsModule(self.client)

    def test_save_params(self):
        self.mod.save_params()
        self.client.write_single_register.assert_called_once_with(
            GpsModule.REG_PARAM_SAVE, 1, expect_response=False
        )

    def test_set_device_address(self):
        self.mod.set_device_address(3)
        self.client.write_single_register.assert_called_once_with(
            GpsModule.REG_DEVICE_ADDR, 3, expect_response=False
        )

    def test_set_device_address_invalid(self):
        with pytest.raises(ValueError):
            self.mod.set_device_address(255)

    def test_set_baudrate(self):
        self.mod.set_baudrate(115200)
        self.client.write_single_register.assert_called_once_with(
            GpsModule.REG_BAUDRATE, 8, expect_response=False
        )

    def test_set_baudrate_invalid(self):
        with pytest.raises(ValueError):
            self.mod.set_baudrate(12345)


class TestGpsData:
    def test_speed_conversions(self):
        d = GpsData(speed_knots=10.0)
        assert round(d.speed_kmh, 3) == 18.52
        assert round(d.speed_ms, 3) == 5.144

    def test_position_mode_text(self):
        d = GpsData(position_mode=3)
        assert d.position_mode_text == "3D 定位"
        d2 = GpsData(position_mode=None)
        assert d2.position_mode_text is None

    def test_utc_datetime(self):
        d = GpsData(
            year=24, month=11, day=24, hour=8, minute=30, second=0
        )
        dt = d.utc_datetime
        assert dt.year == 2024
        assert dt.tzinfo == timezone.utc
        bj = d.beijing_datetime
        assert bj.hour == 16  # 8 + 8

    def test_utc_datetime_missing(self):
        d = GpsData(year=24)
        assert d.utc_datetime is None

    def test_to_dict(self):
        d = GpsData(latitude=29.5, longitude=106.2)
        out = d.to_dict()
        assert out["latitude"] == 29.5
        assert out["longitude"] == 106.2
        assert "read_time" in out


class TestBaudrateMap:
    def test_complete_map(self):
        assert len(BAUDRATE_MAP) == 12
        assert BAUDRATE_MAP[2] == 9600
        assert BAUDRATE_MAP[8] == 115200
