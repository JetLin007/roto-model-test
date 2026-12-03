"""制冰机高层封装与寄存器定义.

寄存器地址对照表（文档 1-based）：
    1   高水位状态       R   0=低于高水位, 1=高于高水位
    2   低水位状态       R   0=低于低水位, 1=高于低水位
    3   冰满             R   0=冰未满, 1=冰满
    4   进水故障         R   0=正常, 1=进水故障
    5   水位线故障       R   0=正常, 1=水位线故障
    6   电机过载         R   0=正常, 1=电机过载
    7   开关机           R/W 0=关机, 1=开机
    8   压缩机状态       R   0=停止, 1=运行
    9   电机状态         R   0=停止, 1=运行
    10  出冰电磁阀       R/W 0=关闭, 1=打开
    11  进水状态         R/W 0=关闭, 1=打开
    12  主水泵1(进水)    R/W 0=关闭, 1=打开
    13  出水水泵3        R/W 0=关闭, 1=打开
    14  单次时间出冰     W   0=无限, 0x0001=0.1秒, 0x0014=2秒
    15  冰满开关状态异常 R   0=正常, 1=冰满开关异常
    16  故障复位操作     W   1=执行复位故障一次
    17  单次重量出冰     W   0x0001=1g, 0x0014=20g (不低于20g)
    18  出冰完成状态     R   0=无状态, 1=单次出冰成功, 2=出冰超时异常
"""

from dataclasses import dataclass
from enum import IntEnum
from typing import Optional

from .modbus_client import ModbusRtuClient


# 寄存器描述表
REGISTER_MAP = {
    1:  {"name": "高水位状态",   "rw": "R", "desc": "0=低于高水位, 1=高于高水位"},
    2:  {"name": "低水位状态",   "rw": "R", "desc": "0=低于低水位, 1=高于低水位"},
    3:  {"name": "冰满",         "rw": "R", "desc": "0=冰未满, 1=冰满"},
    4:  {"name": "进水故障",     "rw": "R", "desc": "0=正常, 1=进水故障"},
    5:  {"name": "水位线故障",   "rw": "R", "desc": "0=正常, 1=水位线故障"},
    6:  {"name": "电机过载",     "rw": "R", "desc": "0=正常, 1=电机过载"},
    7:  {"name": "开关机",       "rw": "R/W", "desc": "0=关机, 1=开机"},
    8:  {"name": "压缩机状态",   "rw": "R", "desc": "0=停止, 1=运行"},
    9:  {"name": "电机状态",     "rw": "R", "desc": "0=停止, 1=运行"},
    10: {"name": "出冰电磁阀",   "rw": "R/W", "desc": "0=关闭, 1=打开"},
    11: {"name": "进水状态",     "rw": "R/W", "desc": "0=关闭, 1=打开"},
    12: {"name": "主水泵1(进水)", "rw": "R/W", "desc": "0=关闭, 1=打开"},
    13: {"name": "出水水泵3",    "rw": "R/W", "desc": "0=关闭, 1=打开"},
    14: {"name": "单次时间出冰", "rw": "W", "desc": "0=无限, 0x0001=0.1秒, 0x0014=2秒"},
    15: {"name": "冰满开关状态异常", "rw": "R", "desc": "0=正常, 1=冰满开关异常"},
    16: {"name": "故障复位操作", "rw": "W", "desc": "1=执行复位故障一次"},
    17: {"name": "单次重量出冰", "rw": "W", "desc": "0x0001=1g, 0x0014=20g (不低于20g)"},
    18: {"name": "出冰完成状态", "rw": "R", "desc": "0=无状态, 1=单次出冰成功, 2=出冰超时异常"},
}


class DispenseStatus(IntEnum):
    """出冰完成状态（寄存器 18）."""

    NONE = 0          # 无状态
    SUCCESS = 1       # 单次出冰成功
    TIMEOUT = 2       # 出冰超时异常


class MachineState(IntEnum):
    """开关机状态（寄存器 7）."""

    OFF = 0
    ON = 1


