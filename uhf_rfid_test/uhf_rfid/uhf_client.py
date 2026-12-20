"""UHFReader288 协议层 - 帧编解码与串口收发.

协议帧格式 (RS485 / UART, 8N1, 默认 57600bps):

    Host → Reader:
    | Head | Len | Address | Cmd | Data    | Check |
    | 0xA0 | 1B  | 1B      | 1B  | N Bytes | 1B    |

    Reader → Host:
    | Head | Len | Address | Cmd | Data    | Check |
    | 0xA0 | 1B  | 1B      | 1B  | N Bytes | 1B    |

字段说明:
    Head   : 固定 0xA0
    Len    : Address(1) + Cmd(1) + Data(N)  = 2 + N, 不包含 Check
    Address: 读写器地址 (0x00~0xFE), 0xFF 广播
    Cmd    : 命令码
    Data   : 命令参数 / 返回数据（首字节常为 ErrorCode）
    Check  : 除 Check 外所有字节累加和低 8 位

收发时序: 上位机发命令 → 等待读写器响应 → 再发下一条命令
"""

import time
from dataclasses import dataclass
from enum import IntEnum
from typing import Optional

import serial

from .checksum import append_checksum, calc_checksum, verify_checksum


# ---------- 常量 ----------
FRAME_HEAD = 0xA0
BROADCAST_ADDR = 0xFF
DEFAULT_READER_ADDR = 0x00
DEFAULT_BAUDRATE = 57600  # 厂家 Demo 默认值，115200 同样支持
DEFAULT_TIMEOUT = 1.0


# ---------- 命令码 ----------
class Cmd(IntEnum):
    """UHFReader288 常用命令码."""
    # 读写器设置 (0x70~0x7B)
    RESET = 0x70
    SET_BAUD = 0x71
    GET_FIRMWARE = 0x72
    SET_READER_ADDR = 0x73
    SET_WORK_ANT = 0x74
    GET_WORK_ANT = 0x75
    SET_OUTPUT_POWER = 0x76
    GET_OUTPUT_POWER = 0x77
    SET_FREQ_REGION = 0x78
    GET_FREQ_REGION = 0x79
    SET_BEEPER = 0x7A
    GET_TEMPERATURE = 0x7B
    # 标签操作 (0x80~0x84)
    INVENTORY = 0x80
    READ_TAG = 0x81
    WRITE_TAG = 0x82
    LOCK_TAG = 0x83
    KILL_TAG = 0x84
    # 缓存操作 (0x90~0x93)
    GET_BUFFER = 0x90
    GET_AND_RESET_BUFFER = 0x91
    GET_BUFFER_COUNT = 0x92
    RESET_BUFFER = 0x93


# ---------- 错误码 ----------
# UHFReader288 响应帧 Data 首字节通常为 ErrorCode
_ERR_CODES = {
    0x00: "CommandSuccess",
    0x01: "CommandNotSupport",
    0x02: "CommandFormatError",
    0x03: "InvalidReadOrWriteRegion",
    0x04: "InvalidReadOrWriteParameter",
    0x05: "TooLongTimeNoReply",
    0x06: "NoTag",
    0x07: "TagDestroyed",
    0x08: "UnableToRead",
    0x09: "UnableToWrite",
    0x0A: "UnableToLock",
    0x0B: "UnableToKill",
    0x0C: "TagPasswordError",
    0x0D: "TagCannotReply",
    0x0E: "OtherRFError",
    0x0F: "CheckError",
    0x10: "ParameterError",
    0x11: "ReturnError",
    0x12: "WorkAntennaError",
    0x13: "TempTooHigh",
    0xFF: "UndefinedError",
}


def _err_desc(code: int) -> str:
    return _ERR_CODES.get(code, f"UnknownError(0x{code:02X})")


# ---------- 异常 ----------
class UhfError(Exception):
    """UHFReader288 协议异常."""

    def __init__(self, message: str, cmd: Optional[int] = None,
                 error_code: Optional[int] = None, raw_frame: Optional[bytes] = None):
        super().__init__(message)
        self.cmd = cmd
        self.error_code = error_code
        self.raw_frame = raw_frame

    @property
    def error_desc(self) -> Optional[str]:
        if self.error_code is not None:
            return _err_desc(self.error_code)
        return None


class UhfTimeoutError(UhfError):
    """响应超时."""


