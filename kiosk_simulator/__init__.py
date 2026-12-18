"""Kiosk ↔ RK3588 局域网 MQTT 模拟器（协议 v1.2 §3）.

支持两种角色：
  - KioskSimulator:       模拟安卓 Kiosk 屏，发 local/order/*、local/ui/heartbeat
  - RKLocalServiceSim:    模拟 RK3588 上的 service_local_comm，发 local/cart/status、
                          local/task/event、local/time/sync，收 Kiosk 上行

Broker 默认 192.168.100.1:1883（RNDIS 私有网段），可用 --broker 覆盖.
"""

from .kiosk_client import KioskSimulator
from .rk_local_sim import RKLocalServiceSim

__all__ = ["KioskSimulator", "RKLocalServiceSim"]
__version__ = "1.0.0"
