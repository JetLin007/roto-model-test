"""MODBUS RTU 协议帧构造测试（对照说明书 6.3 节）."""

import struct

import pytest

from by_e001_tts.crc import append_crc, verify_crc
from by_e001_tts.protocol import ModbusProtocol, TEXT_ENCODING


@pytest.fixture
def proto():
    return ModbusProtocol(slave_addr=1)


class TestModbusRelay:
    def test_relay_open(self, proto):
        # 说明书示例：01 05 00 00 FF 00 8C 3A
        frame = proto.build_relay_open()
        expected = append_crc(bytes([0x01, 0x05, 0x00, 0x00, 0xFF, 0x00]))
        assert frame == expected
        assert frame.hex(" ").upper() == "01 05 00 00 FF 00 8C 3A"

    def test_relay_close(self, proto):
        # 说明书示例：01 05 00 00 00 00 CD CA
        frame = proto.build_relay_close()
        expected = append_crc(bytes([0x01, 0x05, 0x00, 0x00, 0x00, 0x00]))
        assert frame == expected
        assert frame.hex(" ").upper() == "01 05 00 00 00 00 CD CA"

    def test_relay_read(self, proto):
        # FC01 读 1 个线圈
        frame = proto.build_relay_read()
        expected = append_crc(bytes([0x01, 0x01, 0x00, 0x00, 0x00, 0x01]))
        assert frame == expected

    def test_parse_read_open(self, proto):
        # 响应: 01 01 01 01 CRC -> 第 0 位为 1
        data = bytes([0x01, 0x01, 0x01, 0x01])
        frame = append_crc(data)
        assert proto.parse_relay_read_response(frame) == 1

    def test_parse_read_closed(self, proto):
        data = bytes([0x01, 0x01, 0x01, 0x00])
        frame = append_crc(data)
        assert proto.parse_relay_read_response(frame) == 0


class TestModbusTts:
    def test_tts_frame_format(self, proto):
        # 说明书：01 10 00 00 00 00 N Data CRC16
        text = "你好"
        frame = proto.build_tts(text)
        data = ("#" + text).encode(TEXT_ENCODING)
        assert frame[0] == 0x01  # 地址
        assert frame[1] == 0x10  # 功能码
        assert frame[2:6] == bytes([0x00, 0x00, 0x00, 0x00])  # 起始地址+数量
        assert frame[6] == len(data)  # 字节数
        assert frame[7 : 7 + len(data)] == data
        assert verify_crc(frame)

    def test_tts_with_volume_tag(self, proto):
        frame = proto.build_tts("#[v08]欢迎使用")
        data = "#[v08]欢迎使用".encode(TEXT_ENCODING)
        assert frame[7 : 7 + len(data)] == data

    def test_tts_auto_prefix(self, proto):
        frame = proto.build_tts("测试")
        assert frame[7:8] == b"#"


class TestModbusUnsupported:
    def test_set_volume_unsupported(self, proto):
        with pytest.raises(NotImplementedError):
            proto.build_set_volume(5)

    def test_set_poweron_unsupported(self, proto):
        with pytest.raises(NotImplementedError):
            proto.build_set_poweron_voice("你好")


class TestModbusResponse:
    def test_parse_fc05_open(self, proto):
        # 开继电器响应回显 FF00
        data = bytes([0x01, 0x05, 0x00, 0x00, 0xFF, 0x00])
        frame = append_crc(data)
        assert proto.parse_response(frame) == "OPEN"

    def test_parse_fc05_closed(self, proto):
        data = bytes([0x01, 0x05, 0x00, 0x00, 0x00, 0x00])
        frame = append_crc(data)
        assert proto.parse_response(frame) == "CLOSED"

    def test_parse_fc10_ok(self, proto):
        data = bytes([0x01, 0x10, 0x00, 0x00, 0x00, 0x00])
        frame = append_crc(data)
        assert proto.parse_response(frame) == "OK"

    def test_parse_bad_crc(self, proto):
        frame = bytes([0x01, 0x05, 0x00, 0x00, 0xFF, 0x00, 0x00, 0x00])
        assert "BAD_CRC" in proto.parse_response(frame)


class TestModbusSlaveAddr:
    def test_custom_slave_addr(self):
        proto = ModbusProtocol(slave_addr=5)
        frame = proto.build_relay_open()
        assert frame[0] == 5

    def test_invalid_slave_addr(self):
        with pytest.raises(ValueError):
            ModbusProtocol(slave_addr=0)
        with pytest.raises(ValueError):
            ModbusProtocol(slave_addr=248)
