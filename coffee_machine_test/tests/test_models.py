"""数据模型与订单号生成测试（对照文档第 6、8 节）."""

import json
import re
import time

import pytest

from coffee_protocol.coffee_client import (
    FAULTS,
    Canister,
    MachineStatus,
    MachineStatusInfo,
    MakeOrder,
    MakeResult,
    OrderResult,
    Product,
    ProductInfo,
    build_order_id,
)
from coffee_protocol.frame import MessageType, encode_frame


class TestEnums:
    def test_machine_status_values(self):
        assert MachineStatus.STANDBY == 0
        assert MachineStatus.BREWING == 6
        assert MachineStatus.COMPLETED == 8
        assert MachineStatus.FAULT == 10

    def test_make_result_values(self):
        assert MakeResult.FAILED == 0
        assert MakeResult.SUCCESS == 1
        assert MakeResult.PAUSED == 2
        assert MakeResult.RESUMED == 3

    def test_order_result_values(self):
        assert OrderResult.INVALID == -1
        assert OrderResult.FAILED == 0
        assert OrderResult.SUCCESS == 1


class TestFaults:
    def test_faults_coverage(self):
        assert FAULTS["1188"] == "电机堵转"
        assert FAULTS["5900"] == "缺水"
        assert FAULTS["5A00"] == "滴水盘水满"
        assert FAULTS["7700"] == "酿造器错误"
        assert FAULTS["Z0005"] == "大门未关"
        assert FAULTS["Z0040"] == "咖啡渣满"
        assert FAULTS["Z0049"] == "饮品禁售"


class TestProduct:
    def test_to_dict_minimal(self):
        p = Product(product_id="103", recipe_name="意式浓缩")
        d = p.to_dict()
        assert d == {"productId": "103", "recipeName": "意式浓缩"}

    def test_to_dict_with_options(self):
        p = Product(
            product_id="103",
            recipe_name="意式浓缩",
            options={"170": "110", "0": "120"},
        )
        d = p.to_dict()
        assert d["options"] == {"170": "110", "0": "120"}

    def test_to_dict_with_pics(self):
        p = Product(
            product_id="103",
            recipe_name="意式浓缩",
            pic_path="ic_Espresso.png",
            pic_path_big="ic_Espresso.png",
        )
        d = p.to_dict()
        assert d["picPath"] == "ic_Espresso.png"
        assert d["picPathBig"] == "ic_Espresso.png"


class TestMakeOrder:
    def test_to_dict(self):
        p = Product(product_id="103", recipe_name="意式浓缩", options={"170": "110"})
        order = MakeOrder(
            order_id="202504292118050000054824",
            timestamp="1714300000",
            product=p,
        )
        d = order.to_dict()
        assert d["orderId"] == "202504292118050000054824"
        assert d["timestamp"] == "1714300000"
        assert d["product"]["productId"] == "103"
        assert d["product"]["options"] == {"170": "110"}

    def test_matches_doc_example(self):
        """对照文档 6.4 节数据示例."""
        p = Product(
            product_id="103",
            recipe_name="意式浓缩",
            pic_path="ic_Espresso.png",
            pic_path_big="ic_Espresso.png",
            options={"0": "120", "170": "110", "225": "120"},
        )
        order = MakeOrder(
            order_id="202504292118050000054824",
            timestamp="1714300000",
            product=p,
        )
        payload = {"cmd": "make", "data": order.to_dict()}
        frame = encode_frame(MessageType.NORMAL, payload)
        # 校验可解析回原始结构
        from coffee_protocol.frame import decode_frame

        decoded = decode_frame(frame)
        obj = decoded.payload_json
        assert obj["cmd"] == "make"
        assert obj["data"]["orderId"] == "202504292118050000054824"
        assert obj["data"]["product"]["productId"] == "103"
        assert obj["data"]["product"]["options"]["170"] == "110"


class TestBuildOrderId:
    def test_format(self):
        oid = build_order_id("00000")
        # yyyyMMddHHmmss (14) + machine(5) + random(5) = 24
        assert len(oid) == 24
        # 前 14 位为时间
        assert re.match(r"^\d{14}00000\d{5}$", oid)

    def test_machine_num_padding(self):
        oid = build_order_id("42")
        assert oid[14:19] == "00042"

    def test_doc_example_structure(self):
        # 文档示例: 202504292118050000054824
        # 20250429211805 (14位时间) + 00000 (5位机器号) + 54824 (5位随机)
        example = "202504292118050000054824"
        assert len(example) == 24
        assert example[14:19] == "00000"


class TestMachineStatusInfo:
    def test_status_text(self):
        info = MachineStatusInfo(
            machine_num="00000",
            status=MachineStatus.STANDBY,
            faults=[],
        )
        assert info.status_text == "STANDBY"

    def test_faults_text(self):
        info = MachineStatusInfo(
            machine_num="00000",
            status=MachineStatus.FAULT,
            faults=["5900", "1188"],
        )
        assert info.faults_text == ["缺水", "电机堵转"]
