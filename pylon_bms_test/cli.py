"""PYLON 派能 BMS 485 协议测试工具.

用法示例:
    # 探测协议版本
    python cli.py --port COM55 read-version

    # 获取模拟量
    python cli.py --port COM55 read-analog --target FF

    # 获取告警状态
    python cli.py --port COM55 read-alarm

    # 扫描所有电池地址
    python cli.py --port COM55 scan

    # 一键批量读取
    python cli.py --port COM55 read-all

    # 持续轮询（简单单行日志）
    python cli.py --port COM55 poll --interval 2.0

    # ⭐ 实时监控面板（自动扫描所有电池，Dashboard 风格）
    python cli.py --port COM55 watch
    python cli.py --port COM55 watch --interval 1.0 --scan-range 2-15

    # 发送原始命令
    python cli.py --port COM55 raw 46 42 FF
"""

import argparse
import json
import sys
import time
from typing import Optional

from pylon_bms import BmsModule, PylonClient, PylonError, PylonRtnError
from pylon_bms.dashboard import (
    BatterySnapshot,
    render_dashboard,
    _CLEAR,
    _HOME,
    _RESET,
)


def build_client(args) -> PylonClient:
    return PylonClient(
        port=args.port,
        baudrate=args.baudrate,
        timeout=args.timeout,
        slave_id=args.slave_id,
        retries=args.retries,
        retry_delay=0.3,
    )


def _print_raw(resp: dict) -> None:
    """调试输出原始帧解析结果."""
    print(f"  VER=0x{resp['ver']:02X}  ADR=0x{resp['adr']:02X}  "
          f"CID1=0x{resp['cid1']:02X}  RTN=0x{resp['cid2']:02X}")
    print(f"  INFO(HX): {resp['info_hex'].decode('ascii', errors='replace').upper()}")
    print(f"  INFO(BIN): {resp['info_raw'].hex(' ').upper()}")
    print(f"  LCHKSUM={'OK' if resp['lchksum_ok'] else 'FAIL'}  "
          f"CHKSUM={'OK' if resp['chksum_ok'] else 'FAIL'}")


def _maybe_raw(args, resp: dict) -> None:
    if args.raw:
        _print_raw(resp)


def cmd_read_version(args) -> None:
    with build_client(args) as client:
        mod = BmsModule(client)
        v = mod.get_protocol_version(slave_id=args.slave_id)
        print(f"协议版本: {v}")


def cmd_read_manufacturer(args) -> None:
    with build_client(args) as client:
        mod = BmsModule(client)
        m = mod.get_manufacturer(slave_id=args.slave_id)
        print(f"厂商: {m}")


def cmd_read_sn(args) -> None:
    with build_client(args) as client:
        mod = BmsModule(client)
        sn = mod.get_sn(slave_id=args.slave_id)
        print(f"序列号: {sn}")


def cmd_read_firmware(args) -> None:
    with build_client(args) as client:
        mod = BmsModule(client)
        fw = mod.get_firmware(slave_id=args.slave_id)
        print(f"固件版本: {fw}")


def cmd_read_analog(args) -> None:
    from pylon_bms.bms_module import dump_info_raw
    with build_client(args) as client:
        mod = BmsModule(client)
        target = int(args.target, 16) if args.target else 0xFF

        # 诊断模式：先拿原始响应 dump
        if getattr(args, "dump_info", False):
            resp = client.get_analog(slave_id=args.slave_id, target=target)
            # parse_frame 返回的 cid2 在 SM→SU 方向承载 RTN 值
            rtn = resp.get("cid2", 0) if resp.get("cid2", 0) < 0x10 else 0
            cid2_cmd = resp.get("cid2", 0)
            dump_info_raw(resp["info_raw"],
                          context=f"CID2=0x{cid2_cmd:02X} (RTN低4bit={rtn})")
            # 然后正常解析输出
            data = mod.get_analog(slave_id=args.slave_id, target=target)
            _print_analog(data)
            return

        data = mod.get_analog(slave_id=args.slave_id, target=target)
        if args.json:
            print(json.dumps(data.to_dict(), ensure_ascii=False, indent=2))
        else:
            _print_analog(data)


