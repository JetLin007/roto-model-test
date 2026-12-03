"""BY-E001 RS485-TTS 合成语音模块 Python 测试工程.

支持两种协议：
1. 自有协议（默认，4 字节 HEX 指令 + 字符串播报）
2. 标准 MODBUS RTU 协议（功能码 01/05/10）

参考文档：BY-E001 RS485-TTS合成语音模块使用说明书 V1.2
"""

from .protocol import (
    ProprietaryProtocol,
    ModbusProtocol,
    ProtocolBase,
)
from .tts_module import ByE001Module, RelayState, Speaker
from .crc import crc16_modbus, crc16_bytes, verify_crc, append_crc

__all__ = [
    "ByE001Module",
    "RelayState",
    "Speaker",
    "ProprietaryProtocol",
    "ModbusProtocol",
    "ProtocolBase",
    "crc16_modbus",
    "crc16_bytes",
    "verify_crc",
    "append_crc",
]
