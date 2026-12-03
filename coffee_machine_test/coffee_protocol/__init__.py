"""广州技诺智能 咖啡机饮品制作通信协议 (V1.1) Python 测试工程.

通过 USB 转 RS232 串口与咖啡机通信，实现心跳、状态查询、饮品制作、
订单查询、料盒/饮品列表查询等功能。

参考文档：咖啡机饮品制作通信协议V1.1 (CN)- 20251022.pdf
"""

from .crc import crc16_modbus, crc16_bytes, verify_crc, append_crc
from .frame import (
    Frame,
    MessageType,
    encode_frame,
    decode_frame,
    FRAME_HEADER,
)
from .coffee_client import (
    CoffeeMachineClient,
    MachineStatus,
    MakeResult,
    OrderResult,
    Product,
    build_order_id,
)

__all__ = [
    "crc16_modbus",
    "crc16_bytes",
    "verify_crc",
    "append_crc",
    "Frame",
    "MessageType",
    "encode_frame",
    "decode_frame",
    "FRAME_HEADER",
    "CoffeeMachineClient",
    "MachineStatus",
    "MakeResult",
    "OrderResult",
    "Product",
    "build_order_id",
]
