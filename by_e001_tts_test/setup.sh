cd e:\workspace\Model_Test\by_e001_tts_test

# 自有协议播报（默认）
python cli.py --port COM3 speak "你好，欢迎使用"

# 带参数播报
python cli.py --port COM3 speak "测试语音" --volume 8 --speaker 51

# 继电器控制
python cli.py --port COM3 relay open
python cli.py --port COM3 relay pulse --duration 5

# 设置音量、上电语音（仅自有协议）
python cli.py --port COM3 volume 5
python cli.py --port COM3 poweron "欢迎光临"

# 使用 MODBUS 协议
python cli.py --port COM3 --protocol modbus speak "Modbus 播报测试"