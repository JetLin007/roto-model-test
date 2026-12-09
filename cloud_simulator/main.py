"""云端模拟器 —— CLI 入口.

用法（在 e:\\workspace\\CT003 目录下执行）:

    # 交互式会话
    python -m cloud_simulator.main

    # 指定 Broker / 车号
    python -m cloud_simulator.main --broker broker.emqx.io --cart-id cart-0000001

    # 跑一次完整订单场景后退出
    python -m cloud_simulator.main --run-once

    # 启动 Web UI（需 flask）
    python -m cloud_simulator.main --web --port 8080
"""

from __future__ import annotations

import argparse
import signal
import sys
import threading
import time

from .logger import logger
from .cloud_simulator import CloudSimulator
from .protocol_constants import Target, ActionType


def _demo_order_actions() -> list[dict]:
    """演示订单：咖啡 × 1 + 商品柜 × 1 + 冰柜 × 1（对齐协议 §2.2.1 示例）."""
    return [
        {
            "action_id": "ACT-001",
            "order_item_id": "ITEM-001",
            "sku": "COFFEE_LATTE_L_HOT",
            "target": Target.COFFEE_MACHINE.value,
            "module_id": "COFFEE-01",
            "action_type": ActionType.MAKE.value,
            "params": {
                "recipe_version": "v2.1",
                "pickup_code": "0088",
                "qty": 1,
                "sugar": 0,
                "ice": "NO_ICE",
                "cup_ml": 300,
                "temperature_mode": "HOT",
            },
        },
        {
            "action_id": "ACT-002",
            "order_item_id": "ITEM-002",
            "sku": "MERCH_CUP_01",
            "target": Target.MERCH_CABINET.value,
            "cabinet_id": "MERCH-01",
            "action_type": ActionType.UNLOCK.value,
            "params": {
                "duration_sec": 60,
                "authorized_rfid_list": ["RFID_M_001"],
                "qty": 1,
                "transaction_id": "TXN-MERCH-001",
            },
        },
        {
            "action_id": "ACT-003",
            "order_item_id": "ITEM-003",
            "sku": "DRINK_COLA_330ML",
            "target": Target.DRINK_FRIDGE.value,
            "cabinet_id": "FRIDGE-01",
            "action_type": ActionType.UNLOCK.value,
            "params": {
                "duration_sec": 30,
                "qty": 1,
                "transaction_id": "TXN-FRIDGE-001",
            },
        },
    ]


# ---------------------------------------------------------------------------
# 预设场景
# ---------------------------------------------------------------------------

def _scenario_order_flow(sim: CloudSimulator) -> None:
    logger.info("=== 场景1: 完整订单履约流程 ===")
    sim.place_order("ORD-001", "TASK-001", _demo_order_actions(), pickup_code="0088")
    logger.info("等待车端 ACK 与 task/event 上报（30s）...")
    time.sleep(30)
    logger.info("任务列表:")
    for t in sim.list_tasks():
        logger.info(f"  task={t['task_id']}  state={t['state']}/{t['final_status']}")


def _scenario_cancel_flow(sim: CloudSimulator) -> None:
    logger.info("=== 场景2: 下发后取消任务（验证墓碑机制）===")
    sim.place_order("ORD-C-001", "TASK-C-001", _demo_order_actions())
    time.sleep(2)
    sim.cancel_task("TASK-C-001", reason="CLOUD_CANCEL")
    time.sleep(10)


def _scenario_remote_drive(sim: CloudSimulator) -> None:
    logger.info("=== 场景3: 远控驾驶（ENTER_REMOTE → 速度帧 → EXIT_REMOTE）===")
    sim.enter_remote()
    time.sleep(1)
    for _ in range(20):
        sim.drive_step(linear_x=0.3, angular_z=0.0)
        time.sleep(0.2)
    sim.drive_step(linear_x=0.0, angular_z=0.0, enable=False)
    time.sleep(0.5)
    sim.exit_remote()


# ---------------------------------------------------------------------------
# 交互式 REPL
# ---------------------------------------------------------------------------

