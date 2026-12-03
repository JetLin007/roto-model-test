cd e:\workspace\Model_Test\ice_maker_test

# 读取全部状态
python cli.py --port COM3 status

# 开关机
python cli.py --port COM3 power on
python cli.py --port COM3 power off

# 出冰电磁阀
python cli.py --port COM3 valve open
python cli.py --port COM3 valve close

# 按时间出冰（20 = 2秒）
python cli.py --port COM3 dispense-time 20

# 按重量出冰（100g，最低20g）
python cli.py --port COM3 dispense-weight 100

# 故障复位
python cli.py --port COM3 reset

# 持续轮询状态
python cli.py --port COM3 poll --interval 1.0