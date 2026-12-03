"""制冰机 Modbus 协议命令行测试工具.

用法示例:
    # 读取全部状态
    python cli.py --port COM3 status

    # 读取单个寄存器
    python cli.py --port COM3 read 10

    # 开机/关机
    python cli.py --port COM3 power on
    python cli.py --port COM3 power off

    # 出冰电磁阀控制
    python cli.py --port COM3 valve open
    python cli.py --port COM3 valve close

    # 按时间出冰（2秒 = 0x0014 = 20）
    python cli.py --port COM3 dispense-time 20

    # 按重量出冰（100g）
    python cli.py --port COM3 dispense-weight 100

    # 故障复位
    python cli.py --port COM3 reset

    # 持续轮询状态
    python cli.py --port COM3 poll --interval 1.0
"""

import argparse
import json
import sys
import time

from ice_maker_protocol import IceMaker, ModbusRtuClient, REGISTER_MAP


def build_client(args) -> ModbusRtuClient:
    return ModbusRtuClient(
        port=args.port,
        baudrate=args.baudrate,
        timeout=args.timeout,
        slave_id=args.slave_id,
        frame_interval=0.1,
    )


def cmd_status(args) -> None:
    with build_client(args) as client:
        maker = IceMaker(client)
        s = maker.read_status()
        if args.json:
            print(json.dumps(s.to_dict(), ensure_ascii=False, indent=2))
            return
        print("===== 制冰机状态 =====")
        print(f"开关机        : {'开机' if s.is_on else '关机'}")
        print(f"高水位状态    : {'高于高水位' if s.high_water else '低于高水位'}")
        print(f"低水位状态    : {'高于低水位' if s.low_water else '低于低水位'}")
        print(f"冰满          : {'冰满' if s.ice_full else '冰未满'}")
        print(f"压缩机状态    : {'运行' if s.compressor else '停止'}")
        print(f"电机状态      : {'运行' if s.motor else '停止'}")
        print(f"出冰电磁阀    : {'打开' if s.ice_valve else '关闭'}")
        print(f"进水状态      : {'打开' if s.water_inlet else '关闭'}")
        print(f"主水泵1       : {'打开' if s.water_pump1 else '关闭'}")
        print(f"出水水泵3     : {'打开' if s.water_pump3 else '关闭'}")
        print(f"冰满开关异常  : {'异常' if s.ice_full_switch_fault else '正常'}")
        print(f"出冰完成状态  : {s.dispense_status} "
              f"({'无状态' if s.dispense_status == 0 else '出冰成功' if s.dispense_status == 1 else '出冰超时异常'})")
        if s.faults_text:
            print(f"故障列表      : {', '.join(s.faults_text)}")
        else:
            print("故障列表      : 无")


def cmd_read(args) -> None:
    addr = args.address
    info = REGISTER_MAP.get(addr)
    if info is None:
        print(f"未知寄存器地址: {addr}")
        sys.exit(1)
    with build_client(args) as client:
        maker = IceMaker(client)
        value = maker.read_register(addr)
        print(f"寄存器 {addr} ({info['name']}): {value}")
        print(f"  说明: {info['desc']}")


def cmd_power(args) -> None:
    with build_client(args) as client:
        maker = IceMaker(client)
        if args.action == "on":
            maker.power_on()
            print("已发送开机指令")
        else:
            maker.power_off()
            print("已发送关机指令")


def cmd_valve(args) -> None:
    with build_client(args) as client:
        maker = IceMaker(client)
        if args.action == "open":
            maker.open_ice_valve()
            print("已打开出冰电磁阀")
        else:
            maker.close_ice_valve()
            print("已关闭出冰电磁阀")


def cmd_dispense_time(args) -> None:
    with build_client(args) as client:
        maker = IceMaker(client)
        maker.dispense_by_time(args.units)
        print(f"已设置时间出冰: {args.units} (0.1秒单位, {args.units * 0.1:.1f}秒)")


def cmd_dispense_weight(args) -> None:
    with build_client(args) as client:
        maker = IceMaker(client)
        maker.dispense_by_weight(args.grams)
        print(f"已设置重量出冰: {args.grams}g")


def cmd_reset(args) -> None:
    with build_client(args) as client:
        maker = IceMaker(client)
        maker.reset_fault()
        print("已执行故障复位")


def cmd_poll(args) -> None:
    print(f"开始轮询，间隔 {args.interval}s，Ctrl+C 停止...")
    with build_client(args) as client:
        maker = IceMaker(client)
        try:
            while True:
                try:
                    s = maker.read_status()
                    ts = time.strftime("%H:%M:%S")
                    faults = ",".join(s.faults_text) if s.faults_text else "无"
                    print(
                        f"[{ts}] 电源={'ON' if s.is_on else 'OFF'} "
                        f"冰满={'是' if s.ice_full else '否'} "
                        f"压缩机={'运行' if s.compressor else '停'} "
                        f"电机={'运行' if s.motor else '停'} "
                        f"出冰阀={'开' if s.ice_valve else '关'} "
                        f"出冰状态={s.dispense_status} "
                        f"故障={faults}"
                    )
                except Exception as e:
                    print(f"[错误] {e}")
                time.sleep(args.interval)
        except KeyboardInterrupt:
            print("\n轮询已停止")


def main() -> None:
    parser = argparse.ArgumentParser(description="制冰机 Modbus 协议测试工具")
    parser.add_argument("--port", required=True, help="串口名，如 COM3")
    parser.add_argument("--baudrate", type=int, default=19200, help="波特率 (默认 19200)")
    parser.add_argument("--timeout", type=float, default=1.0, help="超时秒数 (默认 1.0)")
    parser.add_argument("--slave-id", type=int, default=1, help="从机地址 (默认 1)")

    sub = parser.add_subparsers(dest="command", required=True)

    p_status = sub.add_parser("status", help="读取全部状态")
    p_status.add_argument("--json", action="store_true", help="JSON 输出")
    p_status.set_defaults(func=cmd_status)

    p_read = sub.add_parser("read", help="读取单个寄存器")
    p_read.add_argument("address", type=int, help="寄存器地址 (1-18)")
    p_read.set_defaults(func=cmd_read)

    p_power = sub.add_parser("power", help="开关机")
    p_power.add_argument("action", choices=["on", "off"], help="on=开机, off=关机")
    p_power.set_defaults(func=cmd_power)

    p_valve = sub.add_parser("valve", help="出冰电磁阀控制")
    p_valve.add_argument("action", choices=["open", "close"], help="open=打开, close=关闭")
    p_valve.set_defaults(func=cmd_valve)

    p_dt = sub.add_parser("dispense-time", help="按时间出冰")
    p_dt.add_argument("units", type=int, help="出冰时间，0.1秒单位 (0=无限)")
    p_dt.set_defaults(func=cmd_dispense_time)

    p_dw = sub.add_parser("dispense-weight", help="按重量出冰")
    p_dw.add_argument("grams", type=int, help="出冰重量 (克，不低于20)")
    p_dw.set_defaults(func=cmd_dispense_weight)

    sub.add_parser("reset", help="故障复位").set_defaults(func=cmd_reset)

    p_poll = sub.add_parser("poll", help="持续轮询状态")
    p_poll.add_argument("--interval", type=float, default=1.0, help="轮询间隔秒数")
    p_poll.set_defaults(func=cmd_poll)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
