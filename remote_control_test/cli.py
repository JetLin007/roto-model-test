"""Q1200 无线遥控器 RS485 Modbus 命令行测试工具.

使用示例：
  python cli.py --port COM5 read-all
  python cli.py --port COM5 poll --interval 0.5
  python cli.py --port COM5 comm-status
  python cli.py --port COM5 monitor
  python cli.py --port COM5 monitor --keys estop,up,start
"""

import argparse
import sys
import time
from pathlib import Path
from typing import Optional

sys.path.insert(0, str(Path(__file__).resolve().parent))

from remote_ctrl.remote_ctrl import RemoteCtrl, KeyState


# 按键定义：(attr_name, 显示名)
ALL_KEYS = [
    ("estop",      "急停"),
    ("up",         "前进"),
    ("down",       "后退"),
    ("left",       "左转"),
    ("right",      "右转"),
    ("speed_up",   "加速"),
    ("speed_down", "减速"),
    ("door_a",     "A门"),
    ("door_b",     "B门"),
    ("door_c",     "C门"),
    ("door_d",     "D门"),
    ("parking",    "驻车"),
    ("start",      "START"),
]
COMM_KEYS = [("comm_ok", "通讯状态")]


def format_keys(keys) -> str:
    """格式化按键状态为可读字符串."""
    active = []
    for attr, name in ALL_KEYS:
        if getattr(keys, attr):
            active.append(name)
    return " + ".join(active) if active else "无按键按下"


def keys_to_tuple(keys: KeyState) -> tuple:
    """把 KeyState 转为可比较的元组（按键+通讯）."""
    return (
        keys.comm_ok,
        keys.estop, keys.up, keys.down, keys.left, keys.right,
        keys.speed_up, keys.speed_down,
        keys.door_a, keys.door_b, keys.door_c, keys.door_d,
        keys.start,
    )


def cmd_read_all(ctrl: RemoteCtrl, args) -> None:
    data = ctrl.read_all()
    keys = data.keys

    print("===== Q1200 无线遥控器状态 =====")
    print(f"通讯状态      : {'正常' if keys.comm_ok else '信号丢失'}")
    print(f"心跳计数器    : 0x{keys.heartbeat_raw:02X} ({keys.heartbeat_raw})"
          f"  delta={keys.heartbeat_delta} (≈{keys.heartbeat_delta * 100}ms)")
    print(f"寄存器值      : W1=0x{data.word1:04X} W2=0x{data.word2:04X} W3=0x{data.word3:04X}")
    print(f"按键状态      : {format_keys(keys)}")
    print(f"采集时间      : {time.strftime('%Y-%m-%d %H:%M:%S')}")
    print()

    # 每个按键单独列出
    print("--- 按键明细 ---")
    for name, value in [
        ("急停", keys.estop),
        ("前进", keys.up),
        ("后退", keys.down),
        ("左转", keys.left),
        ("右转", keys.right),
        ("加速", keys.speed_up),
        ("减速", keys.speed_down),
        ("A门", keys.door_a),
        ("B门", keys.door_b),
        ("C门", keys.door_c),
        ("D门", keys.door_d),
        ("驻车", keys.parking),
        ("START", keys.start),
    ]:
        mark = "●" if value else "○"
        print(f"  {mark} {name}")


def cmd_comm_status(ctrl: RemoteCtrl, args) -> None:
    ok = ctrl.comm_ok()
    print(f"通讯状态: {'正常 ✓' if ok else '信号丢失 ✗'}")


