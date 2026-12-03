"""ModbusRtuClient 测试（Mock 串口）."""

import struct
from unittest.mock import MagicMock

import pytest

from ice_maker_protocol.crc import append_crc
from ice_maker_protocol.modbus_client import (
    ModbusError,
    ModbusRtuClient,
    ModbusTimeoutError,
)


def _resp_frame(addr: int, func: int, payload: bytes) -> bytes:
    return append_crc(bytes([addr, func]) + payload)


def _exc_frame(addr: int, code: int) -> bytes:
    return append_crc(bytes([addr, 0xEE, code]))


class TestReadHoldingRegisters:
    def setup_method(self):
        self.client = ModbusRtuClient("COM99", timeout=0.1, frame_interval=0)
        self.client._ser = MagicMock()
        self.client._ser.is_open = True

    def test_read_two_registers(self):
        # 读寄存器 1-2（帧地址直接为 1）
        payload = bytes([4, 0x00, 0x01, 0x00, 0x00])
        frame = _resp_frame(1, 0x03, payload)
        self.client._ser.read.side_effect = [frame[:3], frame[3:]]

        result = self.client.read_holding_registers(1, 2)
        assert result == [1, 0]

        # 校验发送帧：地址 1-based=1
        sent = self.client._ser.write.call_args[0][0]
        expected = append_crc(struct.pack(">BBHH", 1, 0x03, 1, 2))
        assert sent == expected

    def test_read_register_10_ice_valve(self):
        # 读寄存器 10（帧地址直接为 10），返回 1（打开）
        payload = bytes([2, 0x00, 0x01])
        frame = _resp_frame(1, 0x03, payload)
        self.client._ser.read.side_effect = [frame[:3], frame[3:]]

        result = self.client.read_holding_registers(10, 1)
        assert result == [1]

        sent = self.client._ser.write.call_args[0][0]
        expected = append_crc(struct.pack(">BBHH", 1, 0x03, 10, 1))
        assert sent == expected

    def test_exception_response(self):
        frame = _exc_frame(1, 0x02)  # 寄存器地址不存在
        self.client._ser.read.side_effect = [frame[:3], frame[3:]]
        with pytest.raises(ModbusError, match="寄存器地址不存在"):
            self.client.read_holding_registers(99, 1)

    def test_timeout(self):
        self.client._ser.read.return_value = b"\x01"
        with pytest.raises(ModbusTimeoutError):
            self.client.read_holding_registers(1, 1)

    def test_invalid_count(self):
        with pytest.raises(ModbusError):
            self.client.read_holding_registers(1, 0)
        with pytest.raises(ModbusError):
            self.client.read_holding_registers(1, 17)


class TestWriteSingleRegister:
    def setup_method(self):
        self.client = ModbusRtuClient("COM99", timeout=0.1, frame_interval=0)
        self.client._ser = MagicMock()
        self.client._ser.is_open = True

    def test_write_ice_valve_open(self):
        # 写寄存器 10 = 1（帧地址直接为 10）
        pdu = struct.pack(">BBHH", 1, 0x06, 10, 1)
        frame = append_crc(pdu)
        self.client._ser.read.side_effect = [frame[:3], frame[3:]]

        self.client.write_single_register(10, 1)

        sent = self.client._ser.write.call_args[0][0]
        assert sent == frame
        # 对照文档示例：01 06 00 0A 00 01 68 08
        assert sent.hex(" ").upper() == "01 06 00 0A 00 01 68 08"

    def test_write_ice_valve_close(self):
        # 写寄存器 10 = 0
        pdu = struct.pack(">BBHH", 1, 0x06, 10, 0)
        frame = append_crc(pdu)
        self.client._ser.read.side_effect = [frame[:3], frame[3:]]

        self.client.write_single_register(10, 0)

        sent = self.client._ser.write.call_args[0][0]
        # 对照文档示例：01 06 00 0A 00 00 A9 C8
        assert sent.hex(" ").upper() == "01 06 00 0A 00 00 A9 C8"

    def test_write_power_on(self):
        # 写寄存器 7 = 1
        pdu = struct.pack(">BBHH", 1, 0x06, 7, 1)
        frame = append_crc(pdu)
        self.client._ser.read.side_effect = [frame[:3], frame[3:]]

        self.client.write_single_register(7, 1)

        sent = self.client._ser.write.call_args[0][0]
        expected = append_crc(struct.pack(">BBHH", 1, 0x06, 7, 1))
        assert sent == expected

    def test_write_value_out_of_range(self):
        with pytest.raises(ModbusError):
            self.client.write_single_register(7, 0x10000)
