"""UHFReader288 读写器命令行测试工具.

用法示例:
    # 查询固件版本
    python cli.py --port COM3 version

    # 盘存标签
    python cli.py --port COM3 inventory

    # 设置功率
    python cli.py --port COM3 set-power 20

    # 读取指定 EPC 的 USER 存储区
    python cli.py --port COM3 read-tag 300833B2DDD901C0000000001

    # 轮询盘存（监控标签变化）
    python cli.py --port COM3 monitor --interval 1.0
"""

import argparse
import json
import sys
import time
from typing import Optional

from uhf_rfid import UhfClient, UhfError, UhfReader


def get_backend(args):
    """获取后端 (context manager)."""
    backend = getattr(args, "backend", "serial")
    if backend == "dll":
        from uhf_rfid.uhf_dll_backend import UhfDllBackend
        dll_addr = args.address if args.address != 0x00 else 0xFF
        return UhfDllBackend(
            port=args.port,
            baudrate=args.baudrate,
            reader_address=dll_addr,
        )
    else:
        return UhfClient(
            port=args.port,
            baudrate=args.baudrate,
            timeout=args.timeout,
            reader_address=args.address,
            verbose=getattr(args, "verbose", False),
        )


def build_client(args):
    """获取后端实例 (供旧代码兼容)."""
    return get_backend(args)


def cmd_version(args) -> None:
    with get_backend(args) as backend:
        try:
            if args.backend == "dll":
                ver = backend.get_firmware_version()
                info = backend.get_reader_info()
                print("===== UHFReader288 信息 =====")
                print(f"固件版本    : {ver}")
                print(f"读写器型号  : type={info['type']}")
                print(f"输出功率    : {info['power_dbm']} dBm")
                print(f"工作天线    : {info['antenna']}")
            else:
                reader = UhfReader(backend)
                ver = reader.get_firmware_version()
                cfg = reader.get_reader_info()
                print("===== UHFReader288 信息 =====")
                print(f"固件版本    : {ver}")
                print(f"输出功率    : {cfg.output_power} dBm")
                print(f"工作天线    : {cfg.working_antenna}")
                print(f"读写器地址  : 0x{cfg.reader_address:02X}")
        except UhfError as e:
            print(f"[错误] {e}")
            sys.exit(1)


def cmd_inventory(args) -> None:
    with get_backend(args) as backend:
        try:
            if args.backend == "dll":
                tags = backend.inventory(scantime=getattr(args, "scantime", 50))
                print(f"===== 盘存结果 (共 {len(tags)} 张标签) =====")
                for i, t in enumerate(tags, 1):
                    print(f"  [{i:2d}] RSSI={t['rssi']:>3}  EPC: {t['epc']}")
                if not tags:
                    print("未发现任何标签")
            else:
                reader = UhfReader(backend)
                tags = reader.inventory(timeout=args.timeout + 2)
                print(f"===== 盘存结果 (共 {len(tags)} 张标签) =====")
                if not tags:
                    print("未发现任何标签")
                    return
                for i, t in enumerate(tags, 1):
                    print(f"  [{i}] EPC: {t.epc}  RSSI: {t.rssi} dBm  天线: {t.antenna}")
        except UhfError as e:
            print(f"[错误] {e}")
            sys.exit(1)


def cmd_set_power(args) -> None:
    with get_backend(args) as backend:
        try:
            if args.backend == "dll":
                backend.set_output_power(args.dbm)
            else:
                UhfReader(backend).set_output_power(args.dbm)
            print(f"输出功率已设置为 {args.dbm} dBm")
        except UhfError as e:
            print(f"[错误] {e}")
            sys.exit(1)


def cmd_get_power(args) -> None:
    with get_backend(args) as backend:
        try:
            if args.backend == "dll":
                p = backend.get_output_power()
            else:
                p = UhfReader(backend).get_output_power()
            print(f"当前输出功率: {p} dBm")
        except UhfError as e:
            print(f"[错误] {e}")
            sys.exit(1)


def cmd_reset(args) -> None:
    with get_backend(args) as backend:
        try:
            if args.backend == "dll":
                backend.reset()
            else:
                UhfReader(backend).reset()
            print("复位指令已发送")
        except UhfError as e:
            print(f"[错误] {e}")
            sys.exit(1)


def cmd_read_tag(args) -> None:
    with build_client(args) as client:
        reader = UhfReader(client)
        try:
            bank_names = {0: "RESERVED", 1: "EPC", 2: "TID", 3: "USER"}
            data = reader.read_tag(
                epc=args.epc,
                bank=args.bank,
                start_word=args.start_word,
                num_words=args.num_words,
            )
            print(f"===== 读取标签 EPC: {args.epc} =====")
            print(f"存储区    : {bank_names.get(args.bank, args.bank)} (0x{args.bank:02X})")
            print(f"起始字    : {args.start_word}")
            print(f"字数      : {args.num_words}")
            print(f"原始数据  : {data.hex(' ').upper()}")
        except UhfError as e:
            print(f"[错误] {e}")
            sys.exit(1)
        except ValueError as e:
            print(f"[参数错误] {e}")
            sys.exit(1)