def cmd_watch(ctrl: RemoteCtrl, args) -> None:
    """实时监视模式：每次都打印完整的寄存器值和位分析."""
    interval = args.interval
    duration = args.duration

    def _analyze_word(name: str, val: int, bits: list[tuple[int, str]]) -> str:
        lines = [f"  {name}: 0x{val:04X} ({val})"]
        for bit_pos, label in bits:
            state = (val >> bit_pos) & 1
            mark = "●" if state else "○"
            lines.append(f"    bit{bit_pos:2d} {mark} {label}")
        return "\n".join(lines)

    w1_bits = [
        (15, "A门"), (14, "减速"), (13, "加速"), (12, "右转"),
        (11, "左转"), (10, "后退"), (9, "前进"), (8, "急停"),
        (7, "通讯状态"),
    ]
    w2_bits = [
        (4, "备用2"), (3, "驻车"), (2, "D门"), (1, "C门"), (0, "B门"),
    ]
    w3_bits = [(1, "START")]

    print(f"=== 实时监视 (间隔 {interval}s) ===")
    print(f"按 Ctrl+C 退出\n")

    start = time.time()
    try:
        while True:
            ts = time.strftime("%H:%M:%S")
            try:
                data = ctrl.read_all()
            except Exception as e:
                print(f"[{ts}] ✗ 读取失败: {e}")
                time.sleep(interval)
                continue

            # 清除屏幕并打印
            print("\033[2J\033[H", end="")  # 清屏（部分终端支持）
            print(f"=== Q1200 实时监视 @ {ts} ===  Ctrl+C 退出")
            print(f"心跳增量: +{data.keys.heartbeat_delta}  (≈{data.keys.heartbeat_delta * 100}ms)")
            print()
            print(_analyze_word("W1 (按键/心跳/通讯)", data.word1, w1_bits))
            print()
            print(_analyze_word("W2 (门)", data.word2, w2_bits))
            print()
            print(_analyze_word("W3 (START)", data.word3, w3_bits))
            print()
            print(f"W4 (额外): 0x{data.word4:04X} ({data.word4})")
            print()
            print("提示: 按下遥控器按键，观察对应 bit 是否从 ○ 变成 ●")

            if duration and time.time() - start >= duration:
                break
            time.sleep(interval)
    except KeyboardInterrupt:
        print("\n已停止")


def cmd_debug(ctrl: RemoteCtrl, args) -> None:
    """发送一次请求并打印原始收发，用于排查通信问题."""
    import struct
    from remote_ctrl.crc import append_crc

    interval = args.interval
    count = args.count

    print(f"=== 原始收发调试 (共 {count} 次，间隔 {interval}s) ===")
    print(f"请求帧: [从站={ctrl.client.slave_id} FC03 起始=0 数量=3]")
    print("-" * 60)

    import serial
    # 构造原始 Modbus 请求帧
    sid = ctrl.client.slave_id
    pdu = struct.pack(">BBHH", sid, 0x03, 0, 4)
    frame = append_crc(pdu)

    for i in range(count):
        try:
            ser = ctrl.client._ser
            ser.reset_input_buffer()
            ser.reset_output_buffer()

            # 直接发送
            ser.write(frame)
            ser.flush()
            print(f"\n[#{i+1}] 发送: {frame.hex(' ').upper()}")

            # 等待响应，尝试读取最多 16 字节（厂家工具 quantity=4，响应 13 字节）
            received = ser.read(ser.in_waiting or 1)
            waited = 0
            while len(received) < 13 and waited < 1.0:
                time.sleep(0.02)
                waited += 0.02
                chunk = ser.read(ser.in_waiting or 1)
                if chunk:
                    received += chunk

            if received:
                print(f"       收到: {received.hex(' ').upper()}  ({len(received)} 字节)")
                try:
                    from remote_ctrl.crc import verify_crc
                    crc_ok = verify_crc(received) if len(received) >= 4 else False
                    print(f"       CRC: {'✓ OK' if crc_ok else '✗ 校验失败'}")
                    if (len(received) >= 7 and received[1] == 0x03
                            and received[0] == sid and not (received[1] & 0x80)):
                        byte_count = received[2]
                        data = received[3:3+byte_count]
                        regs = [int.from_bytes(data[j:j+2], "big") for j in range(0, byte_count, 2)]
                        # 显示所有寄存器
                        names = ["W1(按键)", "W2(门)", "W3(START)", "W4(额外)"]
                        parts = [f"{n}=0x{v:04X}" for n, v in zip(names, regs[:4])]
                        print(f"       寄存器: {' '.join(parts)}")
                    elif len(received) >= 2:
                        print(f"       功能码: 0x{received[1]:02X} (期望 0x03)")
                except Exception as e:
                    print(f"       解析失败: {e}")
            else:
                print("       未收到任何响应")
        except Exception as e:
            print(f"       异常: {e}")

        time.sleep(interval)


def cmd_poll(ctrl: RemoteCtrl, args) -> None:
    interval = args.interval
    duration = args.duration
    print(f"持续轮询中 (间隔 {interval}s，Ctrl+C 停止)...")
    if duration:
        print(f"自动停止: {duration}s 后")

    count = 0
    start = time.time()
    try:
        while True:
            data = ctrl.read_all()
            keys = data.keys
            hb_delta = keys.heartbeat_delta
            elapsed = time.time() - start

            # 精简格式输出
            ts = time.strftime("%H:%M:%S")
            comm = "✓" if keys.comm_ok else "✗"
            hb = f"0x{keys.heartbeat_raw:02X}"
            keys_str = format_keys(keys)
            print(f"[{ts}] comm={comm} hb={hb} Δ+{hb_delta} | {keys_str}")

            count += 1
            if duration and elapsed >= duration:
                break
            time.sleep(interval)
    except KeyboardInterrupt:
        pass

    total = time.time() - start
    print(f"\n共读取 {count} 次，用时 {total:.1f}s")


