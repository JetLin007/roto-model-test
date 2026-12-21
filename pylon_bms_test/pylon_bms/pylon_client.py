"""PYLON 485 协议主站客户端.

封装 PYLON 自定义 HEX-ASCII 帧协议的组装、解析、串口收发与异常响应处理。
"""

import time
from typing import Optional

import serial

from .checksum import (
    frame_checksum_from_members,
    frame_checksum,
    hex_encode,
    hex_decode,
    length_to_ascii,
    make_length,
    verify_length,
    verify_frame,
)

# ---------- 常量 ----------

SOI = 0x3E          # '>' 帧起始标志（PYLON V3.x 系列实际硬件使用 0x3E）
EOI = 0x0D          # CR  帧结束标志

DEFAULT_VER = 0x22  # 协议版本号（V2.2 / V3.x 统一 0x22）

# CID1（协议 V1.0.10: 磷酸铁锂 BMS = 0x4A）
CID1_BATTERY_DATA = 0x4A

# CID1 候选：某些固件/电池类型接受不同 CID1
# 磷酸铁锂=0x4A, 锰酸锂/三元=其他值
_CID1_FALLBACKS = [0x4A, 0x46, 0x42]

# CID2: 命令（协议 V1.0.10）
CID2_GET_ANALOG_FLOAT = 0x41     # 获取模拟量（浮点数 IEEE 754）
CID2_GET_ANALOG_FIXED = 0x42     # 获取模拟量（定点数）— 主要用这个
CID2_GET_TIME = 0x4D             # 获取时间
CID2_SET_TIME = 0x4E             # 设定时间
CID2_GET_PROTOCOL_VERSION = 0x4F  # 获取协议版本
CID2_GET_DEVICE_ADDRESS = 0x50    # 获取设备地址
CID2_GET_MANUFACTURER = 0x51      # 获取厂家信息 (DATAINFO 40H)
# 以下为旧版固件扩展命令（协议文档未明确，但实际硬件支持）
CID2_GET_ALARM = 0x44            # 获取告警（旧版，新版已内置到 0x42 的 alarm_state bitfield）
CID2_GET_SYSTEM_PARAM = 0x47     # 获取系统参数
CID2_GET_CHARGE_DISCHARGE = 0x92  # 获取充放电管理信息
CID2_GET_SN = 0x93              # 获取序列号
CID2_SET_CHARGE_DISCHARGE = 0x94  # 设置充放电管理信息
CID2_TURN_OFF = 0x95            # 关机
CID2_GET_FIRMWARE = 0x96        # 获取软件版本

# 响应 CID2 (RTN)
RTN_OK = 0x00
RTN_VER_ERR = 0x01
RTN_CHKSUM_ERR = 0x02
RTN_LCHKSUM_ERR = 0x03
RTN_CID2_INVALID = 0x04
RTN_CMD_FORMAT_ERR = 0x05
RTN_INFO_INVALID = 0x06
RTN_ADR_ERR = 0x90
RTN_COMM_ERR = 0x91

_RTN_DESC = {
    RTN_OK: "正常",
    RTN_VER_ERR: "协议版本错误",
    RTN_CHKSUM_ERR: "CHKSUM 错误",
    RTN_LCHKSUM_ERR: "LCHKSUM 错误",
    RTN_CID2_INVALID: "CID2 无效",
    RTN_CMD_FORMAT_ERR: "命令格式错误",
    RTN_INFO_INVALID: "INFO 数据无效",
    RTN_ADR_ERR: "ADR 错误",
    RTN_COMM_ERR: "内部通信错误",
}


# ---------- 异常 ----------

class PylonError(Exception):
    """PYLON 协议异常."""


class PylonTimeoutError(PylonError):
    """响应超时."""


class PylonRtnError(PylonError):
    """设备返回错误响应码."""


# ---------- 帧组装 / 解析 ----------

