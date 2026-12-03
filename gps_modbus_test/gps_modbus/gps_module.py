"""ZL-GPS-012 GPS/北斗定位模块高层封装.

基于 Modbus-RTU 协议，提供模块配置读写、定位数据解析的高层 API。

寄存器地址映射（十进制，保持寄存器）：
    配置类：
        100  参数保存（写 1 生效）
        102  设备从机地址 (0-254)
        107  波特率 (0-11)
        108  数据位 (0=7, 1=8)
        109  停止位 (0=1, 1=2)
        110  校验位 (0=无, 1=偶, 2=奇)
    数据类（只读）：
        150  纬度 Float (度, ABCD)
        152  经度 Float (度, ABCD)
        154  海拔高度 Float (米, ABCD)
        156  速度 Float (节)
        158  定位状态 Short (0=无定位, 1=定位)
        159  可视卫星数 Short
        160  使用卫星数 Short
        161  时 Short (GMT, 0-23)
        162  分 Short (0-59)
        163  秒 Short (0-59)
        164  日 Short (1-31)
        165  月 Short (1-12)
        166  年 Short (如 22 表示 2022)
        167  定位模式 Short (0/1=未定位, 2=2D, 3=3D)
        168  UTC 时间戳 Long
        170  本地时间戳 Long
        172  航向角 Float
        174  纬度 Double (度)
        178  经度 Double (度)
"""

import struct
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone, timedelta
from typing import Optional

from .modbus_client import ModbusRtuClient

# 波特率寄存器值 -> 实际波特率
BAUDRATE_MAP = {
    0: 2400,
    1: 4800,
    2: 9600,
    3: 14400,
    4: 19200,
    5: 38400,
    6: 56000,
    7: 57600,
    8: 115200,
    9: 230400,
    10: 460800,
    11: 921600,
}
BAUDRATE_REVERSE = {v: k for k, v in BAUDRATE_MAP.items()}

# 数据位映射
DATABITS_MAP = {0: 7, 1: 8}
DATABITS_REVERSE = {7: 0, 8: 1}

# 停止位映射
STOPBITS_MAP = {0: 1, 1: 2}
STOPBITS_REVERSE = {1: 0, 2: 1}

# 校验位映射
PARITY_MAP = {0: "N", 1: "E", 2: "O"}
PARITY_REVERSE = {"N": 0, "E": 1, "O": 2}

# 定位模式
POS_MODE_MAP = {0: "未定位", 1: "未定位", 2: "2D 定位", 3: "3D 定位"}

# 北京时间偏移 +8 小时
_BEIJING_TZ = timezone(timedelta(hours=8))


@dataclass
class SerialConfig:
    """串口配置."""

    baudrate: int = 9600
    bytesize: int = 8
    parity: str = "N"
    stopbits: int = 1

    def __str__(self) -> str:
        return f"{self.baudrate},{self.bytesize}{self.parity}{self.stopbits}"


@dataclass
class GpsData:
    """GPS 定位数据快照."""

    latitude: Optional[float] = None          # 纬度（度）
    longitude: Optional[float] = None         # 经度（度）
    altitude: Optional[float] = None          # 海拔高度（米）
    speed_knots: Optional[float] = None       # 速度（节）
    fix: Optional[int] = None                 # 定位状态 (0/1)
    sv: Optional[int] = None                  # 可视卫星数
    su: Optional[int] = None                  # 使用卫星数
    hour: Optional[int] = None                # 时 (GMT)
    minute: Optional[int] = None              # 分
    second: Optional[int] = None              # 秒
    day: Optional[int] = None                 # 日
    month: Optional[int] = None               # 月
    year: Optional[int] = None                # 年 (22=2022)
    position_mode: Optional[int] = None       # 定位模式
    utc_timestamp: Optional[int] = None       # UTC 时间戳
    local_timestamp: Optional[int] = None     # 本地时间戳
    heading: Optional[float] = None           # 航向角
    latitude_double: Optional[float] = None   # 纬度(Double)
    longitude_double: Optional[float] = None  # 经度(Double)
    read_time: float = field(default_factory=time.time)

    @property
    def speed_kmh(self) -> Optional[float]:
        """速度（公里/小时），1 节 = 1.852 km/h."""
        if self.speed_knots is None:
            return None
        return self.speed_knots * 1.852

    @property
    def speed_ms(self) -> Optional[float]:
        """速度（米/秒），1 节 = 0.514444 m/s."""
        if self.speed_knots is None:
            return None
        return self.speed_knots * 0.514444

    @property
    def position_mode_text(self) -> Optional[str]:
        if self.position_mode is None:
            return None
        return POS_MODE_MAP.get(self.position_mode, f"未知({self.position_mode})")

    @property
    def utc_datetime(self) -> Optional[datetime]:
        """将时分秒日月年解析为 UTC datetime."""
        if None in (
            self.year,
            self.month,
            self.day,
            self.hour,
            self.minute,
            self.second,
        ):
            return None
        try:
            return datetime(
                year=2000 + self.year,
                month=self.month,
                day=self.day,
                hour=self.hour,
                minute=self.minute,
                second=self.second,
                tzinfo=timezone.utc,
            )
        except ValueError:
            return None

    @property
    def beijing_datetime(self) -> Optional[datetime]:
        """北京时间（GMT+8）."""
        if self.utc_datetime is None:
            return None
        return self.utc_datetime.astimezone(_BEIJING_TZ)

    def to_dict(self) -> dict:
        return {
            "latitude": self.latitude,
            "longitude": self.longitude,
            "altitude": self.altitude,
            "speed_knots": self.speed_knots,
            "speed_kmh": self.speed_kmh,
            "speed_ms": self.speed_ms,
            "fix": self.fix,
            "sv": self.sv,
            "su": self.su,
            "hour": self.hour,
            "minute": self.minute,
            "second": self.second,
            "day": self.day,
            "month": self.month,
            "year": self.year,
            "position_mode": self.position_mode,
            "position_mode_text": self.position_mode_text,
            "utc_timestamp": self.utc_timestamp,
            "local_timestamp": self.local_timestamp,
            "heading": self.heading,
            "latitude_double": self.latitude_double,
            "longitude_double": self.longitude_double,
            "utc_datetime": self.utc_datetime.isoformat() if self.utc_datetime else None,
            "beijing_datetime": (
                self.beijing_datetime.isoformat() if self.beijing_datetime else None
            ),
            "read_time": self.read_time,
        }


