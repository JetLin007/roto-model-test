"""咖啡机通信协议命令行测试工具.

用法示例:
    # 查询机器状态
    python cli.py --port COM3 status

    # 查询饮品列表
    python cli.py --port COM3 products

    # 查询料盒列表
    python cli.py --port COM3 canisters

    # 制作意式浓缩 (productId=103)
    python cli.py --port COM3 make --product-id 103 --recipe "意式浓缩"

    # 制作带口味调节（咖啡110%浓度，水120%）
    python cli.py --port COM3 make --product-id 103 --recipe "意式浓缩" --option 170=110 --option 0=120

    # 查询订单结果
    python cli.py --port COM3 query-order 202504292118050000054824

    # 持续监听事件（接单、制作结果等）
    python cli.py --port COM3 listen
"""

import argparse
import json
import sys
import time

from coffee_protocol import CoffeeMachineClient, MachineStatus, Product, build_order_id
from coffee_protocol.coffee_client import FAULTS


def cmd_status(args) -> None:
    with CoffeeMachineClient(args.port, baudrate=args.baudrate, timeout=args.timeout) as client:
        info = client.query_machine_status()
        if info is None:
            print("未收到机器状态响应")
            return
        print(f"机器号: {info.machine_num}")
        print(f"状态: {info.status} ({info.status_text})")
        if info.faults:
            print(f"故障: {info.faults} -> {info.faults_text}")
        else:
            print("故障: 无")


def cmd_products(args) -> None:
    with CoffeeMachineClient(args.port, baudrate=args.baudrate, timeout=args.timeout) as client:
        products = client.query_product_list()
        if products is None:
            print("未收到饮品列表响应")
            return
        print(f"共 {len(products)} 个饮品:")
        for p in products:
            print(
                f"  ID={p.product_id}  配方={p.recipe_name}  "
                f"价格={p.price}  可见={p.visible}  料盒={p.canister_ids}"
            )


def cmd_canisters(args) -> None:
    with CoffeeMachineClient(args.port, baudrate=args.baudrate, timeout=args.timeout) as client:
        canisters = client.query_canister_list()
        if canisters is None:
            print("未收到料盒列表响应")
            return
        print(f"共 {len(canisters)} 个料盒:")
        for c in canisters:
            print(f"  ID={c.canister_id}  名称={c.canister_name}")


def cmd_make(args) -> None:
    options = {}
    if args.option:
        for opt in args.option:
            if "=" in opt:
                k, v = opt.split("=", 1)
                options[k] = v
    product = Product(
        product_id=args.product_id,
        recipe_name=args.recipe,
        options=options,
    )
    with CoffeeMachineClient(args.port, baudrate=args.baudrate, timeout=args.timeout) as client:
        order_id = build_order_id()
        payload = client.make_beverage(product, order_id=order_id)
        print(f"已发送制作指令，订单号: {order_id}")
        if args.json:
            print(json.dumps(payload, ensure_ascii=False, indent=2))
        # 等待接单响应
        print("等待接单响应...")
        for _ in range(10):
            data = client.poll_events(timeout=0.5)
            if data and data.get("cmd") == "acceptOrder":
                d = data["data"]
                accept = d.get("accept")
                print(f"接单结果: {'接收' if accept else '拒绝'}")
                print(f"订单号: {d.get('orderId')}")
                print(f"机器状态: {d.get('status')}")
                if d.get("faults"):
                    print(f"故障: {d['faults']}")
                return
        print("未收到接单响应（可能已被制作）")


def cmd_query_order(args) -> None:
    with CoffeeMachineClient(args.port, baudrate=args.baudrate, timeout=args.timeout) as client:
        result = client.query_order(args.order_id)
        if result is None:
            print("未收到订单结果响应")
            return
        print(f"订单号: {result.get('orderId')}")
        print(f"结果: {result.get('result')}")


