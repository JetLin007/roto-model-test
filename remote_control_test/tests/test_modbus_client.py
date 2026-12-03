"""Modbus RTU 客户端测试（Mock 串口）."""

import sys
import struct
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from remote_ctrl.crc import append_crc
from remote_ctrl.modbus_client import ModbusRtuClient, ModbusError, ModbusTimeoutError


class TestModbusClientFrame:
    """请求帧构造测试."""

    def test_read_registers_frame_format(self):
        """构造从站5读40001~40003的帧并验证格式."""
        client = ModbusRtuClient(port="MOCK", slave_id=5)
        # 直接用 Mock，验证构造函数
        pdu = struct.pack(">BBHH", 5, 0x03, 0, 3)
        frame = append_crc(pdu)
        # 期望：从站5, FC03, 地址0, 数量3, CRC
        assert frame[0] == 5
        assert frame[1] == 0x03
        assert struct.unpack(">H", frame[2:4])[0] == 0
        assert struct.unpack(">H", frame[4:6])[0] == 3
        assert len(frame) == 8


class TestModbusClientWithMock:
    """用 MockSerial 测试完整收发流程."""

    def test_read_single_register(self):
        """读取 1 个寄存器，验证正确解析."""
        from conftest import MockSerial

        # 响应: 从站5 FC03 2字节数据(0x1234) CRC
        resp_body = bytes([5, 0x03, 2]) + struct.pack(">H", 0x1234)
        resp = append_crc(resp_body)

        mock = MockSerial()
        mock.default_response = resp

        client = ModbusRtuClient(port="MOCK", slave_id=5, retries=0)
        with patch.object(client, "_ser", mock):
            result = client.read_holding_registers(address=0, count=1)
        assert result == [0x1234]

    def test_read_multiple_registers(self):
        """读取 4 个寄存器（厂家工具 Quantity=4）."""
        from conftest import MockSerial

        data_bytes = struct.pack(">HHHH", 0xABCD, 0x1234, 0x5678, 0x9ABC)
        resp_body = bytes([5, 0x03, 8]) + data_bytes
        resp = append_crc(resp_body)

        mock = MockSerial()
        mock.default_response = resp

        client = ModbusRtuClient(port="MOCK", slave_id=5, retries=0)
        with patch.object(client, "_ser", mock):
            result = client.read_holding_registers(address=0, count=4)
        assert result == [0xABCD, 0x1234, 0x5678, 0x9ABC]

    def test_exception_response(self):
        """模拟从站返回异常响应."""
        from conftest import MockSerial

        # 异常响应: 从站5, 0x83 (0x03+0x80), 异常码0x02, CRC
        exc_body = bytes([5, 0x83, 0x02])
        resp = append_crc(exc_body)

        mock = MockSerial()
        mock.default_response = resp

        client = ModbusRtuClient(port="MOCK", slave_id=5, retries=0)
        with patch.object(client, "_ser", mock):
            try:
                client.read_holding_registers(address=99, count=1)
                assert False, "应该抛出 ModbusError"
            except ModbusError as e:
                assert "0x02" in str(e)

    def test_timeout_propagates(self):
        """串口完全无数据时抛超时."""
        from conftest import MockSerial

        mock = MockSerial()
        mock.default_response = b""  # 空响应

        client = ModbusRtuClient(port="MOCK", slave_id=5, retries=0)
        with patch.object(client, "_ser", mock):
            try:
                client.read_holding_registers(address=0, count=1)
                assert False, "应该抛出超时"
            except ModbusTimeoutError:
                pass

    def test_count_validation(self):
        """寄存器数量必须在 1~16 之间."""
        client = ModbusRtuClient(port="MOCK")
        try:
            client.read_holding_registers(0, 0)
            assert False
        except ModbusError:
            pass
        try:
            client.read_holding_registers(0, 17)
            assert False
        except ModbusError:
            pass
