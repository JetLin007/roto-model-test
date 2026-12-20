"""Kiosk ↔ RK 本地通信模拟器 —— CLI 入口（v1.3 §3.2）.

用法（broker 默认 192.168.2.2:1883；生产 broker 关闭匿名，需账号口令）：

口令推荐走环境变量，避免留在 shell 历史：
    $env:KIOSK_MQTT_USERNAME="roto"; $env:KIOSK_MQTT_PASSWORD="xxx"
    python -m kiosk_simulator.main --role kiosk --web

    # 模拟 Kiosk 屏（安卓侧），2s 心跳 + 订阅 RK 下行
    python -m kiosk_simulator.main --role kiosk

    # 模拟 RK3588 本地服务，订阅 Kiosk 上行，启动后广播 time/sync
    python -m kiosk_simulator.main --role rk

    # 模拟 RK + 一键跑演示订单流程（ORDERING→MAKING→PRODUCED→PICKED_UP）并退出
    python -m kiosk_simulator.main --role rk --demo

    # 同时开两端做本机闭环测试（两个终端）
    # 终端 A: python -m kiosk_simulator.main --role rk --demo
    # 终端 B: python -m kiosk_simulator.main --role kiosk
    # Kiosk 侧会看到 cart/status=ORDERING → MAKING → IDLE 全链路 UI 更新

    # 连真实 RK3588：只开 Kiosk 端
    python -m kiosk_simulator.main --role kiosk --broker 192.168.2.2


    python -m kiosk_simulator.main --role kiosk --broker 192.168.2.2 --username roto --password roto2026 --web --web-host 0.0.0.0
"""

from __future__ import annotations

import argparse
import os
import signal
import sys
import time
import uuid

from .kiosk_client import KioskSimulator
from .rk_local_sim import RKLocalServiceSim


def _build_argparser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Kiosk ↔ RK3588 局域网 MQTT 模拟器 (v1.3 §3.2)",
    )
    p.add_argument("--role", choices=["kiosk", "rk"], default="kiosk",
                   help="模拟器角色：kiosk=安卓屏侧；rk=车端主控侧（模拟 service_local_comm）")
    p.add_argument("--broker", default="192.168.2.2",
                   help="内网 Broker 地址（默认网线直连 192.168.2.2；可用 KIOSK_BROKER 环境变量）")
    p.add_argument("--port", type=int, default=1883,
                   help="Broker 端口（默认 1883；可用 KIOSK_MQTT_PORT 环境变量）")
    p.add_argument("--username", default=None,
                   help="鉴权用户名（生产 broker 关闭匿名时必填；可用 KIOSK_MQTT_USERNAME）")
    p.add_argument("--password", default=None,
                   help="鉴权口令（推荐用 KIOSK_MQTT_PASSWORD 环境变量，避免留在 shell 历史）")
    p.add_argument("--topic-prefix", default="",
                   help="本地 Broker 默认无前缀，一般不填；仅 Broker 做路径隔离时使用")
    p.add_argument("--demo", action="store_true",
                   help="rk 角色：启动后自动跑一次完整演示订单流程并退出")
    p.add_argument("--run-once", action="store_true", help="rk 角色：同 --demo")
    p.add_argument("--web", action="store_true",
                   help="kiosk 角色：启动 Web UI 页面展示订阅信息（需 flask）")
    p.add_argument("--web-port", type=int, default=8081, help="Web UI 端口，默认 8081")
    p.add_argument("--web-host", default="127.0.0.1",
                   help="Web UI 绑定地址，默认 127.0.0.1（仅本机访问）；需同网段访问时传 0.0.0.0")
    return p


def _sig_handler(sig, frame) -> None:
    print("\n收到 Ctrl+C，正在退出...")
    sys.exit(0)


def _cli_kiosk(k: KioskSimulator) -> None:
    """Kiosk 角色的 REPL 交互."""
    print("\n[kiosk] 已启动，命令:")
    print("  start [session_id]                  进入点单态（local/order/start）")
    print("  cancel [session_id] [order_id] [reason]  取消点单（local/order/cancel）")
    print("  status                              查看当前 cart_state / latest_task")
    print("  quit / q                            退出")
    try:
        while True:
            try:
                line = input("[kiosk] ").strip()
            except EOFError:
                break
            if not line:
                continue
            parts = line.split()
            head = parts[0].lower()
            if head in ("quit", "q", "exit"):
                break
            elif head == "start":
                sid = parts[1] if len(parts) > 1 else f"SESS-{uuid.uuid4().hex[:6].upper()}"
                k.send_order_start(sid)
            elif head == "cancel":
                sid = parts[1] if len(parts) > 1 else "SESS-001"
                oid = parts[2] if len(parts) > 2 else None
                reason = parts[3] if len(parts) > 3 else "USER_CANCEL"
                k.send_order_cancel(sid, order_id=oid, reason=reason)
            elif head == "status":
                print(f"  cart_state       : {k.cart_state}")
                print(f"  latest_task      : {k.latest_task}")
                print(f"  latest_time_sync : {k.latest_time_sync}")
                print(f"  sessions         : {list(k.sessions.keys())}")
            else:
                print(f"未知命令: {line}")
    except KeyboardInterrupt:
        pass


