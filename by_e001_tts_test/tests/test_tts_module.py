"""ByE001Module 高层 API 测试（TTS 标记构造等，不依赖硬件）."""

import pytest

from by_e001_tts import ByE001Module, Speaker
from by_e001_tts.tts_module import RelayState


class TestBuildTtsText:
    def test_plain_text(self):
        text = ByE001Module.build_tts_text("你好")
        assert text == "#你好"

    def test_text_with_hash(self):
        text = ByE001Module.build_tts_text("#你好")
        assert text == "#你好"

    def test_volume(self):
        text = ByE001Module.build_tts_text("测试", volume=8)
        assert text == "#[v8]测试"

    def test_speed(self):
        text = ByE001Module.build_tts_text("测试", speed=3)
        assert text == "#[s3]测试"

    def test_tone(self):
        text = ByE001Module.build_tts_text("测试", tone=7)
        assert text == "#[t7]测试"

    def test_speaker_enum(self):
        text = ByE001Module.build_tts_text("测试", speaker=Speaker.YIXIAOQIANG)
        assert text == "#[m52]测试"

    def test_speaker_int(self):
        text = ByE001Module.build_tts_text("测试", speaker=51)
        assert text == "#[m51]测试"

    def test_number_mode(self):
        text = ByE001Module.build_tts_text("123", number_mode=2)
        assert text == "#[n2]123"

    def test_pause(self):
        text = ByE001Module.build_tts_text("你好", pause_ms=500)
        assert text == "#[p500]你好"

    def test_multiple_tags(self):
        text = ByE001Module.build_tts_text(
            "测试", volume=8, speed=5, tone=6, speaker=Speaker.XIAOLING
        )
        assert text == "#[v8][s5][t6][m3]测试"

    def test_all_tags(self):
        text = ByE001Module.build_tts_text(
            "测试",
            volume=1, speed=2, tone=3, speaker=54, number_mode=1,
            pause_ms=100, pinyin=1, surname=1, prompt=0,
            one_reading=1, prosody=0, style=1, read_punct=1,
        )
        assert "[v1]" in text
        assert "[s2]" in text
        assert "[t3]" in text
        assert "[m54]" in text
        assert "[n1]" in text
        assert "[p100]" in text
        assert "[i1]" in text
        assert "[r1]" in text
        assert "[x0]" in text
        assert "[y1]" in text
        assert "[z0]" in text
        assert "[f1]" in text
        assert "[b1]" in text
        assert text.startswith("#")
        assert text.endswith("测试")

    def test_invalid_volume_ignored(self):
        text = ByE001Module.build_tts_text("测试", volume=99)
        assert "[v" not in text


class TestRelayState:
    def test_values(self):
        assert RelayState.CLOSED == 0
        assert RelayState.OPEN == 1


class TestSpeaker:
    def test_values(self):
        assert Speaker.XIAOLING == 3
        assert Speaker.YINXIAOJIAN == 51
        assert Speaker.YIXIAOQIANG == 52
        assert Speaker.TIANBEIBEI == 53
        assert Speaker.TANGLAOYA == 54
        assert Speaker.XIAOYANZI == 55


class TestModuleInit:
    def test_proprietary_protocol(self):
        mod = ByE001Module("COM99", protocol="proprietary")
        from by_e001_tts.protocol import ProprietaryProtocol
        assert isinstance(mod.proto, ProprietaryProtocol)
        assert not mod.is_open

    def test_modbus_protocol(self):
        mod = ByE001Module("COM99", protocol="modbus", slave_addr=3)
        from by_e001_tts.protocol import ModbusProtocol
        assert isinstance(mod.proto, ModbusProtocol)
        assert mod.proto.slave_addr == 3

    def test_invalid_protocol(self):
        with pytest.raises(ValueError):
            ByE001Module("COM99", protocol="invalid")