@dataclass
class IceMakerStatus:
    """制冰机完整状态快照（寄存器 1~13, 15, 18）."""

    high_water: Optional[int] = None       # 高水位状态
    low_water: Optional[int] = None        # 低水位状态
    ice_full: Optional[int] = None         # 冰满
    water_inlet_fault: Optional[int] = None   # 进水故障
    water_line_fault: Optional[int] = None    # 水位线故障
    motor_overload: Optional[int] = None      # 电机过载
    power: Optional[int] = None            # 开关机
    compressor: Optional[int] = None       # 压缩机状态
    motor: Optional[int] = None            # 电机状态
    ice_valve: Optional[int] = None        # 出冰电磁阀
    water_inlet: Optional[int] = None      # 进水状态
    water_pump1: Optional[int] = None      # 主水泵1
    water_pump3: Optional[int] = None      # 出水水泵3
    ice_full_switch_fault: Optional[int] = None  # 冰满开关异常
    dispense_status: Optional[int] = None  # 出冰完成状态

    @property
    def is_on(self) -> bool:
        return self.power == 1

    @property
    def has_fault(self) -> bool:
        return any([
            self.water_inlet_fault == 1,
            self.water_line_fault == 1,
            self.motor_overload == 1,
            self.ice_full_switch_fault == 1,
            self.dispense_status == DispenseStatus.TIMEOUT,
        ])

    @property
    def faults_text(self) -> list:
        faults = []
        if self.water_inlet_fault == 1:
            faults.append("进水故障")
        if self.water_line_fault == 1:
            faults.append("水位线故障")
        if self.motor_overload == 1:
            faults.append("电机过载")
        if self.ice_full_switch_fault == 1:
            faults.append("冰满开关异常")
        if self.dispense_status == DispenseStatus.TIMEOUT:
            faults.append("出冰超时异常")
        return faults

    def to_dict(self) -> dict:
        return {
            "high_water": self.high_water,
            "low_water": self.low_water,
            "ice_full": self.ice_full,
            "water_inlet_fault": self.water_inlet_fault,
            "water_line_fault": self.water_line_fault,
            "motor_overload": self.motor_overload,
            "power": self.power,
            "compressor": self.compressor,
            "motor": self.motor,
            "ice_valve": self.ice_valve,
            "water_inlet": self.water_inlet,
            "water_pump1": self.water_pump1,
            "water_pump3": self.water_pump3,
            "ice_full_switch_fault": self.ice_full_switch_fault,
            "dispense_status": self.dispense_status,
            "is_on": self.is_on,
            "has_fault": self.has_fault,
            "faults": self.faults_text,
        }


