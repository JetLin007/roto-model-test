"""咖啡机通信客户端与数据模型.

实现文档第 6 节所有指令：
    - heartBeat          心跳包
    - machineStatus      查询机器状态
    - make               饮品制作
    - queryOrder         查询订单结果
    - canisterList       查询料盒列表
    - productList        查询饮品列表

响应指令：
    - machineStatusReply 机器状态响应
    - acceptOrder        订单接收结果
    - makeResult         饮品制作结果
    - canisterListReply  料盒列表
    - productListReply   饮品列表
    - orderResult        订单结果回复
"""

import json
import random
import struct
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime
from enum import IntEnum
from typing import Any, Callable, Optional

import serial

from .frame import (
    FRAME_HEADER,
    Frame,
    MessageType,
    decode_frame,
    encode_frame,
    find_frame_in_buffer,
)


# ---------- 枚举定义 ----------
class MachineStatus(IntEnum):
    """机器状态对照表（文档第 4 节）."""

    STANDBY = 0          # 正常待机
    DOOR_OPEN = 1        # 开门状态
    TESTING = 2          # 测试中
    RINSING = 3          # 冲洗中
    DISINFECTING = 4     # 消毒中
    CUP_SPLITTING = 5    # 分杯中
    BREWING = 6          # 咖啡酿造中
    DISPENSING = 7       # 料盒出粉中
    COMPLETED = 8        # 咖啡完成等待取杯
    WARNING = 9          # 机器警告状态
    FAULT = 10           # 机器故障状态
    RFID_REQUEST = 11    # 有 RFID 开门请求
    BOILER_HEATING = 12  # 锅炉加热中
    NOT_INITIALIZED = 13  # 开机未初始化
    NOT_HOME_PAGE = 14   # 未处于售卖首页


class MakeResult(IntEnum):
    """饮品制作结果（文档 6.6 节）."""

    FAILED = 0       # 制作失败
    SUCCESS = 1      # 制作成功
    PAUSED = 2       # 制作暂停
    RESUMED = 3      # 制作恢复


class OrderResult(IntEnum):
    """订单结果（文档 6.12 节）."""

    INVALID = -1     # 订单有误
    FAILED = 0       # 制作失败
    SUCCESS = 1      # 制作成功


# 故障码对照表
FAULTS = {
    "1188": "电机堵转",
    "5700": "豆仓缺豆",
    "5701": "豆仓缺豆",
    "5900": "缺水",
    "5A00": "滴水盘水满",
    "5B00": "滴水盘不在位",
    "7700": "酿造器错误",
    "7701": "酿造器错误",
    "7702": "酿造器错误",
    "7703": "酿造器错误",
    "7704": "酿造器错误",
    "7705": "酿造器错误",
    "7706": "酿造器错误",
    "7707": "酿造器错误",
    "7708": "酿造器错误",
    "7709": "酿造器错误",
    "7710": "酿造器错误",
    "7711": "酿造器错误",
    "7B00": "水流速低",
    "Z0005": "大门未关",
    "Z0004": "未连接 IO",
    "Z0040": "咖啡渣满",
    "Z0049": "饮品禁售",
}


# ---------- 数据结构 ----------
@dataclass
class Product:
    """饮品信息."""

    product_id: str
    recipe_name: str
    pic_path: Optional[str] = None
    pic_path_big: Optional[str] = None
    options: dict = field(default_factory=dict)  # {canister_id: concentration_percent}

    def to_dict(self) -> dict:
        d = {
            "productId": self.product_id,
            "recipeName": self.recipe_name,
        }
        if self.pic_path is not None:
            d["picPath"] = self.pic_path
        if self.pic_path_big is not None:
            d["picPathBig"] = self.pic_path_big
        if self.options:
            d["options"] = self.options
        return d


@dataclass
class MakeOrder:
    """饮品制作指令数据."""

    order_id: str
    timestamp: str
    product: Product

    def to_dict(self) -> dict:
        return {
            "orderId": self.order_id,
            "timestamp": self.timestamp,
            "product": self.product.to_dict(),
        }


