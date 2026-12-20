"""UHFReader288 业务封装层.

提供读写器配置、标签盘存/读/写/灭活等高层 API，
以及数据模型（TagInfo / ReaderConfig）。

依赖 uhf_client.UhfClient 作为底层协议驱动。
"""

from dataclasses import dataclass, field
from typing import List, Optional

from .uhf_client import Cmd, UhfClient, UhfError, UhfFrame


# ---------- 标签存储区 ----------
class TagBank:
    """ISO18000-6C 标签存储区常量."""
    RESERVED = 0x00  # Kill Password (Word 0) + Access Password (Word 2)
    EPC = 0x01       # EPC 号
    TID = 0x02       # Tag Identifier
    USER = 0x03      # User Memory


# ---------- 数据模型 ----------
@dataclass
class TagInfo:
    """盘存结果中的单张标签信息."""
    epc: str            # EPC 十六进制字符串（如 "300833B2DDD901C0000000001"）
    epc_bytes: bytes = b""  # EPC 原始字节
    rssi: int = 0       # 信号强度（dBm，负数越大越强）
    antenna: int = 0    # 天线号（多天线设备）

    @property
    def epc_length(self) -> int:
        """EPC 长度（字节）."""
        return len(self.epc_bytes)

    def to_dict(self) -> dict:
        return {
            "epc": self.epc,
            "epc_length": self.epc_length,
            "rssi": self.rssi,
            "antenna": self.antenna,
        }


@dataclass
class ReaderConfig:
    """读写器配置快照."""
    firmware_major: int = 0
    firmware_minor: int = 0
    output_power: int = 0       # dBm
    working_antenna: int = 0
    reader_address: int = 0

    @property
    def firmware_version(self) -> str:
        return f"v{self.firmware_major}.{self.firmware_minor}"