def _print_analog(data) -> None:
    print("=" * 54)
    print("  PYLON BMS 模拟量数据")
    print("=" * 54)
    print(f"  目标地址       : 0x{data.command:02X}")
    print(f"  单体数量       : {data.cell_count}")
    print(f"  温度采集点     : {data.temp_count}")
    print("-" * 54)
    v = f"{data.module_voltage:.2f}" if data.module_voltage is not None else "N/A"
    i = f"{data.module_current:.2f}" if data.module_current is not None else "N/A"
    soc = f"{data.soc:.1f}%" if data.soc is not None else "N/A"
    soh = f"{data.soh:.1f}%" if data.soh is not None else "N/A"
    dir_ = (
        "充电" if data.is_charging else ("放电" if data.is_discharging else "待机")
    )
    print(f"  总电压         : {v} V")
    print(f"  总电流         : {i} A  ({dir_})")
    print(f"  充放电功率     : {data.power_w:.1f} W" if data.power_w is not None else
          f"  充放电功率     : N/A")
    print(f"  剩余容量       : {data.remaining_capacity} Ah" if data.remaining_capacity is not None else
          f"  剩余容量       : N/A")
    print(f"  额定容量       : {data.total_capacity} Ah" if data.total_capacity is not None else
          f"  额定容量       : N/A")
    print(f"  SOC            : {soc}")
    print(f"  SOH            : {soh}")
    print(f"  循环次数       : {data.cycle_count}" if data.cycle_count is not None else
          f"  循环次数       : N/A")
    print(f"  运行状态       : 0x{data.run_state:04X}" if data.run_state is not None else
          f"  运行状态       : N/A")
    print("-" * 54)
    if data.cell_voltages:
        print(f"  单体电压 (共 {len(data.cell_voltages)} 串):")
        # 每行显示 8 个
        for idx in range(0, len(data.cell_voltages), 8):
            row = data.cell_voltages[idx : idx + 8]
            cells = "  ".join(f"{v:.3f}V" for v in row)
            print(f"    [{idx:>2}-{idx + len(row) - 1:>2}]  {cells}")
        mx = data.max_cell_voltage
        mn = data.min_cell_voltage
        imb = data.cell_imbalance_mv
        print(f"  最高: {mx:.3f}V  最低: {mn:.3f}V  压差: {imb:.1f} mV")
    if data.temperatures:
        print(f"  温度 (共 {len(data.temperatures)} 点):")
        for idx in range(0, len(data.temperatures), 8):
            row = data.temperatures[idx : idx + 8]
            cells = "  ".join(f"{t:.0f}°C" for t in row)
            print(f"    [{idx:>2}-{idx + len(row) - 1:>2}]  {cells}")
        print(f"  最高: {data.max_temperature:.0f}°C  最低: {data.min_temperature:.0f}°C")
    print("=" * 54)


def cmd_read_alarm(args) -> None:
    with build_client(args) as client:
        mod = BmsModule(client)
        target = int(args.target, 16) if args.target else 0xFF
        alarm = mod.get_alarm(slave_id=args.slave_id, target=target)
        if args.json:
            print(json.dumps(alarm.to_dict(), ensure_ascii=False, indent=2))
        else:
            print("=" * 54)
            print("  PYLON BMS 告警状态")
            print("=" * 54)
            print(f"  State1 : 0x{alarm.state1:04X}")
            print(f"  State2 : 0x{alarm.state2:04X}")
            print(f"  State3 : 0x{alarm.state3:04X}")
            print(f"  State4 : 0x{alarm.state4:04X}")
            print(f"  State5 : 0x{alarm.state5:04X}")
            if alarm.alarm_list:
                print(f"  告警项 ({len(alarm.alarm_list)}):")
                for item in alarm.alarm_list:
                    print(f"    ⚠ {item}")
            else:
                print("  ✅ 当前无告警")
            print("=" * 54)