# ---------- 帧数据类 ----------
@dataclass
class UhfFrame:
    """UHF 协议帧数据结构."""
    address: int
    cmd: int
    data: bytes = b""

    def to_bytes(self) -> bytes:
        """编码为完整帧字节（含帧头+Len+Check）."""
        # Len = Address(1) + Cmd(1) + Data(N)
        payload = bytes([self.address & 0xFF, self.cmd & 0xFF]) + self.data
        length = len(payload)  # = 2 + len(data)
        # Head + Len + payload
        frame = bytes([FRAME_HEAD, length & 0xFF]) + payload
        return append_checksum(frame)

    @classmethod
    def from_bytes(cls, raw: bytes) -> "UhfFrame":
        """从字节序列解析出帧对象.

        Args:
            raw: 完整帧（含 Head + Len + Address + Cmd + Data + Check）。

        Raises:
            UhfError: 帧格式错误或校验失败。
        """
        if len(raw) < 5:  # 最小帧: Head(1)+Len(1)+Addr(1)+Cmd(1)+Check(1) = 5
            raise UhfError(f"数据长度不足，期望 >=5 字节，实际 {len(raw)}")
        if raw[0] != FRAME_HEAD:
            raise UhfError(f"帧头错误: 期望 0x{FRAME_HEAD:02X}，实际 0x{raw[0]:02X}")

        if not verify_checksum(raw):
            raise UhfError(f"帧校验失败: {raw.hex(' ').upper()}")

        length = raw[1]
        address = raw[2]
        cmd = raw[3]
        # Checksum 在 raw[2 + length] 位置
        # Data = raw[4 : 2 + length]
        expected_total = 2 + length + 1  # Head + Len + payload + Check
        if len(raw) < expected_total:
            raise UhfError(
                f"帧长度不匹配: 期望 {expected_total} 字节，实际 {len(raw)}"
            )
        data = bytes(raw[4: 2 + length])
        return cls(address=address, cmd=cmd, data=data)

    def __repr__(self) -> str:
        return (f"UhfFrame(addr=0x{self.address:02X}, cmd=0x{self.cmd:02X}, "
                f"data={self.data.hex(' ').upper()})")


def encode_command(address: int, cmd: int, data: bytes = b"") -> bytes:
    """快速编码上位机命令帧."""
    return UhfFrame(address=address, cmd=cmd, data=data).to_bytes()


def decode_response(raw: bytes) -> UhfFrame:
    """快速解析响应帧."""
    return UhfFrame.from_bytes(raw)


