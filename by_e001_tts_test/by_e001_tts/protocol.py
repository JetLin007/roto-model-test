"""BY-E001 协议帧构造与解析.

支持两种协议：
1. 自有协议（ProprietaryProtocol）—— 默认协议，4 字节 HEX 指令 + 字符串播报
2. 标准 MODBUS RTU 协议（ModbusProtocol）—— 功能码 01/05/10

所有文本统一使用 GB2312 编码（与模块内部编码一致）。
"""

import struct
from abc import ABC, abstractmethod
from typing import Optional

from .crc import append_crc, verify_crc

# 文本编码
TEXT_ENCODING = "gb2312"

# 自有协议继电器指令
_CMD_RELAY_OPEN = 0x03
_CMD_RELAY_CLOSE = 0x02
_CMD_RELAY_PULSE = 0x05
_CMD_RELAY_READ = 0x04

# 自有协议配置指令前缀
_CMD_VOLUME_SET = bytes([0xCC, 0xDD, 0xFF])
_CMD_POWERON_SET = bytes([0xCC, 0xDD, 0xEE])

# 播报字符串前缀
TTS_PREFIX = "#"


class ProtocolBase(ABC):
    """协议基类，定义帧构造接口."""

    @abstractmethod
    def build_relay_open(self) -> bytes: ...

    @abstractmethod
    def build_relay_close(self) -> bytes: ...

    @abstractmethod
    def build_relay_pulse(self, duration_units: int = 1) -> bytes: ...

    @abstractmethod
    def build_relay_read(self) -> bytes: ...

    @abstractmethod
    def parse_relay_read_response(self, resp: bytes) -> int: ...

    @abstractmethod
    def build_tts(self, text: str) -> bytes: ...

    @abstractmethod
    def build_set_volume(self, level: int) -> bytes: ...

    @abstractmethod
    def build_set_poweron_voice(self, text: str) -> bytes: ...

    @abstractmethod
    def parse_response(self, resp: bytes) -> str:
        """解析响应，返回可读状态字符串（如 OK / OPEN / CLOSED 等）."""
        ...


class ProprietaryProtocol(ProtocolBase):
    """BY-E001 自有协议（默认协议）.

    固定串口参数：9600 8N1。
    继电器指令为 4 字节 HEX；语音播报为以 '#' 开头的 GB2312 字符串。
    """

    # ---- 继电器 ----
    def build_relay_open(self) -> bytes:
        """开继电器: 03 01 FF FF -> 回复 03 01."""
        return bytes([_CMD_RELAY_OPEN, 0x01, 0xFF, 0xFF])

    def build_relay_close(self) -> bytes:
        """关继电器: 02 01 FF FF -> 回复 02 01."""
        return bytes([_CMD_RELAY_CLOSE, 0x01, 0xFF, 0xFF])

    def build_relay_pulse(self, duration_units: int = 1) -> bytes:
        """点动继电器: 05 NN FF FF，NN=1~255（100ms 为单位）.

        Args:
            duration_units: 打开后自动关闭的延时，单位 100ms，取值 1~255。
        """
        if not 1 <= duration_units <= 255:
            raise ValueError("duration_units 取值范围 1~255")
        return bytes([_CMD_RELAY_PULSE, duration_units, 0xFF, 0xFF])

    def build_relay_read(self) -> bytes:
        """读取继电器状态: 04 01 FF FF -> 回复 04 N."""
        return bytes([_CMD_RELAY_READ, 0x01, 0xFF, 0xFF])

    def parse_relay_read_response(self, resp: bytes) -> int:
        """解析读状态响应 04 N，返回 1=开, 0=关."""
        if len(resp) < 2 or resp[0] != _CMD_RELAY_READ:
            raise ValueError(f"无效的继电器状态响应: {resp.hex(' ').upper()}")
        return resp[1]

    # ---- 语音播报 ----
    def build_tts(self, text: str) -> bytes:
        """构造播报指令：以 '#' 开头，GB2312 编码.

        如果 text 未以 '#' 开头，自动添加前缀。
        """
        if not text.startswith(TTS_PREFIX):
            text = TTS_PREFIX + text
        return text.encode(TEXT_ENCODING)

    # ---- 音量设定 ----
    def build_set_volume(self, level: int) -> bytes:
        """设置音量: CC DD FF N，N=0x01~0x0A (1~10)."""
        if not 1 <= level <= 10:
            raise ValueError("音量级别取值范围 1~10")
        return _CMD_VOLUME_SET + bytes([level])

    # ---- 上电语音 ----
    def build_set_poweron_voice(self, text: str) -> bytes:
        """设置上电播报内容: CC DD EE Len Data(GB2312)."""
        data = text.encode(TEXT_ENCODING)
        if len(data) > 255:
            raise ValueError("上电播报内容过长（GB2312 编码后超过 255 字节）")
        return _CMD_POWERON_SET + bytes([len(data)]) + data

    # ---- 响应解析 ----
    def parse_response(self, resp: bytes) -> str:
        """解析自有协议响应.

        Returns:
            'OK' / 'OPEN' / 'CLOSED' / 原始 hex 字符串
        """
        if not resp:
            return "EMPTY"
        text = resp.decode(TEXT_ENCODING, errors="ignore").strip()
        if text.upper() == "OK":
            return "OK"
        # 继电器响应
        if len(resp) >= 2:
            cmd, val = resp[0], resp[1]
            if cmd == _CMD_RELAY_OPEN:
                return "OPEN"
            if cmd == _CMD_RELAY_CLOSE:
                return "CLOSED"
            if cmd == _CMD_RELAY_PULSE:
                return "PULSED"
            if cmd == _CMD_RELAY_READ:
                return "OPEN" if val == 1 else "CLOSED"
        return resp.hex(" ").upper()


