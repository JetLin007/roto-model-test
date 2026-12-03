"""CRC16 校验测试."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from remote_ctrl.crc import crc16_modbus, crc16_bytes, verify_crc, append_crc


class TestCrc16:
    """CRC16-Modbus 正确性测试."""

    def test_known_vector_1(self):
        """经典测试向量: 01 03 00 00 00 01 → CRC = 84 0A (低字节在前)."""
        data = bytes.fromhex("01 03 00 00 00 01")
        crc = crc16_modbus(data)
        assert crc == 0x0A84  # 整数形式（高字节在前）

    def test_known_vector_2(self):
        data = bytes.fromhex("01 03 00 00 00 01")
        crc_bytes = crc16_bytes(data)
        assert crc_bytes == bytes.fromhex("84 0A")

    def test_verify_crc_good(self):
        frame = bytes.fromhex("01 03 00 00 00 01 84 0A")
        assert verify_crc(frame) is True

    def test_verify_crc_bad(self):
        frame = bytes.fromhex("01 03 00 00 00 01 84 0B")  # 最后一位错
        assert verify_crc(frame) is False

    def test_verify_crc_too_short(self):
        assert verify_crc(b"01") is False

    def test_append_crc(self):
        data = bytes.fromhex("01 03 00 00 00 01")
        frame = append_crc(data)
        assert len(frame) == 8
        assert verify_crc(frame)

    def test_empty_data(self):
        assert crc16_modbus(b"") == 0xFFFF

    def test_single_byte(self):
        """单字节 CRC 校验（验证实现可处理单字节输入）."""
        crc = crc16_modbus(b"\x00")
        # 只要不抛异常且在 16 位范围内即可
        assert 0 <= crc <= 0xFFFF
        # 与空数据不同
        assert crc != crc16_modbus(b"")
