"""Modbus CRC16 校验实现（标准 Modbus 多项式 0xA001）."""

from typing import Union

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
    """计算 Modbus CRC16，返回 16 位整数."""
    crc = 0xFFFF
    for b in data:
        crc = (crc >> 8) ^ _CRC_TABLE[(crc ^ b) & 0xFF]
    return crc & 0xFFFF


def crc16_bytes(data: Union[bytes, bytearray, list[int]]) -> bytes:
    """计算 Modbus CRC16，返回低字节在前的 2 字节."""
    crc = crc16_modbus(data)
    return bytes([crc & 0xFF, (crc >> 8) & 0xFF])


def verify_crc(frame: Union[bytes, bytearray]) -> bool:
    """校验一帧数据末尾 2 字节 CRC 是否正确."""
    if len(frame) < 4:
        return False
    return crc16_bytes(frame[:-2]) == bytes(frame[-2:])


def append_crc(data: Union[bytes, bytearray, list[int]]) -> bytes:
    """在数据末尾追加 2 字节 CRC."""
    return bytes(data) + crc16_bytes(data)
