"""Kiosk 客户端模拟器（v1.3 §3.2）.

职责：
- 连接 RK3588 内网 Broker（默认 192.168.2.2:1883；生产 broker 关闭匿名，需账号）
- 启动 2s 心跳线程，发 local/ui/heartbeat，断网后自动停发、超过 6s 判离线
- 订阅 RK 下行：local/cart/status、local/task/event、local/time/sync
  ★ local/task/event 按 v1.3 解析：event_version（单调防回退）+ actions[] 数组
    每个 action 含 status/progress/pickup_code；取餐码以字符串保留前导零
- 提供 send_order_start / send_order_cancel 供业务层调用
- 暴露 cart_state / tasks / completed / latest_time_sync 供 UI 观察

优先复用同仓库 cloud_simulator 的 MqttClient + logger；被复制出去时回退到内置实现.
"""

from __future__ import annotations

import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Callable, Optional

# ---------------------------------------------------------------------------
# 优先复用 cloud_simulator 已封装的 MqttClient + logger
# ---------------------------------------------------------------------------
try:
    from cloud_simulator.mqtt_client import MqttClient
    from cloud_simulator.logger import logger
except ImportError:  # 被单独复制出去时回退
    import json
    import logging

    import paho.mqtt.client as mqtt

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%H:%M:%S",
    )
    logger = logging.getLogger("kiosk_sim")
    # 兼容 cloud_simulator 使用的 loguru 风格 logger.success(...)
    if not hasattr(logger, "success"):
        logger.success = logger.info  # type: ignore[attr-defined]

    from . import local_protocol as _lp_fb

    class MqttClient:  # type: ignore[no-redef]
        """极简 MQTT client 回退，仅实现本包用到的 connect/publish/on/disconnect."""

        def __init__(self, broker, port=1883, cart_id="", username=None, password=None,
                     use_tls=False, keepalive=60, topic_prefix=None):
            self.broker, self.port = broker, port
            self.topic_prefix = topic_prefix or ""
            self._client = mqtt.Client(
                client_id=f"kiosk_{uuid.uuid4().hex[:8]}", protocol=mqtt.MQTTv5,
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
                payload = json.loads(msg.payload.decode("utf-8"))
                handler = self._handlers.get(suffix)
                if handler:
                    handler(suffix, payload)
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

        def on(self, topic_suffix, handler):
            self._handlers[topic_suffix] = handler
            full = f"{self.topic_prefix}{topic_suffix}"
            qos = _lp_fb.default_topic_qos.get(topic_suffix, 1)
            if self._connected.is_set():
                self._client.subscribe(full, qos=qos)
            else:
                self._pending_subs.append((full, qos))

        def publish(self, topic_suffix, payload, qos=None):
            qos = qos if qos is not None else _lp_fb.default_topic_qos.get(topic_suffix, 1)
            self._client.publish(
                f"{self.topic_prefix}{topic_suffix}",
                json.dumps(payload, ensure_ascii=False), qos=qos, retain=False,
            )


from . import local_protocol as lp
from . import local_messages as msg


@dataclass
class UiSession:
    """一次点单会话 UI 侧记录."""
    session_id: str
    state: str = "OPEN"       # OPEN / ORDERING / CANCELLED
    order_id: Optional[str] = None
    created_at: int = field(default_factory=lambda: int(time.time() * 1000))


class KioskSimulator:
    """Kiosk 模拟器（v1.3 §3.2）.

    用法:
        kiosk = KioskSimulator(broker="192.168.2.2", port=1883)
        kiosk.start()
        kiosk.send_order_start("SESS-1")
        kiosk.send_order_cancel("SESS-1", order_id="ORD-1")
        print(kiosk.cart_state)      # 来自 RK 下行
        print(kiosk.tasks)            # task_id -> {action_id, status, pickup_code, ...}
        kiosk.stop()
    """

    def __init__(
        self,
        broker: str = "192.168.2.2",
        port: int = 1883,
        username: Optional[str] = None,
        password: Optional[str] = None,
        topic_prefix: str = "",   # 内网 Broker 默认无前缀
    ):
        self.broker = broker
        self.port = port

        self.client = MqttClient(
            broker=broker, port=port, cart_id="",
            username=username, password=password, topic_prefix=topic_prefix,
        )

        # 状态观测
        self.cart_state: Optional[dict] = None
        self.latest_time_sync: Optional[dict] = None
        self.sessions: dict[str, UiSession] = {}

        # ★ v1.3：task_id -> 完整任务状态（来自 actions[] 数组解析）
        self.tasks: dict[str, dict] = {}
        self._task_versions: dict[str, int] = {}   # task_id -> 最近已处理 event_version
        self.completed: list[dict] = []             # PRODUCED 帧持久化（取餐码展示用）

        self._hb_stop = threading.Event()
        self._hb_thread: Optional[threading.Thread] = None
        self._lock = threading.Lock()
        # 消息流（供 Web UI 展示）
        self.messages: list[dict] = []
        self.last_hb_ts: float = 0.0

        # 回调（供 UI 层挂载）
        self.on_cart_status: Optional[Callable[[dict], None]] = None
        self.on_task_event: Optional[Callable[[dict], None]] = None
        self.on_time_sync: Optional[Callable[[dict], None]] = None

    # ------------------------------------------------------------------
    # 生命周期
    # ------------------------------------------------------------------

    def start(self) -> None:
        # 订阅 RK 下行
        self.client.on(lp.Topics.CART_STATUS, self._on_cart_status)
        self.client.on(lp.Topics.TASK_EVENT,  self._on_task_event)
        self.client.on(lp.Topics.TIME_SYNC,   self._on_time_sync)
        self.client.connect()
        self._start_heartbeat()
        logger.success(f"Kiosk 已启动 broker={self.broker}:{self.port}")

    def stop(self) -> None:
        self._hb_stop.set()
        if self._hb_thread:
            self._hb_thread.join(timeout=2)
        self.client.disconnect()
        logger.info("Kiosk 已停止")

    # ------------------------------------------------------------------
    # 对外 API
    # ------------------------------------------------------------------

    def send_order_start(self, session_id: str) -> dict:
        """用户进入点单态（§3.2.3）."""
        payload = msg.make_order_start(session_id)
        self.client.publish(lp.Topics.ORDER_START, payload)
        self._record("TX", lp.Topics.ORDER_START, payload)
        with self._lock:
            self.sessions[session_id] = UiSession(session_id)
        logger.info(f"→ order/start session={session_id}")
        return payload

    def send_order_cancel(
        self, session_id: str,
        order_id: Optional[str] = None,
        reason: str = lp.CancelReason.USER_CANCEL.value,
    ) -> dict:
        """用户点击取消意图（§3.2.4）."""
        payload = msg.make_order_cancel(session_id, reason=reason, order_id=order_id)
        self.client.publish(lp.Topics.ORDER_CANCEL, payload)
        self._record("TX", lp.Topics.ORDER_CANCEL, payload)
        with self._lock:
            sess = self.sessions.get(session_id)
            if sess:
                sess.state = "CANCELLED"
                sess.order_id = order_id
        logger.info(f"→ order/cancel session={session_id} order_id={order_id} reason={reason}")
        return payload

    # ------------------------------------------------------------------
    # 观测接口（供 Web UI 展示订阅信息）
    # ------------------------------------------------------------------

    def _record(self, direction: str, topic: str, payload: dict) -> None:
        with self._lock:
            self.messages.append(
                {"direction": direction, "topic": topic, "payload": payload, "ts": time.time()}
            )
            if len(self.messages) > 200:
                del self.messages[:50]

    def get_messages(self, limit: int = 50) -> list[dict]:
        with self._lock:
            return list(self.messages[-limit:])

    def get_tasks(self) -> dict[str, dict]:
        with self._lock:
            return dict(self.tasks)

    def get_completed(self, limit: int = 50) -> list[dict]:
        with self._lock:
            return list(self.completed[-limit:])

    def is_heartbeat_alive(self) -> bool:
        return (time.time() - self.last_hb_ts) < lp.HEARTBEAT_OFFLINE_SEC

    def is_connected(self) -> bool:
        return self.client.is_connected()

    # ------------------------------------------------------------------
    # 内部：心跳线程
    # ------------------------------------------------------------------

    def _start_heartbeat(self) -> None:
        def _loop():
            while not self._hb_stop.is_set():
                # 仅在连接在线时发心跳并刷新时间戳；断网后停发，
                # is_heartbeat_alive() 会随阈值超时翻 False，避免"假在线"
                if self.client.is_connected():
                    payload = msg.make_heartbeat()
                    self.client.publish(lp.Topics.UI_HEARTBEAT, payload)
                    self.last_hb_ts = time.time()
                self._hb_stop.wait(lp.HEARTBEAT_PERIOD_SEC)
        self._hb_thread = threading.Thread(target=_loop, name="kiosk-hb", daemon=True)
        self._hb_thread.start()
        logger.info(
            f"心跳已启动，周期 {lp.HEARTBEAT_PERIOD_SEC}s"
            f"（断网后自动停发，{lp.HEARTBEAT_OFFLINE_SEC}s 判离线）"
        )

    # ------------------------------------------------------------------
    # 上行 topic handler（RK 下行）
    # ------------------------------------------------------------------

    def _on_cart_status(self, topic: str, payload: dict) -> None:
        self.cart_state = payload
        self._record("RX", topic, payload)
        logger.info(f"← cart/status  state={payload.get('state')}  msg={payload.get('message','')}")
        if self.on_cart_status:
            self.on_cart_status(payload)

    def _on_task_event(self, topic: str, payload: dict) -> None:
        """处理 local/task/event（v1.3 §3.2.2）.

        协议结构：
            {
              "task_id": "TASK-001",
              "order_id": "ORD-001",
              "event_version": 3,       # 单调递增，同版本允许重绘
              "actions": [              # 必填数组，每个 action 有独立状态
                {
                  "action_id": "ACT-001",
                  "status": "PRODUCED",
                  "progress": 100,
                  "pickup_code": "0088",  # 字符串保留前导零
                  ...
                }, ...
              ]
            }
        """
        self._record("RX", topic, payload)

        task_id = payload.get("task_id")
        event_version = payload.get("event_version", 1)
        actions = payload.get("actions") or []

        if not task_id:
            logger.warning(f"← task/event 缺 task_id，丢弃: {payload!r}")
            return

        with self._lock:
            # event_version 单调防回退：比已记录版本旧 → 丢弃；同版本允许重绘（取最新）
            last_v = self._task_versions.get(task_id, 0)
            if event_version < last_v:
                logger.debug(
                    f"← task/event task={task_id} ev={event_version} 比已记录 ev={last_v} 旧，丢弃"
                )
                return
            self._task_versions[task_id] = event_version

            # 遍历 actions[]，以 action_id 为子键存入 self.tasks
            task = self.tasks.get(task_id, {
                "task_id": task_id,
                "order_id": payload.get("order_id"),
                "event_version": event_version,
                "updated_ts": payload.get("timestamp"),
                "actions": {},
            })
            task["event_version"] = event_version
            task["updated_ts"] = payload.get("timestamp")

            rendered_lines = []
            for a in actions:
                action_id = a.get("action_id")
                if not action_id:
                    continue

                # pickup_code 可能在顶层也可能在 action 里，以 action 里为准
                pickup_code = a.get("pickup_code") or payload.get("pickup_code")
                progress = a.get("progress")  # EXECUTING 时 0-100，QUEUED 时 None

                action_rec = {
                    "action_id": action_id,
                    "status": a.get("status"),            # QUEUED / EXECUTING / PRODUCED / FAILED ...
                    "progress": progress,
                    "pickup_code": pickup_code,             # str，前导零保留（"0088"）
                    "sku": a.get("sku"),
                    "success_qty": a.get("success_qty"),
                    "failed_qty": a.get("failed_qty"),
                    "is_final": a.get("is_final"),
                    "estimated_remaining_sec": a.get("estimated_remaining_sec"),
                }
                task["actions"][action_id] = action_rec
                rendered_lines.append(
                    f"action={action_id} status={action_rec['status']}"
                    f" progress={progress} pickup={pickup_code!r}"
                )

                # PRODUCED 帧 → 追加到 completed 持久化列表（取餐码展示用）
                if a.get("status") == "PRODUCED":
                    self.completed.append({
                        "task_id": task_id,
                        "order_id": payload.get("order_id"),
                        "action_id": action_id,
                        "pickup_code": pickup_code,
                        "sku": a.get("sku"),
                        "timestamp": payload.get("timestamp"),
                    })
                    if len(self.completed) > 200:
                        del self.completed[:100]

            self.tasks[task_id] = task

        # 日志（锁外）
        logger.info(
            f"← task/event  task={task_id} ev={event_version}  "
            + " | ".join(rendered_lines)
        )
        if self.on_task_event:
            self.on_task_event(payload)

    def _on_time_sync(self, topic: str, payload: dict) -> None:
        self.latest_time_sync = payload
        self._record("RX", topic, payload)
        logger.info(
            f"← time/sync  utc={payload.get('server_time_utc')} tz={payload.get('timezone_id')}"
        )
        if self.on_time_sync:
            self.on_time_sync(payload)
