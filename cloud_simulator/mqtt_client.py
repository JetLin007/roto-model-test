"""MQTT 客户端封装（paho-mqtt v2，协议 v1.3 要求 MQTT v5）.

职责：
- 连接管理（TLS、认证、遗嘱 LWT）
- 自动重连（paho loop_start 内置）
- 主题路由（收到消息后按主题后缀分发到注册 handler）
- publish / subscribe 便捷方法，QoS 与 Retain 强制对齐协议

使用方式：
    client = MqttClient(broker="broker.emqx.io", port=1883, cart_id="cart-001")
    client.on("cmd/ack", self._on_ack)
    client.connect()
    client.publish("cmd/order", msg_dict)
"""

from __future__ import annotations

import json
import threading
import time
import uuid
from typing import Callable, Optional

import paho.mqtt.client as mqtt

from .logger import logger
from .protocol_constants import TOPIC_QOS


class MqttClient:
    """轻量 MQTT v5 客户端包装."""

    def __init__(
        self,
        broker: str,
        port: int = 1883,
        cart_id: str = "cart-0000001",
        username: Optional[str] = None,
        password: Optional[str] = None,
        use_tls: bool = False,
        keepalive: int = 60,
        topic_prefix: Optional[str] = None,
        ota_prefix: Optional[str] = None,
    ):
        self.broker = broker
        self.port = port
        self.cart_id = cart_id
        self.keepalive = keepalive

        # 主题前缀：None → 默认 cart/{cart_id}/；"" → 裸主题（对齐 RK bridge 默认）；
        # 其它值会规范化为以 "/" 结尾（便于和后缀直接拼接）。
        if topic_prefix is None:
            self.topic_prefix = f"cart/{cart_id}/"
        elif topic_prefix == "":
            self.topic_prefix = ""
        else:
            self.topic_prefix = topic_prefix if topic_prefix.endswith("/") else topic_prefix + "/"

        # OTA 主题独立前缀：兼容车端 RK bridge "cmd/* 用裸主题、ota/* 仍带 cart/{cart_id}/ 前缀"
        # 的半迁移配置。None → 自动：裸主题模式下 ota/* 用 cart/{cart_id}/，非裸模式下与全局一致。
        if ota_prefix is None:
            self.ota_prefix = f"cart/{cart_id}/" if self.topic_prefix == "" else self.topic_prefix
        else:
            self.ota_prefix = ota_prefix if (ota_prefix == "" or ota_prefix.endswith("/")) else ota_prefix + "/"

        self._client = mqtt.Client(
            client_id=f"cloud_sim_{cart_id}_{uuid.uuid4().hex[:8]}",
            protocol=mqtt.MQTTv5,
        )
        if username:
            self._client.username_pw_set(username, password)
        if use_tls:
            self._client.tls_set()

        # 云模拟器掉线时向车端广播（反向 LWT，便于车端感知云端失联）
        self._client.will_set(
            topic=f"{self.topic_prefix}alarm/notify",
            payload=json.dumps({
                "msg_id": str(uuid.uuid4()),
                "timestamp": int(time.time() * 1000),
                "level": "WARN",
                "source": "cloud",
                "code": "CLOUD_OFFLINE",
                "message": "云模拟器断线",
            }),
            qos=1,
            retain=False,
        )

        # 主题后缀 -> handler
        self._handlers: dict[str, Callable[[str, dict], None]] = {}
        # 连接前注册的待订阅主题：full_topic -> qos
        self._pending_subs: dict[str, int] = {}
        self._connected = threading.Event()

        self._client.on_connect    = self._on_connect
        self._client.on_disconnect = self._on_disconnect
        self._client.on_message    = self._on_message
        self._client.on_log        = self._on_log

    # ------------------------------------------------------------------
    # 公共 API
    # ------------------------------------------------------------------

    def connect(self) -> None:
        """建立连接（阻塞直到收到 CONNACK 或超时）."""
        logger.info(f"正在连接 MQTT Broker {self.broker}:{self.port} (cart={self.cart_id})")
        self._client.connect_async(self.broker, self.port, self.keepalive)
        self._client.loop_start()
        if not self._connected.wait(timeout=10):
            raise ConnectionError(f"连接 {self.broker}:{self.port} 超时")
        logger.success("MQTT 已连接")

    def disconnect(self) -> None:
        """断开连接."""
        self._client.loop_stop()
        self._client.disconnect()
        self._connected.clear()
        logger.info("MQTT 已断开")

    def is_connected(self) -> bool:
        return self._connected.is_set()

    def on(self, topic_suffix: str, handler: Callable[[str, dict], None]) -> None:
        """注册主题处理器.

        topic_suffix 相对于 cart/{cart_id}/，例如 "cmd/ack"；
        若传入完整主题（以 cart/ 开头）会自动截取后缀。
        """
        suffix = self._normalize_suffix(topic_suffix)
        self._handlers[suffix] = handler
        full_topic = f"{self._prefix_for(suffix)}{suffix}"
        qos = TOPIC_QOS.get(suffix, 1)
        if self._connected.is_set():
            self._client.subscribe(full_topic, qos=qos)
            logger.debug(f"订阅: {full_topic} (QoS {qos})")
        else:
            self._pending_subs[full_topic] = qos

    def publish(self, topic_suffix: str, payload: dict, qos: Optional[int] = None) -> None:
        """发布 JSON 消息（Retain 强制 False）."""
        suffix = self._normalize_suffix(topic_suffix)
        full_topic = f"{self._prefix_for(suffix)}{suffix}"
        qos = qos if qos is not None else TOPIC_QOS.get(suffix, 1)
        self._client.publish(
            full_topic,
            payload=json.dumps(payload, ensure_ascii=False),
            qos=qos,
            retain=False,   # 协议要求全部 Retain=False
        )
        preview = json.dumps(payload, ensure_ascii=False)
        logger.debug(f"TX  {full_topic} → {preview[:240]}")

    # ------------------------------------------------------------------
    # 内部回调
    # ------------------------------------------------------------------

    def _on_connect(self, client, userdata, flags, reason_code, properties=None):
        if reason_code == 0 or (hasattr(reason_code, "value") and reason_code.value == 0):
            self._connected.set()
            # 先订阅连接前 pending 的主题
            for t, qos in list(self._pending_subs.items()):
                client.subscribe(t, qos=qos)
                logger.debug(f"订阅: {t} (QoS {qos})")
            self._pending_subs.clear()
            # 再订阅已注册 handler 的主题
            for suffix in self._handlers:
                full = f"{self._prefix_for(suffix)}{suffix}"
                qos = TOPIC_QOS.get(suffix, 1)
                client.subscribe(full, qos=qos)
            logger.success("MQTT CONNECTED")
        else:
            logger.error(f"连接被拒绝: reason_code={reason_code}")

    def _on_disconnect(self, client, userdata, disconnect_flags, reason_code, properties=None):
        self._connected.clear()
        logger.warning(f"MQTT DISCONNECTED reason={reason_code} (将自动重连)")

    def _on_message(self, client, userdata, msg):
        full = msg.topic
        # 按配置的前缀剥离（ota 独立前缀优先于全局；前缀可能为空）
        suffix = full
        for pfx in self._all_prefixes():
            if full.startswith(pfx):
                suffix = full[len(pfx):]
                break
        try:
            payload = json.loads(msg.payload.decode("utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError) as e:
            logger.error(f"RX {full} 解析失败: {e} raw={msg.payload[:100]!r}")
            return
        preview = json.dumps(payload, ensure_ascii=False)
        logger.debug(f"RX  {full} ← {preview[:240]}")
        handler = self._handlers.get(suffix)
        if handler:
            try:
                handler(suffix, payload)
            except Exception as e:
                logger.exception(f"handler 异常 [{suffix}]: {e}")
        else:
            logger.debug(f"未注册 handler: {suffix}")

    def _on_log(self, client, userdata, level, buf):
        if level >= mqtt.MQTT_LOG_WARNING:
            logger.debug(f"[paho] {buf}")

    # ------------------------------------------------------------------
    # 工具
    # ------------------------------------------------------------------

    def _prefix_for(self, suffix: str) -> str:
        """集中前缀解析：ota/* 走独立前缀，其余走全局前缀（单一事实来源）."""
        if suffix.startswith("ota/"):
            return self.ota_prefix
        return self.topic_prefix

    def _all_prefixes(self) -> list[str]:
        """所有可能的前缀（ota 独立前缀优先于全局），用于剥离入站主题."""
        prefixes: list[str] = []
        if self.ota_prefix and self.ota_prefix != self.topic_prefix:
            prefixes.append(self.ota_prefix)
        if self.topic_prefix:
            prefixes.append(self.topic_prefix)
        return prefixes

    def _normalize_suffix(self, topic: str) -> str:
        # 优先剥离已配置的前缀（ota 独立前缀优先）
        for pfx in self._all_prefixes():
            if topic.startswith(pfx):
                return topic[len(pfx):]
        # 兼容旧的完整主题写法 cart/{cart_id}/xxx
        if topic.startswith("cart/"):
            parts = topic.split("/", 2)
            if len(parts) == 3:
                return parts[2]
        return topic
