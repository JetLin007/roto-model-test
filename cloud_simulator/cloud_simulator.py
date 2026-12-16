"""云端模拟器核心 —— 场景编排 + 任务/会话状态维护.

职责：
1. 订阅上行主题，把 ACK / task_event / state_report 映射到内部状态机
2. 提供简洁 API：
     - place_order() / cancel_task() / query_task()
     - enter_remote() / drive_step() / exit_remote()        远控驾驶
     - set_temperature() / force_unlock() / stop_device()   远控设备
     - send_config() / trigger_app_ota() / trigger_chassis_ota()
3. 记录消息历史、任务清单，支持 Web 界面查询
"""

from __future__ import annotations

import threading
import time
from collections import deque
from dataclasses import dataclass, field, asdict
from typing import Callable, Optional

from . import ota_packages
from .logger import logger
from .mqtt_client import MqttClient
from . import messages as msg
from .protocol_constants import (
    Topics, AckStatus, ActionStatus,
)


@dataclass
class TaskRecord:
    task_id: str
    order_id: str
    state: str = "SENT"            # SENT / EXECUTING / DONE / FAILED / CANCELLED
    event_version: int = 0
    skus: list = field(default_factory=list)
    created_at: int = field(default_factory=lambda: int(time.time() * 1000))
    last_event: str = ""
    final_status: str = ""         # SUCCESS / FAILED / CANCELLED / (ack 错误码)


@dataclass
class MessageLog:
    direction: str                 # "TX" / "RX"
    topic: str
    payload: dict
    timestamp: int = field(default_factory=lambda: int(time.time() * 1000))


