"""BY-E001 TTS 合成语音模块高层封装.

提供继电器控制、TTS 播报、音量设置、上电语音设置等功能。
支持自有协议与 MODBUS RTU 两种协议。

参考文档：BY-E001 RS485-TTS合成语音模块使用说明书 V1.2
"""

import time
from enum import IntEnum
from typing import Optional

import serial

from .protocol import (
    ModbusProtocol,
    ProprietaryProtocol,
    ProtocolBase,
    TEXT_ENCODING,
    TTS_PREFIX,
)


class RelayState(IntEnum):
    """继电器状态."""

    CLOSED = 0
    OPEN = 1


class Speaker(IntEnum):
    """发音人选择（[m*] 标记）."""

    XIAOLING = 3     # 晓玲（女声）
    YINXIAOJIAN = 51  # 尹小坚（男声）
    YIXIAOQIANG = 52  # 易小强（男声）
    TIANBEIBEI = 53   # 田蓓蓓（女声）
    TANGLAOYA = 54    # 唐老鸭（效果器）
    XIAOYANZI = 55    # 小燕子（女童声）


class ByE001Module:
    """BY-E001 TTS 模块操作类.

    Args:
        port: 串口名，如 'COM3'、'/dev/ttyUSB0'。
        protocol: 协议类型，'proprietary'（默认）或 'modbus'。
        slave_addr: Modbus 从机地址（仅 modbus 协议有效），默认 1。
        baudrate: 波特率，模块固定 9600。
        timeout: 串口读取超时（秒）。
    """

    def __init__(
        self,
        port: str,
        protocol: str = "proprietary",
        slave_addr: int = 1,
        baudrate: int = 9600,
        timeout: float = 1.0,
    ) -> None:
        self.port = port
        self.baudrate = baudrate
        self.timeout = timeout
        if protocol == "proprietary":
            self.proto: ProtocolBase = ProprietaryProtocol()
        elif protocol == "modbus":
            self.proto = ModbusProtocol(slave_addr=slave_addr)
        else:
            raise ValueError("protocol 必须为 'proprietary' 或 'modbus'")
        self._ser: Optional[serial.Serial] = None

    # ---------- 串口生命周期 ----------
    def open(self) -> None:
        self._ser = serial.Serial(
            port=self.port,
            baudrate=self.baudrate,
            bytesize=8,
            parity="N",
            stopbits=1,
            timeout=self.timeout,
        )

    def close(self) -> None:
        if self._ser is not None and self._ser.is_open:
            self._ser.close()
        self._ser = None

    def __enter__(self) -> "ByE001Module":
        self.open()
        return self

    def __exit__(self, *args) -> None:
        self.close()

    @property
    def is_open(self) -> bool:
        return self._ser is not None and self._ser.is_open

    # ---------- 底层收发 ----------
    def _send_and_recv(self, frame: bytes, read_delay: float = 0.0) -> bytes:
        """发送一帧并读取响应.

        Args:
            frame: 待发送的完整帧。
            read_delay: 发送后等待响应的延时（秒），用于慢速命令。
        """
        assert self._ser is not None, "串口未打开"
        self._ser.reset_input_buffer()
        self._ser.reset_output_buffer()
        self._ser.write(frame)
        self._ser.flush()
        if read_delay > 0:
            time.sleep(read_delay)
        # 读取响应：自有协议响应较短，Modbus 响应也较短
        # 先等一小段时间让数据到达
        time.sleep(0.05)
        resp = self._ser.read(self._ser.in_waiting or 1)
        # 再尝试读剩余数据
        time.sleep(0.05)
        rest = self._ser.read(self._ser.in_waiting)
        return resp + rest

    # ---------- 继电器控制 ----------
    def relay_open(self) -> str:
        """打开继电器."""
        frame = self.proto.build_relay_open()
        resp = self._send_and_recv(frame)
        return self.proto.parse_response(resp)

    def relay_close(self) -> str:
        """关闭继电器."""
        frame = self.proto.build_relay_close()
        resp = self._send_and_recv(frame)
        return self.proto.parse_response(resp)

    def relay_pulse(self, duration_units: int = 1) -> str:
        """点动继电器（打开后延时自动关闭）.

        Args:
            duration_units: 自动关闭延时，单位 100ms，取值 1~255。
        """
        frame = self.proto.build_relay_pulse(duration_units)
        resp = self._send_and_recv(frame, read_delay=duration_units * 0.1)
        return self.proto.parse_response(resp)

    def relay_read(self) -> RelayState:
        """读取继电器状态."""
        frame = self.proto.build_relay_read()
        resp = self._send_and_recv(frame)
        val = self.proto.parse_relay_read_response(resp)
        return RelayState.OPEN if val else RelayState.CLOSED

    # ---------- TTS 播报 ----------
    def speak(self, text: str, **kwargs) -> str:
        """播报文本.

        支持通过关键字参数设置播报参数（TTS 标记）：
            volume: 音量 1~10 ([v*])
            speed: 语速 0~10 ([s*])
            tone: 语调 0~10 ([t*])
            speaker: 发音人 Speaker 或 int ([m*])
            number_mode: 数字处理 0/1/2 ([n*])
            pause_ms: 静音时长 ms ([p*])
            pinyin: 是否识别拼音 0/1 ([i*])
            surname: 姓名读音 0/1/2 ([r*])
            prompt: 提示音 0/1 ([x*])
            one_reading: "1"读法 0/1 ([y*])
            prosody: 韵律标注 0/1 ([z*])
            style: 发音风格 0/1 ([f*])
            read_punct: 读标点 0/1 ([b*])

        Args:
            text: 播报文本（不含 '#' 前缀，自动添加）。
            **kwargs: 播报参数。
        """
        full_text = self.build_tts_text(text, **kwargs)
        frame = self.proto.build_tts(full_text)
        resp = self._send_and_recv(frame)
        return self.proto.parse_response(resp)

    @staticmethod
    def build_tts_text(text: str, **kwargs) -> str:
        """根据参数构造带 TTS 标记的播报文本.

        所有标记放在文本最前面，'#' 前缀自动添加。
        """
        tags = []
        if "volume" in kwargs:
            v = kwargs["volume"]
            if 0 <= v <= 10:
                tags.append(f"[v{v}]")
        if "speed" in kwargs:
            s = kwargs["speed"]
            if 0 <= s <= 10:
                tags.append(f"[s{s}]")
        if "tone" in kwargs:
            t = kwargs["tone"]
            if 0 <= t <= 10:
                tags.append(f"[t{t}]")
        if "speaker" in kwargs:
            sp = kwargs["speaker"]
            if isinstance(sp, Speaker):
                sp = sp.value
            tags.append(f"[m{sp}]")
        if "number_mode" in kwargs:
            n = kwargs["number_mode"]
            if n in (0, 1, 2):
                tags.append(f"[n{n}]")
        if "pause_ms" in kwargs:
            tags.append(f"[p{kwargs['pause_ms']}]")
        if "pinyin" in kwargs:
            if kwargs["pinyin"] in (0, 1):
                tags.append(f"[i{kwargs['pinyin']}]")
        if "surname" in kwargs:
            r = kwargs["surname"]
            if r in (0, 1, 2):
                tags.append(f"[r{r}]")
        if "prompt" in kwargs:
            if kwargs["prompt"] in (0, 1):
                tags.append(f"[x{kwargs['prompt']}]")
        if "one_reading" in kwargs:
            if kwargs["one_reading"] in (0, 1):
                tags.append(f"[y{kwargs['one_reading']}]")
        if "prosody" in kwargs:
            if kwargs["prosody"] in (0, 1):
                tags.append(f"[z{kwargs['prosody']}]")
        if "style" in kwargs:
            if kwargs["style"] in (0, 1):
                tags.append(f"[f{kwargs['style']}]")
        if "read_punct" in kwargs:
            if kwargs["read_punct"] in (0, 1):
                tags.append(f"[b{kwargs['read_punct']}]")

        prefix = TTS_PREFIX + "".join(tags)
        if text.startswith(TTS_PREFIX):
            text = text[1:]
        return prefix + text

    # ---------- 音量设定（自有协议） ----------
    def set_volume(self, level: int) -> str:
        """设置全局音量级别 (1~10).

        仅自有协议支持；Modbus 协议请在播报内容中使用 [vN] 标记。
        """
        frame = self.proto.build_set_volume(level)
        resp = self._send_and_recv(frame)
        return self.proto.parse_response(resp)

    # ---------- 上电语音设置（自有协议） ----------
    def set_poweron_voice(self, text: str) -> str:
        """设置上电自动播报内容.

        仅自有协议支持。
        """
        frame = self.proto.build_set_poweron_voice(text)
        resp = self._send_and_recv(frame)
        return self.proto.parse_response(resp)
