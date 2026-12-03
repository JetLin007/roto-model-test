import sys
from pathlib import Path

# 将项目根目录加入 sys.path，使 tests 中可直接 import gps_modbus
ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
