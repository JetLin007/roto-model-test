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

from . import alarms
from . import order_errors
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
    error_summary: str = ""        # 语义化错误摘要（ack 拒绝 / 动作失败等，供 UI 展示）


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

        # 告警：按 code 维护当前活跃告警 + 历史流水（支持 ACTIVE/CLEARED 恢复匹配）
        self._active_alarms: dict[str, dict] = {}   # code -> enrich 后的告警记录
        self._alarm_history: deque = deque(maxlen=500)  # 所有收到/注入的告警（含恢复）
        # 模拟异常总开关（PC 端一键下发 cmd/device，乐观状态；车端异步生效）
        self._sim_enabled: bool = False

        # 语音库管理：车端 voice/library 全量上报缓存 + 最近一次 voice_config ACK
        self._voice_library: Optional[dict] = None
        self._last_voice_config_ack: Optional[dict] = None

        # RFID 盘点交易：车端 rfid/inventory 上行缓存（最近 N 条历史 + 最新一条）
        self._rfid_inventories: deque[dict] = deque(maxlen=100)
        self._last_rfid_inventory: Optional[dict] = None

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
        self.client.on(Topics.RFID_INVENTORY, self._on_rfid_inventory)
        self.client.on(Topics.ALARM_NOTIFY,   self._on_other)
        self.client.on(Topics.OTA_STATUS,     self._on_other)
        self.client.on(Topics.VOICE_LIBRARY,  self._on_voice_library)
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

    def place_selected_order(self, selected: list[dict]) -> dict:
        """按选中的商品目录项下单（支持一单多品类混合）.

        selected: [{"category": "coffee", "sku": "COFFEE_LATTE_L_HOT"}, ...]
        商品字段全部来自 catalog.PRODUCT_CATALOG 同一条目，避免串配。
        """
        from . import catalog
        actions = catalog.build_actions(selected)
        if not actions:
            raise ValueError("未选择任何有效商品")
        ts = int(time.time())
        return self.place_order(f"ORD-{ts}", f"TASK-{ts}", actions, pickup_code="0088")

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

    # --- 底盘运动控制（cmd/motion 速度帧 + cmd/device 急停/驻车）---

    def drive_direction(self, direction: str, speed: float = 0.5) -> dict:
        """单步速度帧（前进/后退/左转/右转），需先 enter_remote.

        direction: FORWARD / BACKWARD / LEFT / RIGHT / STOP
        speed:     linear_x 绝对值（m/s），左转/右转时作为 angular_z
        """
        if not self._control_session:
            raise RuntimeError("请先点击「启动远控」建立会话")
        lin, ang = 0.0, 0.0
        if direction == "FORWARD":
            lin = speed
        elif direction == "BACKWARD":
            lin = -speed
        elif direction == "LEFT":
            ang = speed
        elif direction == "RIGHT":
            ang = -speed
        elif direction == "STOP":
            lin, ang = 0.0, 0.0
        return self.drive_step(linear_x=lin, angular_z=ang, enable=True)

    def estop(self) -> dict:
        """急停：cmd/device command=STOP target=CHASSIS，立即停车并退出远控."""
        payload = msg.make_device_control(
            "CHASSIS", "CHASSIS-01", "STOP",
            params={"reason": "ESTOP"},
        )
        self.client.publish(Topics.CMD_DEVICE, payload)
        self._log("TX", Topics.CMD_DEVICE, payload)
        self._record_device_cmd(payload)
        # 急停后强制退出远控会话
        if self._control_session:
            try:
                self.exit_remote()
            except RuntimeError:
                pass
        return payload

    def set_parking(self, enable: bool) -> dict:
        """驻车：cmd/device command=STOP 或自定义 PARKING_BRAKE，target=CHASSIS."""
        command = "PARKING_BRAKE" if enable else "PARKING_RELEASE"
        payload = msg.make_device_control(
            "CHASSIS", "CHASSIS-01", command,
            params={"enable": enable},
        )
        self.client.publish(Topics.CMD_DEVICE, payload)
        self._log("TX", Topics.CMD_DEVICE, payload)
        self._record_device_cmd(payload)
        return payload

    # --- 远程开门（A/B/C/D 四个柜体）---
    # 协议约定 FORCE_UNLOCK + target/module_id 定位柜体；
    # 实际柜体编号由车端 catalog 映射，这里按惯例 A=饮料柜 B=文创柜 C=冰柜 D=咖啡机柜

    DOOR_MAP = {
        "A": ("DRINK_FRIDGE", "FRIDGE-01"),
        "B": ("MERCHANDISE_CABINET", "MERCH-01"),
        "C": ("ICE_CREAM_CABINET", "ICE-01"),
        "D": ("COFFEE_MACHINE", "COFFEE-01"),
    }

    def open_door(self, door: str) -> dict:
        """远程开启指定车门（A/B/C/D）.

        door: A / B / C / D
        """
        key = door.upper()
        if key not in self.DOOR_MAP:
            raise ValueError(f"未知车门: {door}（仅支持 A/B/C/D）")
        target, module_id = self.DOOR_MAP[key]
        return self.force_unlock(target, module_id)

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

    # --- 模拟告警控制（cmd/device 数值 command，车端 sim_alarm_control_node 消费）---

    def set_sim_alarm(self, enable: bool) -> dict:
        """下发模拟告警开/关到 cmd/device（单发一条）.

        对齐车端 DeviceCommand.msg：enable=True 发 command=5(SIM_ALARM_ON)，
        enable=False 发 command=6(SIM_ALARM_OFF)。开/关靠 command 本身区分，
        不携带 enable 字段（bridge 的 DeviceCommand 消息无此字段，会被丢弃）。
        """
        self._sim_enabled = enable
        payload = msg.make_sim_alarm(enable)
        self.client.publish(Topics.CMD_DEVICE, payload)
        self._log("TX", Topics.CMD_DEVICE, payload)
        self._record_device_cmd(payload)
        logger.info(f"→ 模拟告警: {'开启(ON, cmd=5)' if enable else '关闭(OFF, cmd=6)'}")
        return payload

    def sim_switch_all(self, enable: bool) -> list[dict]:
        """一键开/关模拟告警：单发一条 command=5 或 6（对齐车端协议，不再连发两条）."""
        return [self.set_sim_alarm(enable)]

    def sim_toggle(self) -> bool:
        """翻转模拟异常总开关（乐观状态），返回新状态；同时下发全开/全关命令."""
        self._sim_enabled = not self._sim_enabled
        self.sim_switch_all(self._sim_enabled)
        logger.info(f"模拟异常总开关 → {'开启' if self._sim_enabled else '关闭'}")
        return self._sim_enabled

    def get_sim_enabled(self) -> bool:
        return self._sim_enabled

    # --- 自定义语音播报（cmd/voice，车端 bridge 转 ROS /voice_play）---

    def send_voice(
        self,
        text: str,
        volume: Optional[int] = None,
        priority: Optional[str] = None,
        speaker: Optional[int] = None,
        device_index: Optional[int] = None,
    ) -> dict:
        """下发自定义语音播报内容到 cmd/voice.

        text:         要播报的文本（必填，非空）
        device_index: 目标 TTS 设备（0=第一路，1=第二路），None=走设备 0
        车端 bridge 订阅 cmd/voice 后转 robot_msgs 发到 /voice_play，由 driver_audio 播放。
        """
        text = (text or "").strip()
        if not text:
            raise ValueError("语音内容不能为空")
        payload = msg.make_voice_play(
            text, volume=volume, priority=priority, speaker=speaker, device_index=device_index
        )
        self.client.publish(Topics.CMD_VOICE, payload)
        self._log("TX", Topics.CMD_VOICE, payload)
        logger.info(
            f"→ 语音播报: dev={device_index} priority={priority} "
            f"volume={volume} text={text[:40]!r}"
        )
        return payload

    # --- 语音库 CRUD / 设备管理（cmd/voice_config ↔ voice/library）---

    def send_voice_config(
        self,
        action: str,
        item: Optional[dict] = None,
        device: Optional[dict] = None,
        items: Optional[list] = None,
        device_index: Optional[int] = None,
    ) -> dict:
        """下发语音库 CRUD / 设备管理指令到 cmd/voice_config.

        action: 8 种大写之一（自动转大写校验）：
                QUERY / ADD / UPDATE / DELETE / REPLACE /
                ADD_DEVICE / UPDATE_DEVICE / DELETE_DEVICE
        返回下发 payload（含 msg_id，便于匹配 cmd/ack 回的 ack_msg_id）。
        车端改库成功后会自动上报 voice/library（全量），UI 据此刷新展示。
        """
        payload = msg.make_voice_config(
            action, item=item, device=device, items=items, device_index=device_index
        )
        self.client.publish(Topics.CMD_VOICE_CONFIG, payload)
        self._log("TX", Topics.CMD_VOICE_CONFIG, payload)
        logger.info(
            f"→ 语音库 {payload['action']}: item={item} device={device} "
            f"items={items} idx={device_index}"
        )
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
    # 底盘 OTA：基于 ota-packages 目录下真实 .bin 固件文件下发
    # ------------------------------------------------------------------

    def list_chassis_firmwares(self) -> list[dict]:
        """列出 ota-packages 目录下可用的底盘固件（.bin/.hex，供 UI 下拉）."""
        try:
            return ota_packages.list_chassis_firmwares()
        except Exception:
            return []

    def trigger_chassis_ota_from_firmware(
        self,
        filename: str,
        target_model: str = "STM32G474",
        target_version: str | None = None,
        signature: str | None = None,
    ) -> dict:
        """基于 ota-packages 目录中的真实底盘固件下发 ota/chassis/version.

        关键修复：firmware_url 使用 OTA HTTP base_url（IP:8000）拼接，而非占位域名，
        避免 RK 端 curl "Couldn't resolve host name"。sha256 自动计算自真实文件。
        """
        if not self._ota_base_url:
            raise RuntimeError(
                "OTA HTTP base_url 未就绪（HTTP 服务器未启动），请检查 --ota-http-port")
        payload = ota_packages.build_chassis_payload(
            filename=filename,
            image_base_url=self._ota_base_url,
            target_model=target_model,
            target_version=target_version,
            signature=signature,
        )
        self.client.publish(Topics.OTA_CHASSIS_VER, payload)
        self._log("TX", Topics.OTA_CHASSIS_VER, payload)
        logger.info(
            f"→ 底盘 OTA(firmware) file={filename}  task={payload.get('ota_task_id')}  "
            f"ver={payload.get('target_version')}  firmware_url={payload.get('firmware_url')}"
        )
        return payload

    def inject_alarm(
        self,
        code,
        status: int = alarms.ALARM_STATUS_ACTIVE,
        module_id: Optional[str] = None,
        message: Optional[str] = None,
    ) -> dict:
        """模拟车端上报一条 alarm/notify（真实下行 + 本地即时处理）.

        消息真实发布到 alarm/notify 主题（topic_prefix 前缀），车端/真实云端可收到；
        同时进程内直接调用 _handle_alarm 使模拟器状态与 UI 即时反映（本地 broker
        不回环发送者自身消息，故不依赖自环）。
        """
        payload = alarms.make_alarm(
            code, status=status, cart_id=self.cart_id,
            module_id=module_id, message=message,
        )
        self.client.publish(Topics.ALARM_NOTIFY, payload, qos=1)
        self._log("TX", Topics.ALARM_NOTIFY, payload)
        # 本地轻量 broker 不回环发送者自己的消息（_route_message 跳过 sender），
        # 故注入后进程内直接处理，保证模拟器状态/UI 立即反映注入结果；
        # 消息仍真实下行到 broker，车端与真实云端可正常收到。
        self._handle_alarm(payload)
        logger.info(
            f"→ 注入模拟告警: code={payload['code']} status={payload.get('status')} "
            f"({payload.get('message')})"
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
            # error_code 语义化：拒单场景推送到告警历史
            ed = order_errors.describe_ack_error(err_code)
            if ed["raw"]:
                logger.warning(
                    f"← ACK order 拒绝: task={tid} err={err_code} -> {ed['cn']} "
                    f"(retryable={ed['retryable']})"
                )
                with self._lock:
                    t = self._tasks.get(tid)
                    if t:
                        t.error_summary = ed["cn"]
                        if not t.final_status:
                            t.final_status = ed["raw"]
                self._push_order_alarm(
                    code=f"ACK_{ed['raw']}",
                    semantic=f"订单被拒：{ed['cn']}",
                    level=ed["level"], level_value=ed["level_value"],
                    message=f"task={tid} ack_status={status} error_code={err_code}",
                )
            else:
                logger.info(f"← ACK order  status={status}  task={tid}  err={err_code}")

        elif ack_topic == Topics.CMD_QUERY:
            qr = parsed.get("query_result")
            logger.info(f"← ACK query  query_result={qr}  task={tid}")

        elif ack_topic == Topics.CMD_CANCEL:
            cr = parsed.get("cancel_results", [])
            cr_cn = ", ".join(
                f"{r.get('action_id', '?')}={order_errors.cancel_result_cn(r.get('result'))}"
                for r in cr
            ) or str(cr)
            logger.info(f"← ACK cancel  task={tid}  results={cr_cn}")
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

        elif ack_topic == Topics.CMD_VOICE_CONFIG:
            self._last_voice_config_ack = parsed
            logger.info(f"← ACK voice_config  status={status}  err={err_code}")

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
        abnormal: list = []   # [(action_dict, describe_result)]，锁外推告警用

        with self._lock:
            t = self._tasks.get(tid)
            if t and ver <= t.event_version:
                # 乱序：丢弃旧版本
                return
            if not t:
                t = TaskRecord(task_id=tid, order_id=order_id or tid)
                self._tasks[tid] = t
            t.event_version = ver

            # 状态判断兼容数值(6)与字符串("FAILED")两种上报格式
            st_names = [order_errors.normalize_action_status(a.get("status")) for a in actions]
            all_final = all(a.get("is_final") for a in actions)
            any_failed = any(s == "FAILED" for s in st_names)
            all_cancelled = all(s == "CANCELLED" for s in st_names)

            if all_cancelled:
                t.state = "CANCELLED"
                t.final_status = "CANCELLED"
            elif all_final:
                t.state = "DONE"
                t.final_status = "FAILED" if any_failed else "SUCCESS"
            else:
                t.state = "EXECUTING"

            # 逐动作语义化解析，收集异常
            parts = []
            for a in actions:
                d = order_errors.describe_action(a.get("status"), a.get("error_code"))
                parts.append(
                    f"{a.get('action_id')}={d['cn']}"
                    f"({a.get('success_qty', 0)}/{a.get('requested_qty', 0)})"
                )
                if d["abnormal"]:
                    abnormal.append((a, d))
            t.last_event = ", ".join(parts)
            t.error_summary = "; ".join(
                f"{a.get('action_id')} {d['summary']}" for a, d in abnormal
            )

            # 查询响应：带 query_msg_id，额外记录便于对账
            qmsg = parsed.get("query_msg_id")
            if qmsg:
                self._query_results[qmsg] = parsed

        logger.info(
            f"← task/event  task={tid} v={ver}  state={t.state}/{t.final_status}  "
            f"{len(actions)} actions"
        )

        # 锁外：动作异常语义化日志 + 推送到告警历史
        for a, d in abnormal:
            aid = a.get("action_id")
            logger.warning(
                f"  ⚠ 动作异常: {aid} {d['summary']} "
                f"(status={a.get('status')} error_code={a.get('error_code')!r})"
            )
            self._push_order_alarm(
                code=f"ORDER_ACT_{aid}",
                semantic=f"动作 {aid} {d['summary']}",
                level=d["level"], level_value=d["level_value"],
                message=(
                    f"task={tid} action={aid} status={a.get('status')} "
                    f"error_code={a.get('error_code')!r}"
                ),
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
        # temperature 特殊值 -127=未知；health 特殊值 255=未知
        temp = battery.get("temperature")
        temp_str = "--" if (temp is None or temp == -127) else f"{temp:.1f}°C"
        v = battery.get("voltage")
        v_str = "--" if v is None else f"{v:.1f}V"
        a = battery.get("current_a")
        a_str = "--" if a is None else f"{a:+.2f}A"
        h = battery.get("health")
        h_str = "--" if (h is None or h == 255) else f"{h}%"
        src = {0: "BMS", 1: "EST"}.get(battery.get("source"), "?")
        logger.info(
            f"← state/report  cart={parsed['cart_id']}  state={sys_state}  "
            f"soc={battery.get('soc','?')}%  {v_str} {a_str} {temp_str} "
            f"health={h_str} src={src} charging={battery.get('is_charging')}"
        )
        if self.on_state_report:
            self.on_state_report(parsed)

    def _on_time_sync_req(self, topic_suffix: str, payload: dict) -> None:
        resp = msg.make_time_sync_resp(payload)
        self.client.publish(Topics.TIME_SYNC_RESP, resp)
        self._log("TX", Topics.TIME_SYNC_RESP, resp)
        logger.debug("→ time_sync_resp (offset=((t2-t1)+(t3-t4))/2)")

    def _on_voice_library(self, topic_suffix: str, payload: dict) -> None:
        """车端 voice/library 全量上报：缓存供 Web UI 展示."""
        self._voice_library = payload
        self._log("RX", topic_suffix, payload)
        devices = payload.get("devices", []) or []
        items = payload.get("items", []) or []
        logger.info(
            f"← 语音库上报: cart={payload.get('cart_id')} "
            f"devices={len(devices)} items={len(items)}"
        )

    def _on_rfid_inventory(self, topic_suffix: str, payload: dict) -> None:
        """车端 rfid/inventory 盘点交易上报（协议 v1.3 §2.2.14）.

        payload 必填字段：
            msg_id, timestamp, task_id, action_id, transaction_id, cabinet_id,
            baseline_tags, current_tags, diff_tags, verification_result
        diff_tags[].rfid_code / diff_tags[].status (TAKEN / ADDED)
        verification_result: MATCH / PARTIAL_MATCH / MISMATCH
        """
        self._log("RX", topic_suffix, payload)

        baseline = payload.get("baseline_tags", []) or []
        current = payload.get("current_tags", []) or []
        diff_tags = payload.get("diff_tags", []) or []
        taken = [d for d in diff_tags if d.get("status") == "TAKEN"]
        added = [d for d in diff_tags if d.get("status") == "ADDED"]

        # 语义化 verification_result
        vres = payload.get("verification_result", "?")
        vres_cn = {
            "MATCH": "✅ 完全匹配",
            "PARTIAL_MATCH": "⚠️ 部分匹配",
            "MISMATCH": "❌ 不匹配",
        }.get(vres, vres)

        with self._lock:
            self._last_rfid_inventory = payload
            self._rfid_inventories.append(payload)

        logger.info(
            f"← RFID盘点: cabinet={payload.get('cabinet_id')} "
            f"txn={payload.get('transaction_id')} task={payload.get('task_id')} "
            f"action={payload.get('action_id')}  "
            f"baseline={len(baseline)} current={len(current)} "
            f"diff_taken={len(taken)} diff_added={len(added)}  "
            f"verification={vres_cn}"
        )
        if taken:
            logger.info(
                f"  TAKEN: {', '.join(d.get('rfid_code','?') for d in taken)}"
            )
        if added:
            logger.warning(
                f"  ⚠ ADDED(非授权): {', '.join(d.get('rfid_code','?') for d in added)}"
            )

    def _on_other(self, topic_suffix: str, payload: dict) -> None:
        self._log("RX", topic_suffix, payload)
        if topic_suffix == Topics.ALARM_NOTIFY:
            self._handle_alarm(payload)
        elif topic_suffix == Topics.OTA_STATUS:
            self._last_ota_status = payload
            logger.info(
                f"← OTA状态: task={payload.get('ota_task_id')} "
                f"stage={payload.get('stage')} progress={payload.get('progress')} "
                f"result={payload.get('result')}"
            )

    def _handle_alarm(self, payload: dict) -> None:
        """处理 alarm/notify：按 code 解析语义，维护活跃/历史，支持 CLEARED 恢复匹配."""
        enriched = alarms.enrich_alarm(payload)
        code = str(enriched.get("code", ""))
        status = enriched.get("status")
        sem = enriched.get("semantic", code)
        st_name = enriched.get("status_name", str(status))
        with self._lock:
            self._alarm_history.append(enriched)
            if status == alarms.ALARM_STATUS_CLEARED:
                # 恢复上报：解除同 code 的活跃告警
                if code in self._active_alarms:
                    del self._active_alarms[code]
                logger.warning(f"← 告警恢复: code={code} {sem}")
            else:
                # ACTIVE（含未知状态）：记录/刷新为活跃
                self._active_alarms[code] = enriched
                lvl = enriched.get("level", "?")
                logger.warning(f"← 告警触发: code={code} {sem} level={lvl} status={st_name}")

    def _push_order_alarm(self, code: str, semantic: str, level: str,
                          level_value: int, message: str = "") -> None:
        """把订单异常事件（ack 拒绝 / 动作失败）记入告警历史.

        订单异常是瞬时事件，不进入 active 活跃列表（无 CLEARED 恢复概念），
        仅在「🚨 告警」卡片的历史流水里留痕，带 source=order 标记便于 UI 区分。
        """
        ts = int(time.time() * 1000)
        entry = {
            "msg_id": f"order-{ts}-{code}",
            "timestamp": ts,
            "code": code,
            "level": level,
            "status": 0,
            "status_name": "ACTIVE",
            "module_id": "order_system",
            "message": message,
            "semantic": semantic,
            "level_value": level_value,
            "protection": False,
            "source": "order",
        }
        with self._lock:
            self._alarm_history.append(entry)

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

    def get_voice_library(self) -> Optional[dict]:
        """车端 voice/library 最近一次全量上报（devices + items），未收到则 None."""
        return self._voice_library

    def get_last_voice_config_ack(self) -> Optional[dict]:
        """最近一次 cmd/voice_config 的 ACK（按 ack_topic 过滤）."""
        return self._last_voice_config_ack

    def get_ota_status(self) -> Optional[dict]:
        """最近一次车端 ota/status 上行（stage/progress/result）."""
        return self._last_ota_status

    def get_ota_base_url(self) -> Optional[str]:
        """OTA HTTP 文件服务器的车端访问 base_url（未启动则 None）."""
        return self._ota_base_url

    def get_last_rfid_inventory(self) -> Optional[dict]:
        """最近一次车端 rfid/inventory 盘点交易上报（v1.3 §2.2.14），未收到则 None."""
        return self._last_rfid_inventory

    def get_rfid_history(self, limit: int = 50) -> list[dict]:
        """RFID 盘点交易历史流水（最近 limit 条），按时间升序返回."""
        return list(self._rfid_inventories)[-limit:]

    def list_alarm_codes(self) -> list[dict]:
        """BMS 告警码表（供 UI 下拉展示），按 code 升序."""
        return alarms.list_alarm_codes()

    def get_active_alarms(self) -> list[dict]:
        """当前未恢复的活跃告警（按 code 去重，最新一条）."""
        with self._lock:
            return [dict(v) for v in self._active_alarms.values()]

    def get_alarm_history(self, limit: int = 100) -> list[dict]:
        """告警历史流水（含触发与恢复），最近 limit 条."""
        with self._lock:
            return [dict(v) for v in list(self._alarm_history)[-limit:]]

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