def cmd_monitor(ctrl: RemoteCtrl, args) -> None:
    """监听按键信号变化，只在事件发生时打印."""
    interval = args.interval
    duration = args.duration
    debounce = args.debounce

    # 解析 --keys 过滤
    key_filter: Optional[list[str]] = None
    if args.keys:
        key_filter = [k.strip() for k in args.keys.split(",") if k.strip()]
        valid_attrs = [a for a, _ in ALL_KEYS] + ["comm_ok"]
        bad = [k for k in key_filter if k not in valid_attrs]
        if bad:
            print(f"警告: 未知按键 {bad}，已忽略")
            print(f"可用: {', '.join(valid_attrs)}")
            key_filter = [k for k in key_filter if k in valid_attrs]

    target_keys = []  # (attr, name)
    if key_filter:
        for attr, name in ALL_KEYS + COMM_KEYS:
            if attr in key_filter:
                target_keys.append((attr, name))
    else:
        target_keys = ALL_KEYS + COMM_KEYS

    print(f"监听模式: 间隔 {interval}s, 消抖 {debounce}s")
    print(f"监听按键: {', '.join(n for _, n in target_keys)}")
    print("事件类型: [按下↓] [释放↑] [恢复稳定↔] [通讯恢复⟲] [通讯丢失⟳]")
    print("-" * 60)

    # 初始化：先读一次拿到基准
    try:
        first = ctrl.read_all()
    except Exception as e:
        print(f"首次读取失败: {e}")
        return

    prev_keys = first.keys
    prev_states: dict[str, bool] = {attr: getattr(prev_keys, attr) for attr, _ in target_keys}
    pending_states: dict[str, tuple[bool, float]] = {}  # attr → (pending_value, pending_since)
    event_count = 0
    start = time.time()
    last_status_print = start  # 定期打印当前状态
    status_interval = 5.0      # 每 5 秒打印一次状态心跳
    error_count = 0
    success_count = 0
    last_hb = first.keys.heartbeat_raw  # 用于检测心跳计数器是否在变化

    def _emit_event(attr: str, name: str, new_val: bool, prev_val: bool, ts: str):
        nonlocal event_count
        # 通讯状态特殊显示
        if attr == "comm_ok":
            if new_val and not prev_val:
                print(f"[{ts}] ⟲ 通讯恢复 ")
            elif not new_val and prev_val:
                print(f"[{ts}] ⟳ 通讯丢失 ")
            return
        # 普通按键
        if new_val and not prev_val:
            print(f"[{ts}] ↓ 按下  {name}")
            event_count += 1
        elif not new_val and prev_val:
            print(f"[{ts}] ↑ 释放  {name}")
            event_count += 1

    try:
        while True:
            try:
                data = ctrl.read_all()
                success_count += 1
            except Exception as e:
                error_count += 1
                now = time.time()
                # 定期打印错误（不刷屏，每 5 秒汇总一次）
                if now - last_status_print >= status_interval:
                    ts = time.strftime("%H:%M:%S")
                    print(f"[{ts}] ✗ 读取失败 {error_count}次 (成功{success_count}) 最后错误: {e}")
                    last_status_print = now
                time.sleep(interval)
                continue

            keys = data.keys
            now = time.time()
            ts = time.strftime("%H:%M:%S")

            # 定期状态心跳 —— 每 status_interval 秒打印一次当前寄存器值
            if now - last_status_print >= status_interval:
                # 心跳计数器是否在变
                hb_changing = keys.heartbeat_raw != last_hb
                last_hb = keys.heartbeat_raw

                comm_str = "✓正常" if keys.comm_ok else "✗信号丢失"
                hb_str = f"0x{keys.heartbeat_raw:02X}" + (" (跳变中)" if hb_changing else " (未变化)")
                keys_str = format_keys(keys)
                print(f"[{ts}] 状态心跳 | comm={comm_str} hb={hb_str} | {keys_str}")
                print(f"       寄存器: W1=0x{data.word1:04X} W2=0x{data.word2:04X} W3=0x{data.word3:04X}"
                      f" W4=0x{data.word4:04X}")
                last_status_print = now

            for attr, name in target_keys:
                current = getattr(keys, attr)
                prev = prev_states.get(attr, current)

                if current != prev:
                    # 状态变化 → 进入消抖等待
                    if attr not in pending_states:
                        pending_states[attr] = (current, now)
                    else:
                        # 已在消抖中，更新时间戳（连续变化则不断重新计时）
                        pending_states[attr] = (current, now)
                else:
                    # 当前值和上一稳定值相同 → 清除挂起
                    pending_states.pop(attr, None)

            # 检查消抖完成的项
            settled = []
            for attr, (pending_val, since) in list(pending_states.items()):
                if now - since >= debounce:
                    settled.append(attr)

            for attr in settled:
                pending_val, _ = pending_states.pop(attr)
                prev_val = prev_states.get(attr, pending_val)
                if pending_val != prev_val:
                    _emit_event(attr, next(n for a, n in target_keys if a == attr),
                                pending_val, prev_val, ts)
                    prev_states[attr] = pending_val

            # 心跳失速提示（超过 2 秒无增量）
            if keys.comm_ok and keys.heartbeat_delta == 0:
                # 心跳低字节没变，可能设备没发新帧，但我们能读到 → 正常短轮询间隔
                pass

            elapsed = time.time() - start
            if duration and elapsed >= duration:
                break

            time.sleep(interval)

    except KeyboardInterrupt:
        pass

    total = time.time() - start
    print("-" * 60)
    print(f"监听结束: {total:.1f}s, 检测到 {event_count} 次按键事件")


