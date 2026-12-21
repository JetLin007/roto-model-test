"""PYLON 485 协议两级校验实现.

LCHKSUM（长度校验）：LENID 低 12bit 的 3 个 nibble 分段求和，mod 16 取反加 1。
CHKSUM（帧校验）：除 SOI/EOI/CHKSUM 外所有 ASCII 值累加，mod 65536 取反加 1。
"""

from typing import Union


# ---------- HEX-ASCII 编解码 ----------

def hex_encode(data: Union[bytes, bytearray, list[int]]) -> bytes:
    """将二进制字节序列编码为 HEX-ASCII 字符串（每个字节输出 2 个 ASCII 字符）.

    Args:
        data: 二进制数据。

    Returns:
        大写 HEX-ASCII 字节串。例如 b'\\x46\\x42' -> b'4642'
    """
    return b"".join(f"{b:02X}".encode("ascii") for b in data)


def hex_decode(data: Union[bytes, bytearray, str]) -> bytes:
    """将 HEX-ASCII 字节串解码为二进制.

    Args:
        data: HEX-ASCII 数据，如 b'4642' 或 '4642'。

    Returns:
        二进制数据。

    Raises:
        ValueError: 输入长度不是偶数或包含非法字符。
    """
    if isinstance(data, str):
        data = data.encode("ascii")
    if len(data) % 2 != 0:
        raise ValueError(f"HEX 数据长度必须为偶数，当前 {len(data)}")
    try:
        return bytes.fromhex(data.decode("ascii"))
    except ValueError as e:
        raise ValueError(f"非法 HEX 字符: {e}") from e


# ---------- LENGTH / LCHKSUM ----------

def lchksum(lenid: int) -> int:
    """计算 LCHKSUM 校验码.

    算法：将 LENID（低 12 bit）拆成 3 个 4 bit nibble：
        D11~D8, D7~D4, D3~D0 → 分别求和 → mod 16 → 取反 → +1
        等价于: (16 - sum(nibbles) % 16) % 16

    Args:
        lenid: INFO 的 HEX-ASCII 字节数（0~4095）。

    Returns:
        4 bit LCHKSUM（0~15）。
    """
    if not 0 <= lenid <= 0xFFF:
        raise ValueError(f"LENID 范围 0~4095，当前 {lenid}")
    n0 = (lenid >> 8) & 0x0F
    n1 = (lenid >> 4) & 0x0F
    n2 = lenid & 0x0F
    nibble_sum = (n0 + n1 + n2) & 0x0F
    return (-nibble_sum) & 0x0F  # mod 16 取反加 1


def make_length(lenid: int) -> int:
    """组装完整的 16 bit LENGTH 字段.

    高 4 bit = LCHKSUM，低 12 bit = LENID。

    Args:
        lenid: INFO 的 HEX-ASCII 字节数。

    Returns:
        16 bit LENGTH 整数值。
    """
    ck = lchksum(lenid)
    return (ck << 12) | (lenid & 0xFFF)


def split_length(length: int) -> tuple[int, int]:
    """拆分 LENGTH 字段为 (lchksum, lenid).

    Args:
        length: 16 bit LENGTH 整数值。

    Returns:
        (lchksum 4bit, lenid 12bit)。
    """
    lch = (length >> 12) & 0x0F
    lid = length & 0xFFF
    return lch, lid


def verify_length(length: int) -> bool:
    """校验 LENGTH 字段的 LCHKSUM 是否正确.

    Args:
        length: 16 bit LENGTH 整数值。

    Returns:
        True 表示 LCHKSUM 通过校验。
    """
    lch, lid = split_length(length)
    return lchksum(lid) == lch


def length_to_ascii(length: int) -> bytes:
    """将 16 bit LENGTH 转为 4 字节的 HEX-ASCII.

    Args:
        length: 16 bit LENGTH 值。

    Returns:
        4 字节 ASCII，如 b'D012'。
    """
    return f"{length:04X}".encode("ascii")


def ascii_to_length(data: bytes) -> int:
    """将 4 字节 HEX-ASCII 解析为 16 bit LENGTH 值."""
    return int(data.decode("ascii"), 16)


# ---------- CHKSUM ----------

def frame_checksum(frame_payload: bytes) -> int:
    """计算 PYLON CHKSUM.

    算法：对除 SOI、EOI、CHKSUM 外的所有 ASCII 值累加求和，
    mod 65536 取反加 1。

    Args:
        frame_payload: 整帧数据 bytes，格式为 SOI VER ADR CID1 CID2 LENGTH INFO CHKSUM EOI，
                       本函数内部会自动剔除 SOI(首字节,1B)、CHKSUM(4B)、EOI(1B)。

    Returns:
        16 bit CHKSUM 值（0x0000~0xFFFF）。
    """
    # 排除: SOI(首 1B) + CHKSUM(倒数 5~1B，共 4B) + EOI(末 1B) → 切片 [1:-5]
    # 帧结构: [SOI:1][VER+ADR+CID1+CID2+LEN+INFO][CHKSUM:4][EOI:1]
    #                     待累加区间 ^------->
    if len(frame_payload) < 6:
        raise ValueError("帧数据太短，无法计算 CHKSUM")
    acc = 0
    for b in frame_payload[1:-5]:
        acc = (acc + b) & 0xFFFF
    return (-acc) & 0xFFFF


def frame_checksum_from_members(*parts: Union[bytes, bytearray, str]) -> int:
    """由帧成员直接计算 CHKSUM（无需拼接完整帧）.

    累加范围：VER、ADR、CID1、CID2、LENGTH、INFO —— 这些都是 HEX-ASCII 字节串。

    Args:
        *parts: 依次为 VER, ADR, CID1, CID2, LENGTH, INFO 的 HEX-ASCII 字节串（或 str）。

    Returns:
        16 bit CHKSUM 值。
    """
    acc = 0
    for part in parts:
        if isinstance(part, str):
            part = part.encode("ascii")
        for b in part:
            acc = (acc + b) & 0xFFFF
    return (-acc) & 0xFFFF


def verify_frame(frame: bytes) -> bool:
    """校验完整帧的 LCHKSUM 和 CHKSUM.

    Args:
        frame: 完整帧 bytes，含 SOI 和 EOI。

    Returns:
        True 表示两级校验全部通过。
    """
    if len(frame) < 6:
        return False
    # 1) 校验 LCHKSUM
    # frame 结构: [SOI:1][VER:2][ADR:2][CID1:2][CID2:2][LEN:4][INFO:N][CHKSUM:4][EOI:1]
    # SOI at 0, EOI at -1, CHKSUM at -5:-1
    len_ascii = frame[9:13]  # 跳过 SOI(1) + VER(2) + ADR(2) + CID1(2) + CID2(2) = 9
    try:
        length = ascii_to_length(len_ascii)
    except ValueError:
        return False
    if not verify_length(length):
        return False

    # 2) 校验 CHKSUM
    expected = frame_checksum(frame)
    actual = int(frame[-5:-1].decode("ascii"), 16)
    return expected == actual
