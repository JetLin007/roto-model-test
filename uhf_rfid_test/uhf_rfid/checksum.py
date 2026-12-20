"""UHFReader288 校验和算法.

UHFReader288 使用简单的 1 字节累加和（Checksum），
即除校验和本身外，所有字节的累加和取低 8 位。

与 Modbus CRC16 不同，这里是加法而非异或。
"""

from typing import Union


def calc_checksum(data: Union[bytes, bytearray, list[int]]) -> int:
    """计算校验和：所有字节累加和取低 8 位.

    Args:
        data: 待校验的字节序列（不含校验和字段）。

    Returns:
        1 字节校验和（0x00 ~ 0xFF）。
    """
    s = 0
    for b in data:
        s = (s + b) & 0xFF
    return s


def append_checksum(data: Union[bytes, bytearray, list[int]]) -> bytes:
    """在数据末尾追加 1 字节校验和，返回完整帧.

    Args:
        data: 不含校验和的数据。

    Returns:
        追加了校验和的完整字节序列。
    """
    data_bytes = bytes(data)
    return data_bytes + bytes([calc_checksum(data_bytes)])


def verify_checksum(frame: Union[bytes, bytearray]) -> bool:
    """校验完整帧末尾的 Checksum 字节是否正确.

    Args:
        frame: 完整帧（含末尾 1 字节校验和）。

    Returns:
        True 表示校验通过。
    """
    if len(frame) < 2:
        return False
    payload = frame[:-1]
    expected = frame[-1]
    return calc_checksum(payload) == expected