class GpsModule:
    """ZL-GPS-012 GPS/北斗定位模块操作封装.

    Args:
        client: 已配置的 ModbusRtuClient 实例。
    """

    # 配置寄存器地址
    REG_PARAM_SAVE = 100
    REG_DEVICE_ADDR = 102
    REG_BAUDRATE = 107
    REG_DATABITS = 108
    REG_STOPBITS = 109
    REG_PARITY = 110

    # 数据寄存器地址
    REG_LAT = 150
    REG_LON = 152
    REG_ALT = 154
    REG_SPD = 156
    REG_FIX = 158
    REG_SV = 159
    REG_SU = 160
    REG_HOUR = 161
    REG_MIN = 162
    REG_SEC = 163
    REG_DAY = 164
    REG_MON = 165
    REG_YEAR = 166
    REG_POS_MODE = 167
    REG_UTC_TS = 168
    REG_LOCAL_TS = 170
    REG_HEADING = 172
    REG_LAT_D = 174
    REG_LON_D = 178

    def __init__(self, client: ModbusRtuClient) -> None:
        self.client = client

    # ---------- 底层寄存器读写 ----------
    def _read_float(self, address: int) -> float:
        """读取 2 个寄存器并按大端 ABCD 解析为 Float."""
        raw = self.client.read_registers_as_bytes(address, 2)
        return struct.unpack(">f", raw)[0]

    def _read_double(self, address: int) -> float:
        """读取 4 个寄存器并按大端解析为 Double."""
        raw = self.client.read_registers_as_bytes(address, 4)
        return struct.unpack(">d", raw)[0]

    def _read_long(self, address: int) -> int:
        """读取 2 个寄存器并按大端解析为无符号 32 位整数."""
        raw = self.client.read_registers_as_bytes(address, 2)
        return struct.unpack(">I", raw)[0]

    def _read_short(self, address: int) -> int:
        """读取 1 个寄存器（16 位无符号）."""
        return self.client.read_holding_registers(address, 1)[0]

    # ---------- 配置类读写 ----------
    def save_params(self) -> None:
        """保存串口参数（写 1 到参数保存寄存器）.

        部分设备在保存参数时不返回 Modbus 响应，因此此处不等待响应。
        """
        self.client.write_single_register(self.REG_PARAM_SAVE, 1, expect_response=False)

    def get_device_address(self) -> int:
        """读取当前设备从机地址."""
        return self._read_short(self.REG_DEVICE_ADDR)

    def set_device_address(self, address: int) -> None:
        """设置设备从机地址 (0-254).

        注意：修改后需调用 save_params() 生效，且后续通信需使用新地址。
        由于修改地址后设备可能以新地址响应，此处不等待响应。
        """
        if not 0 <= address <= 254:
            raise ValueError("设备地址范围 0-254")
        self.client.write_single_register(
            self.REG_DEVICE_ADDR, address, expect_response=False
        )

    def get_baudrate(self) -> int:
        """读取当前波特率（实际 bps）."""
        reg = self._read_short(self.REG_BAUDRATE)
        return BAUDRATE_MAP.get(reg, -1)

    def set_baudrate(self, baudrate: int) -> None:
        """设置波特率.

        支持 2400, 4800, 9600, 14400, 19200, 38400, 56000, 57600,
        115200, 230400, 460800, 921600。
        修改后需调用 save_params() 生效，且需用新波特率重新打开串口。
        """
        if baudrate not in BAUDRATE_REVERSE:
            raise ValueError(f"不支持的波特率: {baudrate}")
        self.client.write_single_register(
            self.REG_BAUDRATE, BAUDRATE_REVERSE[baudrate], expect_response=False
        )

    def get_serial_config(self) -> SerialConfig:
        """读取完整串口配置."""
        baud = self.get_baudrate()
        db = self._read_short(self.REG_DATABITS)
        sb = self._read_short(self.REG_STOPBITS)
        par = self._read_short(self.REG_PARITY)
        return SerialConfig(
            baudrate=baud,
            bytesize=DATABITS_MAP.get(db, 8),
            parity=PARITY_MAP.get(par, "N"),
            stopbits=STOPBITS_MAP.get(sb, 1),
        )

    # ---------- 定位数据读取 ----------
    def get_latitude(self) -> float:
        return self._read_float(self.REG_LAT)

    def get_longitude(self) -> float:
        return self._read_float(self.REG_LON)

    def get_altitude(self) -> float:
        return self._read_float(self.REG_ALT)

    def get_speed(self) -> float:
        """速度（节）."""
        return self._read_float(self.REG_SPD)

    def get_fix(self) -> int:
        return self._read_short(self.REG_FIX)

    def get_visible_satellites(self) -> int:
        return self._read_short(self.REG_SV)

    def get_used_satellites(self) -> int:
        return self._read_short(self.REG_SU)

    def get_position_mode(self) -> int:
        return self._read_short(self.REG_POS_MODE)

    def get_utc_timestamp(self) -> int:
        return self._read_long(self.REG_UTC_TS)

    def get_local_timestamp(self) -> int:
        return self._read_long(self.REG_LOCAL_TS)

    def get_heading(self) -> float:
        return self._read_float(self.REG_HEADING)

    def get_latitude_double(self) -> float:
        return self._read_double(self.REG_LAT_D)

    def get_longitude_double(self) -> float:
        return self._read_double(self.REG_LON_D)

    # ---------- 时间字段 ----------
    def get_hour(self) -> int:
        return self._read_short(self.REG_HOUR)

    def get_minute(self) -> int:
        return self._read_short(self.REG_MIN)

    def get_second(self) -> int:
        return self._read_short(self.REG_SEC)

    def get_day(self) -> int:
        return self._read_short(self.REG_DAY)

    def get_month(self) -> int:
        return self._read_short(self.REG_MON)

    def get_year(self) -> int:
        return self._read_short(self.REG_YEAR)

    # ---------- 批量读取 ----------
    def read_all(self) -> GpsData:
        """一次性读取所有定位数据字段，返回 GpsData 对象."""
        data = GpsData()
        # 连续读取 150~167 区间（共 18 个寄存器），减少通信次数
        # 150: lat, 151: lat, 152: lon, 153: lon, 154: alt, 155: alt,
        # 156: spd, 157: spd, 158: fix, 159: sv, 160: su, 161: hour,
        # 162: min, 163: sec, 164: day, 165: mon, 166: year, 167: pos_mode
        block1 = self.client.read_holding_registers(self.REG_LAT, 18)
        raw1 = b"".join(v.to_bytes(2, "big") for v in block1)
        data.latitude = struct.unpack(">f", raw1[0:4])[0]
        data.longitude = struct.unpack(">f", raw1[4:8])[0]
        data.altitude = struct.unpack(">f", raw1[8:12])[0]
        data.speed_knots = struct.unpack(">f", raw1[12:16])[0]
        data.fix = block1[8]
        data.sv = block1[9]
        data.su = block1[10]
        data.hour = block1[11]
        data.minute = block1[12]
        data.second = block1[13]
        data.day = block1[14]
        data.month = block1[15]
        data.year = block1[16]
        data.position_mode = block1[17]

        # 时间戳：168(utc) + 169, 170(local) + 171  共 4 寄存器
        block2 = self.client.read_holding_registers(self.REG_UTC_TS, 4)
        raw2 = b"".join(v.to_bytes(2, "big") for v in block2)
        data.utc_timestamp = struct.unpack(">I", raw2[0:4])[0]
        data.local_timestamp = struct.unpack(">I", raw2[4:8])[0]

        # 航向角：172 + 173
        data.heading = self._read_float(self.REG_HEADING)

        # Double 经纬度：174~177, 178~181
        data.latitude_double = self._read_double(self.REG_LAT_D)
        data.longitude_double = self._read_double(self.REG_LON_D)

        return data