class CloudSimulator:
    """云端模拟器.

    Args:
        broker: MQTT Broker 地址
        port:   MQTT 端口
        cart_id:车端 cart_id（主题前缀 cart/{cart_id}/）
    """

    def __init__(
        self,
        broker: str,
        port: int = 1883,
        cart_id: str = "cart-0000001",
        username: Optional[str] = None,
        password: Optional[str] = None,
        use_tls: bool = False,
        topic_prefix: Optional[str] = None,
        ota_prefix: Optional[str] = None,
        ota_http: bool = True,
        ota_http_port: int = 8000,
        ota_http_url: Optional[str] = None,
    ):
        self.cart_id = cart_id
        self.client = MqttClient(
            broker=broker, port=port, cart_id=cart_id,
            username=username, password=password, use_tls=use_tls,
            topic_prefix=topic_prefix, ota_prefix=ota_prefix,
        )

        # 内部状态
        self._tasks: dict[str, TaskRecord] = {}
        self._msgs: deque[MessageLog] = deque(maxlen=2000)
        self._state_report: Optional[dict] = None
        self._last_ack: Optional[dict] = None
        self._last_event: Optional[dict] = None
        self._query_results: dict[str, dict] = {}    # query_msg_id -> task_event
        self._control_session: Optional[str] = None
        self._drive_seq: int = 0
        self._lock = threading.Lock()

        # 远控会话状态机（供 Web UI 观测 ENTER→速度帧→EXIT 闭环）
        self._remote_state: dict = {
            "active": False,
            "session_id": None,
            "last_cmd": None,        # ENTER_REMOTE / EXIT_REMOTE / SET_TEMPERATURE / ...
            "last_ack_status": None,
            "last_ack_error": None,
            "updated_at": None,
        }
        # 最近设备指令流水（msg_id 关联 ACK）
        self._device_cmd_log: deque[dict] = deque(maxlen=100)
        self._last_config_ack: Optional[dict] = None
        self._last_ota_ack: Optional[dict] = None

        # OTA：HTTP 文件服务器（为车端提供 tar.gz 下载）+ 真实 manifest 下发
        self._ota_http = ota_http
        self._ota_http_port = ota_http_port
        self._ota_http_url = ota_http_url          # 显式覆盖 base_url；None 则自动检测本机 IP
        self._http_server = None
        self._ota_base_url: Optional[str] = None   # start() 时计算
        self._last_ota_status: Optional[dict] = None  # 车端 ota/status 上行

        # 事件回调（供 Web UI / 测试脚本扩展）
        self.on_state_report: Optional[Callable[[dict], None]] = None
        self.on_task_event: Optional[Callable[[dict], None]] = None
        self.on_ack: Optional[Callable[[dict], None]] = None

    # ------------------------------------------------------------------
    # 生命周期
    # ------------------------------------------------------------------

    def start(self) -> None:
        """启动：连接并订阅全部上行主题 + 启动 OTA HTTP 文件服务器."""
        self.client.on(Topics.CMD_ACK,        self._on_ack)
        self.client.on(Topics.TASK_EVENT,     self._on_task_event)
        self.client.on(Topics.STATE_REPORT,   self._on_state_report)
        self.client.on(Topics.TIME_SYNC_REQ,  self._on_time_sync_req)
        self.client.on(Topics.RFID_INVENTORY, self._on_other)
        self.client.on(Topics.ALARM_NOTIFY,   self._on_other)
        self.client.on(Topics.OTA_STATUS,     self._on_other)
        self.client.connect()
        # OTA：计算 base_url（用户指定 url 或自动检测 IP），按需启动 HTTP 服务器
        if self._ota_http or self._ota_http_url:
            self._start_ota_http()

    def _start_ota_http(self) -> None:
        """启动 HTTP 文件服务器，计算车端可访问的 base_url 并打印."""
        host_ip = self._ota_http_url
        if host_ip is None:
            # 自动检测本机局域网 IP（车端 RK 能访问的地址）
            detected = ota_packages.detect_local_ip()
            host_ip = detected
        # 计算车端可访问的 base_url（支持：纯 IP、http://IP、http://IP:PORT）
        from urllib.parse import urlparse
        base = host_ip.rstrip("/")
        if base.startswith("http://") or base.startswith("https://"):
            parsed = urlparse(base)
            host = parsed.hostname or ""
            port = parsed.port if parsed.port is not None else self._ota_http_port
            base = f"{parsed.scheme}://{host}:{port}{parsed.path}".rstrip("/")
        else:
            base = f"http://{base}:{self._ota_http_port}"
        self._ota_base_url = base
        if self._ota_http:
            try:
                self._http_server = ota_packages.start_http_server("0.0.0.0", self._ota_http_port)
                logger.info(f"OTA HTTP 文件服务器已启动: 0.0.0.0:{self._ota_http_port}  base_url={base}")
            except OSError as e:
                logger.warning(f"OTA HTTP 服务器启动失败（端口 {self._ota_http_port} 可能被占用）: {e}")
                self._http_server = None
        else:
            logger.info(f"OTA HTTP base_url（使用外部服务器，不启动本地 HTTP）: {base}")

    def stop(self) -> None:
        if self._http_server is not None:
            try:
                self._http_server.shutdown()
            except Exception:
                pass
            self._http_server = None
        self.client.disconnect()

    # ------------------------------------------------------------------
    # 对外：下行指令 API
    # ------------------------------------------------------------------

    def place_order(
        self,
        order_id: str,
        task_id: str,
        actions: list[dict],
        expire_at: Optional[int] = None,
        pickup_code: str = "0088",
    ) -> dict:
        payload = msg.make_order(order_id, task_id, actions, expire_at, pickup_code)
        self.client.publish(Topics.CMD_ORDER, payload)
        self._log("TX", Topics.CMD_ORDER, payload)
        with self._lock:
            self._tasks[task_id] = TaskRecord(
                task_id=task_id, order_id=order_id,
                skus=[a.get("sku", "?") for a in actions],
            )
        logger.info(f"→ 订单 {order_id} / {task_id} ({len(actions)} 个动作)")
        return payload

    def cancel_task(
        self,
        task_id: str,
        action_ids: Optional[list[str]] = None,
        reason: str = "CLOUD_CANCEL",
    ) -> dict:
        payload = msg.make_cancel(task_id, action_ids, reason)
        self.client.publish(Topics.CMD_CANCEL, payload)
        self._log("TX", Topics.CMD_CANCEL, payload)
        logger.info(f"→ 取消任务 {task_id}  actions={action_ids or '(全部)'}  reason={reason}")
        return payload

    def query_task(self, task_id: str) -> dict:
        payload = msg.make_query(task_id)
        self.client.publish(Topics.CMD_QUERY, payload)
        self._log("TX", Topics.CMD_QUERY, payload)
        logger.info(f"→ 查询任务 {task_id}")
        return payload

    # --- 远控驾驶 ---

    def enter_remote(
        self,
        control_session_id: str = "SESS-CLOUD-001",
        auth_ref: str = "DRIVE-AUTH-001",
    ) -> dict:
        payload = msg.make_enter_remote(control_session_id, auth_ref)
        self.client.publish(Topics.CMD_DEVICE, payload)
        self._log("TX", Topics.CMD_DEVICE, payload)
        self._record_device_cmd(payload)
        self._control_session = control_session_id
        self._drive_seq = 0
        logger.info(f"→ 进入远控 session={control_session_id}")
        return payload

    def drive_step(
        self, linear_x: float = 0.0, angular_z: float = 0.0, enable: bool = True
    ) -> dict:
        if not self._control_session:
            raise RuntimeError("未进入远控，请先调用 enter_remote()")
        self._drive_seq += 1
        payload = msg.make_motion(
            self._control_session, self._drive_seq, linear_x, angular_z, enable
        )
        self.client.publish(Topics.CMD_MOTION, payload)   # QoS 0
        return payload

    def exit_remote(self) -> dict:
        if not self._control_session:
            raise RuntimeError("没有活动的远控会话")
        payload = msg.make_exit_remote(self._control_session)
        self.client.publish(Topics.CMD_DEVICE, payload)
        self._log("TX", Topics.CMD_DEVICE, payload)
        self._record_device_cmd(payload)
        logger.info("→ 退出远控")
        self._control_session = None
        return payload

    # --- 远程设备 ---

    def set_temperature(
        self, target: str, module_id: str, target_temp: float, unit: str = "C"
    ) -> dict:
        payload = msg.make_device_control(
            target, module_id, "SET_TEMPERATURE",
            params={"target_temp": target_temp, "unit": unit},
        )
        self.client.publish(Topics.CMD_DEVICE, payload)
        self._log("TX", Topics.CMD_DEVICE, payload)
        self._record_device_cmd(payload)
        return payload

    def force_unlock(self, target: str, module_id: str) -> dict:
        payload = msg.make_device_control(target, module_id, "FORCE_UNLOCK")
        self.client.publish(Topics.CMD_DEVICE, payload)
        self._log("TX", Topics.CMD_DEVICE, payload)
        self._record_device_cmd(payload)
        return payload

    def stop_device(self, target: str, module_id: str) -> dict:
        payload = msg.make_device_control(target, module_id, "STOP")
        self.client.publish(Topics.CMD_DEVICE, payload)
        self._log("TX", Topics.CMD_DEVICE, payload)
        self._record_device_cmd(payload)
        return payload

    # --- 设备指令记录 / 远控状态机（供 Web UI 观测闭环）---

    def _record_device_cmd(self, payload: dict) -> None:
        """记录一条已下发的设备指令，便于和 ACK 按 msg_id 关联."""
        params = payload.get("params") or {}
        entry = {
            "msg_id": payload.get("msg_id"),
            "command": payload.get("command"),
            "target": payload.get("target"),
            "module_id": payload.get("module_id"),
            "session_id": params.get("control_session_id"),
            "timestamp": payload.get("timestamp"),
            "ack_status": None,
            "ack_error": None,
        }
        self._device_cmd_log.append(entry)
        with self._lock:
            self._remote_state["last_cmd"] = entry["command"]
            if entry["session_id"]:
                self._remote_state["session_id"] = entry["session_id"]
            self._remote_state["updated_at"] = int(time.time() * 1000)

    def _match_device_ack(self, ack_msg_id: Optional[str], status: str, err_code: Optional[str]) -> None:
        """用 ack_msg_id 回查设备指令流水，并驱动远控会话状态机."""
        matched: Optional[dict] = None
        for entry in reversed(self._device_cmd_log):
            # 首次匹配生效：已收到 ACK 的指令不再被重复/迟到的 ACK 覆盖
            if entry.get("msg_id") == ack_msg_id and entry.get("ack_status") is None:
                entry["ack_status"] = status
                entry["ack_error"] = err_code
                matched = entry
                break
        with self._lock:
            rs = self._remote_state
            rs["last_ack_status"] = status
            rs["last_ack_error"] = err_code
            rs["updated_at"] = int(time.time() * 1000)
            if matched:
                cmd = matched.get("command")
                rs["last_cmd"] = cmd
                if matched.get("session_id"):
                    rs["session_id"] = matched["session_id"]
                if cmd == "ENTER_REMOTE":
                    rs["active"] = (status == "SUCCESS")
                elif cmd == "EXIT_REMOTE":
                    rs["active"] = False

    # --- 配置 & OTA ---

    def send_config(
        self, config_id: str, version: str, payload_data: dict, action: str = "UPDATE"
    ) -> dict:
        payload = msg.make_config_update(config_id, version, payload_data, action)
        self.client.publish(Topics.CONFIG_UPDATE, payload)
        self._log("TX", Topics.CONFIG_UPDATE, payload)
        return payload

    def trigger_app_ota(
        self,
        ota_task_id: str,
        target_version: str,
        image_url: str,
        sha256: str,
        signature: str,
    ) -> dict:
        payload = msg.make_app_ota(ota_task_id, target_version, image_url, sha256, signature)
        self.client.publish(Topics.OTA_APP_VER, payload)
        self._log("TX", Topics.OTA_APP_VER, payload)
        return payload

    def trigger_chassis_ota(
        self,
        ota_task_id: str,
        target_model: str,
        target_version: str,
        firmware_url: str,
        sha256: str,
        signature: str,
    ) -> dict:
        payload = msg.make_chassis_ota(
            ota_task_id, target_model, target_version, firmware_url, sha256, signature
        )
        self.client.publish(Topics.OTA_CHASSIS_VER, payload)
        self._log("TX", Topics.OTA_CHASSIS_VER, payload)
        return payload

    # ------------------------------------------------------------------
    # OTA：基于真实 manifest 的下发（供 Web UI / CLI 使用，能完成真实升级）
    # ------------------------------------------------------------------

    def list_ota_versions(self) -> list[dict]:
        """列出 ota-packages 目录下可用的 OTA 版本（供 UI 选择）."""
        try:
            vs = ota_packages.list_versions()
        except Exception:
            return []
        for v in vs:
            if "size_mb" not in v:
                v["size_mb"] = round(v.get("size_bytes", 0) / 1048576, 2)
            v.setdefault("package_name", v.get("package", "?"))
        return vs

    def trigger_app_ota_from_manifest(self, version: str) -> dict:
        """从 manifest 加载真实 payload 并下发应用层 OTA.

        自动用 HTTP 文件服务器的 base_url 替换 image_url，使车端能下载真实 tar.gz
        并通过 sha256/signature 校验完成真实升级（等价于 ota_simulator.py publish）。
        """
        if not self._ota_base_url:
            raise RuntimeError(
                "OTA HTTP base_url 未就绪（HTTP 服务器未启动），请检查 --ota-http-port")
        payload = ota_packages.build_payload(version, self._ota_base_url)
        self.client.publish(Topics.OTA_APP_VER, payload)
        self._log("TX", Topics.OTA_APP_VER, payload)
        logger.info(
            f"→ 应用层 OTA(manifest) version={version}  task={payload.get('ota_task_id')}  "
            f"image_url={payload.get('image_url')}"
        )
        return payload

    # ------------------------------------------------------------------
    # 上行：topic handler
    # ------------------------------------------------------------------

    def _on_ack(self, topic_suffix: str, payload: dict) -> None:
        parsed = msg.parse_ack(payload)
        if not parsed:
            logger.error(f"ACK 字段缺失: {payload}")
            return
        self._last_ack = parsed
        self._log("RX", topic_suffix, parsed)

        tid = parsed.get("task_id")
        ack_topic = parsed.get("ack_topic")
        status = parsed.get("status")
        err_code = parsed.get("error_code")

        if tid and ack_topic == Topics.CMD_ORDER:
            with self._lock:
                t = self._tasks.get(tid)
                if t:
                    if status == AckStatus.RECEIVED:
                        t.state = "EXECUTING"
                    elif status == AckStatus.FAILED:
                        t.state = "FAILED"
                        t.final_status = err_code or "ACK_FAILED"
            logger.info(f"← ACK order  status={status}  task={tid}  err={err_code}")

        elif ack_topic == Topics.CMD_QUERY:
            qr = parsed.get("query_result")
            logger.info(f"← ACK query  query_result={qr}  task={tid}")

        elif ack_topic == Topics.CMD_CANCEL:
            cr = parsed.get("cancel_results", [])
            logger.info(f"← ACK cancel  task={tid}  results={cr}")
            if tid:
                with self._lock:
                    t = self._tasks.get(tid)
                    if t:
                        t.state = "CANCELLED"

        elif ack_topic == Topics.CMD_DEVICE:
            self._match_device_ack(parsed.get("ack_msg_id"), status, err_code)
            logger.info(f"← ACK device  status={status}  err={err_code}")

        elif ack_topic == Topics.CONFIG_UPDATE:
            self._last_config_ack = parsed
            logger.info(f"← ACK config  status={status}  err={err_code}")

        elif ack_topic in (Topics.OTA_APP_VER, Topics.OTA_CHASSIS_VER):
            self._last_ota_ack = parsed
            logger.info(f"← ACK ota({ack_topic})  status={status}  err={err_code}")

        if self.on_ack:
            self.on_ack(parsed)

    def _on_task_event(self, topic_suffix: str, payload: dict) -> None:
        parsed = msg.parse_task_event(payload)
        if not parsed:
            return
        self._last_event = parsed
        self._log("RX", topic_suffix, parsed)

        tid = parsed["task_id"]
        ver = parsed["event_version"]
        actions = parsed["actions"]
        order_id = parsed.get("order_id", "")

        with self._lock:
            t = self._tasks.get(tid)
            if t and ver <= t.event_version:
                # 乱序：丢弃旧版本
                return
            if not t:
                t = TaskRecord(task_id=tid, order_id=order_id or tid)
                self._tasks[tid] = t
            t.event_version = ver

            all_final = all(a.get("is_final") for a in actions)
            any_failed = any(a.get("status") == ActionStatus.FAILED for a in actions)
            all_cancelled = all(a.get("status") == ActionStatus.CANCELLED for a in actions)

            if all_cancelled:
                t.state = "CANCELLED"
                t.final_status = "CANCELLED"
            elif all_final:
                t.state = "DONE"
                t.final_status = "FAILED" if any_failed else "SUCCESS"
            else:
                t.state = "EXECUTING"

            t.last_event = ", ".join(
                f"{a['action_id']}={a['status']}({a.get('success_qty', 0)}/{a.get('requested_qty', 0)})"
                for a in actions
            )

            # 查询响应：带 query_msg_id，额外记录便于对账
            qmsg = parsed.get("query_msg_id")
            if qmsg:
                self._query_results[qmsg] = parsed

        logger.info(
            f"← task/event  task={tid} v={ver}  state={t.state}/{t.final_status}  "
            f"{len(actions)} actions"
        )

        if self.on_task_event:
            self.on_task_event(parsed)

    def _on_state_report(self, topic_suffix: str, payload: dict) -> None:
        parsed = msg.parse_state_report(payload)
        if not parsed:
            return
        self._state_report = parsed
        self._log("RX", topic_suffix, parsed)
        sys_state = parsed.get("system_state")
        battery = parsed.get("battery", {})
        logger.info(
            f"← state/report  cart={parsed['cart_id']}  state={sys_state}  "
            f"battery={battery.get('soc', '?')}%  charging={battery.get('is_charging')}"
        )
        if self.on_state_report:
            self.on_state_report(parsed)

    def _on_time_sync_req(self, topic_suffix: str, payload: dict) -> None:
        resp = msg.make_time_sync_resp(payload)
        self.client.publish(Topics.TIME_SYNC_RESP, resp)
        self._log("TX", Topics.TIME_SYNC_RESP, resp)
        logger.debug("→ time_sync_resp (offset=((t2-t1)+(t3-t4))/2)")

    def _on_other(self, topic_suffix: str, payload: dict) -> None:
        self._log("RX", topic_suffix, payload)
        if topic_suffix == Topics.ALARM_NOTIFY:
            logger.warning(f"← 告警: {payload}")
        elif topic_suffix == Topics.OTA_STATUS:
            self._last_ota_status = payload
            logger.info(
                f"← OTA状态: task={payload.get('ota_task_id')} "
                f"stage={payload.get('stage')} progress={payload.get('progress')} "
                f"result={payload.get('result')}"
            )
        elif topic_suffix == Topics.RFID_INVENTORY:
            logger.info(f"← RFID盘点: {len(payload.get('tags', []))} 个标签")

    # ------------------------------------------------------------------
    # 查询接口（供 Web UI / CLI / 测试）
    # ------------------------------------------------------------------

    def list_tasks(self) -> list[dict]:
        with self._lock:
            return [asdict(t) for t in self._tasks.values()]

    def get_task(self, task_id: str) -> Optional[dict]:
        with self._lock:
            t = self._tasks.get(task_id)
            return asdict(t) if t else None

    def get_state_report(self) -> Optional[dict]:
        return self._state_report

    def get_messages(self, limit: int = 200) -> list[dict]:
        return [asdict(m) for m in list(self._msgs)[-limit:]]

    def get_remote_state(self) -> dict:
        """远控会话状态（active / session_id / last_cmd / last_ack）."""
        with self._lock:
            return dict(self._remote_state)

    def get_device_log(self, limit: int = 50) -> list[dict]:
        """最近设备指令及对应 ACK 状态（按 msg_id 关联）."""
        return list(self._device_cmd_log)[-limit:]

    def get_last_config_ack(self) -> Optional[dict]:
        return self._last_config_ack

    def get_last_ota_ack(self) -> Optional[dict]:
        return self._last_ota_ack

    def get_ota_status(self) -> Optional[dict]:
        """最近一次车端 ota/status 上行（stage/progress/result）."""
        return self._last_ota_status

    def get_ota_base_url(self) -> Optional[str]:
        """OTA HTTP 文件服务器的车端访问 base_url（未启动则 None）."""
        return self._ota_base_url

    def get_topic_prefix(self) -> str:
        """当前生效的 MQTT 主题前缀（便于 UI / 日志展示）."""
        return self.client.topic_prefix

    def get_ota_prefix(self) -> str:
        """当前生效的 OTA 主题独立前缀（裸主题模式下默认 cart/{cart_id}/）."""
        return self.client.ota_prefix

    # ------------------------------------------------------------------
    # 内部
    # ------------------------------------------------------------------

    def _log(self, direction: str, topic: str, payload: dict) -> None:
        self._msgs.append(MessageLog(direction=direction, topic=topic, payload=payload))