def cmd_read_all(args) -> None:
    with build_client(args) as client:
        mod = BmsModule(client)
        target_slaves = args.slave_id
        if args.scan:
            slaves = mod.scan_batteries()
            print(f"扫描到电池地址: {slaves}")
        else:
            slaves = [target_slaves] if target_slaves else [2]

        for addr in slaves:
            print(f"\n>>> 从机地址 0x{addr:02X} ({addr}) <<<")
            result = mod.read_all(slave_id=addr)
            print(json.dumps(result, ensure_ascii=False, indent=2))


def cmd_scan(args) -> None:
    with build_client(args) as client:
        mod = BmsModule(client)
        start, end = args.range.split("-")
        found = mod.scan_batteries(int(start), int(end))
        if found:
            print(f"✅ 在线电池地址: {found}")
            print(f"   建议主地址: {found[0]}")
        else:
            print("❌ 未发现任何在线电池，请检查：串口、波特率、接线、电源")


def cmd_poll(args) -> None:
    print(f"开始轮询，间隔 {args.interval}s，Ctrl+C 停止...")
    with build_client(args) as client:
        mod = BmsModule(client)
        try:
            while True:
                try:
                    data = mod.get_analog(slave_id=args.slave_id)
                    now = time.strftime("%H:%M:%S")
                    v = f"{data.module_voltage:.2f}V" if data.module_voltage is not None else "---V"
                    i = f"{data.module_current:+.2f}A" if data.module_current is not None else "---A"
                    soc = f"{data.soc:.1f}%" if data.soc is not None else "---%"
                    imb = (
                        f"{data.cell_imbalance_mv:.0f}mV"
                        if data.cell_imbalance_mv is not None
                        else "---mV"
                    )
                    temps = (
                        f"{data.max_temperature:.0f}/{data.min_temperature:.0f}°C"
                        if data.max_temperature is not None
                        else "---°C"
                    )
                    p = f"{data.power_w:+.1f}W" if data.power_w is not None else "---W"
                    print(
                        f"[{now}] {v} {i} {soc} {p} 差{imb} 温{temps}"
                    )
                except Exception as e:
                    print(f"[{time.strftime('%H:%M:%S')}] ❌ {e}")
                time.sleep(args.interval)
        except KeyboardInterrupt:
            print("\n轮询已停止。")


def _read_snapshot(mod: BmsModule, addr: int) -> BatterySnapshot:
    """尝试读取某个从站的 analog + alarm 快照."""
    from pylon_bms.bms_module import BmsAlarmState

    snap = BatterySnapshot(addr=addr)
    t0 = time.perf_counter()
    errors: list[str] = []

    try:
        snap.analog = mod.get_analog(slave_id=addr)
        snap.last_ok_ts = time.time()
    except Exception as e:
        errors.append(f"analog: {str(e)[:40]}")
        snap.analog = None

    # alarm 很多固件（尤其是新批次 US3000）不回 0x44，保底空对象
    try:
        snap.alarm = mod.get_alarm(slave_id=addr)
    except Exception as e:
        snap.alarm = BmsAlarmState()  # 保底空对象，避免 dashboard 崩
        errors.append(f"alarm: {str(e)[:30]}")

    snap.latency_ms = int((time.perf_counter() - t0) * 1000)
    snap.last_error = errors[0] if errors else None
    return snap


def _terminal_clear() -> None:
    """清屏并把光标挪到左上角."""
    sys.stdout.write(_CLEAR + _HOME)
    sys.stdout.flush()


