"""CRC16 测试（对照文档末尾示例）."""

from ice_maker_protocol.crc import crc16_bytes, crc16_modbus, verify_crc, append_crc


class TestCrc16:
    def test_close_ice_valve(self):
        # 文档示例：关电磁阀 01 06 00 0A 00 00 A9 C8
        data = bytes.fromhex("01 06 00 0A 00 00")
        crc = crc16_bytes(data)
        assert crc.hex(" ").upper() == "A9 C8"

    def test_open_ice_valve(self):
        # 文档示例：开电磁阀 01 06 00 0A 00 01 68 08
        data = bytes.fromhex("01 06 00 0A 00 01")
        crc = crc16_bytes(data)
        assert crc.hex(" ").upper() == "68 08"

    def test_standard_123456789(self):
        assert crc16_modbus(b"123456789") == 0x4B37

    def test_verify_crc_ok(self):
        frame = bytes.fromhex("01 06 00 0A 00 00 A9 C8")
        assert verify_crc(frame)

    def test_verify_crc_fail(self):
        frame = bytearray(bytes.fromhex("01 06 00 0A 00 00 A9 C8"))
        frame[-1] ^= 0xFF
        assert not verify_crc(bytes(frame))

    def test_append_crc(self):
        data = bytes.fromhex("01 06 00 0A 00 01")
        frame = append_crc(data)
        assert frame.hex(" ").upper() == "01 06 00 0A 00 01 68 08"
