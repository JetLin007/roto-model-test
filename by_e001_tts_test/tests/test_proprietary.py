"""自有协议帧构造测试（对照说明书 6.2 节）."""

import pytest

from by_e001_tts.crc import verify_crc
from by_e001_tts.protocol import ProprietaryProtocol, TEXT_ENCODING


@pytest.fixture
def proto():
    return ProprietaryProtocol()


class TestProprietaryRelay:
    def test_relay_open(self, proto):
        # 说明书：03 01 FF FF
        assert proto.build_relay_open() == bytes([0x03, 0x01, 0xFF, 0xFF])

    def test_relay_close(self, proto):
        # 说明书：02 01 FF FF
        assert proto.build_relay_close() == bytes([0x02, 0x01, 0xFF, 0xFF])

    def test_relay_pulse_default(self, proto):
        # 说明书：05 01 FF FF
        assert proto.build_relay_pulse(1) == bytes([0x05, 0x01, 0xFF, 0xFF])

    def test_relay_pulse_custom(self, proto):
        # 第二字节为延时（100ms 单位）
        assert proto.build_relay_pulse(10) == bytes([0x05, 0x0A, 0xFF, 0xFF])
        assert proto.build_relay_pulse(255) == bytes([0x05, 0xFF, 0xFF, 0xFF])

    def test_relay_pulse_invalid(self, proto):
        with pytest.raises(ValueError):
            proto.build_relay_pulse(0)
        with pytest.raises(ValueError):
            proto.build_relay_pulse(256)

    def test_relay_read(self, proto):
        # 说明书：04 01 FF FF
        assert proto.build_relay_read() == bytes([0x04, 0x01, 0xFF, 0xFF])

    def test_parse_relay_read_open(self, proto):
        # 04 01 表示打开
        assert proto.parse_relay_read_response(bytes([0x04, 0x01])) == 1

    def test_parse_relay_read_closed(self, proto):
        # 04 00 表示关闭
        assert proto.parse_relay_read_response(bytes([0x04, 0x00])) == 0


class TestProprietaryTts:
    def test_tts_auto_prefix(self, proto):
        frame = proto.build_tts("你好")
        # 自动加 '#' 前缀，GB2312 编码
        assert frame == ("#你好").encode(TEXT_ENCODING)

    def test_tts_keep_prefix(self, proto):
        frame = proto.build_tts("#你好")
        assert frame == "#你好".encode(TEXT_ENCODING)

    def test_tts_with_volume_tag(self, proto):
        frame = proto.build_tts("#[v5]您好")
        assert frame == "#[v5]您好".encode(TEXT_ENCODING)


class TestProprietaryVolume:
    def test_set_volume(self, proto):
        # 说明书：CC DD FF 05
        assert proto.build_set_volume(5) == bytes([0xCC, 0xDD, 0xFF, 0x05])

    def test_set_volume_bounds(self, proto):
        assert proto.build_set_volume(1) == bytes([0xCC, 0xDD, 0xFF, 0x01])
        assert proto.build_set_volume(10) == bytes([0xCC, 0xDD, 0xFF, 0x0A])

    def test_set_volume_invalid(self, proto):
        with pytest.raises(ValueError):
            proto.build_set_volume(0)
        with pytest.raises(ValueError):
            proto.build_set_volume(11)


class TestProprietaryPowerOn:
    def test_set_poweron_voice(self, proto):
        # 说明书示例：CC DD EE 04 C4 E3 BA C3 -> "你好"
        frame = proto.build_set_poweron_voice("你好")
        assert frame == bytes([0xCC, 0xDD, 0xEE, 0x04, 0xC4, 0xE3, 0xBA, 0xC3])

    def test_set_poweron_voice_length(self, proto):
        frame = proto.build_set_poweron_voice("欢迎")
        data = "欢迎".encode(TEXT_ENCODING)
        assert frame[3] == len(data)


class TestProprietaryResponse:
    def test_parse_ok(self, proto):
        assert proto.parse_response(b"OK") == "OK"

    def test_parse_open(self, proto):
        assert proto.parse_response(bytes([0x03, 0x01])) == "OPEN"

    def test_parse_closed(self, proto):
        assert proto.parse_response(bytes([0x02, 0x01])) == "CLOSED"

    def test_parse_pulsed(self, proto):
        assert proto.parse_response(bytes([0x05, 0x01])) == "PULSED"

    def test_parse_read_open(self, proto):
        assert proto.parse_response(bytes([0x04, 0x01])) == "OPEN"

    def test_parse_read_closed(self, proto):
        assert proto.parse_response(bytes([0x04, 0x00])) == "CLOSED"

    def test_parse_empty(self, proto):
        assert proto.parse_response(b"") == "EMPTY"
