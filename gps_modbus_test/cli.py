"""ZL-GPS-012 模块命令行测试工具.

用法示例:
    # 读取全部定位数据
    python cli.py --port COM3 read-all

    # 读取单个字段
    python cli.py --port COM3 read lat
    python cli.py --port COM3 read lon
    python cli.py --port COM3 read alt
    python cli.py --port COM3 read speed
    python cli.py --port COM3 read satellites

    # 读取配置
    python cli.py --port COM3 config

    # 修改波特率（需谨慎，修改后串口需用新波特率重连）
    python cli.py --port COM3 set-baud 115200 --save

    # 修改从机地址
    python cli.py --port COM3 set-addr 2 --save

    # 持续轮询
    python cli.py --port COM3 poll --interval 1.0
"""

import argparse
import json
import sys
import time
from typing import Optional

from gps_modbus import GpsModule, ModbusRtuClient
from gps_modbus.gps_module import BAUDRATE_MAP


def build_client(args) -> ModbusRtuClient:
    return ModbusRtuClient(
        port=args.port,
        baudrate=args.baudrate,
        bytesize=args.bytesize,
        parity=args.parity,
        stopbits=args.stopbits,
        timeout=args.timeout,
        slave_id=args.slave_id,
    )


def cmd_read_all(args) -> None:
    with build_client(args) as client:
        mod = GpsModule(client)
        data = mod.read_all()
        if args.json:
            print(json.dumps(data.to_dict(), ensure_ascii=False, indent=2, default=str))
        else:
            print("===== ZL-GPS-012 定位数据 =====")
            print(f"纬度 (Float)  : {data.latitude}°")
            print(f"经度 (Float)  : {data.longitude}°")
            print(f"纬度 (Double) : {data.latitude_double}°")
            print(f"经度 (Double) : {data.longitude_double}°")
            print(f"海拔高度      : {data.altitude} m")
            print(f"速度          : {data.speed_knots} 节 = "
                  f"{data.speed_kmh:.2f} km/h = {data.speed_ms:.2f} m/s")
            print(f"定位状态      : {data.fix} (0=无定位, 1=定位)")
            print(f"定位模式      : {data.position_mode_text}")
            print(f"可视卫星数    : {data.sv}")
            print(f"使用卫星数    : {data.su}")
            print(f"航向角        : {data.heading}°")
            print(f"UTC 时间戳    : {data.utc_timestamp}")
            print(f"本地时间戳    : {data.local_timestamp}")
            if data.utc_datetime:
                print(f"UTC 时间      : {data.utc_datetime.isoformat()}")
                print(f"北京时间      : {data.beijing_datetime.isoformat()}")
            print(f"采集时间      : {time.ctime(data.read_time)}")


_READ_FIELDS = {
    "lat": ("纬度", lambda m: m.get_latitude(), "°"),
    "lon": ("经度", lambda m: m.get_longitude(), "°"),
    "alt": ("海拔高度", lambda m: m.get_altitude(), "m"),
    "speed": ("速度", lambda m: m.get_speed(), "节"),
    "fix": ("定位状态", lambda m: m.get_fix(), ""),
    "sv": ("可视卫星数", lambda m: m.get_visible_satellites(), ""),
    "su": ("使用卫星数", lambda m: m.get_used_satellites(), ""),
    "mode": ("定位模式", lambda m: m.get_position_mode(), ""),
    "heading": ("航向角", lambda m: m.get_heading(), "°"),
    "utc_ts": ("UTC时间戳", lambda m: m.get_utc_timestamp(), ""),
    "local_ts": ("本地时间戳", lambda m: m.get_local_timestamp(), ""),
    "lat_d": ("纬度(Double)", lambda m: m.get_latitude_double(), "°"),
    "lon_d": ("经度(Double)", lambda m: m.get_longitude_double(), "°"),
    "hour": ("时", lambda m: m.get_hour(), ""),
    "minute": ("分", lambda m: m.get_minute(), ""),
    "second": ("秒", lambda m: m.get_second(), ""),
    "day": ("日", lambda m: m.get_day(), ""),
    "month": ("月", lambda m: m.get_month(), ""),
    "year": ("年", lambda m: m.get_year(), ""),
}


def cmd_read(args) -> None:
    field = args.field
    if field == "satellites":
        with build_client(args) as client:
            mod = GpsModule(client)
            sv = mod.get_visible_satellites()
            su = mod.get_used_satellites()
            fix = mod.get_fix()
            mode = mod.get_position_mode()
            print(f"定位状态: {fix}, 定位模式: {mode}, "
                  f"可视卫星: {sv}, 使用卫星: {su}")
        return
    if field not in _READ_FIELDS:
        print(f"未知字段: {field}，可选: {', '.join(_READ_FIELDS)}, satellites")
        sys.exit(1)
    name, getter, unit = _READ_FIELDS[field]
    with build_client(args) as client:
        mod = GpsModule(client)
        value = getter(mod)
        print(f"{name}: {value}{unit}")


