"""ModbusRtuClient 单元测试（使用 Mock 串口，无需硬件）."""

import struct
from unittest.mock import MagicMock, patch

import pytest

from gps_modbus.crc import append_crc
from gps_modbus.modbus_client import (
    ModbusError,
    ModbusRtuClient,
    ModbusTimeoutError,
)


def _make_response_frame(addr: int, func: int, payload: bytes) -> bytes:
    """构造一个正常响应帧（自动加 CRC）."""
    return append_crc(bytes([addr, func]) + payload)


def _make_exception_frame(addr: int, func: int, exc_code: int) -> bytes:
    """构造异常响应帧."""
    return append_crc(bytes([addr, func | 0x80, exc_code]))


class TestReadHoldingRegisters:
    def setup_method(self):
        self.client = ModbusRtuClient(port="COM99", timeout=0.1)
        self.client._ser = MagicMock()
        self.client._ser.is_open = True

    def test_read_two_registers(self):
        # 模拟返回 2 个寄存器 = 4 字节数据: 0x1234 0x5678
        payload = bytes([4, 0x12, 0x34, 0x56, 0x78])
        frame = _make_response_frame(1, 0x03, payload)
        self.client._ser.read.side_effect = [frame[:3], frame[3:]]

        result = self.client.read_holding_registers(0x96, 2)
        assert result == [0x1234, 0x5678]

        # 校验发送帧
        sent = self.client._ser.write.call_args[0][0]
        expected = append_crc(struct.pack(">BBHH", 1, 0x03, 0x96, 2))
        assert sent == expected

    def test_read_float_latitude(self):
        # 纬度 29.5466 -> 0x41EC5F6F
        import struct as _s
        raw = _s.pack(">f", 29.5466)
        payload = bytes([4]) + raw
        frame = _make_response_frame(1, 0x03, payload)
        self.client._ser.read.side_effect = [frame[:3], frame[3:]]

        result = self.client.read_holding_registers(0x96, 2)
        value = _s.unpack(">f", b"".join(v.to_bytes(2, "big") for v in result))[0]
        assert round(value, 4) == 29.5466

    def test_response_crc_error(self):
        # CRC 错误的响应
        payload = bytes([4, 0x12, 0x34, 0x56, 0x78])
        frame = _make_response_frame(1, 0x03, payload)
        frame = frame[:-2] + b"\x00\x00"  # 破坏 CRC
        self.client._ser.read.side_effect = [frame[:3], frame[3:]]

        with pytest.raises(ModbusError, match="CRC"):
            self.client.read_holding_registers(0x96, 2)

    def test_exception_response(self):
        # 异常码 0x02 非法数据地址
        frame = _make_exception_frame(1, 0x03, 0x02)
        self.client._ser.read.side_effect = [frame[:3], frame[3:]]

        with pytest.raises(ModbusError, match="非法数据地址"):
            self.client.read_holding_registers(0x96, 2)

    def test_timeout(self):
        # 只返回 1 字节就超时
        self.client._ser.read.return_value = b"\x01"
        with pytest.raises(ModbusTimeoutError):
            self.client.read_holding_registers(0x96, 2)

    def test_invalid_count(self):
        with pytest.raises(ModbusError):
            self.client.read_holding_registers(0x96, 0)
        with pytest.raises(ModbusError):
            self.client.read_holding_registers(0x96, 126)

    def test_custom_slave_id(self):
        payload = bytes([2, 0x00, 0x01])
        frame = _make_response_frame(5, 0x03, payload)
        self.client._ser.read.side_effect = [frame[:3], frame[3:]]

        self.client.read_holding_registers(0x100, 1, slave_id=5)
        sent = self.client._ser.write.call_args[0][0]
        assert sent[0] == 5


class TestWriteSingleRegister:
    def setup_method(self):
        self.client = ModbusRtuClient(port="COM99", timeout=0.1)
        self.client._ser = MagicMock()
        self.client._ser.is_open = True

    def test_write_ok(self):
        # 写地址 0x64 (100) 值 1
        pdu = struct.pack(">BBHH", 1, 0x06, 100, 1)
        frame = append_crc(pdu)
        self.client._ser.read.side_effect = [frame[:3], frame[3:]]

        self.client.write_single_register(100, 1)

        sent = self.client._ser.write.call_args[0][0]
        assert sent == frame

    def test_write_value_out_of_range(self):
        with pytest.raises(ModbusError):
            self.client.write_single_register(100, 0x10000)
