"""云端模拟器 —— CLI 入口.

用法（在 cloud_simulator 目录下执行）:

    # 启动 Web UI（需 flask）
    python -m cloud_simulator.main --web --port 8080

    #使用本地模拟器
    python -m cloud_simulator.main --web --web-port 8080 --broker 127.0.0.1 --port 1885 --username "" --password ""
"""

from __future__ import annotations

import argparse
import signal
import sys
import threading
import time
import os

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
                versions = sim.list_ota_versions()
                if not versions:
                    logger.error("ota-packages 目录无可用 manifest")
                else:
                    ver = parts[1] if len(parts) > 1 else versions[-1]["version"]
                    try:
                        sim.trigger_app_ota_from_manifest(ver)
                    except Exception as e:
                        logger.error(f"OTA 下发失败: {e}")

            elif head == "chassis-ota":
                fws = sim.list_chassis_firmwares()
                if not fws:
                    logger.error("ota-packages 目录下无底盘固件 (.bin/.hex)")
                else:
                    fname = parts[1] if len(parts) > 1 else fws[-1]["filename"]
                    try:
                        p = sim.trigger_chassis_ota_from_firmware(fname)
                        logger.info(f"已下发: {p['firmware_url']}")
                    except Exception as e:
                        logger.error(f"底盘 OTA 下发失败: {e}")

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

# ---------------------------------------------------------------------------
# 云端 Broker 默认凭据（来自后台开发人员）
# 如需本地调试切换到公共 broker，CLI 覆盖即可：
#   python -m cloud_simulator.main --broker broker.emqx.io --username "" --password ""
# 环境变量也可覆盖（优先级：CLI > ENV > DEFAULT）
# ---------------------------------------------------------------------------
_DEFAULT_BROKER      = "jhmqtt1.jhwangluo.com"
_DEFAULT_PORT        = 1883
_DEFAULT_CART_ID     = "MC-TEST-001"
_DEFAULT_USERNAME    = "MC-TEST-001"
_DEFAULT_PASSWORD    = "29bc1a8bbf2d5c77d9fa9a02a58dfa51"  # 仅开发测试用，生产应从密钥管理服务获取


def _env_or_default(key: str, default: str | None) -> str | None:
    """环境变量优先，其次默认值。"""
    import os
    v = os.environ.get(key)
    return v if v else default


def main() -> None:
    parser = argparse.ArgumentParser(description="移动售卖车云端模拟器 (协议 v1.3)")
    parser.add_argument("--broker",
                        default=_env_or_default("CLOUD_MQTT_BROKER", _DEFAULT_BROKER),
                        help=f"MQTT Broker 地址（默认 {_DEFAULT_BROKER}；可由环境变量 CLOUD_MQTT_BROKER 覆盖）")
    parser.add_argument("--port", type=int,
                        default=int(_env_or_default("CLOUD_MQTT_PORT", str(_DEFAULT_PORT)) or _DEFAULT_PORT))
    parser.add_argument("--cart-id",
                        default=_env_or_default("CLOUD_MQTT_CART_ID", _DEFAULT_CART_ID),
                        help=f"车端 cart_id（默认 {_DEFAULT_CART_ID}，对应订阅主题 cart/{_DEFAULT_CART_ID}/#）")
    parser.add_argument("--username",
                        default=_env_or_default("CLOUD_MQTT_USERNAME", _DEFAULT_USERNAME),
                        help=f"MQTT 鉴权用户名（默认 {_DEFAULT_USERNAME}；留空关闭鉴权）")
    parser.add_argument("--password",
                        default=_env_or_default("CLOUD_MQTT_PASSWORD", _DEFAULT_PASSWORD),
                        help="MQTT 鉴权密码（默认读取内置凭据；留空关闭鉴权）")
    parser.add_argument("--tls", action="store_true")
    parser.add_argument("--run-once", action="store_true",
                        help="只跑一次完整订单场景然后退出")
    parser.add_argument("--scenario", choices=["order", "cancel", "drive"],
                        default="order", help="--run-once 时选择场景")
    parser.add_argument("--web", action="store_true", help="启动 Web UI（需 flask）")
    parser.add_argument("--web-port", type=int, default=8080)
    parser.add_argument("--amap-key", default=None,
                        help="高德地图 JS API Key（也可用环境变量 AMAP_KEY）。未配置时嵌入地图降级为坐标+链接")
    parser.add_argument("--amap-security-code", default=None,
                        help="高德地图安全密钥 securityJsCode（也可用环境变量 AMAP_SECURITY_CODE），JS API 2.0 必填")
    parser.add_argument(
        "--topic-prefix", default=None,
        help="MQTT 主题前缀。不传则默认 cart/{cart_id}/；也可传自定义前缀如 cart/cart-0000001/。"
             "要使用裸主题请用 --bare-topics（避免空串传参问题）。",
    )
    parser.add_argument(
        "--bare-topics", action="store_true",
        help="使用裸主题（topic_prefix 为空），对齐 RK bridge 端 cmd/* 与 state/report 的默认配置",
    )
    parser.add_argument(
        "--ota-prefix", default=None,
        help="OTA 主题独立前缀（对齐车端 ota/* 带 cart/{cart_id}/ 前缀的配置）。"
             "不传则自动：裸主题模式下用 cart/{cart_id}/，非裸模式下与全局一致。",
    )
    parser.add_argument(
        "--no-ota-prefix", action="store_true",
        help="禁用 OTA 独立前缀（ota/* 与其它主题使用相同全局前缀）",
    )
    parser.add_argument("--ota-http-port", type=int, default=8000,
                        help="OTA HTTP 文件服务器监听端口（车端下载 tar.gz 用），默认 8000")
    parser.add_argument("--ota-http-url", default=None,
                        help="OTA HTTP base_url 覆盖（车端可访问的地址，如 http://192.168.0.80:8000）。"
                             "不传则自动检测本机局域网 IP")
    parser.add_argument("--no-ota-http", action="store_true",
                        help="不启动 OTA HTTP 文件服务器（已单独用 ota_simulator.py http 提供时）")
    args = parser.parse_args()

    # --bare-topics 等价于 --topic-prefix ""，但避开 PowerShell 空串引号坑
    topic_prefix = "" if args.bare_topics else args.topic_prefix

    # ota_prefix：--no-ota-prefix → 显式等于全局（不覆盖）；--ota-prefix → 显式指定；否则自动
    if args.no_ota_prefix:
        ota_prefix = topic_prefix
    elif args.ota_prefix:
        ota_prefix = args.ota_prefix
    else:
        ota_prefix = None

    sim = CloudSimulator(
        broker=args.broker, port=args.port, cart_id=args.cart_id,
        username=args.username, password=args.password, use_tls=args.tls,
        topic_prefix=topic_prefix, ota_prefix=ota_prefix,
        ota_http=not args.no_ota_http,
        ota_http_port=args.ota_http_port,
        ota_http_url=args.ota_http_url,
    )
    logger.info(f"生效主题前缀: topic={sim.get_topic_prefix()!r}  ota={sim.get_ota_prefix()!r}")
    sim.start()
    if sim.get_ota_base_url():
        logger.info(f"OTA HTTP base_url（车端下载 tar.gz 用）: {sim.get_ota_base_url()}")
        logger.info(f"可用 OTA 版本: {[v['version'] for v in sim.list_ota_versions()]}")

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
            amap_key = args.amap_key or os.environ.get("AMAP_KEY")
            amap_sec = args.amap_security_code or os.environ.get("AMAP_SECURITY_CODE")
            run_web(sim, args.web_port, amap_key=amap_key, amap_security_code=amap_sec)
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
