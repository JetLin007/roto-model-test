"""示例：完整业务流程 —— 查询状态 -> 查询饮品 -> 制作饮品 -> 监听结果.

运行前修改 PORT 为实际串口号。
"""

import time

from coffee_protocol import CoffeeMachineClient, MachineStatus, Product, build_order_id

PORT = "COM3"


def main():
    with CoffeeMachineClient(PORT, baudrate=115200, timeout=2.0) as client:
        # 1. 启动心跳
        client.start_heartbeat()
        print("心跳已启动")

        # 2. 查询机器状态
        status = client.query_machine_status()
        if status:
            print(f"机器状态: {status.status_text}, 故障: {status.faults_text}")
            if status.status != MachineStatus.STANDBY:
                print("警告：机器非待机状态，制作可能失败")

        # 3. 查询饮品列表
        products = client.query_product_list()
        if products:
            print(f"饮品数量: {len(products)}")
            for p in products[:3]:
                print(f"  {p.product_id}: {p.recipe_name} ({p.price}元)")

        # 4. 制作饮品（意式浓缩，咖啡浓度110%）
        product = Product(
            product_id="103",
            recipe_name="意式浓缩",
            options={"170": "110"},
        )
        order_id = build_order_id()
        client.make_beverage(product, order_id=order_id)
        print(f"已发送制作指令，订单号: {order_id}")

        # 5. 监听接单与制作结果
        print("等待接单和制作结果...")
        for _ in range(60):
            data = client.poll_events(timeout=1.0)
            if data:
                cmd = data.get("cmd")
                if cmd == "acceptOrder":
                    d = data["data"]
                    print(f"接单: {'接收' if d.get('accept') else '拒绝'}")
                elif cmd == "makeResult":
                    d = data["data"]
                    print(f"制作结果: {d.get('result')}, 状态: {d.get('status')}")
                    if d.get("result") in (0, 1):
                        print("制作流程结束")
                        break


if __name__ == "__main__":
    main()