def cmd_config(args) -> None:
    with build_client(args) as client:
        mod = GpsModule(client)
        cfg = mod.get_serial_config()
        addr = mod.get_device_address()
        print(f"设备从机地址 : {addr}")
        print(f"串口配置     : {cfg}")
        print(f"  波特率     : {cfg.baudrate}")
        print(f"  数据位     : {cfg.bytesize}")
        print(f"  校验位     : {cfg.parity}")
        print(f"  停止位     : {cfg.stopbits}")


def cmd_set_baud(args) -> None:
    baud = args.baud
    valid = set(BAUDRATE_MAP.values())
    if baud not in valid:
        print(f"不支持的波特率: {baud}，可选: {sorted(valid)}")
        sys.exit(1)
    with build_client(args) as client:
        mod = GpsModule(client)
        mod.set_baudrate(baud)
        if args.save:
            mod.save_params()
            print(f"波特率已设置为 {baud} 并保存。请用新波特率重连串口。")
        else:
            print(f"波特率已设置为 {baud}（未保存，掉电失效）。")


def cmd_set_addr(args) -> None:
    addr = args.addr
    if not 0 <= addr <= 254:
        print("从机地址范围 0-254")
        sys.exit(1)
    with build_client(args) as client:
        mod = GpsModule(client)
        mod.set_device_address(addr)
        if args.save:
            mod.save_params()
            print(f"从机地址已设置为 {addr} 并保存。")
        else:
            print(f"从机地址已设置为 {addr}（未保存，掉电失效）。")


def cmd_poll(args) -> None:
    print(f"开始轮询，间隔 {args.interval}s，Ctrl+C 停止...")
    with build_client(args) as client:
        mod = GpsModule(client)
        try:
            while True:
                try:
                    data = mod.read_all()
                    ts = data.beijing_datetime or data.utc_datetime
                    ts_str = ts.strftime("%Y-%m-%d %H:%M:%S") if ts else "N/A"
                    print(
                        f"[{ts_str}] "
                        f"定位:{data.position_mode_text} "
                        f"纬:{data.latitude:.6f} 经:{data.longitude:.6f} "
                        f"高:{data.altitude:.1f}m "
                        f"速:{data.speed_kmh:.2f}km/h "
                        f"卫星:{data.sv}/{data.su}"
                    )
                except Exception as e:
                    print(f"[错误] {e}")
                time.sleep(args.interval)
        except KeyboardInterrupt:
            print("\n轮询已停止。")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="ZL-GPS-012 GPS/北斗定位模块 Modbus-RTU 测试工具"
    )
    parser.add_argument("--port", required=True, help="串口名，如 COM3 或 /dev/ttyUSB0")
    parser.add_argument("--baudrate", type=int, default=9600, help="波特率 (默认 9600)")
    parser.add_argument("--bytesize", type=int, default=8, help="数据位 (默认 8)")
    parser.add_argument("--parity", default="N", choices=["N", "E", "O"], help="校验位 (默认 N)")
    parser.add_argument("--stopbits", type=int, default=1, help="停止位 (默认 1)")
    parser.add_argument("--timeout", type=float, default=1.0, help="超时秒数 (默认 1.0)")
    parser.add_argument("--slave-id", type=int, default=1, help="从机地址 (默认 1)")

    sub = parser.add_subparsers(dest="command", required=True)

    # read-all
    p_all = sub.add_parser("read-all", help="读取全部定位数据")
    p_all.add_argument("--json", action="store_true", help="以 JSON 格式输出")
    p_all.set_defaults(func=cmd_read_all)

    # read
    p_read = sub.add_parser("read", help="读取单个字段")
    p_read.add_argument(
        "field",
        help="字段名: lat, lon, alt, speed, fix, sv, su, mode, heading, "
             "utc_ts, local_ts, lat_d, lon_d, hour, minute, second, "
             "day, month, year, satellites",
    )
    p_read.set_defaults(func=cmd_read)

    # config
    p_cfg = sub.add_parser("config", help="读取串口配置与从机地址")
    p_cfg.set_defaults(func=cmd_config)

    # set-baud
    p_baud = sub.add_parser("set-baud", help="设置波特率")
    p_baud.add_argument("baud", type=int, help="波特率")
    p_baud.add_argument("--save", action="store_true", help="保存参数到模块")
    p_baud.set_defaults(func=cmd_set_baud)

    # set-addr
    p_addr = sub.add_parser("set-addr", help="设置从机地址")
    p_addr.add_argument("addr", type=int, help="从机地址 (0-254)")
    p_addr.add_argument("--save", action="store_true", help="保存参数到模块")
    p_addr.set_defaults(func=cmd_set_addr)

    # poll
    p_poll = sub.add_parser("poll", help="持续轮询定位数据")
    p_poll.add_argument("--interval", type=float, default=1.0, help="轮询间隔秒数 (默认 1.0)")
    p_poll.set_defaults(func=cmd_poll)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
