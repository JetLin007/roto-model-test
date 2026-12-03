"""协议帧编解码.

帧格式（文档第 5 节）:
    字段      长度(byte)  说明
    帧头      1          0xF1
    总长度    2          后续数据长度（type + payload + CRC）
    消息类型  1          0x01 普通消息、0x02 心跳
    Payload   N          JSON 序列化内容（UTF-8）
    校验      2          CRC16/MODBUS（type + payload 的校验，低字节在前）

注意：CRC 计算范围 = 消息类型(1) + Payload(N)，不包含帧头和长度字段。
总长度 = 1 (type) + N (payload) + 2 (crc)
"""

import json
import struct
from dataclasses import dataclass
from enum import IntEnum
from typing import Any

from .crc import crc16_bytes, verify_crc

# 帧头
FRAME_HEADER = 0xF1


class MessageType(IntEnum):
    """消息类型."""

    NORMAL = 0x01      # 普通消息
    HEARTBEAT = 0x02   # 心跳


@dataclass
class Frame:
    """协议帧数据结构."""

    msg_type: MessageType
    payload: bytes  # JSON 序列化后的原始字节（UTF-8）

    @property
    def payload_json(self) -> Any:
        """将 payload 解析为 JSON 对象."""
        return json.loads(self.payload.decode("utf-8"))

    def to_dict(self) -> dict:
        return {
            "msg_type": int(self.msg_type),
            "payload": self.payload_json,
        }


def encode_frame(msg_type: MessageType, payload_obj: Any) -> bytes:
    """将消息类型与 JSON 对象编码为完整帧字节.

    Args:
        msg_type: 消息类型。
        payload_obj: 可序列化为 JSON 的对象（dict/list 等）。

    Returns:
        完整的帧字节（含帧头、长度、类型、payload、CRC）。
    """
    if isinstance(payload_obj, (bytes, bytearray)):
        payload_bytes = bytes(payload_obj)
    else:
        payload_bytes = json.dumps(
            payload_obj, ensure_ascii=False, separators=(",", ":")
        ).encode("utf-8")

    # 长度 = type(1) + payload(N) + crc(2)
    total_len = 1 + len(payload_bytes) + 2
    header = struct.pack("<B H B", FRAME_HEADER, total_len, int(msg_type))
    # CRC 计算：仅 payload（不含 type），低字节在前
    crc = crc16_bytes(payload_bytes)
    return header + payload_bytes + crc


def decode_frame(data: bytes) -> Frame:
    """从字节流中解码一个帧.

    Args:
        data: 完整的帧字节。

    Returns:
        Frame 对象。

    Raises:
        ValueError: 帧头错误、长度不匹配或 CRC 校验失败。
    """
    if len(data) < 6:  # 最小帧：头(1)+长度(2)+类型(1)+空payload+CRC(2) = 6
        raise ValueError(f"数据长度不足，无法解析帧: {len(data)} 字节")
    if data[0] != FRAME_HEADER:
        raise ValueError(f"帧头错误: 期望 0x{FRAME_HEADER:02X}，实际 0x{data[0]:02X}")

    total_len = struct.unpack("<H", data[1:3])[0]
    msg_type = data[3]
    payload_len = total_len - 1 - 2  # total_len = type(1) + payload + crc(2)

    # 帧头(1) + 总长度(2) + total_len = 3 + total_len
    expected_total = 3 + total_len
    if len(data) < expected_total:
        raise ValueError(
            f"帧数据不完整：期望 {expected_total} 字节，实际 {len(data)} 字节"
        )

    payload = data[4 : 4 + payload_len]
    crc = data[4 + payload_len : 4 + payload_len + 2]
    # CRC 校验范围：仅 payload（不含 type）
    if crc16_bytes(payload) != bytes(crc):
        raise ValueError("CRC 校验失败")

    return Frame(msg_type=MessageType(msg_type), payload=bytes(payload))


def find_frame_in_buffer(buffer: bytes) -> tuple[bytes, bytes]:
    """从接收缓冲区中查找并提取一个完整帧.

    扫描缓冲区寻找帧头 0xF1，按长度字段判断帧是否完整。

    Args:
        buffer: 接收到的原始字节流。

    Returns:
        (frame_bytes, remaining_buffer)
        frame_bytes 为完整帧（可能为空 bytes 表示未找到完整帧）。
    """
    start = 0
    while start < len(buffer):
        idx = buffer.find(bytes([FRAME_HEADER]), start)
        if idx < 0:
            return b"", buffer[-1:] if buffer else b""  # 保留最后字节以防帧头跨包
        # 检查是否有足够字节读取长度
        if idx + 4 > len(buffer):
            return b"", buffer[idx:]
        total_len = struct.unpack("<H", buffer[idx + 1 : idx + 3])[0]
        frame_size = 3 + total_len  # 帧头(1) + 总长度(2) + total_len
        if len(buffer) >= idx + frame_size:
            frame = buffer[idx : idx + frame_size]
            remaining = buffer[idx + frame_size :]
            return frame, remaining
        else:
            # 帧不完整，等待更多数据
            return b"", buffer[idx:]
    return b"", b""
