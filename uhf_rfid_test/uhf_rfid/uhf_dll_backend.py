"""UHFReader288 厂家 DLL 后端 - 作为裸串口的备选方案.

当 pyserial 无法直接和读写器通信时 (如 CH340 私有驱动模式),
可用此 DLL 后端. 要求系统中已安装厂家 UHFReader288.dll.
"""
import ctypes
import time
from pathlib import Path
from typing import List, Optional, Tuple

DLL_CANDIDATES = [
    Path(__file__).parent.parent / "external" / "UHFReader288.dll",
    Path(r"E:\workspace\CT003\选型\RFID\UHFReader288Demo V6.8\中文版\SDK\windows\VC\x64\UHFReader288.dll"),
]

# DLL 波特率编码
BAUD_CODES = {9600: 0, 19200: 1, 38400: 2, 57600: 3, 115200: 4}

# DLL 层错误码 (ret 返回值)
DLL_ERR = {
    -5: "读写器响应长度错误",
    -4: "没有标签",
    -3: "命令超时",
    -2: "命令长度错误",
    -1: "串口打开失败",
     0: "成功",
     1: "Inventory 有数据返回",
   248: "参数错误 (Mask 或 WordPtr 非法)",
   251: "参数错误 (ENum/Mem 等)",
   252: "设备层错误 (看 Errorcode)",
}

# EPC C1G2 标签返回错误代码 (Errorcode int)
# 来源: UHFReader288 用户手册 V2.25 "电子标签返回错误代码"
G2_TAG_ERR = {
    0x00: "其它错误 (未被其它代码覆盖)",
    0x01: "不支持 (标签不支持特定命令)",
    0x02: "不支持",
    0x03: "存储器超限 或 不被支持的 PC 值 (WordPtr/Num 越界)",
    0x04: "存储器锁定 (访问密码不对, 或该区已永久锁定)",
    0x05: "不支持",
    0x06: "不支持",
    0x07: "不支持",
    0x08: "不支持",
    0x09: "不支持",
    0x0A: "不支持",
    0x0B: "电源不足 (标签无法执行写入操作)",
    0x0C: "不支持",
    0x0D: "不支持",
    0x0E: "不支持",
    0x0F: "非特定错误",
}


class UhfDllError(Exception):
    """厂家 DLL 返回错误. 同时支持 ret (DLL 层) 和 err_code (G2 标签层)."""
    def __init__(self, ret: int, msg: str = "", err_code: int = -1):
        self.ret = ret
        self.err_code = err_code
        dll_desc = DLL_ERR.get(ret, f"未知 DLL 错误码 {ret}")
        if err_code >= 0 and err_code in G2_TAG_ERR:
            tag_desc = G2_TAG_ERR[err_code]
            self.msg = f"{dll_desc}; 标签 Errorcode=0x{err_code:02X}: {tag_desc}"
        elif msg:
            self.msg = f"{dll_desc}; {msg}"
        else:
            self.msg = dll_desc
        super().__init__(f"DLL ret={ret}: {self.msg}")