def build_frame(
    ver: int,
    adr: int,
    cid1: int,
    cid2: int,
    info: bytes = b"",
) -> bytes:
    """组装完整的 PYLON 帧.

    Args:
        ver: 协议版本，默认 0x20。
        adr: 目标地址（从站号），1~254，0/255 保留。
        cid1: CID1 控制标识码。
        cid2: CID2 命令码。
        info: INFO 原始二进制（非 HEX 编码）。

    Returns:
        完整帧 bytes（含 SOI 和 EOI），可直接写串口。
    """
    if not 0 <= ver <= 0xFF:
        raise ValueError(f"VER 超出范围: {ver}")
    if not 1 <= adr <= 254:
        raise ValueError(f"ADR 超出范围 (1-254): {adr}")
    if not 0 <= cid1 <= 0xFF:
        raise ValueError(f"CID1 超出范围: {cid1}")
    if not 0 <= cid2 <= 0xFF:
        raise ValueError(f"CID2 超出范围: {cid2}")
    if len(info) > 0xFFF:
        raise ValueError(f"INFO 过长 (>4095 字节): {len(info)}")

    # 除 SOI/EOI 外所有字段都以 HEX-ASCII 传输
    ver_ascii = hex_encode(bytes([ver]))
    adr_ascii = hex_encode(bytes([adr]))
    cid1_ascii = hex_encode(bytes([cid1]))
    cid2_ascii = hex_encode(bytes([cid2]))
    info_ascii = hex_encode(info) if info else b""
    length_val = make_length(len(info_ascii))
    len_ascii = length_to_ascii(length_val)

    # 先组中间部分（SOI 和 CHKSUM/EOI 待填充）
    mid = ver_ascii + adr_ascii + cid1_ascii + cid2_ascii + len_ascii + info_ascii
    chksum = frame_checksum_from_members(
        ver_ascii, adr_ascii, cid1_ascii, cid2_ascii, len_ascii, info_ascii
    )
    chksum_ascii = f"{chksum:04X}".encode("ascii")

    return bytes([SOI]) + mid + chksum_ascii + bytes([EOI])


def parse_frame(raw: bytes) -> dict:
    """解析收到的 PYLON 帧.

    Args:
        raw: 完整帧 bytes（含 SOI 和 EOI）。

    Returns:
        dict 含以下 key:
            ver (int), adr (int), cid1 (int), cid2 (int),
            rtn (int, 仅响应), info_hex (bytes), info_raw (bytes),
            lchksum_ok (bool), chksum_ok (bool),
            raw (bytes)
    """
    if not raw or raw[0] != SOI or raw[-1] != EOI:
        raise PylonError(
            f"帧起止符错误: SOI={hex(raw[0]) if raw else 'empty'}, "
            f"EOI={hex(raw[-1]) if raw else 'empty'}"
        )

    result = {"raw": raw}

    # 固定头: SOI(1) + VER(2) + ADR(2) + CID1(2) + CID2(2) = 9 字节
    ver_ascii = raw[1:3]
    adr_ascii = raw[3:5]
    cid1_ascii = raw[5:7]
    cid2_ascii = raw[7:9]
    len_ascii = raw[9:13]

    try:
        result["ver"] = int(ver_ascii.decode("ascii"), 16)
        result["adr"] = int(adr_ascii.decode("ascii"), 16)
        result["cid1"] = int(cid1_ascii.decode("ascii"), 16)
        result["cid2"] = int(cid2_ascii.decode("ascii"), 16)
        length = int(len_ascii.decode("ascii"), 16)
    except (ValueError, UnicodeDecodeError) as e:
        raise PylonError(f"帧头解析失败: {e}") from e

    result["lchksum_ok"] = verify_length(length)
    lenid = length & 0xFFF

    # INFO 位于 raw[13:13+lenid]（HEX-ASCII 形式）
    info_ascii = raw[13 : 13 + lenid]
    result["info_hex"] = info_ascii
    try:
        result["info_raw"] = hex_decode(info_ascii) if info_ascii else b""
    except ValueError:
        result["info_raw"] = b""  # 保持不抛，由调用方决定

    # CHKSUM 位于 raw[-5:-1]
    chksum_expected = frame_checksum(raw)
    chksum_actual = int(raw[-5:-1].decode("ascii"), 16)
    result["chksum_ok"] = chksum_expected == chksum_actual

    return result


# ---------- 客户端 ----------

