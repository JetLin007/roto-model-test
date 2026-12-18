"""模拟 RK3588 service_local_comm 节点（v1.2 §3）.

职责：
- 连接内网 Broker，订阅 Kiosk 3 个上行主题
- 心跳断线检测：2s 周期 × 3 次 = 6s 没收到 → 判定 KIOSK_OFFLINE（§4.4）
- 提供 broadcast_cart_status / broadcast_task_event / broadcast_time_sync
  供外部（比如脚本模拟云端履约场景）调用，向 Kiosk 广播 UI 状态
- 维护本地 cart_state 状态机（IDLE/ORDERING/MAKING/REMOTE_DRIVE/FAULT）
"""

from __future__ import annotations

import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Callable, Optional

# 优先复用 cloud_simulator 的 MqttClient + logger
try:
    from cloud_simulator.mqtt_client import MqttClient
    from cloud_simulator.logger import logger
except ImportError:
    import json
    import logging

    import paho.mqtt.client as mqtt

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%H:%M:%S",
    )
    logger = logging.getLogger("rk_sim")

    from . import local_protocol as _lp_fb

    class MqttClient:  # type: ignore[no-redef]
        def __init__(self, broker, port=1883, cart_id="", username=None, password=None,
                     use_tls=False, keepalive=60, topic_prefix=None):
            self.broker, self.port = broker, port
            self.topic_prefix = topic_prefix or ""
            self._client = mqtt.Client(
                client_id=f"rk_{uuid.uuid4().hex[:8]}", protocol=mqtt.MQTTv5,
            )
            if username:
                self._client.username_pw_set(username, password)
            self._connected = threading.Event()
            self._handlers: dict = {}
            self._pending_subs: list = []
            self._client.on_connect = self._on_connect
            self._client.on_message = self._on_message

        def _on_connect(self, client, userdata, flags, reason_code, properties=None):
            if reason_code == 0 or (hasattr(reason_code, "value") and reason_code.value == 0):
                self._connected.set()
                for t, q in self._pending_subs:
                    client.subscribe(t, qos=q)
                self._pending_subs.clear()
                logger.info("MQTT 已连接 %s:%s", self.broker, self.port)
            else:
                logger.error("连接被拒绝 reason=%s", reason_code)

        def _on_message(self, client, userdata, msg):
            suffix = msg.topic[len(self.topic_prefix):] if self.topic_prefix else msg.topic
            try:
                h = self._handlers.get(suffix)
                if h:
                    h(suffix, json.loads(msg.payload.decode("utf-8")))
            except Exception as e:
                logger.error("RX 解析失败: %s", e)

        def connect(self):
            self._client.connect_async(self.broker, self.port, 60)
            self._client.loop_start()
            if not self._connected.wait(timeout=10):
                raise ConnectionError(f"连接 {self.broker}:{self.port} 超时")

        def disconnect(self):
            self._client.loop_stop()
            self._client.disconnect()

        def is_connected(self):
            return self._connected.is_set()

        def on(self, ts, h):
            self._handlers[ts] = h
            full = f"{self.topic_prefix}{ts}"
            q = _lp_fb.default_topic_qos.get(ts, 1)
            if self._connected.is_set():
                self._client.subscribe(full, qos=q)
            else:
                self._pending_subs.append((full, q))

        def publish(self, ts, payload, qos=None):
            q = qos if qos is not None else _lp_fb.default_topic_qos.get(ts, 1)
            self._client.publish(
                f"{self.topic_prefix}{ts}",
                json.dumps(payload, ensure_ascii=False), qos=q, retain=False,
            )


from . import local_protocol as lp
from . import local_messages as msg


@dataclass
class OrderSession:
    session_id: str
    state: str = "ORDER_STARTED"    # ORDER_STARTED / CANCELLED / CLOUD_TASK
    started_at: int = field(default_factory=lambda: int(time.time() * 1000))
    task_id: Optional[str] = None
    order_id: Optional[str] = None