def cmd_watch(args) -> None:
    """实时监控面板主循环."""
    # 扫描范围
    if args.slave_ids:
        addrs = [int(a.strip()) for a in args.slave_ids.split(",")]
    else:
        range_str = args.scan_range
        s, e = range_str.split("-")
        # 如果用户指定了 --slave-id 单独值，优先用它
        if args.slave_id is not None and not args.slave_ids:
            addrs = [args.slave_id]
        else:
            addrs = list(range(int(s), int(e) + 1))

    snapshots: dict[int, BatterySnapshot] = {
        a: BatterySnapshot(addr=a) for a in addrs
    }
    errors_total = 0
    started_at = time.time()
    scan_attempts = 0

    print(f"🔍 正在扫描 {len(addrs)} 个从站地址...")
    with build_client(args) as client:
        mod = BmsModule(client)

        # 先尝试读一次 SN，能回复就算在线
        online_addrs: list[int] = []
        for a in addrs:
            try:
                sn = mod.get_sn(slave_id=a)
                snapshots[a].sn = sn[:16] if sn else None
                online_addrs.append(a)
            except Exception:
                # 有些从站可能不响应 SN 但响应 analog，试一下
                try:
                    mod.get_analog(slave_id=a)
                    online_addrs.append(a)
                except Exception:
                    pass

        if not online_addrs:
            print("❌ 未发现任何在线电池，请检查：")
            print("   · 串口 (--port)")
            print("   · 波特率 (--baudrate，常见 9600 / 115200)")
            print("   · 从站地址范围 (--scan-range 2-15)")
            print("   · RS485 A/B 接线、供电")
            sys.exit(1)

        # 重新构建 snapshots，仅保留在线地址
        snapshots = {a: snapshots.get(a, BatterySnapshot(addr=a)) for a in online_addrs}
        print(f"✅ 发现 {len(online_addrs)} 台在线电池: {online_addrs}")
        print(f"🎯 启动实时监控面板（间隔 {args.interval}s）... Ctrl+C 退出\n")
        time.sleep(1)

        # 主循环
        try:
            while True:
                scan_attempts += 1
                t0 = time.perf_counter()

                # 并发（Python 层面串行但速度快，足够覆盖 1 秒内轮询）
                current_snapshots: list[BatterySnapshot] = []
                for addr in online_addrs:
                    old = snapshots[addr]
                    snap = _read_snapshot(mod, addr)
                    # 保留 SN（只读一次）
                    if old.sn and not snap.sn:
                        snap.sn = old.sn
                    snapshots[addr] = snap
                    current_snapshots.append(snap)
                    if snap.last_error:
                        errors_total += 1

                # 清屏 + 渲染
                _terminal_clear()
                rendered = render_dashboard(
                    snapshots=current_snapshots,
                    port=args.port,
                    baudrate=args.baudrate,
                    interval=args.interval,
                    scan_attempts=scan_attempts,
                    errors_total=errors_total,
                    started_at=started_at,
                )
                sys.stdout.write(rendered + "\n")
                sys.stdout.flush()

                # 控制间隔（减去本轮已耗时）
                elapsed = time.perf_counter() - t0
                sleep_time = max(0, args.interval - elapsed)
                if sleep_time > 0:
                    time.sleep(sleep_time)

        except KeyboardInterrupt:
            sys.stdout.write(_RESET)
            sys.stdout.flush()
            elapsed_total = int(time.time() - started_at)
            online_count = sum(
                1 for s in snapshots.values() if s.last_ok_ts > 0
            )
            print(f"\n\n👋 已停止监控，共运行 {elapsed_total}s，"
                  f"在线 {online_count}/{len(snapshots)} 台，"
                  f"总错误 {errors_total} 次。")