@dataclass
class MachineStatusInfo:
    """机器状态信息."""

    machine_num: str
    status: MachineStatus
    faults: list = field(default_factory=list)

    @property
    def status_text(self) -> str:
        return MachineStatus(self.status).name if isinstance(self.status, int) else str(self.status)

    @property
    def faults_text(self) -> list:
        return [FAULTS.get(str(f), str(f)) for f in self.faults]


@dataclass
class Canister:
    """料盒信息."""

    canister_id: str
    canister_name: str


@dataclass
class ProductInfo:
    """饮品列表项."""

    product_id: str
    recipe_name: str
    product_name: Optional[str] = None
    pic_path: Optional[str] = None
    pic_path_big: Optional[str] = None
    visible: Optional[bool] = None
    save_out: Optional[bool] = None
    price: Optional[str] = None
    canister_ids: list = field(default_factory=list)


# ---------- 订单号生成 ----------
def build_order_id(machine_num: str = "00000") -> str:
    """生成订单号（文档第 8 节）.

    格式：yyyyMMddHHmmss + 机器号(5位) + 5位随机数
    示例：202504292118050000054824
    """
    ts = datetime.now().strftime("%Y%m%d%H%M%S")
    machine = str(machine_num).zfill(5)[:5]
    rand = f"{random.randint(0, 99999):05d}"
    return ts + machine + rand