def _run_demo_rk(rk: RKLocalServiceSim) -> None:
    """RK 角色一键演示."""
    task_id = f"TASK-{uuid.uuid4().hex[:6].upper()}"
    print(f"\n[rk-demo] 启动演示 task={task_id}")
    rk.run_demo_order_flow(task_id=task_id)


def _cli_rk(rk: RKLocalServiceSim) -> None:
    """RK 角色 REPL."""
    print("\n[rk] 已启动，命令:")
    print("  cart [STATE] [MSG]               广播 cart/status（IDLE/ORDERING/MAKING/REMOTE_DRIVE/FAULT）")
    print("  task [TASK_ID] [ACTION_ID] [STATUS] [CODE]  广播 task/event")
    print("  sync                              广播 time/sync")
    print("  demo                              跑一次演示订单流程")
    print("  ki                                查看 Kiosk 在线状态 / 活跃会话")
    print("  quit                              退出")
    try:
        while True:
            try:
                line = input("[rk] ").strip()
            except EOFError:
                break
            if not line:
                continue
            parts = line.split()
            head = parts[0].lower()
            if head in ("quit", "q", "exit"):
                break
            elif head == "cart":
                st = parts[1] if len(parts) > 1 else "IDLE"
                msg_ = " ".join(parts[2:]) if len(parts) > 2 else ""
                rk.broadcast_cart_status(st, msg_)
            elif head == "task":
                tid = parts[1] if len(parts) > 1 else "TASK-001"
                aid = parts[2] if len(parts) > 2 else "ACT-001"
                st = parts[3] if len(parts) > 3 else "PRODUCED"
                code = parts[4] if len(parts) > 4 else None
                rk.broadcast_task_event(tid, aid, st, pickup_code=code)
            elif head == "sync":
                rk.broadcast_time_sync()
            elif head == "demo":
                _run_demo_rk(rk)
            elif head == "ki":
                print(f"  kiosk_online    : {rk.get_kiosk_online()}")
                print(f"  active_sessions : {rk.get_active_sessions()}")
                print(f"  cart_state      : {rk.cart_state}")
            else:
                print(f"未知命令: {line}")
    except KeyboardInterrupt:
        pass


def main() -> None:
    args = _build_argparser().parse_args()
    signal.signal(signal.SIGINT, _sig_handler)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, _sig_handler)

    # 连接参数：命令行优先，其次环境变量（口令可不写进命令行/shell 历史）
    broker = os.getenv("KIOSK_BROKER") or args.broker
    port = int(os.getenv("KIOSK_MQTT_PORT") or args.port)
    username = os.getenv("KIOSK_MQTT_USERNAME") or args.username
    password = os.getenv("KIOSK_MQTT_PASSWORD") or args.password

    if args.role == "kiosk":
        kiosk = KioskSimulator(
            broker=broker, port=port,
            username=username, password=password,
            topic_prefix=args.topic_prefix,
        )
        try:
            kiosk.start()   # start() 移入 try：失败时 finally 仍会 stop() 清理线程
            if args.web:
                from .web_ui import run_web
                print(f"\n🌐 Kiosk Web UI 已启动: http://localhost:{args.web_port}  (Ctrl+C 退出)")
                run_web(kiosk, args.web_port, host=args.web_host)
            else:
                _cli_kiosk(kiosk)
        finally:
            kiosk.stop()
    else:  # rk
        rk = RKLocalServiceSim(
            broker=broker, port=port,
            username=username, password=password,
            topic_prefix=args.topic_prefix,
        )
        try:
            rk.start()
            if args.demo or args.run_once:
                _run_demo_rk(rk)
            else:
                # 先广播一次 time/sync（对齐 §4.8 车端校准后广播给 Kiosk）
                rk.broadcast_time_sync()
                _cli_rk(rk)
        finally:
            rk.stop()


if __name__ == "__main__":
    main()
