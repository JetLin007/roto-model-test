"""CoffeeMachineClient 测试（Mock 串口，无硬件依赖）."""

import json
import struct
import time
from unittest.mock import MagicMock, patch

import pytest

from coffee_protocol.coffee_client import (
    CoffeeMachineClient,
    MachineStatus,
    Product,
    build_order_id,
)
from coffee_protocol.frame import MessageType, encode_frame


def _make_response(payload: dict, msg_type: MessageType = MessageType.NORMAL) -> bytes:
    return encode_frame(msg_type, payload)


class TestClientCommands:
    def setup_method(self):
        self.client = CoffeeMachineClient("COM99", timeout=0.1)
        self.client._ser = MagicMock()
        self.client._ser.is_open = True

    def _set_response(self, frame: bytes):
        """设置串口读取返回的响应帧."""
        # 第一次 in_waiting 返回帧长度，read 返回帧数据
        self.client._ser.in_waiting = len(frame)
        self.client._ser.read.return_value = frame

    def test_send_heartbeat(self):
        self.client.send_heartbeat()
        sent = self.client._ser.write.call_args[0][0]
        # 帧头
        assert sent[0] == 0xF1
        # 消息类型 0x02
        assert sent[3] == 0x02
        # 解析 payload
        from coffee_protocol.frame import decode_frame

        decoded = decode_frame(sent)
        assert decoded.payload_json == {"cmd": "heartBeat"}

    def test_query_machine_status(self):
        resp = _make_response({
            "cmd": "machineStatusReply",
            "data": {"machineNum": "00000", "status": 0, "faults": []},
        })
        self._set_response(resp)
        info = self.client.query_machine_status()
        assert info is not None
        assert info.machine_num == "00000"
        assert info.status == MachineStatus.STANDBY
        assert info.faults == []

    def test_query_machine_status_with_fault(self):
        resp = _make_response({
            "cmd": "machineStatusReply",
            "data": {"machineNum": "00001", "status": 10, "faults": ["5900"]},
        })
        self._set_response(resp)
        info = self.client.query_machine_status()
        assert info.status == MachineStatus.FAULT
        assert info.faults == ["5900"]

    def test_query_machine_status_no_response(self):
        self.client._ser.in_waiting = 0
        self.client._ser.read.return_value = b""
        info = self.client.query_machine_status(timeout=0.2)
        assert info is None

    def test_make_beverage(self):
        product = Product(product_id="103", recipe_name="意式浓缩", options={"170": "110"})
        payload = self.client.make_beverage(product, order_id="TEST123")
        sent = self.client._ser.write.call_args[0][0]
        from coffee_protocol.frame import decode_frame

        decoded = decode_frame(sent)
        obj = decoded.payload_json
        assert obj["cmd"] == "make"
        assert obj["data"]["orderId"] == "TEST123"
        assert obj["data"]["product"]["productId"] == "103"

    def test_make_beverage_auto_order_id(self):
        product = Product(product_id="103", recipe_name="意式浓缩")
        self.client.make_beverage(product)
        sent = self.client._ser.write.call_args[0][0]
        from coffee_protocol.frame import decode_frame

        decoded = decode_frame(sent)
        order_id = decoded.payload_json["data"]["orderId"]
        assert len(order_id) == 24

    def test_query_order(self):
        resp = _make_response({
            "cmd": "orderResult",
            "data": {"orderId": "OID", "result": 1},
        })
        self._set_response(resp)
        result = self.client.query_order("OID")
        assert result["orderId"] == "OID"
        assert result["result"] == 1

    def test_query_canister_list(self):
        resp = _make_response({
            "cmd": "canisterListReply",
            "data": [
                {"canisterId": "170", "canisterName": "Coffee bean"},
                {"canisterId": "225", "canisterName": "Hot milk"},
            ],
        })
        self._set_response(resp)
        canisters = self.client.query_canister_list()
        assert len(canisters) == 2
        assert canisters[0].canister_id == "170"
        assert canisters[1].canister_name == "Hot milk"

    def test_query_product_list(self):
        resp = _make_response({
            "cmd": "productListReply",
            "data": [
                {
                    "productId": "103",
                    "recipeName": "意式浓缩",
                    "picPath": "ic_Espresso.png",
                    "visible": "true",
                    "saveOut": "false",
                    "price": "14.85",
                    "canisterIds": ["170"],
                },
            ],
        })
        self._set_response(resp)
        products = self.client.query_product_list()
        assert len(products) == 1
        assert products[0].product_id == "103"
        assert products[0].price == "14.85"
        assert products[0].canister_ids == ["170"]


class TestClientCallbacks:
    def setup_method(self):
        self.client = CoffeeMachineClient("COM99", timeout=0.1)
        self.client._ser = MagicMock()
        self.client._ser.is_open = True

    def test_poll_events_accept_order(self):
        received = {}
        self.client.on_accept_order = lambda d: received.update(d)
        resp = _make_response({
            "cmd": "acceptOrder",
            "data": {"orderId": "OID", "accept": True, "status": 0, "faults": []},
        })
        self.client._ser.in_waiting = len(resp)
        self.client._ser.read.return_value = resp
        self.client.poll_events()
        assert received["orderId"] == "OID"
        assert received["accept"] is True

    def test_poll_events_make_result(self):
        received = {}
        self.client.on_make_result = lambda d: received.update(d)
        resp = _make_response({
            "cmd": "makeResult",
            "data": {"orderId": "OID", "result": 2, "status": 6, "faults": ["5900"]},
        })
        self.client._ser.in_waiting = len(resp)
        self.client._ser.read.return_value = resp
        self.client.poll_events()
        assert received["result"] == 2
        assert received["status"] == 6


class TestHeartbeatThread:
    def test_heartbeat_start_stop(self):
        client = CoffeeMachineClient("COM99", heartbeat_interval=0.05, timeout=0.1)
        client._ser = MagicMock()
        client._ser.is_open = True
        client._ser.in_waiting = 0
        client._ser.read.return_value = b""
        client.start_heartbeat()
        time.sleep(0.2)
        client.stop_heartbeat()
        assert client._ser.write.call_count >= 2
