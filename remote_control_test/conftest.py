"""通用 fixtures — Mock 串口."""

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


class MockSerial:
    """模拟 pyserial.Serial，用于单元测试."""

    def __init__(self, port="MOCK", baudrate=9600, **kwargs):
        self.port = port
        self.baudrate = baudrate
        self.is_open = True
        self.dtr = False
        self.rts = False
        # 可配置：收到什么请求，返回什么响应
        self.response_map: dict[bytes, bytes] = {}
        self.default_response: bytes = b""
        self.last_sent: bytes = b""
        self._input_buffer: bytes = b""

    def write(self, data: bytes) -> int:
        self.last_sent = bytes(data)
        # 根据发送的帧查找响应
        resp = self.response_map.get(data, self.default_response)
        self._input_buffer = resp
        return len(data)

    def flush(self):
        pass

    def read(self, size: int = 1) -> bytes:
        if len(self._input_buffer) >= size:
            data = self._input_buffer[:size]
            self._input_buffer = self._input_buffer[size:]
            return data
        # 不够的话把剩余的返回
        data = self._input_buffer
        self._input_buffer = b""
        return data

    def reset_input_buffer(self):
        self._input_buffer = b""

    def reset_output_buffer(self):
        pass

    def close(self):
        self.is_open = False


@pytest.fixture
def mock_serial():
    """创建一个 MockSerial 实例."""
    return MockSerial()
