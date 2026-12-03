"""BY-E001 TTS 模块命令行测试工具.

用法示例:
    # 自有协议播报（默认）
    python cli.py --port COM3 speak "你好，欢迎使用"

    # 带音量和发音人
    python cli.py --port COM3 speak "测试语音" --volume 8 --speaker 51

    # 继电器控制
    python cli.py --port COM3 relay open
    python cli.py --port COM3 relay close
    python cli.py --port COM3 relay pulse --duration 5
    python cli.py --port COM3 relay read

    # 设置音量
    python cli.py --port COM3 volume 5

    # 设置上电播报
    python cli.py --port COM3 poweron "欢迎光临"

    # 使用 MODBUS 协议
    python cli.py --port COM3 --protocol modbus speak "Modbus 播报测试"
"""

import argparse
import sys
import time

from by_e001_tts import ByE001Module, Speaker


def cmd_speak(args) -> None:
    kwargs = {}
    if args.volume is not None:
        kwargs["volume"] = args.volume
    if args.speed is not None:
        kwargs["speed"] = args.speed
    if args.tone is not None:
        kwargs["tone"] = args.tone
    if args.speaker is not None:
        kwargs["speaker"] = args.speaker
    if args.number_mode is not None:
        kwargs["number_mode"] = args.number_mode

    with ByE001Module(args.port, protocol=args.protocol, slave_addr=args.slave_id) as mod:
        result = mod.speak(args.text, **kwargs)
        print(f"播报结果: {result}")


def cmd_relay(args) -> None:
    with ByE001Module(args.port, protocol=args.protocol, slave_addr=args.slave_id) as mod:
        if args.action == "open":
            print(f"继电器打开: {mod.relay_open()}")
        elif args.action == "close":
            print(f"继电器关闭: {mod.relay_close()}")
        elif args.action == "pulse":
            print(f"继电器点动({args.duration}*100ms): {mod.relay_pulse(args.duration)}")
        elif args.action == "read":
            state = mod.relay_read()
            print(f"继电器状态: {'打开' if state else '关闭'}")


def cmd_volume(args) -> None:
    if args.protocol != "proprietary":
        print("音量设定仅支持自有协议，请使用 --protocol proprietary")
        sys.exit(1)
    with ByE001Module(args.port, protocol=args.protocol) as mod:
        print(f"音量设置结果: {mod.set_volume(args.level)}")


def cmd_poweron(args) -> None:
    if args.protocol != "proprietary":
        print("上电语音设置仅支持自有协议，请使用 --protocol proprietary")
        sys.exit(1)
    with ByE001Module(args.port, protocol=args.protocol) as mod:
        print(f"上电语音设置结果: {mod.set_poweron_voice(args.text)}")


def main() -> None:
    parser = argparse.ArgumentParser(description="BY-E001 TTS 模块 RS485 测试工具")
    parser.add_argument("--port", required=True, help="串口名，如 COM3")
    parser.add_argument(
        "--protocol",
        default="proprietary",
        choices=["proprietary", "modbus"],
        help="通信协议 (默认 proprietary)",
    )
    parser.add_argument("--slave-id", type=int, default=1, help="Modbus 从机地址 (默认 1)")
    parser.add_argument("--timeout", type=float, default=1.0, help="串口超时秒数")

    sub = parser.add_subparsers(dest="command", required=True)

    # speak
    p_speak = sub.add_parser("speak", help="播报文本")
    p_speak.add_argument("text", help="播报文本内容")
    p_speak.add_argument("--volume", type=int, choices=range(0, 11), help="音量 0-10")
    p_speak.add_argument("--speed", type=int, choices=range(0, 11), help="语速 0-10")
    p_speak.add_argument("--tone", type=int, choices=range(0, 11), help="语调 0-10")
    p_speak.add_argument(
        "--speaker",
        type=int,
        choices=[3, 51, 52, 53, 54, 55],
        help="发音人: 3晓玲 51尹小坚 52易小强 53田蓓蓓 54唐老鸭 55小燕子",
    )
    p_speak.add_argument("--number-mode", type=int, choices=[0, 1, 2], help="数字处理策略")
    p_speak.set_defaults(func=cmd_speak)

    # relay
    p_relay = sub.add_parser("relay", help="继电器控制")
    p_relay.add_argument(
        "action",
        choices=["open", "close", "pulse", "read"],
        help="动作: open/close/pulse/read",
    )
    p_relay.add_argument(
        "--duration",
        type=int,
        default=1,
        help="点动延时，单位 100ms (仅 pulse 有效，默认 1)",
    )
    p_relay.set_defaults(func=cmd_relay)

    # volume
    p_vol = sub.add_parser("volume", help="设置全局音量 (仅自有协议)")
    p_vol.add_argument("level", type=int, choices=range(1, 11), help="音量级别 1-10")
    p_vol.set_defaults(func=cmd_volume)

    # poweron
    p_pw = sub.add_parser("poweron", help="设置上电播报内容 (仅自有协议)")
    p_pw.add_argument("text", help="上电播报文本")
    p_pw.set_defaults(func=cmd_poweron)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
