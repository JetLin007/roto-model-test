"""示例：制冰机完整操作流程.

运行前修改 PORT 为实际串口号。
"""

import time

from ice_maker_protocol import IceMaker, ModbusRtuClient

PORT = "COM3"


def main():
    with ModbusRtuClient(PORT, baudrate=19200, timeout=1.0, slave_id=1) as client:
        maker = IceMaker(client)

        # 1. 读取状态
        status = maker.read_status()
        print(f"电源: {'开机' if status.is_on else '关机'}")
        print(f"冰满: {'是' if status.ice_full else '否'}")
        print(f"故障: {status.faults_text if status.faults_text else '无'}")

        # 2. 如果有故障，先复位
        if status.has_fault:
            print("检测到故障，执行复位...")
            maker.reset_fault()
            time.sleep(1)

        # 3. 开机
        if not status.is_on:
            print("开机...")
            maker.power_on()
            time.sleep(2)

        # 4. 按时间出冰 2 秒 (0x0014 = 20)
        print("按时间出冰 2 秒...")
        maker.dispense_by_time(20)
        time.sleep(3)

        # 5. 检查出冰状态
        disp = maker.get_dispense_status()
        print(f"出冰状态: {disp} ({'成功' if disp == 1 else '超时异常' if disp == 2 else '无状态'})")

        # 6. 按重量出冰 100g
        print("按重量出冰 100g...")
        maker.dispense_by_weight(100)
        time.sleep(5)

        # 7. 关机
        print("关机...")
        maker.power_off()


if __name__ == "__main__":
    main()