class RKLocalServiceSim:
    """模拟 service_local_comm 节点."""

    def __init__(
        self,
        broker: str = "192.168.100.1",
        port: int = 1883,
        username: Optional[str] = None,
        password: Optional[str] = None,
        topic_prefix: str = "",
    ):
        self.broker = broker
        self.port = port
        self.client = MqttClient(
            broker=broker, port=port, cart_id="",
            username=username, password=password, topic_prefix=topic_prefix,
        )

        # 内部状态
        self.cart_state: str = lp.CartState.IDLE.value
        self.active_sessions: dict[str, OrderSession] = {}

        # 心跳断线检测
        self._last_hb_ts: Optional[int] = None   # ms
        self._kiosk_online: bool = False
        self._last_kiosk_alarm: Optional[str] = None
        self._checker_stop = threading.Event()
        self._checker_thread: Optional[threading.Thread] = None

        self._lock = threading.Lock()

        # 回调
        self.on_order_start: Optional[Callable[[dict], None]] = None
        self.on_order_cancel: Optional[Callable[[dict], None]] = None
        self.on_kiosk_alarm: Optional[Callable[[str], None]] = None  # "KIOSK_OFFLINE"/"KIOSK_RECOVERED"

    # ------------------------------------------------------------------
    # 生命周期
    # ------------------------------------------------------------------

    def start(self) -> None:
        self.client.on(lp.Topics.ORDER_START,  self._on_order_start)
        self.client.on(lp.Topics.ORDER_CANCEL, self._on_order_cancel)
        self.client.on(lp.Topics.UI_HEARTBEAT,  self._on_heartbeat)
        self.client.connect()
        self._start_hb_checker()
        # 启动后先广播一次 cart/status=IDLE
        self.broadcast_cart_status(lp.CartState.IDLE.value, "服务就绪")
        logger.success(f"RK 本地服务模拟器已启动 broker={self.broker}:{self.port}")

    def stop(self) -> None:
        self._checker_stop.set()
        if self._checker_thread:
            self._checker_thread.join(timeout=2)
        self.client.disconnect()
        logger.info("RK 本地服务模拟器已停止")

    # ------------------------------------------------------------------
    # 对外：RK → Kiosk 下行广播
    # ------------------------------------------------------------------

    def broadcast_cart_status(self, state: str, message: str = "") -> dict:
        """QoS 0，车在运动时不追求严格送达."""
        payload = msg.make_cart_status(state, message)
        self.client.publish(lp.Topics.CART_STATUS, payload)
        with self._lock:
            self.cart_state = state
        logger.info(f"→ cart/status  state={state}  msg={message}")
        return payload

    def broadcast_task_event(
        self, task_id: str, action_id: str, status: str,
        pickup_code: Optional[str] = None,
        message: str = "",
    ) -> dict:
        """QoS 1，任务状态必须送达."""
        payload = msg.make_task_event(
            task_id, action_id, status,
            pickup_code=pickup_code, message=message,
        )
        self.client.publish(lp.Topics.TASK_EVENT, payload)
        logger.info(f"→ task/event  task={task_id} action={action_id} status={status}")
        return payload

    def broadcast_time_sync(self, **kwargs) -> dict:
        payload = msg.make_time_sync(**kwargs)
        self.client.publish(lp.Topics.TIME_SYNC, payload)
        logger.info(f"→ time/sync  utc={payload['server_time_utc']}")
        return payload

    # ------------------------------------------------------------------
    # 典型场景联动脚本（演示完整订单流程）
    # ------------------------------------------------------------------

    def run_demo_order_flow(
        self,
        task_id: str,
        action_id: str = "ACT-001",
        pickup_code: str = "0088",
        pickup_delay_sec: int = 8,
    ) -> None:
        """模拟云端履约流程：ORDERING → MAKING → PRODUCED → PICKED_UP → IDLE.

        用于在没有真实云端时演示完整 RK→Kiosk UI 刷新链路。
        """
        self.broadcast_cart_status(lp.CartState.ORDERING.value, "订单已收到")
        self.broadcast_cart_status(lp.CartState.MAKING.value, "咖啡制作中...")
        time.sleep(1.5)
        self.broadcast_task_event(
            task_id, action_id, lp.TaskStatusLocal.MAKING.value,
            message="正在制作拿铁",
        )
        time.sleep(2.5)
        self.broadcast_task_event(
            task_id, action_id, lp.TaskStatusLocal.PRODUCED.value,
            pickup_code=pickup_code,
            message=f"您的拿铁已制作完成，取餐码 {pickup_code}",
        )
        logger.info(f"等待 {pickup_delay_sec}s 模拟取货...")
        time.sleep(pickup_delay_sec)
        self.broadcast_task_event(
            task_id, action_id, lp.TaskStatusLocal.PICKED_UP.value,
            message="已完成取货",
        )
        self.broadcast_cart_status(lp.CartState.IDLE.value, "服务就绪")
        logger.info("✓ 演示订单流程完成")

    # ------------------------------------------------------------------
    # 内部：心跳断线检测（v1.2 §4.4）
    # ------------------------------------------------------------------

    def _start_hb_checker(self) -> None:
        def _loop():
            # 等首次心跳到来（最多 20s），没收到就判定离线
            for _ in range(10):
                if self._checker_stop.is_set():
                    return
                if self._last_hb_ts is not None:
                    break
                self._checker_stop.wait(lp.HEARTBEAT_PERIOD_SEC)

            while not self._checker_stop.is_set():
                self._checker_stop.wait(lp.HEARTBEAT_PERIOD_SEC)
                with self._lock:
                    last = self._last_hb_ts
                if last is None:
                    continue
                gap_ms = int(time.time() * 1000) - last
                # 阈值：心跳周期 × (丢包次数+1)，即连续 missed 次都没收到即离线
                offline_gap = lp.HEARTBEAT_PERIOD_SEC * 1000 * (lp.HEARTBEAT_MISSED_THRESH + 1)
                if gap_ms > offline_gap:
                    if self._kiosk_online:
                        self._kiosk_online = False
                        self._last_kiosk_alarm = "KIOSK_OFFLINE"
                        logger.warning(f"⚠️  KIOSK_OFFLINE  gap={gap_ms}ms")
                        if self.on_kiosk_alarm:
                            self.on_kiosk_alarm("KIOSK_OFFLINE")
                else:
                    if not self._kiosk_online:
                        self._kiosk_online = True
                        self._last_kiosk_alarm = "KIOSK_RECOVERED"
                        logger.info("✅  KIOSK_RECOVERED")
                        if self.on_kiosk_alarm:
                            self.on_kiosk_alarm("KIOSK_RECOVERED")

        self._checker_thread = threading.Thread(
            target=_loop, name="rk-hb-check", daemon=True,
        )
        self._checker_thread.start()
        logger.info(
            f"心跳检测已启动，阈值 "
            f"{lp.HEARTBEAT_PERIOD_SEC}s×{lp.HEARTBEAT_MISSED_THRESH}"
            f"={lp.HEARTBEAT_PERIOD_SEC * lp.HEARTBEAT_MISSED_THRESH}s"
        )

    # ------------------------------------------------------------------
    # 上行 handler（Kiosk → RK）
    # ------------------------------------------------------------------

    def _on_order_start(self, topic: str, payload: dict) -> None:
        sess = payload.get("session_id", "")
        with self._lock:
            self.active_sessions[sess] = OrderSession(session_id=sess)
        logger.info(f"← order/start  session={sess}")
        if self.on_order_start:
            self.on_order_start(payload)

    def _on_order_cancel(self, topic: str, payload: dict) -> None:
        sess = payload.get("session_id", "")
        with self._lock:
            s = self.active_sessions.get(sess)
            if s:
                s.state = "CANCELLED"
        logger.info(
            f"← order/cancel  session={sess} "
            f"reason={payload.get('reason')} order_id={payload.get('order_id')}"
        )
        if self.on_order_cancel:
            self.on_order_cancel(payload)

    def _on_heartbeat(self, topic: str, payload: dict) -> None:
        self._last_hb_ts = int(time.time() * 1000)
        if not self._kiosk_online:
            self._kiosk_online = True
            logger.info("✅ Kiosk 心跳恢复")

    # ------------------------------------------------------------------
    # 查询接口
    # ------------------------------------------------------------------

    def get_kiosk_online(self) -> bool:
        with self._lock:
            return self._kiosk_online

    def get_active_sessions(self) -> list[dict]:
        with self._lock:
            return [s.__dict__ for s in self.active_sessions.values()]
