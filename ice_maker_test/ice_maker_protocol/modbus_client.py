"""Modbus-RTU 主站客户端（功能码 0x03 读寄存器 / 0x06 写寄存器）.

仅依赖 pyserial。
"""

import struct
import time
from typing import Optional

import serial

from .crc import append_crc, verify_crc


class ModbusError(Exception):
    """Modbus 协议异常."""


class ModbusTimeoutError(ModbusError):
    """响应超时."""


_EXCEPTION_CODES = {
    0x01: "命令或通讯格式错误",
    0x02: "寄存器地址不存在",
    0x03: "写入的数据超出使用范围",
}


class ModbusRtuClient:
    """Modbus-RTU 主站客户端.

    Args:
        port: 串口名。
        baudrate: 波特率，默认 19200（制冰机协议）。
        bytesize: 数据位，默认 8。
        parity: 校验位，默认 'N'。
        stopbits: 停止位，默认 1。
        timeout: 读取超时（秒）。
        slave_id: 从站地址，默认 1。
        frame_interval: 连续两帧发送最小间隔（秒），默认 0.1。
    """

    def __init__(
        self,
        port: str,
        baudrate: int = 19200,
        bytesize: int = 8,
        parity: str = "N",
        stopbits: int = 1,
        timeout: float = 1.0,
        slave_id: int = 1,
        frame_interval: float = 0.1,
    ) -> None:
        self.port = port
        self.baudrate = baudrate
        self.bytesize = bytesize
        self.parity = parity
        self.stopbits = stopbits
        self.timeout = timeout
        self.slave_id = slave_id
        self.frame_interval = frame_interval
        self._ser: Optional[serial.Serial] = None
        self._last_send_time: float = 0.0

    # ---------- 串口生命周期 ----------
    def open(self) -> None:
        self._ser = serial.Serial(
            port=self.port,
            baudrate=self.baudrate,
            bytesize=self.bytesize,
            parity=self.parity,
            stopbits=self.stopbits,
            timeout=self.timeout,
        )

    def close(self) -> None:
        if self._ser is not None and self._ser.is_open:
            self._ser.close()
        self._ser = None

    def __enter__(self) -> "ModbusRtuClient":
        self.open()
        return self

    def __exit__(self, *args) -> None:
        self.close()

    @property
    def is_open(self) -> bool:
        return self._ser is not None and self._ser.is_open

    # ---------- 帧级收发 ----------
    def _wait_interval(self) -> None:
        """确保连续两帧间隔 >= frame_interval."""
        elapsed = time.time() - self._last_send_time
        if elapsed < self.frame_interval:
            time.sleep(self.frame_interval - elapsed)

    def _send_frame(self, frame: bytes) -> None:
        assert self._ser is not None, "串口未打开"
        self._wait_interval()
        self._ser.reset_input_buffer()
        self._ser.reset_output_buffer()
        self._ser.write(frame)
        self._ser.flush()
        self._last_send_time = time.time()

    def _read_response(self, expected_func: int) -> bytes:
        """读取并校验响应帧."""
        assert self._ser is not None, "串口未打开"
        header = self._ser.read(3)
        if len(header) < 3:
            raise ModbusTimeoutError(
                f"响应超时，仅收到 {len(header)} 字节"
            )
        addr, func = header[0], header[1]

        # 异常响应：功能码 0xEE
        if func == 0xEE:
            exc_code = header[2]
            tail = self._ser.read(2)
            frame = header + tail
            if not verify_crc(frame):
                raise ModbusError(f"异常响应 CRC 校验失败: {frame.hex(' ').upper()}")
            desc = _EXCEPTION_CODES.get(exc_code, f"未知错误码 0x{exc_code:02X}")
            raise ModbusError(
                f"从站 {addr} 返回错误：错误码 0x{exc_code:02X} ({desc})"
            )

        if func != expected_func:
            raise ModbusError(
                f"响应功能码不匹配：期望 0x{expected_func:02X}，实际 0x{func:02X}"
            )

        if func == 0x03:
            byte_count = header[2]
            remaining = byte_count + 2
        elif func == 0x06:
            # 06 响应固定 8 字节，已读 3，还需 5
            remaining = 5
        else:
            raise ModbusError(f"暂不支持的功能码响应: 0x{func:02X}")

        rest = self._ser.read(remaining)
        if len(rest) < remaining:
            raise ModbusTimeoutError(
                f"响应数据不完整：期望 {remaining} 字节，实际 {len(rest)} 字节"
            )

        frame = header + rest
        if not verify_crc(frame):
            raise ModbusError(f"响应 CRC 校验失败: {frame.hex(' ').upper()}")
        return frame

    # ---------- 功能码 0x03：读保持寄存器 ----------
    def read_holding_registers(
        self,
        address: int,
        count: int,
        slave_id: Optional[int] = None,
    ) -> list[int]:
        """读取保持寄存器，返回寄存器值列表（每个 16 位）.

        Args:
            address: 起始寄存器地址（1-based，与协议文档一致）。
            count: 读取数量（1~16）。
        """
        sid = slave_id if slave_id is not None else self.slave_id
        if not 1 <= count <= 16:
            raise ModbusError("读取寄存器数量必须在 1~16 之间")
        # 本设备寄存器地址直接用于 Modbus 帧（1-based 与帧地址一致）
        pdu = struct.pack(">BBHH", sid, 0x03, address, count)
        frame = append_crc(pdu)
        self._send_frame(frame)
        resp = self._read_response(0x03)
        byte_count = resp[2]
        data = resp[3 : 3 + byte_count]
        if byte_count != count * 2:
            raise ModbusError(
                f"返回字节数 {byte_count} 与期望 {count * 2} 不匹配"
            )
        return [int.from_bytes(data[i : i + 2], "big") for i in range(0, byte_count, 2)]

    # ---------- 功能码 0x06：写单个寄存器 ----------
    def write_single_register(
        self,
        address: int,
        value: int,
        slave_id: Optional[int] = None,
    ) -> None:
        """写单个寄存器.

        Args:
            address: 寄存器地址（1-based）。
            value: 写入值（0~65535）。
        """
        sid = slave_id if slave_id is not None else self.slave_id
        if not 0 <= value <= 0xFFFF:
            raise ModbusError("写入值超出 16 位范围")
        # 本设备寄存器地址直接用于 Modbus 帧
        pdu = struct.pack(">BBHH", sid, 0x06, address, value)
        frame = append_crc(pdu)
        self._send_frame(frame)
        resp = self._read_response(0x06)
        resp_addr = int.from_bytes(resp[2:4], "big")
        resp_val = int.from_bytes(resp[4:6], "big")
        if resp_addr != address or resp_val != value:
            raise ModbusError(
                f"写寄存器响应不匹配：写入地址={address} 值={value}，"
                f"响应地址={resp_addr} 值={resp_val}"
            )