# ---------- 业务类 ----------
class UhfReader:
    """UHFReader288 读写器高层操作封装.

    Args:
        client: 已配置的 UhfClient 实例。
    """

    def __init__(self, client: UhfClient) -> None:
        self.client = client

    # ---------- 读写器设置 ----------
    def reset(self) -> None:
        """复位读写器（重启并蜂鸣器响一声）.

        注意：复位后需等待约 300ms 才能继续发送命令。
        """
        self.client.send_command(Cmd.RESET)

    def get_firmware_version(self) -> str:
        """读取固件版本号.

        Returns:
            版本字符串，如 'v1.12'。
        """
        resp = self.client.send_command(Cmd.GET_FIRMWARE)
        if len(resp.data) < 2:
            raise UhfError(f"固件版本响应数据不足: {resp.data.hex()}")
        major = resp.data[0]
        minor = resp.data[1]
        return f"v{major}.{minor}"

    def get_reader_info(self) -> ReaderConfig:
        """读取完整配置快照（固件版本 + 功率 + 工作天线）."""
        cfg = ReaderConfig(reader_address=self.client.reader_address)
        # 固件版本
        resp = self.client.send_command(Cmd.GET_FIRMWARE)
        if len(resp.data) >= 2:
            cfg.firmware_major = resp.data[0]
            cfg.firmware_minor = resp.data[1]
        # 输出功率
        resp = self.client.send_command(Cmd.GET_OUTPUT_POWER)
        if len(resp.data) >= 1:
            cfg.output_power = resp.data[0]
        # 工作天线
        resp = self.client.send_command(Cmd.GET_WORK_ANT)
        if len(resp.data) >= 1:
            cfg.working_antenna = resp.data[0]
        return cfg

    # ---------- 功率 ----------
    def set_output_power(self, dbm: int) -> None:
        """设置输出功率.

        Args:
            dbm: 功率值 (0~33 dBm)。
        """
        if not 0 <= dbm <= 33:
            raise ValueError("功率范围 0~33 dBm")
        self.client.send_command(Cmd.SET_OUTPUT_POWER, bytes([dbm]))

    def get_output_power(self) -> int:
        """读取当前输出功率 (dBm)."""
        resp = self.client.send_command(Cmd.GET_OUTPUT_POWER)
        if len(resp.data) < 1:
            raise UhfError(f"功率响应数据不足: {resp.data.hex()}")
        return resp.data[0]

    # ---------- 天线 ----------
    def set_work_antenna(self, antenna_id: int) -> None:
        """设置工作天线 (0~3)."""
        if not 0 <= antenna_id <= 3:
            raise ValueError("天线号范围 0~3")
        self.client.send_command(Cmd.SET_WORK_ANT, bytes([antenna_id]))

    def get_work_antenna(self) -> int:
        """读取当前工作天线号."""
        resp = self.client.send_command(Cmd.GET_WORK_ANT)
        if len(resp.data) < 1:
            raise UhfError(f"天线响应数据不足: {resp.data.hex()}")
        return resp.data[0]

    # ---------- 读写器地址 ----------
    def set_reader_address(self, address: int) -> None:
        """设置读写器地址 (0~254)."""
        if not 0 <= address <= 0xFE:
            raise ValueError("地址范围 0~254")
        self.client.send_command(Cmd.SET_READER_ADDR, bytes([address]))

    # ---------- 温度 ----------
    def get_temperature(self) -> Optional[int]:
        """读取读写器内部温度（摄氏度）.

        Returns:
            温度值（零上为正，零下为负），或 None（无数据）。
        """
        resp = self.client.send_command(Cmd.GET_TEMPERATURE)
        if len(resp.data) < 2:
            return None
        plus_minus = resp.data[0]  # 0x00 零下, 0x01 零上
        temp = resp.data[1]
        return temp if plus_minus == 0x01 else -temp

    # ---------- 盘存 ----------
    def inventory(
        self,
        session: int = 0,
        target: int = 0,
        inventory_flag: int = 0,
        timeout: float = 3.0,
    ) -> List[TagInfo]:
        """盘存标签，返回识别到的标签列表.

        Args:
            session: EPC C1G2 Session (0~3)。
            target: Target (0=A, 1=B)。
            inventory_flag: 盘存方式 (0=单标签, 1=多标签)。
            timeout: 等待标签返回的超时（秒）。

        Returns:
            TagInfo 列表。
        """
        data = bytes([session & 0x03, target & 0x01, inventory_flag & 0x01])
        resp = self.client.send_command(Cmd.INVENTORY, data)
        return self._parse_inventory_response(resp)

    @staticmethod
    def _parse_inventory_response(resp: UhfFrame) -> List[TagInfo]:
        """解析盘存响应帧 Data 字段（即时盘存 Inventory_G2 格式）.

        对齐厂家 SDK Inventory_G2 返回格式（Page1.cpp Query 函数）:
            纯 EPC 数组，连续重复:
                EPCLength (1B)  EPC 字节长度
                EPC (EPCLength B)  EPC 号
                RSSI (1B)  信号强度（0x80~0xFF = 负数 dBm）

        注意: 我们假设 UhfClient.send_command 已剥离首字节 ErrorCode，
              所以 resp.data 直接就是标签数组的起始。
        """
        tags: List[TagInfo] = []
        payload = resp.data
        pos = 0

        while pos < len(payload):
            epc_len = payload[pos]
            pos += 1
            if pos + epc_len + 1 > len(payload):
                break
            epc_bytes = payload[pos:pos + epc_len]
            pos += epc_len
            rssi_raw = payload[pos]
            pos += 1
            rssi = rssi_raw if rssi_raw < 0x80 else rssi_raw - 256

            tags.append(TagInfo(
                epc=epc_bytes.hex().upper(),
                epc_bytes=epc_bytes,
                rssi=rssi,
            ))

        return tags

    @staticmethod
    def _parse_buffer_response(resp: UhfFrame, skip_header: int = 0) -> List[TagInfo]:
        """解析缓存读回响应帧 Data 字段（ReadBuffer_G2 格式）.

        对齐厂家 SDK ReadBuffer_G2 返回格式（Page2.cpp OnBnClickedButton2）:
            [Totallen (2B)]  可选，skip_header 控制是否跳过
            然后连续重复:
                EPCLength (1B)  EPC 字节长度
                EPC (EPCLength B)  EPC 号
                RSSI (1B)  信号强度
                ReadCount (1B)  盘存次数
                Reserved (2B)  厂家保留字段

        每标签消耗 EPCLength + 5 字节。
        """
        tags: List[TagInfo] = []
        payload = resp.data
        pos = skip_header

        while pos < len(payload):
            epc_len = payload[pos]
            pos += 1
            # 缓存模式每标签占 epc_len + 5: 1(len) + epc_len + 1(RSSI) + 1(ncount) + 2(pad)
            need = epc_len + 4  # 还要读 RSSI + ncount + 2pad
            if pos + need > len(payload):
                break
            epc_bytes = payload[pos:pos + epc_len]
            pos += epc_len
            rssi_raw = payload[pos]
            pos += 1
            rssi = rssi_raw if rssi_raw < 0x80 else rssi_raw - 256
            read_count = payload[pos]
            pos += 1
            pos += 2  # 跳过保留的 2 字节

            tags.append(TagInfo(
                epc=epc_bytes.hex().upper(),
                epc_bytes=epc_bytes,
                rssi=rssi,
            ))
            # read_count 暂存为 antenna 字段作为"次数"扩展位
            # 保持 TagInfo 简洁，如需暴露次数可后续扩展

        return tags

    # ---------- 读标签 ----------
    def read_tag(
        self,
        epc: str,
        bank: int = TagBank.EPC,
        start_word: int = 0,
        num_words: int = 2,
        password: bytes = b"\x00\x00\x00\x00",
    ) -> bytes:
        """读取标签存储区数据.

        Args:
            epc: 目标标签 EPC（十六进制字符串，如 '3008...0001'）。
            bank: 存储区 (0=RESERVED, 1=EPC, 2=TID, 3=USER)。
            start_word: 起始字地址（16-bit word）。
            num_words: 读取字数（最大 255）。
            password: 访问密码（4 字节，默认全 0）。

        Returns:
            读取到的原始字节数据。
        """
        epc_bytes = bytes.fromhex(epc)
        if len(password) != 4:
            raise ValueError("password 必须为 4 字节")

        # 命令数据格式: Password(4) + Bank(1) + StartWord(2) + NumWords(1)
        # 高位在前（大端）
        data = (password
                + bytes([bank & 0x03])
                + bytes([(start_word >> 8) & 0xFF, start_word & 0xFF])
                + bytes([num_words & 0xFF]))
        # EPC 拼在后面（不同型号协议有差异，UHFReader288 通常放在 Data 开头）
        # 一些实现是: Password(4) + Bank(1) + StartWord(2) + NumWords(1) + EPC
        data_full = data + epc_bytes

        resp = self.client.send_command(Cmd.READ_TAG, data_full)

        # 响应 Data 首字节通常是 ErrorCode（已在 UhfClient 中 check 过）
        # 剩余的就是读取到的数据
        return resp.data

    # ---------- 写标签 ----------
    def write_tag(
        self,
        epc: str,
        bank: int = TagBank.EPC,
        start_word: int = 0,
        write_data: bytes = b"",
        password: bytes = b"\x00\x00\x00\x00",
    ) -> None:
        """向标签存储区写入数据.

        Args:
            epc: 目标标签 EPC（十六进制字符串）。
            bank: 存储区。
            start_word: 起始字地址。
            write_data: 要写入的数据（字节数必须是偶数，按 Word 对齐）。
            password: 访问密码（4 字节）。
        """
        epc_bytes = bytes.fromhex(epc)
        if len(password) != 4:
            raise ValueError("password 必须为 4 字节")
        if len(write_data) % 2 != 0:
            raise ValueError("write_data 必须按 2 字节（Word）对齐")

        num_words = len(write_data) // 2

        # 命令数据格式: Password(4) + Bank(1) + StartWord(2) + NumWords(1) + Data + EPC
        data = (password
                + bytes([bank & 0x03])
                + bytes([(start_word >> 8) & 0xFF, start_word & 0xFF])
                + bytes([num_words & 0xFF])
                + write_data
                + epc_bytes)

        self.client.send_command(Cmd.WRITE_TAG, data)

    # ---------- 灭活标签 ----------
    def kill_tag(self, epc: str, kill_password: bytes = b"\x00\x00\x00\x00") -> None:
        """灭活（销毁）指定标签.

        注意：灭活是不可逆操作！

        Args:
            epc: 目标标签 EPC。
            kill_password: Kill 密码（4 字节）。
        """
        epc_bytes = bytes.fromhex(epc)
        if len(kill_password) != 4:
            raise ValueError("kill_password 必须为 4 字节")

        data = kill_password + epc_bytes
        self.client.send_command(Cmd.KILL_TAG, data)

    # ---------- 缓存操作 ----------
    def reset_inventory_buffer(self) -> None:
        """清空盘存缓存."""
        self.client.send_command(Cmd.RESET_BUFFER)

    def get_buffer_tag_count(self) -> int:
        """读取缓存中已盘存标签数量."""
        resp = self.client.send_command(Cmd.GET_BUFFER_COUNT)
        if len(resp.data) < 1:
            raise UhfError(f"缓存计数响应不足: {resp.data.hex()}")
        return resp.data[0]
