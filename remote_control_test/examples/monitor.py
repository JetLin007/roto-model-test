"""示例：持续监控遥控器按键状态 10 秒."""

import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pathlib import Path

from remote_ctrl import RemoteCtrl


def main(port: str = "COM5", duration: float = 10.0):
    print(f"连接遥控器 {port}，持续监控 {duration} 秒...")

    with RemoteCtrl(port=port) as ctrl:
        end = time.time() + duration
        last_keys_str = ""
        while time.time() < end:
            try:
                data = ctrl.read_all()
                keys = data.keys

                # 只在按键变化时打印
                current = (
                    keys.comm_ok, keys.estop, keys.up, keys.down,
                    keys.left, keys.right, keys.speed_up, keys.speed_down,
                    keys.door_a, keys.door_b, keys.door_c, keys.door_d,
                    keys.start,
                )
                if current != last_keys_str:
                    last_keys_str = current
                    active = []
                    if keys.estop:    active.append("急停")
                    if keys.up:       active.append("前进")
                    if keys.down:     active.append("后退")
                    if keys.left:     active.append("左转")
                    if keys.right:    active.append("右转")
                    if keys.speed_up: active.append("加速")
                    if keys.speed_down:active.append("减速")
                    if keys.door_a:   active.append("A门")
                    if keys.door_b:   active.append("B门")
                    if keys.door_c:   active.append("C门")
                    if keys.door_d:   active.append("D门")
                    if keys.start:    active.append("START")

                    ts = time.strftime("%H:%M:%S")
                    comm = "✓" if keys.comm_ok else "✗"
                    keys_str = " + ".join(active) if active else "(无)"
                    print(f"[{ts}] comm={comm} | {keys_str}")

            except Exception as e:
                print(f"读取错误: {e}")

            time.sleep(0.3)

    print("监控结束")


if __name__ == "__main__":
    port = sys.argv[1] if len(sys.argv) > 1 else "COM5"
    duration = float(sys.argv[2]) if len(sys.argv) > 2 else 10.0
    main(port, duration)
