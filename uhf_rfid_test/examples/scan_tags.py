"""UHFReader288 盘存标签示例.

先用 `python cli.py --port COM3 version` 确认读写器连通，
再运行本示例：`python examples/scan_tags.py`。
"""

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from uhf_rfid import UhfClient, UhfError, UhfReader


def main() -> None:
    port = sys.argv[1] if len(sys.argv) > 1 else "COM3"
    print(f"连接 {port} ...")

    with UhfClient(port=port) as client:
        reader = UhfReader(client)

        # 1. 读取固件版本
        try:
            cfg = reader.get_reader_info()
            print(f"✅ 读写器就绪: {cfg.firmware_version}, "
                  f"功率={cfg.output_power}dBm, 天线={cfg.working_antenna}")
        except UhfError as e:
            print(f"❌ 连接失败: {e}")
            return

        # 2. 持续盘存
        print("\n开始持续盘存（Ctrl+C 退出）...\n")
        try:
            while True:
                try:
                    tags = reader.inventory(timeout=1.5)
                    ts = time.strftime("%H:%M:%S")
                    if tags:
                        print(f"[{ts}] 发现 {len(tags)} 张标签:")
                        for t in tags:
                            print(f"  {t.epc}  RSSI={t.rssi}dBm")
                    else:
                        print(f"[{ts}] 无标签")
                except UhfError as e:
                    print(f"[{time.strftime('%H:%M:%S')}] [错误] {e}")
                time.sleep(1.0)
        except KeyboardInterrupt:
            print("\n已停止。")


if __name__ == "__main__":
    main()