# ---------- 客户端 ----------
class UhfClient:
    """UHFReader288 串口客户端.

    Args:
        port: 串口名，如 'COM3'。
        baudrate: 波特率（默认 115200）。
        timeout: 单次读取超时（秒，默认 1.0）。
        reader_address: 读写器地址（默认 0x00）。
        retries: 超时重试次数。
        retry_delay: 重试间隔（秒）。
    """

    def __init__(
        self,
        port: str,
        baudrate: int = DEFAULT_BAUDRATE,
        timeout: float = DEFAULT_TIMEOUT,
        reader_address: int = DEFAULT_READER_ADDR,
        retries: int = 2,
        retry_delay: float = 0.2,
        verbose: bool = False,
        rs485_rts: bool = True,
    ) -> None:
        self.port = port
        self.baudrate = baudrate
        self.timeout = timeout
        self.reader_address = reader_address
        self.retries = retries
        self.retry_delay = retry_delay
        self.verbose = verbose
        self.rs485_rts = rs485_rts  # True: 发送前拉高 RTS (RS485 方向控制)
        self._ser: Optional[serial.Serial] = None

    # ---------- 串口生命周期 ----------
    def open(self) -> None:
        """打开串口."""
        self._ser = serial.Serial(
            port=self.port,
            baudrate=self.baudrate,
            bytesize=8,
            parity="N",
            stopbits=1,
            timeout=self.timeout,
        )
        # 关闭 DTR/RTS 避免触发硬件复位
        self._ser.dtr = False
        self._ser.rts = False

    def close(self) -> None:
        """关闭串口."""
        if self._ser is not None and self._ser.is_open:
            self._ser.close()
        self._ser = None

    def __enter__(self) -> "UhfClient":
        self.open()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.close()

    @property
    def is_open(self) -> bool:
        return self._ser is not None and self._ser.is_open

    # ---------- 底层收发 ----------
    def _send(self, frame: bytes) -> None:
        assert self._ser is not None, "串口未打开"
        self._ser.reset_input_buffer()
        self._ser.reset_output_buffer()
        # RS485 半双工方向控制: 拉高 RTS → 发送模式
        if self.rs485_rts:
            self._ser.rts = True
            time.sleep(0.002)  # 等待方向切换稳定
        try:
            self._ser.write(frame)
            self._ser.flush()
            # 等最后一字节发完再切回接收
            # 每字节约 10 bits，发送时间 = 字节数 × 10 / 波特率 (秒)
            xmit_time = len(frame) * 10.0 / self.baudrate
            time.sleep(0.002 + xmit_time)
        finally:
            if self.rs485_rts:
                self._ser.rts = False

    def _read_exact(self, n: int, timeout: Optional[float] = None) -> bytes:
        """精确读取 n 字节."""
        assert self._ser is not None, "串口未打开"
        if timeout is not None:
            old_timeout = self._ser.timeout
            self._ser.timeout = timeout
        try:
            data = self._ser.read(n)
        finally:
            if timeout is not None:
                self._ser.timeout = old_timeout
        return data

    def _read_response(self, timeout: Optional[float] = None) -> bytes:
        """读取一帧响应.

        UHF 帧结构: Head(1) Len(1) Addr(1) Cmd(1) Data... Check(1)
        先读 Head+Len (2字节)，确认帧长度后再读剩余部分。
        """
        assert self._ser is not None, "串口未打开"
        deadline = time.time() + (timeout or self.timeout)
        # 等待帧头 —— 直接 read(1) 并循环，依赖 serial 内部 timeout
        head = b""
        while time.time() < deadline:
            head = self._ser.read(1)
            if head and len(head) > 0 and head[0] == FRAME_HEAD:
                break
            time.sleep(0.005)
        if not head or head[0] != FRAME_HEAD:
            raise UhfTimeoutError("等待帧头超时")

        # 读 Len + Addr + Cmd (3字节)
        remaining = max(0.01, deadline - time.time())
        rest = self._read_exact(3, timeout=remaining)
        if len(rest) < 3:
            raise UhfTimeoutError(
                f"响应不完整：Len/Addr/Cmd 仅收到 {len(rest)} 字节"
            )

        total_len = rest[0]  # 帧载荷长度 = Addr + Cmd + Data
        # 剩余需要读取: Data(total_len - 2) + Check(1) = total_len - 1
        need = total_len - 1
        frame = head + rest
        if need > 0:
            remaining = max(0.01, deadline - time.time())
            more = self._read_exact(need, timeout=remaining)
            if len(more) < need:
                raise UhfTimeoutError(
                    f"响应不完整：期望 {need} 字节，实际 {len(more)} 字节"
                )
            frame += more
        return frame

    def send_command(
        self,
        cmd: int,
        data: bytes = b"",
        address: Optional[int] = None,
        expect_response: bool = True,
    ) -> Optional[UhfFrame]:
        """发送命令并返回响应帧.

        Args:
            cmd: 命令码 (Cmd 枚举值)。
            data: 命令参数字节。
            address: 读写器地址，默认使用实例默认值。
            expect_response: 是否等待响应。

        Returns:
            解析后的响应帧；若 expect_response=False 或超时返回 None。

        Raises:
            UhfError: 协议错误（CRC失败、格式错误、设备返回错误码等）。
            UhfTimeoutError: 超时（已自动重试 retries 次）。
        """
        addr = address if address is not None else self.reader_address
        frame = encode_command(addr, cmd, data)

        last_exc: Optional[Exception] = None
        for attempt in range(self.retries + 1):
            try:
                self._send(frame)
                if self.verbose:
                    print(f"[TX] {frame.hex(' ').upper()}  "
                          f"(cmd=0x{cmd:02X}, addr=0x{addr:02X})")
                if not expect_response:
                    return None
                raw = self._read_response()
                if self.verbose:
                    print(f"[RX] {raw.hex(' ').upper()}")
                resp = UhfFrame.from_bytes(raw)
                # 检查设备返回的 ErrorCode（Data 首字节）
                # UHFReader288 响应帧 Data 首字节固定为 ErrorCode
                if not resp.data:
                    return resp
                err_code = resp.data[0]
                if err_code != 0x00:
                    raise UhfError(
                        f"设备返回错误: cmd=0x{resp.cmd:02X}, "
                        f"error=0x{err_code:02X} ({_err_desc(err_code)})",
                        cmd=resp.cmd,
                        error_code=err_code,
                        raw_frame=raw,
                    )
                # 成功时剥离首字节 ErrorCode，让上层拿到纯数据
                resp.data = resp.data[1:]
                return resp
            except UhfTimeoutError as e:
                last_exc = e
                if attempt < self.retries:
                    time.sleep(self.retry_delay)
                    continue
                raise
            except UhfError:
                raise

        # 理论上不会到达这里
        assert last_exc is not None
        raise last_exc  # type: ignore[misc]
