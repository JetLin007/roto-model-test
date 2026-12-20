"""诊断 inventory 为什么有时只扫到 2 张."""
import time, inspect
from uhf_rfid.uhf_dll_backend import UhfDllBackend

print("=== 版本检查 ===")
print(f"源文件          : {UhfDllBackend.__module__}")
sig = inspect.signature(UhfDllBackend.inventory)
print(f"scantime 默认值 : {sig.parameters['scantime'].default}")

with UhfDllBackend('COM55', baudrate=57600) as dll:
    print(f"当前功率        : {dll.get_output_power()} dBm")
    print()
    print("=== 不同 scantime 对比 ===")
    for st in [5, 10, 30, 50]:
        t0 = time.time()
        tags = dll.inventory(scantime=st)
        dt = time.time() - t0
        epc_preview = tags[0]['epc'][:12] + '...' if tags else '无'
        print(f"  scantime={st:3d}  耗时 {dt:.1f}s  →  {len(tags):2d} 张  首张: {epc_preview}")

print()
print("=== 连续 3 次快速扫描 (scantime=50) ===")
with UhfDllBackend('COM55', baudrate=57600) as dll2:
    for i in range(3):
        t0 = time.time()
        n = len(dll2.inventory(scantime=50))
        print(f"  第 {i+1} 次: {n} 张 ({time.time()-t0:.1f}s)")