# ---------- 客户端 ----------
class CoffeeMachineClient:
    """咖啡机通信客户端.

    Args:
        port: 串口名，如 'COM3'、'/dev/ttyUSB0'。
        baudrate: 波特率，默认 115200。
        timeout: 串口读取超时（秒）。
        heartbeat_interval: 心跳间隔（秒），默认 5。
    """

    def __init__(
        self,
        port: str,
        baudrate: int = 115200,
        timeout: float = 1.0,
        heartbeat_interval: float = 5.0,
    ) -> None:
        self.port = port
        self.baudrate = baudrate
        self.timeout = timeout
        self.heartbeat_interval = heartbeat_interval
        self._ser: Optional[serial.Serial] = None
        self._buffer = bytearray()
        self._lock = threading.Lock()
        self._heartbeat_thread: Optional[threading.Thread] = None
        self._heartbeat_running = False
        # 响应回调
        self.on_machine_status: Optional[Callable[[MachineStatusInfo], None]] = None
        self.on_accept_order: Optional[Callable[[dict], None]] = None
        self.on_make_result: Optional[Callable[[dict], None]] = None
        self.on_canister_list: Optional[Callable[[list], None]] = None
        self.on_product_list: Optional[Callable[[list], None]] = None
        self.on_order_result: Optional[Callable[[dict], None]] = None
        self.on_heartbeat: Optional[Callable[[], None]] = None
        # 同步等待
        self._response_event = threading.Event()
        self._last_response: Optional[dict] = None

    # ---------- 串口生命周期 ----------
    def open(self) -> None:
        self._ser = serial.Serial(
            port=self.port,
            baudrate=self.baudrate,
            bytesize=8,
            parity="N",
            stopbits=1,
            timeout=self.timeout,
        )
        # 关闭 DTR/RTS，匹配串口助手默认状态（避免设备被复位）
        self._ser.dtr = False
        self._ser.rts = False
        # 清空缓冲区中可能积压的心跳帧
        self._ser.reset_input_buffer()
        self._buffer.clear()

    def close(self) -> None:
        self.stop_heartbeat()
        if self._ser is not None and self._ser.is_open:
            self._ser.close()
        self._ser = None

    def __enter__(self) -> "CoffeeMachineClient":
        self.open()
        return self

    def __exit__(self, *args) -> None:
        self.close()

    @property
    def is_open(self) -> bool:
        return self._ser is not None and self._ser.is_open

    # ---------- 底层收发 ----------
    def _send(self, msg_type: MessageType, payload: dict) -> None:
        """发送一帧."""
        assert self._ser is not None, "串口未打开"
        frame = encode_frame(msg_type, payload)
        with self._lock:
            self._ser.write(frame)
            self._ser.flush()

    def _receive_frame(self, timeout: float = 2.0) -> Optional[Frame]:
        """从串口读取并解析一帧.

        持续读取直到获得一个完整帧或超时。
        """
        assert self._ser is not None, "串口未打开"
        deadline = time.time() + timeout
        while time.time() < deadline:
            if self._ser.in_waiting:
                data = self._ser.read(self._ser.in_waiting)
                self._buffer.extend(data)
            frame_bytes, remaining = find_frame_in_buffer(bytes(self._buffer))
            self._buffer = bytearray(remaining)
            if frame_bytes:
                try:
                    return decode_frame(frame_bytes)
                except ValueError:
                    # CRC 失败或格式错误，丢弃
                    continue
            time.sleep(0.01)
        return None

    def _send_and_wait(self, msg_type: MessageType, payload: dict, timeout: float = 2.0, expected_cmd: Optional[str] = None) -> Optional[dict]:
        """发送指令并等待响应，返回响应 JSON.

        会跳过心跳帧，直到收到期望的响应或超时。
        """
        self._last_response = None
        self._response_event.clear()
        self._send(msg_type, payload)
        deadline = time.time() + timeout
        while time.time() < deadline:
            remain = deadline - time.time()
            frame = self._receive_frame(min(remain, 0.5))
            if frame is None:
                continue
            # 跳过心跳帧
            if frame.msg_type == MessageType.HEARTBEAT:
                continue
            try:
                resp = frame.payload_json
            except Exception:
                continue
            # 如果指定了期望的 cmd，则过滤
            if expected_cmd is not None and resp.get("cmd") != expected_cmd:
                continue
            return resp
        return None

    # ---------- 指令：心跳 ----------
    def send_heartbeat(self) -> bool:
        """发送心跳包（文档 6.1 节）.

        点单系统每 5 秒发送一次。
        """
        self._send(MessageType.HEARTBEAT, {"cmd": "heartBeat"})
        return True

    def start_heartbeat(self) -> None:
        """启动心跳线程，每 heartbeat_interval 秒发送一次."""
        if self._heartbeat_running:
            return
        self._heartbeat_running = True

        def _loop():
            while self._heartbeat_running and self.is_open:
                try:
                    self.send_heartbeat()
                    if self.on_heartbeat:
                        self.on_heartbeat()
                except Exception:
                    pass
                time.sleep(self.heartbeat_interval)

        self._heartbeat_thread = threading.Thread(target=_loop, daemon=True)
        self._heartbeat_thread.start()

    def stop_heartbeat(self) -> None:
        self._heartbeat_running = False
        if self._heartbeat_thread is not None:
            self._heartbeat_thread.join(timeout=2)
            self._heartbeat_thread = None

    # ---------- 指令：机器状态 ----------
    def query_machine_status(self, timeout: float = 2.0) -> Optional[MachineStatusInfo]:
        """查询机器状态（文档 6.2 节），返回 machineStatusReply."""
        resp = self._send_and_wait(MessageType.NORMAL, {"cmd": "machineStatus"}, timeout, expected_cmd="machineStatusReply")
        if resp is None or resp.get("cmd") != "machineStatusReply":
            return None
        data = resp.get("data", {})
        info = MachineStatusInfo(
            machine_num=data.get("machineNum", ""),
            status=MachineStatus(data.get("status", 0)),
            faults=data.get("faults", []),
        )
        if self.on_machine_status:
            self.on_machine_status(info)
        return info

    # ---------- 指令：饮品制作 ----------
    def make_beverage(self, product: Product, order_id: Optional[str] = None) -> dict:
        """发送饮品制作指令（文档 6.4 节）.

        Args:
            product: 饮品信息。
            order_id: 订单号，为空则自动生成。

        Returns:
            发送的指令 dict。
        """
        if order_id is None:
            order_id = build_order_id()
        order = MakeOrder(
            order_id=order_id,
            timestamp=str(int(time.time())),
            product=product,
        )
        payload = {"cmd": "make", "data": order.to_dict()}
        self._send(MessageType.NORMAL, payload)
        return payload

    # ---------- 指令：订单结果查询 ----------
    def query_order(self, order_id: str, timeout: float = 2.0) -> Optional[dict]:
        """查询订单结果（文档 6.11 节），返回 orderResult."""
        payload = {"cmd": "queryOrder", "data": {"orderId": order_id}}
        resp = self._send_and_wait(MessageType.NORMAL, payload, timeout, expected_cmd="orderResult")
        if resp is None or resp.get("cmd") != "orderResult":
            return None
        result = resp.get("data", {})
        if self.on_order_result:
            self.on_order_result(result)
        return result

    # ---------- 指令：料盒列表 ----------
    def query_canister_list(self, timeout: float = 2.0) -> Optional[list]:
        """查询料盒列表（文档 6.7 节），返回 canisterListReply 数据."""
        resp = self._send_and_wait(MessageType.NORMAL, {"cmd": "canisterList"}, timeout, expected_cmd="canisterListReply")
        if resp is None or resp.get("cmd") != "canisterListReply":
            return None
        data = resp.get("data", [])
        canisters = [
            Canister(canister_id=c["canisterId"], canister_name=c["canisterName"])
            for c in data
        ]
        if self.on_canister_list:
            self.on_canister_list(canisters)
        return canisters

    # ---------- 指令：饮品列表 ----------
    def query_product_list(self, timeout: float = 2.0) -> Optional[list]:
        """查询饮品列表（文档 6.9 节），返回 productListReply 数据."""
        resp = self._send_and_wait(MessageType.NORMAL, {"cmd": "productList"}, timeout, expected_cmd="productListReply")
        if resp is None or resp.get("cmd") != "productListReply":
            return None
        data = resp.get("data", [])
        products = [
            ProductInfo(
                product_id=p.get("productId", ""),
                recipe_name=p.get("recipeName", ""),
                product_name=p.get("productName"),
                pic_path=p.get("picPath"),
                pic_path_big=p.get("picPathBig"),
                visible=p.get("visible"),
                save_out=p.get("saveOut"),
                price=p.get("price"),
                canister_ids=p.get("canisterIds", []),
            )
            for p in data
        ]
        if self.on_product_list:
            self.on_product_list(products)
        return products

    # ---------- 事件循环（接收异步推送） ----------
    def poll_events(self, timeout: float = 0.1) -> Optional[dict]:
        """轮询接收一帧并分发事件回调.

        用于接收咖啡机主动推送的 acceptOrder、makeResult 等。
        返回解析出的 JSON dict。
        """
        frame = self._receive_frame(timeout)
        if frame is None:
            return None
        try:
            data = frame.payload_json
        except Exception:
            return None
        cmd = data.get("cmd", "")
        if cmd == "machineStatusReply":
            d = data.get("data", {})
            if self.on_machine_status:
                self.on_machine_status(MachineStatusInfo(
                    machine_num=d.get("machineNum", ""),
                    status=MachineStatus(d.get("status", 0)),
                    faults=d.get("faults", []),
                ))
        elif cmd == "acceptOrder":
            if self.on_accept_order:
                self.on_accept_order(data.get("data", {}))
        elif cmd == "makeResult":
            if self.on_make_result:
                self.on_make_result(data.get("data", {}))
        elif cmd == "canisterListReply":
            if self.on_canister_list:
                self.on_canister_list(data.get("data", []))
        elif cmd == "productListReply":
            if self.on_product_list:
                self.on_product_list(data.get("data", []))
        elif cmd == "orderResult":
            if self.on_order_result:
                self.on_order_result(data.get("data", {}))
        return data
