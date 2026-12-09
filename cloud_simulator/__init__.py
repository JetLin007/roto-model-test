"""移动售卖车云端模拟器（基于通信协议 v1.3）.

包入口，暴露核心类与协议常量，便于外部脚本集成：

    from cloud_simulator import CloudSimulator, protocol

    sim = CloudSimulator(broker="broker.emqx.io", cart_id="cart-001")
    sim.start()
    sim.place_order(...)
"""

from .cloud_simulator import CloudSimulator
from . import protocol_constants as protocol
from . import messages

__all__ = ["CloudSimulator", "protocol", "messages"]
__version__ = "1.0.0"
