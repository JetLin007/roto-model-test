"""CRC16 单元测试.

使用规格书 4.2.3 节中的已知指令作为测试向量。
"""

import pytest

from gps_modbus.crc import append_crc, crc16_bytes, crc16_modbus, verify_crc


class TestCrc16:
    def test_latitude_query(self):
        # 规格书：01 03 00 96 00 02 24 27
        data = bytes.fromhex("01 03 00 96 00 02")
        assert crc16_bytes(data).hex(" ").upper() == "24 27"

    def test_longitude_query(self):
        # 规格书：01 03 00 98 00 02 45 E4
        data = bytes.fromhex("01 03 00 98 00 02")
        assert crc16_bytes(data).hex(" ").upper() == "45 E4"

    def test_fix_query(self):
        # 规格书：01 03 00 9E 00 01 E5 E4
        data = bytes.fromhex("01 03 00 9E 00 01")
        assert crc16_bytes(data).hex(" ").upper() == "E5 E4"

    def test_hour_query(self):
        # 规格书：01 03 00 A1 00 01 D5 E8
        data = bytes.fromhex("01 03 00 A1 00 01")
        assert crc16_bytes(data).hex(" ").upper() == "D5 E8"

    def test_crc_int_value(self):
        # CRC 低字节 24, 高字节 27 -> 0x2724
        data = bytes.fromhex("01 03 00 96 00 02")
        assert crc16_modbus(data) == 0x2724

    def test_append_crc(self):
        data = bytes.fromhex("01 03 00 96 00 02")
        frame = append_crc(data)
        assert frame.hex(" ").upper() == "01 03 00 96 00 02 24 27"

    def test_verify_crc_ok(self):
        frame = bytes.fromhex("01 03 00 96 00 02 24 27")
        assert verify_crc(frame) is True

    def test_verify_crc_bad(self):
        frame = bytes.fromhex("01 03 00 96 00 02 00 00")
        assert verify_crc(frame) is False

    def test_verify_crc_too_short(self):
        assert verify_crc(bytes.fromhex("01 03")) is False

    def test_latitude_response_parse(self):
        # 规格书返回示例：01 03 04 41 EC 5F 6F 56 26  -> 纬度 29.5466°
        frame = bytes.fromhex("01 03 04 41 EC 5F 6F 56 26")
        assert verify_crc(frame) is True
        import struct

        value = struct.unpack(">f", frame[3:7])[0]
        assert round(value, 4) == 29.5466