class UhfDllBackend:
    """厂家 UHFReader288.dll 后端."""

    def __init__(
        self,
        port: str,
        baudrate: int = 57600,
        reader_address: int = 0xFF,
        dll_path: Optional[str] = None,
    ) -> None:
        self.port = port
        self.port_num = int(port.replace("COM", "").replace("com", ""))
        self.baudrate = baudrate
        self.reader_address = reader_address
        self._handle: int = -1
        self._dll = self._load_dll(dll_path)

    @staticmethod
    def _load_dll(dll_path: Optional[str]) -> ctypes.WinDLL:
        paths = [Path(dll_path)] if dll_path else []
        paths.extend(DLL_CANDIDATES)
        for p in paths:
            if p and p.exists():
                try:
                    return ctypes.WinDLL(str(p))
                except OSError as e:
                    continue
        raise RuntimeError(
            f"找不到 UHFReader288.dll, 已尝试: {[str(p) for p in paths]}"
        )

    # ---------- 生命周期 ----------
    def open(self) -> None:
        addr = ctypes.c_ubyte(self.reader_address)
        handle = ctypes.c_int(0)
        baud_code = BAUD_CODES.get(self.baudrate, 3)
        ret = self._dll.OpenComPort(
            ctypes.c_int(self.port_num),
            ctypes.byref(addr),
            ctypes.c_ubyte(baud_code),
            ctypes.byref(handle),
        )
        if ret != 0 or handle.value <= 0:
            raise UhfDllError(ret)
        self._handle = handle.value

    def close(self) -> None:
        if self._handle > 0:
            self._dll.CloseSpecComPort(self._handle)
            self._handle = -1

    def __enter__(self):
        self.open()
        return self

    def __exit__(self, *exc):
        self.close()

    # ---------- 业务 API ----------
    def get_firmware_version(self) -> str:
        ver = (ctypes.c_ubyte * 32)()
        rtype = ctypes.c_ubyte()
        trtype = ctypes.c_ubyte()
        dmaxf = ctypes.c_ubyte()
        dminf = ctypes.c_ubyte()
        pwr = ctypes.c_ubyte()
        scan = ctypes.c_ubyte()
        ant = ctypes.c_ubyte()
        beep = ctypes.c_ubyte()
        outrep = ctypes.c_ubyte()
        checkant = ctypes.c_ubyte()
        addr = ctypes.c_ubyte(self.reader_address)

        ret = self._dll.GetReaderInformation(
            ctypes.byref(addr), ver, ctypes.byref(rtype),
            ctypes.byref(trtype), ctypes.byref(dmaxf),
            ctypes.byref(dminf), ctypes.byref(pwr),
            ctypes.byref(scan), ctypes.byref(ant),
            ctypes.byref(beep), ctypes.byref(outrep),
            ctypes.byref(checkant), self._handle,
        )
        if ret != 0:
            raise UhfDllError(ret)
        # VersionInfo: 前两个字节是主次版本 (0x02, 0x08 -> v2.08)
        # 厂家 Demo 里直接把 VersionInfo 当字符串显示, 但实际是二进制
        v_major = ver[0]
        v_minor = ver[1]
        return f"v{v_major}.{v_minor:02d}"

    def get_reader_info(self) -> dict:
        ver = (ctypes.c_ubyte * 32)()
        rtype = ctypes.c_ubyte()
        pwr = ctypes.c_ubyte()
        ant = ctypes.c_ubyte()
        addr = ctypes.c_ubyte(self.reader_address)
        self._dll.GetReaderInformation(
            ctypes.byref(addr), ver, ctypes.byref(rtype),
            ctypes.byref(ctypes.c_ubyte()), ctypes.byref(ctypes.c_ubyte()),
            ctypes.byref(ctypes.c_ubyte()), ctypes.byref(pwr),
            ctypes.byref(ctypes.c_ubyte()), ctypes.byref(ant),
            ctypes.byref(ctypes.c_ubyte()), ctypes.byref(ctypes.c_ubyte()),
            ctypes.byref(ctypes.c_ubyte()), self._handle,
        )
        return {
            "firmware": bytes(ver).split(b'\x00')[0].decode('gbk', errors='replace'),
            "type": rtype.value,
            "power_dbm": pwr.value,
            "antenna": ant.value,
        }

    def set_output_power(self, dbm: int) -> None:
        if not (0 <= dbm <= 33):
            raise ValueError(f"功率范围 0-33, 当前 {dbm}")
        addr = ctypes.c_ubyte(self.reader_address)
        ret = self._dll.SetRfPower(ctypes.byref(addr), ctypes.c_ubyte(dbm), self._handle)
        if ret != 0:
            raise UhfDllError(ret)

    def get_output_power(self) -> int:
        pwr = ctypes.c_ubyte()
        addr = ctypes.c_ubyte(self.reader_address)
        ret = self._dll.ReadRfPower(ctypes.byref(addr), ctypes.byref(pwr), self._handle)
        if ret != 0:
            raise UhfDllError(ret)
        return pwr.value

    def inventory(self, scantime: int = 50, antenna: int = 1) -> List[dict]:
        """盘存标签, 返回 [{'epc': '...', 'rssi': int}, ...].

        Args:
            scantime: 询查时间 = scantime × 100ms, 范围 3~255 (手册 V2.25).
                      默认 50 → 5 秒, 能稳定扫完全部标签.
                      10 以下容易扫不全 (只读到前几张).
            antenna: 天线号, 1 口设备传 1.
        """
        epc_list = (ctypes.c_ubyte * 4096)()
        ant_buf = (ctypes.c_ubyte * 256)()
        total = ctypes.c_int(0)
        card = ctypes.c_int(0)
        addr = ctypes.c_ubyte(self.reader_address)

        # Session=0xFF 让 DLL 自动配置 (手册 8.2.1: 仅对 EPC 询查有效)
        # Session=0 (S0) 在连续调用后标签会被 mute, 导致后续扫不到
        ret = self._dll.Inventory_G2(
            ctypes.byref(addr),
            ctypes.c_ubyte(0),       # QValue=0 (DLL 内部自动调整)
            ctypes.c_ubyte(0xFF),     # Session=0xFF 自动
            ctypes.c_ubyte(0),       # MaskMem=0 不 mask
            None,                    # MaskAdr
            ctypes.c_ubyte(0),       # MaskLen
            None,                    # MaskData
            ctypes.c_ubyte(0),       # MaskFlag
            ctypes.c_ubyte(0),       # AdrTID
            ctypes.c_ubyte(0),       # LenTID
            ctypes.c_ubyte(0),       # TIDFlag
            ctypes.c_ubyte(0),       # Target
            ctypes.c_ubyte(antenna), # InAnt
            ctypes.c_ubyte(scantime),
            ctypes.c_ubyte(0),       # FastFlag
            epc_list, ant_buf,
            ctypes.byref(total), ctypes.byref(card),
            self._handle,
        )
        # ret=0/1 成功; 0xF8=248/0xF9=249=更多标签待读; ret<0 才是真正错误
        if ret < 0 and ret != -4:
            raise UhfDllError(ret)

        # 解析 + 去重 (同一标签可能因 Session 问题被多次上报)
        seen = set()
        tags: List[dict] = []
        pos = 0
        raw = bytes(epc_list)
        for i in range(card.value):
            if pos + 1 > len(raw):
                break
            epc_len = raw[pos]
            pos += 1
            if epc_len == 0 or pos + epc_len + 1 > len(raw):
                break
            epc_bytes = raw[pos:pos + epc_len]
            pos += epc_len
            rssi = raw[pos]
            pos += 1
            epc_hex = epc_bytes.hex().upper()
            if epc_hex in seen:
                continue   # ← 跳过重复
            seen.add(epc_hex)
            tags.append({"epc": epc_hex, "rssi": rssi})
        return tags

    def reset(self) -> None:
        addr = ctypes.c_ubyte(self.reader_address)
        ret = self._dll.ResetReader(ctypes.byref(addr), self._handle)
        if ret != 0:
            raise UhfDllError(ret)

    # ---------- 标签读写 ----------
    def read_tag(
        self,
        epc: str,
        bank: int = 1,        # 0=RESERVED, 1=EPC, 2=TID, 3=USER
        start_word: int = 0,  # RESERVED 必须用密码; EPC 0/2/4 可读; TID 0~4; USER 通常锁定
        num_words: int = 2,   # 每次读 2 word (4 字节), 避免越界
        password: bytes = b'\x00\x00\x00\x00',
    ) -> bytes:
        """读标签存储区. 返回读取到的原始字节.
        
        注意: ENum 是 EPC 的 word 数 (2 字节为 1 word), 不是字节数.
        """
        epc_bytes = bytes.fromhex(epc.replace(" ", ""))
        epc_len = len(epc_bytes)
        if epc_len == 0 or epc_len > 31:
            raise ValueError(f"EPC 长度异常: {epc_len} 字节")
        if len(password) != 4:
            raise ValueError("password 必须 4 字节")
        enum = epc_len // 2  # ✅ word 数, 厂家代码 str.Length/4 等价
        
        addr = ctypes.c_ubyte(self.reader_address)
        epc_c = (ctypes.c_ubyte * epc_len)(*epc_bytes)
        pwd_c = (ctypes.c_ubyte * 4)(*password)
        data_buf = (ctypes.c_ubyte * 128)()
        err_code = ctypes.c_int(0)

        # 重试 10 次 (厂家 Demo 做法, 提高抗标签信号波动能力)
        ret = -1
        for _ in range(10):
            ret = self._dll.ReadData_G2(
                ctypes.byref(addr),
                ctypes.byref(epc_c), ctypes.c_ubyte(enum),
                ctypes.c_ubyte(bank),
                ctypes.c_ubyte(start_word),
                ctypes.c_ubyte(num_words),
                ctypes.byref(pwd_c),
                ctypes.c_ubyte(0), None, ctypes.c_ubyte(0), None,
                data_buf, ctypes.byref(err_code), self._handle,
            )
            if ret == 0:
                break
        
        if ret != 0:
            raise UhfDllError(ret, err_code=err_code.value)
        return bytes(bytes(data_buf)[:num_words * 2])

    def write_tag(
        self,
        epc: str,
        bank: int = 1,
        start_word: int = 2,
        write_data: bytes = b'',
        password: bytes = b'\x00\x00\x00\x00',
    ) -> None:
        """写标签存储区. ENum 是 EPC word 数."""
        epc_bytes = bytes.fromhex(epc.replace(" ", ""))
        epc_len = len(epc_bytes)
        if epc_len == 0 or epc_len > 31:
            raise ValueError(f"EPC 长度异常: {epc_len} 字节")
        if len(password) != 4:
            raise ValueError("password 必须 4 字节")
        if len(write_data) == 0 or len(write_data) % 2 != 0:
            raise ValueError("write_data 必须非空且偶数长度 (按 word)")
        wnum = len(write_data) // 2
        enum = epc_len // 2

        addr = ctypes.c_ubyte(self.reader_address)
        epc_c = (ctypes.c_ubyte * epc_len)(*epc_bytes)
        pwd_c = (ctypes.c_ubyte * 4)(*password)
        wdt_c = (ctypes.c_ubyte * len(write_data))(*write_data)
        err_code = ctypes.c_int(0)

        ret = self._dll.WriteData_G2(
            ctypes.byref(addr),
            ctypes.byref(epc_c),
            ctypes.c_ubyte(wnum),      # WNum
            ctypes.c_ubyte(enum),      # ENum ✅ word 数
            ctypes.c_ubyte(bank),
            ctypes.c_ubyte(start_word),
            ctypes.byref(wdt_c),
            ctypes.byref(pwd_c),
            ctypes.c_ubyte(0), None, ctypes.c_ubyte(0), None,
            ctypes.byref(err_code),
            self._handle,
        )
        if ret != 0:
            raise UhfDllError(ret, err_code=err_code.value)

    def kill_tag(
        self,
        epc: str,
        kill_password: bytes = b'\x00\x00\x00\x00',
    ) -> None:
        """灭活标签 (⚠️ 不可逆). ENum 是 EPC word 数."""
        epc_bytes = bytes.fromhex(epc.replace(" ", ""))
        epc_len = len(epc_bytes)
        if len(kill_password) != 4:
            raise ValueError("kill_password 必须 4 字节")
        enum = epc_len // 2

        addr = ctypes.c_ubyte(self.reader_address)
        epc_c = (ctypes.c_ubyte * epc_len)(*epc_bytes)
        pwd_c = (ctypes.c_ubyte * 4)(*kill_password)
        err_code = ctypes.c_int(0)

        ret = self._dll.KillTag_G2(
            ctypes.byref(addr),
            ctypes.byref(epc_c),
            ctypes.c_ubyte(enum),  # ✅ word 数
            ctypes.byref(pwd_c),
            ctypes.c_ubyte(0), None, ctypes.c_ubyte(0), None,
            ctypes.byref(err_code),
            self._handle,
        )
        if ret != 0:
            raise UhfDllError(ret, err_code=err_code.value)

    # ---------- 温度 ----------
    def get_temperature(self) -> float:
        """读取读写器模块温度 (摄氏度)."""
        plus_minus = ctypes.c_ubyte(0)
        temp_val = ctypes.c_ubyte(0)
        addr = ctypes.c_ubyte(self.reader_address)
        ret = self._dll.GetReaderTemperature(
            ctypes.byref(addr),
            ctypes.byref(plus_minus),
            ctypes.byref(temp_val),
            self._handle,
        )
        if ret != 0:
            raise UhfDllError(ret)
        # PlusMinus: 1=正温度, 0=负温度 (厂家文档, 和之前假设相反)
        sign = 1 if plus_minus.value else -1
        return sign * float(temp_val.value)


def find_dll_path() -> Optional[str]:
    """搜索系统中可用的 UHFReader288.dll."""
    import os, glob
    candidates = list(DLL_CANDIDATES)
    # 搜索常见安装位置
    for base in [
        r"C:\Program Files (x86)",
        r"C:\Program Files",
        r"E:\workspace\CT003",
        os.environ.get("ProgramFiles", ""),
    ]:
        for p in glob.glob(f"{base}/**/UHFReader288.dll", recursive=True):
            candidates.append(Path(p))
    for c in candidates:
        if c and c.exists():
            return str(c)
    return None