def cmd_raw(args) -> None:
    """发送原始十六进制命令字节（空格/逗号分隔）."""
    parts = args.bytes.replace(",", " ").split()
    raw_bytes = bytes(int(p, 16) for p in parts)
    print(f"目标地址: 0x{args.slave_id:02X}  原始命令: {raw_bytes.hex(' ').upper()}")
    with build_client(args) as client:
        resp = client.send_command(
            cid1=raw_bytes[0] if len(raw_bytes) >= 1 else 0x46,
            cid2=raw_bytes[1] if len(raw_bytes) >= 2 else 0x42,
            info=raw_bytes[2:] if len(raw_bytes) > 2 else b"",
        )
        _print_raw(resp)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="PYLON 派能 BMS 485 协议测试工具"
    )
    parser.add_argument("--port", required=True, help="串口名，如 COM55")
    parser.add_argument("--baudrate", type=int, default=9600,
                        help="波特率 (默认 9600，推荐 115200)")
    parser.add_argument("--timeout", type=float, default=2.0,
                        help="单次响应超时秒数 (默认 2.0)")
    parser.add_argument("--slave-id", type=int, default=1,
                        help="默认从站地址 (默认 1，单组主机)")
    parser.add_argument("--retries", type=int, default=2,
                        help="超时重试次数 (默认 2)")
    parser.add_argument("--raw", action="store_true",
                        help="在响应后额外打印原始帧解析详情")
    parser.add_argument("--json", action="store_true",
                        help="以 JSON 格式输出数据命令")
    parser.add_argument("--dump-info", action="store_true",
                        help="诊断模式：dump INFO 原始字节 + 协议 offset 解释")

    sub = parser.add_subparsers(dest="command", required=True)

    # read-version
    p_ver = sub.add_parser("read-version", help="获取协议版本")
    p_ver.set_defaults(func=cmd_read_version)

    # read-manufacturer
    p_mfg = sub.add_parser("read-manufacturer", help="获取厂商信息")
    p_mfg.set_defaults(func=cmd_read_manufacturer)

    # read-sn
    p_sn = sub.add_parser("read-sn", help="获取序列号")
    p_sn.set_defaults(func=cmd_read_sn)

    # read-firmware
    p_fw = sub.add_parser("read-firmware", help="获取固件版本")
    p_fw.set_defaults(func=cmd_read_firmware)

    # read-analog
    p_ana = sub.add_parser("read-analog", help="获取模拟量数据")
    p_ana.add_argument("--target", default="FF",
                       help="请求的目标电池地址 (HEX，默认 FF=从机自身)")
    p_ana.set_defaults(func=cmd_read_analog)

    # read-alarm
    p_alm = sub.add_parser("read-alarm", help="获取告警状态")
    p_alm.add_argument("--target", default="FF",
                       help="请求的目标电池地址 (HEX)")
    p_alm.set_defaults(func=cmd_read_alarm)

    # read-all
    p_all = sub.add_parser("read-all", help="批量读取所有常用字段")
    p_all.add_argument("--scan", action="store_true",
                       help="先扫描所有在线地址，再逐个读取")
    p_all.set_defaults(func=cmd_read_all)

    # scan
    p_scn = sub.add_parser("scan", help="扫描在线电池地址范围")
    p_scn.add_argument("--range", default="2-15",
                       help="扫描范围 HEX-HEX (默认 2-15)")
    p_scn.set_defaults(func=cmd_scan)

    # poll
    p_pll = sub.add_parser("poll", help="持续轮询模拟量（单行日志）")
    p_pll.add_argument("--interval", type=float, default=2.0,
                        help="轮询间隔秒数 (默认 2.0)")
    p_pll.set_defaults(func=cmd_poll)

    # watch
    p_w = sub.add_parser("watch", help="⭐ 实时监控面板（Dashboard，自动扫描所有电池）")
    p_w.add_argument("--interval", type=float, default=2.0,
                     help="轮询间隔秒数 (默认 2.0)")
    p_w.add_argument("--scan-range", default="2-15",
                     help="扫描范围 起始-结束 (默认 2-15)")
    p_w.add_argument("--slave-ids", default="",
                     help="指定固定从站列表，逗号分隔 (如 '2,3,4')；设置后不再扫描")
    p_w.set_defaults(func=cmd_watch)

    # raw
    p_raw = sub.add_parser("raw", help="发送原始命令 (CID1 CID2 INFO...)")
    p_raw.add_argument("bytes", help="HEX 字节串，空格分隔，如 '46 42 FF'")
    p_raw.set_defaults(func=cmd_raw)

    args = parser.parse_args()
    try:
        args.func(args)
    except PylonRtnError as e:
        print(f"❌ 设备返回错误: {e}", file=sys.stderr)
        sys.exit(2)
    except PylonError as e:
        print(f"❌ 协议错误: {e}", file=sys.stderr)
        sys.exit(1)
    except Exception as e:
        print(f"❌ 异常: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
