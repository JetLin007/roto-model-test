"""示例：使用 BY-E001 模块播报文本并控制继电器.

运行前修改 PORT 为实际串口号。
"""

from by_e001_tts import ByE001Module, Speaker

PORT = "COM3"


def main():
    with ByE001Module(PORT, protocol="proprietary") as mod:
        # 播报
        print("播报结果:", mod.speak("你好，欢迎使用百为语音模块"))

        # 带参数播报
        print("带参数播报:", mod.speak(
            "这是一段测试语音", volume=8, speed=5, speaker=Speaker.YIXIAOQIANG
        ))

        # 继电器控制
        print("继电器打开:", mod.relay_open())
        import time
        time.sleep(1)
        print("继电器状态:", mod.relay_read())
        print("继电器关闭:", mod.relay_close())

        # 点动（打开 500ms 后自动关闭）
        print("继电器点动:", mod.relay_pulse(5))


if __name__ == "__main__":
    main()
