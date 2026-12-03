cd e:\workspace\Model_Test\gps_modbus_test

# 读取全部定位数据
python cli.py --port COM3 read-all

# 持续轮询
python cli.py --port COM3 poll --interval 1.0

# 读取配置
python cli.py --port COM3 config

# 设置波特率并保存（需用新波特率重连）
python cli.py --port COM3 set-baud 115200 --save