"""pylon_client.py 单元测试（使用 MagicMock 模拟 serial.Serial）."""

from unittest.mock import MagicMock

import pytest

from pylon_bms.checksum import (
    frame_checksum_from_members,
    hex_encode,
    make_length,
)
from pylon_bms.pylon_client import (
    CID1_BATTERY_DATA,
    RTN_OK,
    SOI,
    PylonClient,
    PylonError,
    PylonRtnError,
    PylonTimeoutError,
    build_frame,
    parse_frame,
)


# ============================================================
# 辅助：构造真实的响应帧
# ============================================================

def make_response_frame(
    adr: int = 2,
    rtn: int = RTN_OK,
    info: bytes = b"",
    ver: int = 0x20,
    cid1: int = CID1_BATTERY_DATA,
) -> bytes:
    """构造一个合法的 PYLON 响应帧."""
    return build_frame(ver, adr, cid1, rtn, info)


class TestBuildFrame:
    def test_basic(self):
        frame = build_frame(0x22, 1, 0x46, 0x42, bytes([0xFF]))
        # 帧必须以 SOI 开头、EOI 结尾
        assert frame[0] == SOI
        assert frame[-1] == 0x0D
        # VER=0x22 → ASCII '22'
        assert frame[1:3] == b"22"
        # ADR=1 → ASCII '01'
        assert frame[3:5] == b"01"
        # CID1=0x46 → '46'
        assert frame[5:7] == b"46"
        # CID2=0x42 → '42'
        assert frame[7:9] == b"42"
        # INFO 是 0xFF → HEX 'FF'（2 字节）
        assert frame[13:15] == b"FF"

    def test_empty_info(self):
        frame = build_frame(0x22, 1, 0x46, 0x42, b"")
        # INFO 为空 → lenid=0 → LENGTH 应对应 0
        assert frame[13:13] == b""  # len 0 slice 正确
        # 帧整体应可 parse
        parsed = parse_frame(frame)
        assert parsed["info_raw"] == b""

    def test_frame_roundtrip(self):
        """build_frame → parse_frame 应一致."""
        for ver in [0x22]:
            for adr in [1, 2, 0x0A]:
                for cid2 in [0x42, 0x44, 0x4F, 0x93]:
                    info = bytes([i for i in range(min(cid2 % 4 + 1, 3))])
                    frame = build_frame(ver, adr, CID1_BATTERY_DATA, cid2, info)
                    parsed = parse_frame(frame)
                    assert parsed["ver"] == ver
                    assert parsed["adr"] == adr
                    assert parsed["cid1"] == CID1_BATTERY_DATA
                    assert parsed["cid2"] == cid2
                    assert parsed["info_raw"] == info
                    assert parsed["lchksum_ok"]
                    assert parsed["chksum_ok"]

    def test_invalid_adr(self):
        with pytest.raises(ValueError):
            build_frame(0x22, 0, 0x46, 0x42, b"")
        with pytest.raises(ValueError):
            build_frame(0x22, 255, 0x46, 0x42, b"")


class TestParseFrame:
    def test_malformed_no_soi(self):
        with pytest.raises(PylonError):
            parse_frame(b"02464200\r")

    def test_malformed_no_eoi(self):
        with pytest.raises(PylonError):
            parse_frame(b"~2002464200FF0000")


class TestPylonClientMock:
    """用 MagicMock 模拟串口读写."""

    def _make_client(self) -> PylonClient:
        return PylonClient(port="MOCK", baudrate=9600, timeout=0.01, retries=0)

    def test_open_close(self):
        client = self._make_client()
        client._ser = MagicMock()
        client._ser.is_open = True
        assert client.is_open
        client.close()
        assert not client.is_open

    def test_send_command_ok(self):
        client = self._make_client()
        ser = MagicMock()
        client._ser = ser

        # 构造一个模拟响应帧：CID2=0x4F (version), INFO=b'\x20\x05'
        # 命令帧: SOI + VER + ADR + CID1 + CID2 + LEN + INFO + CHK + EOI
        resp_frame = make_response_frame(adr=2, rtn=RTN_OK, info=b"\x20\x05")

        # _read_response 依次调 _read_exact(1), _read_exact(12), _read_exact(lenid+5)
        # 这里直接让 read 返回完整帧
        all_data = bytearray()
        idx = [0]

        def fake_read(n):
            if idx[0] >= len(resp_frame):
                return b""
            chunk = resp_frame[idx[0] : idx[0] + n]
            idx[0] += len(chunk)
            return bytes(chunk)

        ser.read = fake_read

        resp = client.send_command(0x46, 0x4F, b"")
        assert resp["cid2"] == RTN_OK
        assert resp["info_raw"] == b"\x20\x05"
        assert resp["lchksum_ok"]
        assert resp["chksum_ok"]

    def test_send_command_rtn_error(self):
        client = self._make_client()
        ser = MagicMock()
        client._ser = ser

        # 响应帧：CID2=0x06 (INFO 无效)
        resp_frame = make_response_frame(adr=2, rtn=0x06, info=b"")
        idx = [0]

        def fake_read(n):
            chunk = resp_frame[idx[0] : idx[0] + n]
            idx[0] += len(chunk)
            return bytes(chunk)

        ser.read = fake_read

        with pytest.raises(PylonRtnError) as exc_info:
            client.send_command(0x46, 0x4F, b"")
        assert "INFO 数据无效" in str(exc_info.value) or "0x06" in str(exc_info.value)

    def test_send_command_timeout(self):
        client = self._make_client()
        ser = MagicMock()
        client._ser = ser
        ser.read.return_value = b""
        with pytest.raises(PylonTimeoutError):
            client.send_command(0x46, 0x4F, b"")

    def test_get_analog_convenience(self):
        client = self._make_client()
        ser = MagicMock()
        client._ser = ser

        # 模拟 0x42 响应：构造一个简单的 analog INFO
        import struct

        cells = 3
        temps = 2
        # 固定头 + 模拟量 + 数组
        buf = bytearray()
        buf.append(2)  # command=2 (主机自己)
        buf.extend(struct.pack(">H", cells))
        buf.extend(struct.pack(">H", temps))
        buf.extend(struct.pack(">H", 4800))   # 48.00 V
        buf.extend(struct.pack(">h", 500))    # 5.00 A 充电
        buf.extend(struct.pack(">H", 100))    # 100 Ah 剩余
        buf.extend(struct.pack(">H", 100))    # 100 Ah 总
        buf.extend(struct.pack(">H", 8000))   # 80.00% SOC
        buf.extend(struct.pack(">H", 10000))  # 100.00% SOH
        buf.extend(struct.pack(">H", 42))     # 循环数
        buf.extend(struct.pack(">h", 240))    # 功率 ×0.1 → 24.0 W
        buf.extend(struct.pack(">H", 0))      # run_state
        for v in [3200, 3210, 3190]:          # 3 个单体 ×0.001
            buf.extend(struct.pack(">h", v))
        for t in [25, 26]:                    # 2 个温度
            buf.extend(struct.pack(">h", t))

        resp_frame = make_response_frame(adr=2, rtn=RTN_OK, info=bytes(buf))
        idx = [0]

        def fake_read(n):
            chunk = resp_frame[idx[0] : idx[0] + n]
            idx[0] += len(chunk)
            return bytes(chunk)

        ser.read = fake_read
        resp = client.get_analog(target=0xFF, slave_id=2)
        assert resp["cid2"] == RTN_OK