def cmd_write_tag(args) -> None:
    with build_client(args) as client:
        reader = UhfReader(client)
        try:
            write_data = bytes.fromhex(args.data)
            reader.write_tag(
                epc=args.epc,
                bank=args.bank,
                start_word=args.start_word,
                write_data=write_data,
            )
            print(f"写入成功")
            print(f"EPC       : {args.epc}")
            print(f"存储区    : {args.bank}")
            print(f"起始字    : {args.start_word}")
            print(f"写入数据  : {args.data.upper()}")
        except UhfError as e:
            print(f"[错误] {e}")
            sys.exit(1)
        except ValueError as e:
            print(f"[参数错误] {e}")
            sys.exit(1)


def cmd_kill_tag(args) -> None:
    print("⚠️  警告：灭活标签是不可逆操作！")
    confirm = input(f"确认灭活 EPC={args.epc}? (yes/no): ")
    if confirm.lower() != "yes":
        print("已取消")
        return
    with build_client(args) as client:
        reader = UhfReader(client)
        try:
            reader.kill_tag(args.epc)
            print(f"标签 {args.epc} 已灭活")
        except UhfError as e:
            print(f"[错误] {e}")
            sys.exit(1)


def cmd_monitor(args) -> None:
    print(f"开始持续盘存监控，间隔 {args.interval}s，Ctrl+C 停止...")
    with build_client(args) as client:
        reader = UhfReader(client)
        try:
            while True:
                try:
                    tags = reader.inventory(timeout=args.timeout + 1)
                    now = time.strftime("%H:%M:%S")
                    if tags:
                        print(f"[{now}] 发现 {len(tags)} 张标签:")
                        for t in tags:
                            print(f"  {t.epc}  RSSI={t.rssi}dBm")
                    else:
                        print(f"[{now}] 无标签")
                except UhfError as e:
                    print(f"[{time.strftime('%H:%M:%S')}] [错误] {e}")
                time.sleep(args.interval)
        except KeyboardInterrupt:
            print("\n监控已停止。")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="UHFReader288 UHF RFID 读写器测试工具",
    )
    parser.add_argument("--port", required=True, help="串口名，如 COM3")
    parser.add_argument("--baudrate", type=int, default=57600, help="波特率 (默认 57600)")
    parser.add_argument("--timeout", type=float, default=1.0, help="单次超时秒数 (默认 1.0)")
    parser.add_argument("--address", type=lambda x: int(x, 0), default=0x00, help="读写器地址 (默认 0x00, 支持 0x 前缀)")
    parser.add_argument("--verbose", "-v", action="store_true", help="打印原始帧 hex dump，联调时用")
    parser.add_argument("--backend", choices=["serial", "dll"], default="dll",
                        help="通信后端: serial=裸串口协议实现, dll=厂家 UHFReader288.dll (默认 dll)")

    sub = parser.add_subparsers(dest="command", required=True)

    # version
    sub.add_parser("version", help="查询读写器信息") \
        .set_defaults(func=cmd_version)

    # inventory
    p_inv = sub.add_parser("inventory", help="盘存标签")
    p_inv.add_argument("--json", action="store_true", help="以 JSON 输出")
    p_inv.add_argument("--scantime", type=int, default=50,
                       help="询查时间 = scantime × 100ms (3~255, 默认 50 → 5秒)")
    p_inv.set_defaults(func=cmd_inventory)

    # set-power
    p_pwr = sub.add_parser("set-power", help="设置输出功率")
    p_pwr.add_argument("dbm", type=int, help="功率值 (0~33 dBm)")
    p_pwr.set_defaults(func=cmd_set_power)

    # get-power
    sub.add_parser("get-power", help="读取当前输出功率") \
        .set_defaults(func=cmd_get_power)

    # reset
    sub.add_parser("reset", help="复位读写器") \
        .set_defaults(func=cmd_reset)

    # read-tag
    p_read = sub.add_parser("read-tag", help="读取标签存储区")
    p_read.add_argument("epc", help="目标 EPC (十六进制)")
    p_read.add_argument("--bank", type=int, default=1,
                        help="存储区 (0=RESERVED, 1=EPC, 2=TID, 3=USER)")
    p_read.add_argument("--start-word", type=int, default=2, help="起始字地址")
    p_read.add_argument("--num-words", type=int, default=2, help="读取字数")
    p_read.set_defaults(func=cmd_read_tag)

    # write-tag
    p_write = sub.add_parser("write-tag", help="写入标签存储区")
    p_write.add_argument("epc", help="目标 EPC (十六进制)")
    p_write.add_argument("data", help="写入数据 (十六进制, 偶数长度)")
    p_write.add_argument("--bank", type=int, default=1, help="存储区")
    p_write.add_argument("--start-word", type=int, default=2, help="起始字地址")
    p_write.set_defaults(func=cmd_write_tag)

    # kill-tag
    p_kill = sub.add_parser("kill-tag", help="灭活标签 (⚠️ 不可逆)")
    p_kill.add_argument("epc", help="目标 EPC (十六进制)")
    p_kill.set_defaults(func=cmd_kill_tag)

    # monitor
    p_mon = sub.add_parser("monitor", help="持续盘存监控")
    p_mon.add_argument("--interval", type=float, default=1.0, help="轮询间隔秒数")
    p_mon.set_defaults(func=cmd_monitor)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
