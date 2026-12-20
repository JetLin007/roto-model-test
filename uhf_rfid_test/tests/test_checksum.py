"""Checksum 校验和算法单元测试."""

from uhf_rfid.checksum import append_checksum, calc_checksum, verify_checksum


class TestCalcChecksum:
    def test_single_byte(self):
        assert calc_checksum(b"\x00") == 0x00
        assert calc_checksum(b"\xFF") == 0xFF
        assert calc_checksum(b"\x01") == 0x01

    def test_multiple_bytes(self):
        # 0x70 + 0x03 + 0x00 = 0x73
        assert calc_checksum(b"\x70\x03\x00") == 0x73

    def test_overflow(self):
        # 累加和超过 255，应取低 8 位
        # 0xFF + 0xFF + 0xFF = 0x2FD -> 0xFD
        assert calc_checksum(b"\xFF\xFF\xFF") == 0xFD

    def test_reset_command(self):
        # Reset 命令: [0xA0, 0x03, 0x00, 0x70]
        # Len = 0x03 表示 payload 长 3 (Addr+Cmd+Data)
        # 实际: Head(0xA0) + Len(0x03) + Addr(0x00) + Cmd(0x70) + Check
        # Check 计算: Head + Len + Addr + Cmd = 0xA0 + 0x03 + 0x00 + 0x70 = 0x113 -> 0x13
        frame_head = bytes([0xA0, 0x03, 0x00, 0x70])
        assert calc_checksum(frame_head) == 0x13


class TestAppendChecksum:
    def test_basic(self):
        data = b"\x00\x72"  # Addr + Cmd
        result = append_checksum(data)
        # Check = 0x00 + 0x72 = 0x72
        assert result == b"\x00\x72\x72"

    def test_with_head(self):
        # 完整命令帧（不含 Check）: Head + Len + Addr + Cmd
        frame = bytes([0xA0, 0x03, 0x00, 0x70])
        full = append_checksum(frame)
        assert len(full) == 5
        assert full[-1] == (0xA0 + 0x03 + 0x00 + 0x70) & 0xFF


class TestVerifyChecksum:
    def test_valid(self):
        # Head(0xA0) + Len(0x03) + Addr(0x00) + Cmd(0x70) + Check
        frame = append_checksum(bytes([0xA0, 0x03, 0x00, 0x70]))
        assert verify_checksum(frame) is True

    def test_invalid(self):
        frame = append_checksum(bytes([0xA0, 0x03, 0x00, 0x70]))
        # 破坏 Check 字节
        broken = frame[:-1] + b"\x00"
        assert verify_checksum(broken) is False

    def test_too_short(self):
        assert verify_checksum(b"") is False
        assert verify_checksum(b"\x00") is False

    def test_get_firmware_response(self):
        # 正常响应 (v1.12): Head + Len(0x05) + Addr + Cmd(0x72) + Major(0x01) + Minor(0x0C) + Check
        raw = bytes([0xA0, 0x05, 0x00, 0x72, 0x01, 0x0C])
        full = append_checksum(raw)
        assert verify_checksum(full) is True
        # 验证 Check 值: 0xA0+0x05+0x00+0x72+0x01+0x0C = 0x124 -> 0x24
        assert full[-1] == 0x24
