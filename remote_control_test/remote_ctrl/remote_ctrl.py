"""Q1200 无线遥控器高层封装.

寄存器映射（文档中的 40001 起始 → Modbus 帧地址 0-based）：

| PLC 地址 | Modbus 地址 | 内容 |
|---------|------------|------|
| 40001   | 0x0000     | Word1: 按键状态 + 心跳 + 通讯状态 |
| 40002   | 0x0001     | Word2: B/C/D 门 + 备用 |
| 40003   | 0x0002     | Word3: START |

Word1 位定义 (文档 "中文版"):
  HighByte (BYTE0):
    bit0: 急停（拍下为1）
    bit1: 前进
    bit2: 后退
    bit3: 左转
    bit4: 右转
    bit5: 加速
    bit6: 减速
    bit7: A门
  LowByte (BYTE1):
    bit0: 每100ms自加1（心跳计数器）
    bit1-6: 未定义
    bit7: 通讯状态（发射器正常=1，信号丢失=0）

Word2 位定义:
  LowByte (BYTE3):
    bit0: B门
    bit1: C门
    bit2: D门
    bit3: 备用
    bit4: 备用

Word3 位定义:
  LowByte (BYTE5):
    bit1: START

备注：发射器信号丢失时所有功能 2.5s 后置零。
"""

from dataclasses import dataclass, field
from typing import Optional

from .modbus_client import ModbusRtuClient


# ---------- 寄存器地址（0-based） ----------
REGISTER_WORD1 = 0   # PLC 40001
REGISTER_WORD2 = 1   # PLC 40002
REGISTER_WORD3 = 2   # PLC 40003

# ---------- Word1 位掩码 ----------
class Word1Bit:
    # HighByte (BYTE0) - word bit 8~15
    ESTOP     = 1 << 8    # bit8  急停
    UP        = 1 << 9    # bit9  前进
    DOWN      = 1 << 10   # bit10 后退
    LEFT      = 1 << 11   # bit11 左转
    RIGHT     = 1 << 12   # bit12 右转
    SPEED_UP  = 1 << 13   # bit13 加速
    SPEED_DN  = 1 << 14   # bit14 减速
    DOOR_A    = 1 << 15   # bit15 A门

    # LowByte (BYTE1) - word bit 0~7
    HEARTBEAT_MASK = 0x7F  # bit0~6 心跳计数器（每100ms自加1）
    COMM_OK        = 1 << 7    # bit7  通讯状态


# ---------- Word2 位掩码 ----------
class Word2Bit:
    DOOR_B    = 1 << 0    # bit0 B门
    DOOR_C    = 1 << 1    # bit1 C门
    DOOR_D    = 1 << 2    # bit2 D门
    SPARE_1   = 1 << 3    # bit3 备用
    SPARE_2   = 1 << 4    # bit4 备用


# ---------- Word3 位掩码 ----------
class Word3Bit:
    START     = 1 << 1    # bit1 START


@dataclass
class KeyState:
    """按键状态（从寄存器位解析）."""
    # Word1
    estop: bool = False
    up: bool = False
    down: bool = False
    left: bool = False
    right: bool = False
    speed_up: bool = False
    speed_down: bool = False
    door_a: bool = False
    comm_ok: bool = False

    # Word2
    door_b: bool = False
    door_c: bool = False
    door_d: bool = False
    spare_1: bool = False
    spare_2: bool = False

    # Word3
    start: bool = False

    # 心跳相关
    heartbeat_raw: int = 0       # 低字节原始值
    heartbeat_delta: int = 0     # 与上次读取的增量（计数周期）
    heartbeat_interval_ms: int = 100  # 每步对应毫秒数


@dataclass
class RemoteCtrlData:
    """遥控器完整数据快照."""
    word1: int = 0
    word2: int = 0
    word3: int = 0
    word4: int = 0  # 厂家工具 quantity=4，多出来的寄存器
    keys: KeyState = field(default_factory=KeyState)
    timestamp: float = 0.0  # 本机时间戳


class RemoteCtrl:
    """Q1200 无线遥控器高层封装."""

    def __init__(
        self,
        port: str,
        slave_id: int = 5,
        baudrate: int = 9600,
        timeout: float = 0.1,
    ) -> None:
        self._client = ModbusRtuClient(
            port=port,
            baudrate=baudrate,
            slave_id=slave_id,
            timeout=timeout,
        )
        self._last_hb: Optional[int] = None

    @property
    def client(self) -> ModbusRtuClient:
        return self._client

    # ---------- 生命周期 ----------
    def open(self) -> None:
        self._client.open()

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> "RemoteCtrl":
        self.open()
        return self

    def __exit__(self, *args) -> None:
        self.close()

    # ---------- 解析逻辑 ----------
    @staticmethod
    def parse_keys(word1: int, word2: int, word3: int) -> KeyState:
        """从三个寄存器值解析按键状态."""
        keys = KeyState()

        # Word1
        keys.estop     = bool(word1 & Word1Bit.ESTOP)
        keys.up        = bool(word1 & Word1Bit.UP)
        keys.down      = bool(word1 & Word1Bit.DOWN)
        keys.left      = bool(word1 & Word1Bit.LEFT)
        keys.right     = bool(word1 & Word1Bit.RIGHT)
        keys.speed_up  = bool(word1 & Word1Bit.SPEED_UP)
        keys.speed_down= bool(word1 & Word1Bit.SPEED_DN)
        keys.door_a    = bool(word1 & Word1Bit.DOOR_A)
        keys.comm_ok   = bool(word1 & Word1Bit.COMM_OK)
        keys.heartbeat_raw = word1 & Word1Bit.HEARTBEAT_MASK  # 低 7 位心跳

        # Word2
        keys.door_b    = bool(word2 & Word2Bit.DOOR_B)
        keys.door_c    = bool(word2 & Word2Bit.DOOR_C)
        keys.door_d    = bool(word2 & Word2Bit.DOOR_D)
        keys.spare_1   = bool(word2 & Word2Bit.SPARE_1)
        keys.spare_2   = bool(word2 & Word2Bit.SPARE_2)

        # Word3
        keys.start     = bool(word3 & Word3Bit.START)

        return keys

    # ---------- 高层 API ----------
    def read_all(self) -> RemoteCtrlData:
        """读取全部寄存器（厂家工具默认 Quantity=4）并解析为 RemoteCtrlData."""
        regs = self._client.read_holding_registers(
            address=REGISTER_WORD1, count=4
        )
        word1, word2, word3 = regs[0], regs[1], regs[2]
        word4 = regs[3] if len(regs) > 3 else 0

        keys = self.parse_keys(word1, word2, word3)

        # 计算心跳增量
        if self._last_hb is not None:
            raw = keys.heartbeat_raw
            delta = (raw - self._last_hb) & 0xFF  # 8 位循环
            keys.heartbeat_delta = delta
        self._last_hb = keys.heartbeat_raw

        import time
        return RemoteCtrlData(
            word1=word1,
            word2=word2,
            word3=word3,
            word4=word4,
            keys=keys,
            timestamp=time.time(),
        )

    def read_keys(self) -> KeyState:
        """仅读取按键状态（忽略心跳增量追踪）."""
        data = self.read_all()
        return data.keys

    def comm_ok(self) -> bool:
        """快速读取通讯状态位."""
        regs = self._client.read_holding_registers(
            address=REGISTER_WORD1, count=1
        )
        return bool(regs[0] & Word1Bit.COMM_OK)
