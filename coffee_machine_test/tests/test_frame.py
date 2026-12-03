"""帧编解码测试（对照文档第 5 节）."""

import json
import struct

import pytest

from coffee_protocol.crc import crc16_bytes
from coffee_protocol.frame import (
    FRAME_HEADER,
    Frame,
    MessageType,
    decode_frame,
    encode_frame,
    find_frame_in_buffer,
)


class TestEncodeFrame:
    def test_heartbeat_frame(self):
        # 心跳帧：type=0x02, payload={"cmd":"heartBeat"}
        frame = encode_frame(MessageType.HEARTBEAT, {"cmd": "heartBeat"})
        assert frame[0] == FRAME_HEADER
        total_len = struct.unpack("<H", frame[1:3])[0]
        assert frame[3] == 0x02
        # 校验 CRC（仅 payload，不含 type）
        crc_data = frame[4:-2]
        assert crc16_bytes(crc_data) == frame[-2:]
        # 解析回 JSON
        decoded = decode_frame(frame)
        assert decoded.payload_json == {"cmd": "heartBeat"}

    def test_normal_message_frame(self):
        payload = {"cmd": "machineStatus"}
        frame = encode_frame(MessageType.NORMAL, payload)
        assert frame[0] == FRAME_HEADER
        assert frame[3] == 0x01
        decoded = decode_frame(frame)
        assert decoded.payload_json == payload

    def test_total_length_field(self):
        # 总长度 = type(1) + payload(N) + crc(2)
        payload = {"cmd": "heartBeat"}
        frame = encode_frame(MessageType.HEARTBEAT, payload)
        total_len = struct.unpack("<H", frame[1:3])[0]
        payload_bytes = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        assert total_len == 1 + len(payload_bytes) + 2

    def test_crc_covers_payload_only(self):
        payload = {"a": 1}
        frame = encode_frame(MessageType.NORMAL, payload)
        # CRC 计算范围：仅 payload（不含 type）
        expected_crc_data = json.dumps(
            payload, ensure_ascii=False, separators=(",", ":")
        ).encode("utf-8")
        assert crc16_bytes(expected_crc_data) == frame[-2:]


class TestDecodeFrame:
    def test_decode_heartbeat(self):
        frame = encode_frame(MessageType.HEARTBEAT, {"cmd": "heartBeat"})
        decoded = decode_frame(frame)
        assert decoded.msg_type == MessageType.HEARTBEAT
        assert decoded.payload_json["cmd"] == "heartBeat"

    def test_bad_header(self):
        frame = encode_frame(MessageType.NORMAL, {"cmd": "x"})
        bad = bytes([0x00]) + frame[1:]
        with pytest.raises(ValueError, match="帧头错误"):
            decode_frame(bad)

    def test_bad_crc(self):
        frame = bytearray(encode_frame(MessageType.NORMAL, {"cmd": "x"}))
        frame[-1] ^= 0xFF  # 破坏 CRC
        with pytest.raises(ValueError, match="CRC"):
            decode_frame(bytes(frame))

    def test_too_short(self):
        with pytest.raises(ValueError):
            decode_frame(b"\xF1\x00\x01\x01")


class TestFindFrame:
    def test_complete_frame(self):
        frame = encode_frame(MessageType.HEARTBEAT, {"cmd": "heartBeat"})
        extracted, remaining = find_frame_in_buffer(frame)
        assert extracted == frame
        assert remaining == b""

    def test_frame_with_prefix_garbage(self):
        frame = encode_frame(MessageType.NORMAL, {"cmd": "x"})
        buf = b"\x00\x01\x02" + frame
        extracted, remaining = find_frame_in_buffer(buf)
        assert extracted == frame
        assert remaining == b""

    def test_incomplete_frame(self):
        frame = encode_frame(MessageType.NORMAL, {"cmd": "x"})
        buf = frame[:-3]  # 截断
        extracted, remaining = find_frame_in_buffer(buf)
        assert extracted == b""
        assert remaining == buf

    def test_multiple_frames(self):
        f1 = encode_frame(MessageType.HEARTBEAT, {"cmd": "heartBeat"})
        f2 = encode_frame(MessageType.NORMAL, {"cmd": "machineStatus"})
        buf = f1 + f2
        extracted1, rem = find_frame_in_buffer(buf)
        assert extracted1 == f1
        extracted2, rem2 = find_frame_in_buffer(rem)
        assert extracted2 == f2
        assert rem2 == b""