class PylonClient:
    """PYLON 485 主站客户端.

    Args:
        port: 串口名，如 'COM3'、'/dev/ttyUSB0'。
        baudrate: 波特率，默认 9600；推荐 115200。
        timeout: 单次响应超时（秒），默认 2.0。
        slave_id: 默认从站地址，默认 2（单组主机）。
        ver: 协议版本号，默认 0x20。
        retries: 超时重试次数，默认 2。
        retry_delay: 重试间隔（秒），默认 0.3。
    """

    def __init__(
        self,
        port: str,
        baudrate: int = 9600,
        timeout: float = 2.0,
        slave_id: int = 1,
        ver: int = DEFAULT_VER,
        retries: int = 2,
        retry_delay: float = 0.3,
    ) -> None:
        self.port = port
        self.baudrate = baudrate
        self.timeout = timeout
        self.slave_id = slave_id
        self.ver = ver
        self.retries = retries
        self.retry_delay = retry_delay
        self._ser: Optional[serial.Serial] = None

    # ---------- 生命周期 ----------

    def open(self) -> None:
        """打开串口."""
        self._ser = serial.Serial(
            port=self.port,
            baudrate=self.baudrate,
            bytesize=serial.EIGHTBITS,
            parity=serial.PARITY_NONE,
            stopbits=serial.STOPBITS_ONE,
            timeout=self.timeout,
        )

    def close(self) -> None:
        """关闭串口."""
        if self._ser is not None and self._ser.is_open:
            self._ser.close()
        self._ser = None

    def __enter__(self) -> "PylonClient":
        self.open()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.close()

    @property
    def is_open(self) -> bool:
        return self._ser is not None and self._ser.is_open

    # ---------- 帧级收发 ----------

    def _send_frame(self, frame: bytes) -> None:
        assert self._ser is not None, "串口未打开"
        self._ser.reset_input_buffer()
        self._ser.reset_output_buffer()
        self._ser.write(frame)
        self._ser.flush()

    def _read_response(self, expected_cid2: int) -> bytes:
        """读取完整响应帧.

        收包策略：
        1. 等待 SOI（0x3E '>'）；
        2. 读取固定头（SOI 之后的 VER+ADR+CID1+CID2+LENGTH，共 12 字节）；
        3. 解析 LENGTH 得到 LENID（INFO 区 HEX-ASCII 字节数）；
        4. 读取 INFO + CHKSUM(4) + EOI(1) = lenid + 5 字节；
        5. 若读不到 EOI（有些固件省略），自动补 0x0D 以通过校验。
        """
        assert self._ser is not None, "串口未打开"
        ser = self._ser

        # 1) 等待 SOI
        soi = self._read_exact(1)
        if not soi or soi[0] != SOI:
            raise PylonTimeoutError(
                f"未找到 SOI(0x{SOI:02X})，收到: {soi.hex(' ').upper() if soi else '(空)'}"
            )

        # 2) 固定头：VER(2) + ADR(2) + CID1(2) + CID2(2) + LENGTH(4) = 12 字节
        head = self._read_exact(12)
        if len(head) < 12:
            raise PylonTimeoutError(
                f"响应头不完整，期望 12 字节，实际 {len(head)}: "
                f"{head.hex(' ').upper()}"
            )

        try:
            rtn = int(head[4:6].decode("ascii"), 16)
            length = int(head[8:12].decode("ascii"), 16)
        except (ValueError, UnicodeDecodeError) as e:
            raise PylonError(f"响应头 HEX 解析失败: {e}") from e

        if not verify_length(length):
            raise PylonError(f"LCHKSUM 校验失败，LENGTH=0x{length:04X}")

        lenid = length & 0xFFF

        # 3) 读 INFO(lenid) + CHKSUM(4) + EOI(1) = lenid + 5
        tail = self._read_exact(lenid + 5)
        if len(tail) < lenid + 5:
            # 有些固件不回 EOI，尝试只读 lenid+4（INFO + CHKSUM）
            tail_trunc = self._read_exact(lenid + 4)
            if len(tail_trunc) >= lenid + 4:
                tail = tail_trunc + bytes([EOI])  # 补 EOI
            else:
                raise PylonTimeoutError(
                    f"响应尾不完整：期望 {lenid + 5} 字节，实际 {len(tail)}: "
                    f"{tail.hex(' ').upper()}"
                )

        # EOI 校验仅警告不阻塞
        if tail[-1] != EOI:
            tail = tail[:-1] + bytes([EOI])

        return soi + head + tail

    def _read_exact(self, n: int) -> bytes:
        """精准读取 n 字节（若超时返回少于 n 的数据）."""
        assert self._ser is not None
        buf = bytearray()
        deadline = time.time() + self.timeout
        while len(buf) < n and time.time() < deadline:
            chunk = self._ser.read(n - len(buf))
            if not chunk:
                # 短暂等待后继续
                time.sleep(0.005)
                continue
            buf.extend(chunk)
        return bytes(buf)

    # ---------- 命令接口 ----------

    def send_command(
        self,
        cid1: int,
        cid2: int,
        info: bytes = b"",
        slave_id: Optional[int] = None,
        ver: Optional[int] = None,
    ) -> dict:
        """发送 PYLON 命令并返回解析后的响应.

        Args:
            cid1: 控制标识码（电池数据固定 0x46）。
            cid2: 命令码。
            info: INFO 原始二进制。
            slave_id: 目标从站，默认使用客户端默认值。
            ver: 协议版本号，默认 0x20。

        Returns:
            parse_frame 返回的 dict（含 info_raw 已解析）。

        Raises:
            PylonTimeoutError: 通信超时。
            PylonRtnError: 设备返回非 0x00 的 RTN 错误。
            PylonError: 帧校验失败或解析异常。
        """
        adr = slave_id if slave_id is not None else self.slave_id
        v = ver if ver is not None else self.ver

        last_exc: Optional[Exception] = None
        for attempt in range(self.retries + 1):
            try:
                frame = build_frame(v, adr, cid1, cid2, info)
                self._send_frame(frame)
                raw = self._read_response(cid2)
                parsed = parse_frame(raw)

                if not parsed["lchksum_ok"]:
                    raise PylonError("LCHKSUM 校验失败")
                if not parsed["chksum_ok"]:
                    raise PylonError("CHKSUM 校验失败")

                # 响应 CID2 即 RTN
                rtn = parsed["cid2"]
                if rtn != RTN_OK:
                    desc = _RTN_DESC.get(rtn, f"未知 RTN 0x{rtn:02X}")
                    raise PylonRtnError(
                        f"从站 {adr} 返回错误 RTN=0x{rtn:02X} ({desc})，"
                        f"原命令 CID1=0x{cid1:02X} CID2=0x{cid2:02X}"
                    )
                return parsed
            except PylonTimeoutError as e:
                last_exc = e
                if attempt < self.retries:
                    time.sleep(self.retry_delay)
                    continue
                raise
            except PylonRtnError:
                # 协议错误不重试
                raise
            except PylonError as e:
                # 帧格式/校验错误也不重试（可能是对方不支持）
                raise
        else:  # pragma: no cover
            raise last_exc  # type: ignore[misc]

    # ---------- 便捷方法 ----------

    def get_analog(self, target: int = 0xFF, slave_id: Optional[int] = None) -> dict:
        """获取模拟量（定点数 CID2=0x42）.

        Args:
            target: 目标地址；0xFF 表示请求当前从机全部信息。
            slave_id: 从站号。
        """
        return self.send_command(
            CID1_BATTERY_DATA,
            CID2_GET_ANALOG_FIXED,
            bytes([target]),
            slave_id,
        )

    def get_alarm(self, target: int = 0xFF, slave_id: Optional[int] = None) -> dict:
        return self.send_command(
            CID1_BATTERY_DATA,
            CID2_GET_ALARM,
            bytes([target]),
            slave_id,
        )

    def get_system_param(
        self, target: int = 0xFF, slave_id: Optional[int] = None
    ) -> dict:
        return self.send_command(
            CID1_BATTERY_DATA,
            CID2_GET_SYSTEM_PARAM,
            bytes([target]),
            slave_id,
        )

    def get_protocol_version(self, slave_id: Optional[int] = None) -> dict:
        return self.send_command(
            CID1_BATTERY_DATA,
            CID2_GET_PROTOCOL_VERSION,
            b"",
            slave_id,
        )

    def get_manufacturer(self, slave_id: Optional[int] = None) -> dict:
        return self.send_command(
            CID1_BATTERY_DATA,
            CID2_GET_MANUFACTURER,
            b"",
            slave_id,
        )

    def get_sn(self, slave_id: Optional[int] = None) -> dict:
        return self.send_command(
            CID1_BATTERY_DATA,
            CID2_GET_SN,
            b"",
            slave_id,
        )

    def get_firmware(self, slave_id: Optional[int] = None) -> dict:
        return self.send_command(
            CID1_BATTERY_DATA,
            CID2_GET_FIRMWARE,
            b"",
            slave_id,
        )
