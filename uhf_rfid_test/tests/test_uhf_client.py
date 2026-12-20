"""UhfClient 协议层单元测试（Mock 串口）."""

from unittest.mock import MagicMock

import pytest

from uhf_rfid.checksum import append_checksum
from uhf_rfid.uhf_client import (
    FRAME_HEAD,
    Cmd,
    UhfClient,
    UhfError,
    UhfFrame,
    UhfTimeoutError,
    decode_response,
    encode_command,
)


def _make_command_frame(address: int, cmd: int, data: bytes = b"") -> bytes:
    """构造上位机命令帧."""
    payload = bytes([address & 0xFF, cmd & 0xFF]) + data
    length = len(payload)
    head = bytes([FRAME_HEAD, length])
    return append_checksum(head + payload)


def _make_response_frame(address: int, cmd: int, data: bytes = b"") -> bytes:
    """构造读写器响应帧."""
    return _make_command_frame(address, cmd, data)


# ---------- UhfFrame 编解码 ----------
class TestUhfFrame:
    def test_encode_simple(self):
        # Reset 命令: Addr=0x00, Cmd=0x70, Data=无
        frame = UhfFrame(address=0x00, cmd=0x70).to_bytes()
        # Head(0xA0) Len(0x02) Addr(0x00) Cmd(0x70) Check
        expected = _make_command_frame(0x00, 0x70)
        assert frame == expected

    def test_encode_with_data(self):
        # SetPower: Addr=0x00, Cmd=0x76, Data=[20]
        frame = UhfFrame(address=0x00, cmd=0x76, data=bytes([20])).to_bytes()
        expected = _make_command_frame(0x00, 0x76, bytes([20]))
        assert frame == expected

    def test_decode_response(self):
        # GetFirmware 响应 v1.12: Data=[0x01, 0x0C]
        raw = _make_response_frame(0x00, 0x72, bytes([0x01, 0x0C]))
        frame = UhfFrame.from_bytes(raw)
        assert frame.address == 0x00
        assert frame.cmd == 0x72
        assert frame.data == bytes([0x01, 0x0C])

    def test_decode_wrong_head(self):
        raw = _make_response_frame(0x00, 0x72)
        raw = b"\x00" + raw[1:]  # 破坏帧头
        with pytest.raises(UhfError, match="帧头错误"):
            UhfFrame.from_bytes(raw)

    def test_decode_bad_checksum(self):
        raw = _make_response_frame(0x00, 0x72)
        raw = raw[:-1] + b"\x00"
        with pytest.raises(UhfError, match="校验失败"):
            UhfFrame.from_bytes(raw)

    def test_decode_too_short(self):
        with pytest.raises(UhfError):
            UhfFrame.from_bytes(b"\xA0\x03")


# ---------- encode_command / decode_response ----------
class TestEncodeDecodeHelpers:
    def test_encode_command(self):
        frame = encode_command(0x00, 0x70)
        assert frame[0] == 0xA0
        assert frame[1] == 0x02  # Len = Addr(1) + Cmd(1) = 2
        assert frame[2] == 0x00  # Addr
        assert frame[3] == 0x70  # Cmd

    def test_decode_response(self):
        raw = _make_response_frame(0x00, 0x72, bytes([0x01, 0x0C]))
        frame = decode_response(raw)
        assert frame.cmd == 0x72
        assert frame.data == bytes([0x01, 0x0C])


# ---------- UhfClient 收发 ----------
class TestUhfClientSendReceive:
    def setup_method(self):
        self.client = UhfClient(port="COM99", timeout=0.1)
        self.client._ser = MagicMock()
        self.client._ser.is_open = True
        self.client._ser.in_waiting = 0

    def test_send_command_get_firmware(self):
        # 构造响应帧: GetFirmware 成功, Data=[0x00(ErrorCode=OK), 0x01(Major), 0x0C(Minor)]
        resp_data_with_err = bytes([0x00, 0x01, 0x0C])  # 含 ErrorCode 原始响应
        resp_frame = _make_response_frame(0x00, 0x72, resp_data_with_err)

        # Mock: 第一次读取帧头 (0xA0), 第二次读剩余
        self.client._ser.read.side_effect = [
            b"\xA0",                                    # Head
            resp_frame[1:4],                            # Len + Addr + Cmd
            resp_frame[4:],                              # Data + Check
        ]

        resp = self.client.send_command(Cmd.GET_FIRMWARE)
        assert resp.cmd == 0x72
        # 成功时 ErrorCode 被剥离，resp.data 只剩纯数据
        assert resp.data == bytes([0x01, 0x0C])  # Major + Minor

        # 验证发送帧
        sent = self.client._ser.write.call_args[0][0]
        expected_sent = _make_command_frame(0x00, 0x72)
        assert sent == expected_sent

    def test_send_command_device_error(self):
        # 设备返回错误 ErrorCode=0x06 (NoTag)
        resp_data = bytes([0x06])
        resp_frame = _make_response_frame(0x00, 0x80, resp_data)

        self.client._ser.read.side_effect = [
            b"\xA0",
            resp_frame[1:4],
            resp_frame[4:],
        ]

        with pytest.raises(UhfError, match="NoTag") as exc_info:
            self.client.send_command(Cmd.INVENTORY)
        assert exc_info.value.error_code == 0x06
        assert exc_info.value.cmd == 0x80

    def test_send_command_timeout_retry(self):
        # 全部返回空，触发超时重试，最终失败
        self.client.retries = 1
        self.client._ser.read.return_value = b""
        self.client._ser.in_waiting = 0

        with pytest.raises(UhfTimeoutError):
            self.client.send_command(Cmd.RESET)

        # 初始命令调用了一次，重试又调用了一次
        assert self.client._ser.write.call_count == 2

    def test_send_command_success_after_retry(self):
        self.client.retries = 1
        # 第一次超时，第二次成功
        resp_data = bytes([0x00])  # ErrorCode=OK
        resp_frame = _make_response_frame(0x00, 0x70, resp_data)

        # 第一次 read 返回空（模拟超时），第二次返回正常响应
        read_call_count = [0]

        def mock_read(n):
            read_call_count[0] += 1
            if read_call_count[0] <= 1:
                return b""
            if read_call_count[0] == 2:
                return b"\xA0"
            if read_call_count[0] == 3:
                return resp_frame[1:4]
            return resp_frame[4:]

        self.client._ser.read.side_effect = mock_read

        resp = self.client.send_command(Cmd.RESET)
        assert resp.cmd == 0x70

    def test_send_expect_response_false(self):
        # reset 命令不需要等待响应
        self.client.send_command(Cmd.RESET, expect_response=False)
        sent = self.client._ser.write.call_args[0][0]
        assert sent[3] == 0x70  # Cmd=RESET
        # 没有调用 read
        self.client._ser.read.assert_not_called()
