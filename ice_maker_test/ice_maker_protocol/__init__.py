"""制冰机 Modbus-RTU 通信协议 Python 测试工程.

通过 RS485/RS232 串口与制冰机通信，实现状态查询、开关机、出冰控制、
故障复位等功能。

参考文档：制冰机modbus(2026-9-1) - 增加485复位-称重协议-增加出冰成功状态
"""

from .crc import crc16_modbus, crc16_bytes, verify_crc, append_crc
from .modbus_client import ModbusRtuClient, ModbusError, ModbusTimeoutError
from .ice_maker import (
    IceMaker,
    IceMakerStatus,
    MachineState,
    DispenseStatus,
    REGISTER_MAP,
)

__all__ = [
    "crc16_modbus",
    "crc16_bytes",
    "verify_crc",
    "append_crc",
    "ModbusRtuClient",
    "ModbusError",
    "ModbusTimeoutError",
    "IceMaker",
    "IceMakerStatus",
    "MachineState",
    "DispenseStatus",
    "REGISTER_MAP",
]
