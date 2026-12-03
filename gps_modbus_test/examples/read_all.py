"""示例：读取 ZL-GPS-012 模块的全部定位数据并打印.

运行前请修改 PORT 为实际串口号，并确保模块已通过 RS485 连接。
"""

from gps_modbus import GpsModule, ModbusRtuClient

PORT = "COM3"  # Windows 示例；Linux 下如 "/dev/ttyUSB0"


def main():
    with ModbusRtuClient(PORT, baudrate=9600, timeout=1.0, slave_id=1) as client:
        mod = GpsModule(client)

        # 读取配置
        cfg = mod.get_serial_config()
        print(f"串口配置: {cfg}")
        print(f"从机地址: {mod.get_device_address()}")

        # 读取全部定位数据
        data = mod.read_all()
        print("\n===== 定位数据 =====")
        print(f"纬度: {data.latitude}°")
        print(f"经度: {data.longitude}°")
        print(f"海拔: {data.altitude} m")
        print(f"速度: {data.speed_kmh:.2f} km/h")
        print(f"定位: {data.position_mode_text}")
        print(f"卫星: {data.sv} 可视 / {data.su} 使用")
        if data.beijing_datetime:
            print(f"北京时间: {data.beijing_datetime.isoformat()}")


if __name__ == "__main__":
    main()
