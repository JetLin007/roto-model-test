"""基于 RS485 串口的 Modbus-RTU 客户端.

封装 Modbus-RTU 协议的帧组装、CRC 校验、串口收发与异常响应处理。
仅依赖 pyserial。
"""

import struct
import time
from typing import Optional, Union

import serial

from .crc import append_crc, crc16_bytes, verify_crc


class ModbusError(Exception):
    """Modbus 协议异常（设备返回异常码或帧错误）."""


class ModbusTimeoutError(ModbusError):
    """Modbus 响应超时."""


# Modbus 异常码描述
_EXCEPTION_CODES = {
    0x01: "非法功能 (Illegal Function)",
    0x02: "非法数据地址 (Illegal Data Address)",
    0x03: "非法数据值 (Illegal Data Value)",
    0x04: "从站设备故障 (Slave Device Failure)",
    0x05: "确认 (Acknowledge)",
    0x06: "从站设备忙 (Slave Device Busy)",
    0x08: "存储奇偶校验错误 (Memory Parity Error)",
    0x0A: "网关路径不可用 (Gateway Path Unavailable)",
    0x0B: "网关目标设备响应失败 (Gateway Target Device Failed to Respond)",
}


class ModbusRtuClient:
    """Modbus-RTU 主站客户端.

    Args:
        port: 串口名，如 'COM3'、'/dev/ttyUSB0'。
        baudrate: 波特率，默认 9600。
        bytesize: 数据位，默认 8。
        parity: 校验位，'N'/'E'/'O'，默认 'N'。
        stopbits: 停止位，默认 1。
        timeout: 单次读取超时（秒），默认 1.0。
        slave_id: 默认从站地址，默认 1。
    """

    def __init__(
        self,
        port: str,
        baudrate: int = 9600,
        bytesize: int = 8,
        parity: str = "N",
        stopbits: int = 1,
        timeout: float = 1.0,
        slave_id: int = 1,
        retries: int = 2,
        retry_delay: float = 0.2,
    ) -> None:
        self.port = port
        self.baudrate = baudrate
        self.bytesize = bytesize
        self.parity = parity
        self.stopbits = stopbits
        self.timeout = timeout
        self.slave_id = slave_id
        self.retries = retries
        self.retry_delay = retry_delay
        self._ser: Optional[serial.Serial] = None

    # ---------- 串口生命周期 ----------
    def open(self) -> None:
        """打开串口."""
        self._ser = serial.Serial(
            port=self.port,
            baudrate=self.baudrate,
            bytesize=self.bytesize,
            parity=self.parity,
            stopbits=self.stopbits,
            timeout=self.timeout,
        )

    def close(self) -> None:
        """关闭串口."""
        if self._ser is not None and self._ser.is_open:
            self._ser.close()
        self._ser = None

    def __enter__(self) -> "ModbusRtuClient":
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

    def _read_response(self, expected_func: int) -> bytes:
        """读取并校验响应帧.

        先读前 3 字节（地址 + 功能码 + 长度/异常码），
        再根据功能码读取剩余字节。
        """
        assert self._ser is not None, "串口未打开"
        header = self._ser.read(3)
        if len(header) < 3:
            raise ModbusTimeoutError(
                f"响应超时，仅收到 {len(header)} 字节: {header.hex(' ').upper()}"
            )

        addr, func = header[0], header[1]
        # 异常响应：功能码最高位为 1
        if func & 0x80:
            exc_code = header[2]
            # 读 CRC 2 字节（异常响应共 5 字节）
            tail = self._ser.read(2)
            frame = header + tail
            if not verify_crc(frame):
                raise ModbusError(f"异常响应 CRC 校验失败: {frame.hex(' ').upper()}")
            desc = _EXCEPTION_CODES.get(exc_code, f"未知异常码 0x{exc_code:02X}")
            raise ModbusError(
                f"从站 {addr} 返回异常：功能码 0x{expected_func:02X}，"
                f"异常码 0x{exc_code:02X} ({desc})"
            )

        if func != expected_func:
            raise ModbusError(
                f"响应功能码不匹配：期望 0x{expected_func:02X}，"
                f"实际 0x{func:02X}"
            )

        if func == 0x03:
            byte_count = header[2]
            remaining = byte_count + 2  # 数据 + CRC
        elif func in (0x06, 0x10):
            remaining = 5  # 地址(2) + 数量/值(2) + CRC(2) - 已读3 = 还需5？
            # 06/10 响应固定 8 字节：addr func reg_hi reg_lo val_hi val_lo crc_lo crc_hi
            # 已读 3，还需 5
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
            address: 起始寄存器地址（0-65535）。
            count: 读取的寄存器数量（1-125）。
            slave_id: 从站地址，默认使用实例默认值。

        Returns:
            寄存器值列表，长度为 count。
        """
        sid = slave_id if slave_id is not None else self.slave_id
        if not 1 <= count <= 125:
            raise ModbusError("读取寄存器数量必须在 1~125 之间")
        if not 0 <= address <= 0xFFFF:
            raise ModbusError("寄存器地址超出范围")

        pdu = struct.pack(">BBHH", sid, 0x03, address, count)
        frame = append_crc(pdu)

        last_exc = None
        for attempt in range(self.retries + 1):
            try:
                self._send_frame(frame)
                resp = self._read_response(0x03)
                break
            except ModbusTimeoutError as e:
                last_exc = e
                if attempt < self.retries:
                    time.sleep(self.retry_delay)
                    continue
                raise
            except ModbusError:
                # 协议错误（CRC 错误、异常响应等）不重试
                raise
        else:
            raise last_exc  # type: ignore[misc]

        # resp: addr func byte_count data... crc_lo crc_hi
        byte_count = resp[2]
        data = resp[3 : 3 + byte_count]
        if byte_count != count * 2:
            raise ModbusError(
                f"返回字节数 {byte_count} 与期望 {count * 2} 不匹配"
            )
        values = [int.from_bytes(data[i : i + 2], "big") for i in range(0, byte_count, 2)]
        return values

    # ---------- 功能码 0x06：写单个保持寄存器 ----------
    def write_single_register(
        self,
        address: int,
        value: int,
        slave_id: Optional[int] = None,
        expect_response: bool = True,
    ) -> None:
        """写单个保持寄存器.

        Args:
            address: 寄存器地址（0-65535）。
            value: 写入值（0-65535）。
            slave_id: 从站地址，默认使用实例默认值。
            expect_response: 是否等待并校验响应。部分寄存器（如参数保存）
                             设备可能不返回响应，设为 False 可跳过等待。
        """
        sid = slave_id if slave_id is not None else self.slave_id
        if not 0 <= address <= 0xFFFF:
            raise ModbusError("寄存器地址超出范围")
        if not 0 <= value <= 0xFFFF:
            raise ModbusError("写入值超出 16 位范围")

        pdu = struct.pack(">BBHH", sid, 0x06, address, value)
        frame = append_crc(pdu)
        self._send_frame(frame)
        if not expect_response:
            return
        try:
            resp = self._read_response(0x06)
        except ModbusTimeoutError:
            # 部分设备对某些写操作不返回响应，允许超时静默处理
            return
        # 响应应回显地址与值
        resp_addr = int.from_bytes(resp[2:4], "big")
        resp_val = int.from_bytes(resp[4:6], "big")
        if resp_addr != address or resp_val != value:
            raise ModbusError(
                f"写寄存器响应不匹配：写入地址={address} 值={value}，"
                f"响应地址={resp_addr} 值={resp_val}"
            )

    # ---------- 工具方法 ----------
    def read_registers_as_bytes(
        self,
        address: int,
        count: int,
        slave_id: Optional[int] = None,
    ) -> bytes:
        """读取保持寄存器并返回原始大端字节序列."""
        values = self.read_holding_registers(address, count, slave_id)
        return b"".join(v.to_bytes(2, "big") for v in values)
