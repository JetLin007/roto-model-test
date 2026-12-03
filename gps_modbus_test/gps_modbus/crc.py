"""Modbus-RTU CRC16 校验实现.

使用标准 Modbus 多项式 0xA001（0x8005 的反转形式），
初始值 0xFFFF，结果低字节在前、高字节在后。
"""

from typing import Union

# 预计算的 CRC16 查找表（Modbus），以空间换时间
_CRC_TABLE = []
for _i in range(256):
    _crc = _i
    for _ in range(8):
        if _crc & 0x0001:
            _crc = (_crc >> 1) ^ 0xA001
        else:
            _crc >>= 1
    _CRC_TABLE.append(_crc & 0xFFFF)


def crc16_modbus(data: Union[bytes, bytearray, list[int]]) -> int:
    """计算 Modbus CRC16，返回 16 位整数.

    Args:
        data: 字节序列（不含 CRC 字段）。

    Returns:
        16 位 CRC 值（范围 0x0000 ~ 0xFFFF）。
    """
    crc = 0xFFFF
    for b in data:
        crc = (crc >> 8) ^ _CRC_TABLE[(crc ^ b) & 0xFF]
    return crc & 0xFFFF


def crc16_bytes(data: Union[bytes, bytearray, list[int]]) -> bytes:
    """计算 Modbus CRC16，返回低字节在前的 2 字节.

    Args:
        data: 字节序列（不含 CRC 字段）。

    Returns:
        2 字节 CRC，顺序为 [低字节, 高字节]。
    """
    crc = crc16_modbus(data)
    return bytes([crc & 0xFF, (crc >> 8) & 0xFF])


def verify_crc(frame: Union[bytes, bytearray]) -> bool:
    """校验一帧 Modbus-RTU 数据的 CRC 是否正确.

    Args:
        frame: 完整帧（含末尾 2 字节 CRC）。

    Returns:
        True 表示校验通过。
    """
    if len(frame) < 4:
        return False
    payload = frame[:-2]
    return crc16_bytes(payload) == bytes(frame[-2:])


def append_crc(data: Union[bytes, bytearray, list[int]]) -> bytes:
    """在数据末尾追加 2 字节 CRC，返回完整帧.

    Args:
        data: 待发送的数据（不含 CRC）。

    Returns:
        追加了 CRC 的完整字节帧。
    """
    return bytes(data) + crc16_bytes(data)