class ModbusProtocol(ProtocolBase):
    """标准 MODBUS RTU 协议.

    串口参数：9600 8N1，默认从机地址 0x01。
    功能码：01 读线圈（继电器状态）、05 写单线圈、10 写多寄存器（语音输出）。
    """

    def __init__(self, slave_addr: int = 0x01) -> None:
        if not 1 <= slave_addr <= 247:
            raise ValueError("从机地址取值范围 1~247")
        self.slave_addr = slave_addr

    # ---- 继电器 ----
    def build_relay_open(self) -> bytes:
        """开继电器: 01 05 00 00 FF 00 + CRC."""
        pdu = struct.pack(">BBHHH", self.slave_addr, 0x05, 0x0000, 0xFF00, 0x0000)
        # 01 05 00 00 FF 00  -- 注意最后 0000 是数量占位，按文档开继电器
        # 文档示例: 01 05 00 00 FF 00 8C 3A
        frame = bytes([self.slave_addr, 0x05, 0x00, 0x00, 0xFF, 0x00])
        return append_crc(frame)

    def build_relay_close(self) -> bytes:
        """关继电器: 01 05 00 00 00 00 + CRC."""
        frame = bytes([self.slave_addr, 0x05, 0x00, 0x00, 0x00, 0x00])
        return append_crc(frame)

    def build_relay_pulse(self, duration_units: int = 1) -> bytes:
        """Modbus 协议无点动指令，用 开+延时关 模拟（此处仅返回开指令）.

        点动功能建议使用自有协议。若使用 Modbus，可先开再关，中间由调用方延时。
        """
        if not 1 <= duration_units <= 255:
            raise ValueError("duration_units 取值范围 1~255")
        return self.build_relay_open()

    def build_relay_read(self) -> bytes:
        """读继电器状态: 01 01 00 00 00 01 + CRC（读 1 个线圈）."""
        frame = bytes([self.slave_addr, 0x01, 0x00, 0x00, 0x00, 0x01])
        return append_crc(frame)

    def parse_relay_read_response(self, resp: bytes) -> int:
        """解析 FC01 响应: addr 01 byte_count data crc.

        返回 1=开, 0=关。
        """
        if len(resp) < 5 or not verify_crc(resp):
            raise ValueError(f"无效的 Modbus 读线圈响应: {resp.hex(' ').upper()}")
        if resp[1] & 0x80:
            raise ValueError(f"Modbus 异常响应: {resp.hex(' ').upper()}")
        byte_count = resp[2]
        data = resp[3 : 3 + byte_count]
        # 第 0 位为继电器状态
        return 1 if (data[0] & 0x01) else 0

    # ---- 语音播报 ----
    def build_tts(self, text: str) -> bytes:
        """构造 FC10 语音输出帧.

        格式: addr 10 00 00 00 00 N Data(GB2312) CRC16
        寄存器起始地址和数量按文档说明可任意填写，使用 00 00 00 00。
        """
        if not text.startswith(TTS_PREFIX):
            text = TTS_PREFIX + text
        data = text.encode(TEXT_ENCODING)
        if len(data) > 255:
            raise ValueError("播报内容过长（GB2312 编码后超过 255 字节）")
        frame = bytes([self.slave_addr, 0x10, 0x00, 0x00, 0x00, 0x00, len(data)]) + data
        return append_crc(frame)

    # ---- 音量设定 ----
    def build_set_volume(self, level: int) -> bytes:
        """Modbus 协议无直接音量设定寄存器，使用内置 [vN] 标记播报.

        若需设置全局音量，建议使用自有协议的 CC DD FF N 指令。
        此处在 Modbus 下返回一个空帧并抛出异常提示。
        """
        raise NotImplementedError(
            "Modbus 协议不支持直接设定全局音量，"
            "请使用自有协议 (CC DD FF N) 或在播报内容中加入 [vN] 标记"
        )

    # ---- 上电语音 ----
    def build_set_poweron_voice(self, text: str) -> bytes:
        """Modbus 协议不支持设置上电语音，请使用自有协议."""
        raise NotImplementedError("Modbus 协议不支持设置上电语音，请使用自有协议")

    # ---- 响应解析 ----
    def parse_response(self, resp: bytes) -> str:
        """解析 Modbus 响应."""
        if not resp:
            return "EMPTY"
        if not verify_crc(resp):
            return f"BAD_CRC: {resp.hex(' ').upper()}"
        func = resp[1]
        if func & 0x80:
            return f"EXCEPTION(0x{func:02X}, code=0x{resp[2]:02X})"
        if func == 0x01:
            val = self.parse_relay_read_response(resp)
            return "OPEN" if val else "CLOSED"
        if func == 0x05:
            val = int.from_bytes(resp[4:6], "big")
            return "OPEN" if val == 0xFF00 else "CLOSED"
        if func == 0x10:
            return "OK"
        return resp.hex(" ").upper()