def run_interactive(sim: CloudSimulator) -> None:
    logger.info("=== 云端模拟器交互式模式 ===")
    logger.info(
        "命令: order / cancel [task_id] / query [task_id] / drive / "
        "set-temp / force-unlock / stop / config / app-ota / chassis-ota / "
        "state / tasks / messages / quit"
    )
    try:
        while True:
            try:
                cmd = input("\n[sim] ").strip()
            except EOFError:
                break
            if not cmd:
                continue
            parts = cmd.split(maxsplit=2)
            head = parts[0].lower()

            if head == "order":
                ts = int(time.time())
                sim.place_order(f"ORD-{ts}", f"TASK-{ts}", _demo_order_actions())

            elif head == "cancel":
                tid = parts[1] if len(parts) > 1 else "TASK-001"
                sim.cancel_task(tid)

            elif head == "query":
                tid = parts[1] if len(parts) > 1 else "TASK-001"
                sim.query_task(tid)

            elif head == "drive":
                def _drive():
                    sim.enter_remote()
                    time.sleep(1)
                    for _ in range(10):
                        sim.drive_step(linear_x=0.2, angular_z=0.1)
                        time.sleep(0.2)
                    sim.exit_remote()
                threading.Thread(target=_drive, daemon=True).start()

            elif head == "set-temp":
                sim.set_temperature("DRINK_FRIDGE", "FRIDGE-01", 4.5)

            elif head == "force-unlock":
                sim.force_unlock("MERCHANDISE_CABINET", "MERCH-01")

            elif head == "stop":
                sim.stop_device("COFFEE_MACHINE", "COFFEE-01")

            elif head == "config":
                sim.send_config(
                    "CFG-001", "v1.0",
                    {"heartbeat_interval_sec": 30,
                     "allowed_skus": ["COFFEE_LATTE_L_HOT"]},
                )

            elif head == "app-ota":
                sim.trigger_app_ota(
                    "OTA-APP-001", "v1.3.0",
                    "https://ota.example.com/app_v1.3.0.tar",
                    "a1b2c3d4e5f6", "MEUCIQD...",
                )

            elif head == "chassis-ota":
                sim.trigger_chassis_ota(
                    "OTA-CH-001", "STM32G474", "v1.1.5",
                    "https://ota.example.com/fw.bin",
                    "e5f6g7h8i9j0", "MEQCIF...",
                )

            elif head == "state":
                logger.info(f"state/report: {sim.get_state_report()}")

            elif head == "tasks":
                for t in sim.list_tasks():
                    logger.info(f"  {t}")

            elif head == "messages":
                for m in sim.get_messages(limit=20):
                    logger.info(f"  {m['direction']} {m['topic']}")

            elif head in ("quit", "exit", "q"):
                break

            else:
                logger.warning(f"未知命令: {cmd}")
    except KeyboardInterrupt:
        logger.info("收到 Ctrl+C，退出...")


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------

def main() -> None:
    parser = argparse.ArgumentParser(description="移动售卖车云端模拟器 (协议 v1.3)")
    parser.add_argument("--broker", default="broker.emqx.io",
                        help="MQTT Broker 地址（默认公共测试 Broker）")
    parser.add_argument("--port", type=int, default=1883)
    parser.add_argument("--cart-id", default="cart-0000001")
    parser.add_argument("--username", default=None)
    parser.add_argument("--password", default=None)
    parser.add_argument("--tls", action="store_true")
    parser.add_argument("--run-once", action="store_true",
                        help="只跑一次完整订单场景然后退出")
    parser.add_argument("--scenario", choices=["order", "cancel", "drive"],
                        default="order", help="--run-once 时选择场景")
    parser.add_argument("--web", action="store_true", help="启动 Web UI（需 flask）")
    parser.add_argument("--web-port", type=int, default=8080)
    parser.add_argument(
        "--topic-prefix", default=None,
        help="MQTT 主题前缀。不传则默认 cart/{cart_id}/；传空串 \"\" 则用裸主题（对齐 RK bridge 默认）；"
             "也可传自定义前缀如 cart/cart-0000001/",
    )
    args = parser.parse_args()

    sim = CloudSimulator(
        broker=args.broker, port=args.port, cart_id=args.cart_id,
        username=args.username, password=args.password, use_tls=args.tls,
        topic_prefix=args.topic_prefix,
    )
    logger.info(f"生效主题前缀: {sim.get_topic_prefix()!r}")
    sim.start()

    def _sig_handler(signum, frame):
        logger.info("正在退出...")
        sim.stop()
        sys.exit(0)
    signal.signal(signal.SIGINT, _sig_handler)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, _sig_handler)

    try:
        if args.web:
            try:
                from .web_ui import run_web
            except ImportError as e:
                logger.error(f"启动 Web UI 失败（缺少依赖）: {e}")
                logger.error("请先安装: pip install flask flask-cors")
                return
            run_web(sim, args.web_port)
        elif args.run_once:
            if args.scenario == "cancel":
                _scenario_cancel_flow(sim)
            elif args.scenario == "drive":
                _scenario_remote_drive(sim)
            else:
                _scenario_order_flow(sim)
        else:
            run_interactive(sim)
    finally:
        sim.stop()


if __name__ == "__main__":
    main()