class IceMaker:
    """制冰机操作封装.

    Args:
        client: 已配置的 ModbusRtuClient 实例。
    """

    # 寄存器地址（1-based）
    REG_HIGH_WATER = 1
    REG_LOW_WATER = 2
    REG_ICE_FULL = 3
    REG_WATER_INLET_FAULT = 4
    REG_WATER_LINE_FAULT = 5
    REG_MOTOR_OVERLOAD = 6
    REG_POWER = 7
    REG_COMPRESSOR = 8
    REG_MOTOR = 9
    REG_ICE_VALVE = 10
    REG_WATER_INLET = 11
    REG_WATER_PUMP1 = 12
    REG_WATER_PUMP3 = 13
    REG_TIME_DISPENSE = 14
    REG_ICE_FULL_SWITCH_FAULT = 15
    REG_FAULT_RESET = 16
    REG_WEIGHT_DISPENSE = 17
    REG_DISPENSE_STATUS = 18

    def __init__(self, client: ModbusRtuClient) -> None:
        self.client = client

    # ---------- 底层寄存器读写 ----------
    def _read_reg(self, address: int) -> int:
        return self.client.read_holding_registers(address, 1)[0]

    def _write_reg(self, address: int, value: int) -> None:
        self.client.write_single_register(address, value)

    # ---------- 状态读取 ----------
    def read_status(self) -> IceMakerStatus:
        """一次性读取全部状态寄存器（1~13, 15, 18）."""
        # 连续读 1~13（13 个寄存器）
        block1 = self.client.read_holding_registers(1, 13)
        status = IceMakerStatus(
            high_water=block1[0],
            low_water=block1[1],
            ice_full=block1[2],
            water_inlet_fault=block1[3],
            water_line_fault=block1[4],
            motor_overload=block1[5],
            power=block1[6],
            compressor=block1[7],
            motor=block1[8],
            ice_valve=block1[9],
            water_inlet=block1[10],
            water_pump1=block1[11],
            water_pump3=block1[12],
        )
        # 寄存器 15
        status.ice_full_switch_fault = self._read_reg(self.REG_ICE_FULL_SWITCH_FAULT)
        # 寄存器 18
        status.dispense_status = self._read_reg(self.REG_DISPENSE_STATUS)
        return status

    # ---------- 单寄存器读取 ----------
    def get_high_water(self) -> int:
        return self._read_reg(self.REG_HIGH_WATER)

    def get_low_water(self) -> int:
        return self._read_reg(self.REG_LOW_WATER)

    def get_ice_full(self) -> int:
        return self._read_reg(self.REG_ICE_FULL)

    def get_water_inlet_fault(self) -> int:
        return self._read_reg(self.REG_WATER_INLET_FAULT)

    def get_water_line_fault(self) -> int:
        return self._read_reg(self.REG_WATER_LINE_FAULT)

    def get_motor_overload(self) -> int:
        return self._read_reg(self.REG_MOTOR_OVERLOAD)

    def get_power(self) -> int:
        return self._read_reg(self.REG_POWER)

    def get_compressor(self) -> int:
        return self._read_reg(self.REG_COMPRESSOR)

    def get_motor(self) -> int:
        return self._read_reg(self.REG_MOTOR)

    def get_ice_valve(self) -> int:
        return self._read_reg(self.REG_ICE_VALVE)

    def get_water_inlet(self) -> int:
        return self._read_reg(self.REG_WATER_INLET)

    def get_water_pump1(self) -> int:
        return self._read_reg(self.REG_WATER_PUMP1)

    def get_water_pump3(self) -> int:
        return self._read_reg(self.REG_WATER_PUMP3)

    def get_ice_full_switch_fault(self) -> int:
        return self._read_reg(self.REG_ICE_FULL_SWITCH_FAULT)

    def get_dispense_status(self) -> int:
        return self._read_reg(self.REG_DISPENSE_STATUS)

    # ---------- 控制类操作 ----------
    def power_on(self) -> None:
        """开机（寄存器 7 写 1）."""
        self._write_reg(self.REG_POWER, 1)

    def power_off(self) -> None:
        """关机（寄存器 7 写 0）."""
        self._write_reg(self.REG_POWER, 0)

    def open_ice_valve(self) -> None:
        """打开出冰电磁阀（寄存器 10 写 1）."""
        self._write_reg(self.REG_ICE_VALVE, 1)

    def close_ice_valve(self) -> None:
        """关闭出冰电磁阀（寄存器 10 写 0）."""
        self._write_reg(self.REG_ICE_VALVE, 0)

    def open_water_inlet(self) -> None:
        """打开进水（寄存器 11 写 1）."""
        self._write_reg(self.REG_WATER_INLET, 1)

    def close_water_inlet(self) -> None:
        """关闭进水（寄存器 11 写 0）."""
        self._write_reg(self.REG_WATER_INLET, 0)

    def open_water_pump1(self) -> None:
        """打开主水泵1（寄存器 12 写 1）."""
        self._write_reg(self.REG_WATER_PUMP1, 1)

    def close_water_pump1(self) -> None:
        """关闭主水泵1（寄存器 12 写 0）."""
        self._write_reg(self.REG_WATER_PUMP1, 0)

    def open_water_pump3(self) -> None:
        """打开出水水泵3（寄存器 13 写 1）."""
        self._write_reg(self.REG_WATER_PUMP3, 1)

    def close_water_pump3(self) -> None:
        """关闭出水水泵3（寄存器 13 写 0）."""
        self._write_reg(self.REG_WATER_PUMP3, 0)

    def dispense_by_time(self, units_0_1s: int) -> None:
        """按时间出冰（寄存器 14）.

        Args:
            units_0_1s: 出冰时间，单位 0.1 秒。
                        0=无限出冰，0x0001=0.1秒，0x0014=2秒。
        """
        if not 0 <= units_0_1s <= 0xFFFF:
            raise ValueError("时间出冰值范围 0~65535")
        self._write_reg(self.REG_TIME_DISPENSE, units_0_1s)

    def dispense_by_weight(self, grams: int) -> None:
        """按重量出冰（寄存器 17）.

        Args:
            grams: 出冰重量（克）。单次称重不能低于 20g。
        """
        if grams < 20:
            raise ValueError("单次称重出冰不能低于 20g")
        if grams > 0xFFFF:
            raise ValueError("重量出冰值不能超过 65535")
        self._write_reg(self.REG_WEIGHT_DISPENSE, grams)

    def reset_fault(self) -> None:
        """执行故障复位（寄存器 16 写 1）."""
        self._write_reg(self.REG_FAULT_RESET, 1)

    # ---------- 通用寄存器读写 ----------
    def read_register(self, address: int) -> int:
        """读取指定寄存器（1-based 地址）."""
        if address not in REGISTER_MAP:
            raise ValueError(f"未知寄存器地址: {address}")
        return self._read_reg(address)

    def write_register(self, address: int, value: int) -> None:
        """写入指定寄存器（1-based 地址）."""
        info = REGISTER_MAP.get(address)
        if info is None:
            raise ValueError(f"未知寄存器地址: {address}")
        if "W" not in info["rw"]:
            raise ValueError(f"寄存器 {address} ({info['name']}) 为只读")
        self._write_reg(address, value)