def cmd_listen(args) -> None:
    print(f"开始监听事件（Ctrl+C 停止），串口: {args.port}")
    with CoffeeMachineClient(args.port, baudrate=args.baudrate, timeout=args.timeout) as client:
        client.start_heartbeat()
        try:
            while True:
                data = client.poll_events(timeout=1.0)
                if data:
                    ts = time.strftime("%H:%M:%S")
                    print(f"[{ts}] {json.dumps(data, ensure_ascii=False)}")
        except KeyboardInterrupt:
            print("\n监听已停止")


def cmd_debug(args) -> None:
    """调试模式：发送一帧并显示原始收发字节."""
    import serial as _serial
    from coffee_protocol.frame import encode_frame, MessageType, find_frame_in_buffer, decode_frame

    payload = {"cmd": args.cmd}
    frame = encode_frame(MessageType.NORMAL, payload)
    print(f"发送指令: {json.dumps(payload, ensure_ascii=False)}")
    print(f"发送帧  : {frame.hex(' ').upper()}")
    print(f"帧长度  : {len(frame)} 字节")
    print()

    with _serial.Serial(
        port=args.port,
        baudrate=args.baudrate,
        bytesize=8,
        parity="N",
        stopbits=1,
        timeout=args.timeout,
    ) as ser:
        ser.dtr = False
        ser.rts = False
        ser.reset_input_buffer()
        ser.write(frame)
        ser.flush()
        print("等待响应...")

        raw = b""
        deadline = time.time() + args.timeout
        while time.time() < deadline:
            chunk = ser.read(ser.in_waiting or 1)
            if chunk:
                raw += chunk
                # 尝试解析帧
                frame_bytes, _ = find_frame_in_buffer(raw)
                if frame_bytes:
                    break
            time.sleep(0.02)

    if raw:
        print(f"收到字节: {raw.hex(' ').upper()}")
        try:
            text = raw.decode("utf-8", errors="replace")
            print(f"文本形式: {text}")
        except Exception:
            pass
        # 尝试解析协议帧
        fb, _ = find_frame_in_buffer(raw)
        if fb:
            try:
                parsed = decode_frame(fb)
                print(f"解析帧  : type=0x{int(parsed.msg_type):02X}, payload={parsed.payload_json}")
            except Exception as e:
                print(f"帧解析失败: {e}")
        else:
            print("未找到完整协议帧")
    else:
        print("未收到任何响应数据")


def main() -> None:
    parser = argparse.ArgumentParser(description="咖啡机饮品制作通信协议测试工具")
    parser.add_argument("--port", required=True, help="串口名，如 COM3")
    parser.add_argument("--baudrate", type=int, default=115200, help="波特率 (默认 115200)")
    parser.add_argument("--timeout", type=float, default=2.0, help="超时秒数 (默认 2.0)")

    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("status", help="查询机器状态").set_defaults(func=cmd_status)
    sub.add_parser("products", help="查询饮品列表").set_defaults(func=cmd_products)
    sub.add_parser("canisters", help="查询料盒列表").set_defaults(func=cmd_canisters)

    p_make = sub.add_parser("make", help="制作饮品")
    p_make.add_argument("--product-id", required=True, help="饮品 ID")
    p_make.add_argument("--recipe", required=True, help="饮品配方名称")
    p_make.add_argument(
        "--option",
        action="append",
        help="口味调节，格式 canisterId=percent，可多次使用，如 170=110",
    )
    p_make.add_argument("--json", action="store_true", help="打印发送的 JSON")
    p_make.set_defaults(func=cmd_make)

    p_qo = sub.add_parser("query-order", help="查询订单结果")
    p_qo.add_argument("order_id", help="订单号")
    p_qo.set_defaults(func=cmd_query_order)

    sub.add_parser("listen", help="持续监听事件（含心跳）").set_defaults(func=cmd_listen)

    p_debug = sub.add_parser("debug", help="调试模式：发送一帧并显示原始字节")
    p_debug.add_argument("--cmd", default="machineStatus", help="发送的 cmd 字段 (默认 machineStatus)")
    p_debug.set_defaults(func=cmd_debug)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
