"""CRC16 测试（对照文档第 7 节）."""

from coffee_protocol.crc import crc16_bytes, crc16_modbus, verify_crc, append_crc


class TestCrc16:
    def test_crc16_basic(self):
        # 验证 CRC 函数可运行且结果在范围内
        crc = crc16_modbus(b"123456789")
        assert 0 <= crc <= 0xFFFF

    def test_crc16_known_value(self):
        # 标准 Modbus CRC16 对 "123456789" 的结果为 0x4B37
        assert crc16_modbus(b"123456789") == 0x4B37

    def test_crc16_bytes_lsb_first(self):
        crc = crc16_modbus(b"123456789")
        low = crc & 0xFF
        high = (crc >> 8) & 0xFF
        assert crc16_bytes(b"123456789") == bytes([low, high])

    def test_verify_crc_ok(self):
        data = b"\x01\x03\x00\x00\x00\x0A"
        frame = append_crc(data)
        assert verify_crc(frame)

    def test_verify_crc_fail(self):
        # 构造一个正确 CRC 的帧，然后破坏 CRC 字节
        data = b"\x01\x03\x00\x00\x00\x0A"
        frame = bytearray(append_crc(data))
        frame[-1] ^= 0xFF  # 翻转最后一个 CRC 字节
        assert not verify_crc(bytes(frame))

    def test_verify_crc_too_short(self):
        assert not verify_crc(b"\x01")