def main():
    parser = argparse.ArgumentParser(
        description="Q1200 无线遥控器 RS485 Modbus 测试工具"
    )
    parser.add_argument("--port", required=True, help="串口名，如 COM5 或 /dev/ttyUSB0")
    parser.add_argument("--baudrate", type=int, default=9600, help="波特率 (默认 9600)")
    parser.add_argument("--slave-id", type=int, default=5, help="从站地址 (默认 5)")
    parser.add_argument("--timeout", type=float, default=0.1, help="读取超时秒 (厂家工具 100ms)")

    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("read-all", help="读取并解析全部状态")
    sub.add_parser("comm-status", help="仅读取通讯状态位")

    p_watch = sub.add_parser("watch", help="实时监视（每次打印完整位分析，看清哪一位变了）")
    p_watch.add_argument("--interval", type=float, default=0.3, help="刷新间隔秒")
    p_watch.add_argument("--duration", type=float, default=None, help="自动停止秒数")

    p_debug = sub.add_parser("debug", help="原始收发调试（显示帧和 CRC）")
    p_debug.add_argument("--count", type=int, default=10, help="发送次数")
    p_debug.add_argument("--interval", type=float, default=0.2, help="帧间隔秒")

    p_poll = sub.add_parser("poll", help="持续轮询遥控器状态（每次都输出）")
    p_poll.add_argument("--interval", type=float, default=0.5, help="轮询间隔秒")
    p_poll.add_argument("--duration", type=float, default=None, help="自动停止秒数")

    p_mon = sub.add_parser("monitor", help="监听按键事件（边沿触发+消抖，只在变化时输出）")
    p_mon.add_argument("--interval", type=float, default=0.5,
                       help="轮询间隔秒 (厂家工具 Scan Rate=1000ms, 建议 0.2~1.0)")
    p_mon.add_argument("--duration", type=float, default=None, help="自动停止秒数")
    p_mon.add_argument("--debounce", type=float, default=0.15,
                       help="消抖时间秒（状态稳定多久才确认）")
    p_mon.add_argument("--keys", default=None,
                       help="只监听指定按键，逗号分隔属性名，如 estop,up,start,comm_ok")

    args = parser.parse_args()

    ctrl = RemoteCtrl(
        port=args.port,
        slave_id=args.slave_id,
        baudrate=args.baudrate,
        timeout=args.timeout,
    )

    try:
        ctrl.open()
    except Exception as e:
        print(f"打开串口失败: {e}")
        sys.exit(1)

    print(f"已连接 {args.port} @ {args.baudrate} 8N1, 从站={args.slave_id}")

    try:
        if args.command == "read-all":
            cmd_read_all(ctrl, args)
        elif args.command == "comm-status":
            cmd_comm_status(ctrl, args)
        elif args.command == "watch":
            cmd_watch(ctrl, args)
        elif args.command == "debug":
            cmd_debug(ctrl, args)
        elif args.command == "poll":
            cmd_poll(ctrl, args)
        elif args.command == "monitor":
            cmd_monitor(ctrl, args)
    except Exception as e:
        print(f"命令执行失败: {e}")
        sys.exit(1)
    finally:
        ctrl.close()


if __name__ == "__main__":
    main()
