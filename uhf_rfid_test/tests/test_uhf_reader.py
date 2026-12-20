"""UhfReader 业务层单元测试（Mock UhfClient）."""

from unittest.mock import MagicMock

import pytest

from uhf_rfid.uhf_client import Cmd, UhfFrame
from uhf_rfid.uhf_reader import ReaderConfig, TagInfo, TagBank, UhfReader


# ---------- 辅助函数 ----------
def _frame(cmd: int, data: bytes = b"", address: int = 0x00) -> UhfFrame:
    """构造 UhfFrame，模拟 UhfClient 已剥离 ErrorCode 后的纯数据."""
    return UhfFrame(address=address, cmd=cmd, data=data)


def _setup_reader(client_return_frames: dict) -> UhfReader:
    """创建 Mock UhfClient 和 UhfReader.

    Args:
        client_return_frames: {cmd: UhfFrame} 映射，client.send_command 返回对应帧。
                              构造的 UhfFrame.data 应为"已剥离 ErrorCode 后的纯数据"。
    """
    mock_client = MagicMock()
    mock_client.reader_address = 0x00

    def _send_cmd(cmd, *args, **kwargs):
        return client_return_frames.get(cmd, _frame(cmd, b""))

    mock_client.send_command.side_effect = _send_cmd
    return UhfReader(mock_client)


# ---------- 读写器设置 ----------
class TestReaderConfig:
    def test_get_firmware_version(self):
        # 纯数据: Major(0x01) + Minor(0x0C) = v1.12
        reader = _setup_reader({
            Cmd.GET_FIRMWARE: _frame(Cmd.GET_FIRMWARE, bytes([0x01, 0x0C]))
        })
        ver = reader.get_firmware_version()
        assert ver == "v1.12"

    def test_get_firmware_version_v203(self):
        reader = _setup_reader({
            Cmd.GET_FIRMWARE: _frame(Cmd.GET_FIRMWARE, bytes([0x02, 0x03]))
        })
        assert reader.get_firmware_version() == "v2.3"

    def test_get_reader_info(self):
        reader = _setup_reader({
            Cmd.GET_FIRMWARE: _frame(Cmd.GET_FIRMWARE, bytes([0x01, 0x0C])),
            Cmd.GET_OUTPUT_POWER: _frame(Cmd.GET_OUTPUT_POWER, bytes([0x14])),  # 20dBm
            Cmd.GET_WORK_ANT: _frame(Cmd.GET_WORK_ANT, bytes([0x00])),
        })
        cfg = reader.get_reader_info()
        assert isinstance(cfg, ReaderConfig)
        assert cfg.firmware_major == 1
        assert cfg.firmware_minor == 12
        assert cfg.output_power == 20
        assert cfg.working_antenna == 0
        assert cfg.reader_address == 0x00
        assert cfg.firmware_version == "v1.12"


class TestPower:
    def test_set_output_power(self):
        reader = _setup_reader({Cmd.SET_OUTPUT_POWER: _frame(Cmd.SET_OUTPUT_POWER)})
        reader.set_output_power(20)
        reader.client.send_command.assert_called_once_with(
            Cmd.SET_OUTPUT_POWER, bytes([20])
        )

    def test_set_output_power_invalid(self):
        reader = _setup_reader({})
        with pytest.raises(ValueError):
            reader.set_output_power(-1)
        with pytest.raises(ValueError):
            reader.set_output_power(34)

    def test_get_output_power(self):
        reader = _setup_reader({
            Cmd.GET_OUTPUT_POWER: _frame(Cmd.GET_OUTPUT_POWER, bytes([0x15]))  # 21dBm
        })
        assert reader.get_output_power() == 21


class TestAntenna:
    def test_set_work_antenna(self):
        reader = _setup_reader({Cmd.SET_WORK_ANT: _frame(Cmd.SET_WORK_ANT)})
        reader.set_work_antenna(2)
        reader.client.send_command.assert_called_once_with(
            Cmd.SET_WORK_ANT, bytes([2])
        )

    def test_get_work_antenna(self):
        reader = _setup_reader({
            Cmd.GET_WORK_ANT: _frame(Cmd.GET_WORK_ANT, bytes([0x01]))
        })
        assert reader.get_work_antenna() == 1

    def test_set_work_antenna_invalid(self):
        reader = _setup_reader({})
        with pytest.raises(ValueError):
            reader.set_work_antenna(4)


class TestTemperature:
    def test_positive(self):
        # 纯数据: PlusMinus(0x01=零上) + Temp(0x32=50)
        reader = _setup_reader({
            Cmd.GET_TEMPERATURE: _frame(Cmd.GET_TEMPERATURE, bytes([0x01, 0x32]))
        })
        assert reader.get_temperature() == 50  # 0x32

    def test_negative(self):
        # 纯数据: PlusMinus(0x00=零下) + Temp(0x0A=10)
        reader = _setup_reader({
            Cmd.GET_TEMPERATURE: _frame(Cmd.GET_TEMPERATURE, bytes([0x00, 0x0A]))
        })
        assert reader.get_temperature() == -10


# ---------- 盘存 ----------
class TestInventory:
    def test_parse_two_tags(self):
        """解析有两张标签的盘存响应（纯 EPC 数组格式，对齐厂家 SDK）."""
        # 盘存纯数据格式（Inventory_G2）:
        #   Tag1: EPCLen(6) + EPC(6B) + RSSI(0xED=-19dBm)
        #   Tag2: EPCLen(6) + EPC(6B) + RSSI(0xE8=-24dBm)
        # 无前缀、无分隔，连续排列
        tag1 = bytes([
            6, 0x30, 0x08, 0x33, 0xB2, 0xDD, 0xD9,  # EPC
            0xED,                                      # RSSI=-19
        ])
        tag2 = bytes([
            6, 0x30, 0x08, 0x33, 0xB2, 0xDD, 0xDA,  # 另一个 EPC
            0xE8,                                      # RSSI=-24
        ])
        data = tag1 + tag2  # 纯数组，无前缀！
        resp = _frame(Cmd.INVENTORY, data)

        tags = UhfReader._parse_inventory_response(resp)
        assert len(tags) == 2
        assert isinstance(tags[0], TagInfo)
        assert tags[0].epc == "300833B2DDD9"
        assert tags[0].rssi == -19
        assert tags[1].rssi == -24

    def test_inventory_empty(self):
        reader = _setup_reader({
            Cmd.INVENTORY: _frame(Cmd.INVENTORY, b"")
        })
        tags = reader.inventory()
        assert tags == []

    def test_parse_buffer_response(self):
        """测试缓存读回格式（每标签多 ReadCount + 2 字节）."""
        # 缓存格式: EPCLen + EPC + RSSI + ReadCount + 2pad
        tag1 = bytes([
            6, 0x30, 0x08, 0x33, 0xB2, 0xDD, 0xD9,
            0xED,  # RSSI=-19
            0x05,  # ReadCount
            0x00, 0x00,  # pad
        ])
        tag2 = bytes([
            6, 0x30, 0x08, 0x33, 0xB2, 0xDD, 0xDA,
            0xE8,  # RSSI=-24
            0x03,  # ReadCount
            0x00, 0x00,  # pad
        ])
        data = tag1 + tag2
        resp = _frame(Cmd.GET_BUFFER, data)
        tags = UhfReader._parse_buffer_response(resp)
        assert len(tags) == 2
        assert tags[0].epc == "300833B2DDD9"
        assert tags[0].rssi == -19


# ---------- 数据模型 ----------
class TestDataModels:
    def test_tag_info(self):
        t = TagInfo(
            epc="300833B2DDD9",
            epc_bytes=bytes.fromhex("300833B2DDD9"),
            rssi=-20,
            antenna=0,
        )
        assert t.epc_length == 6
        assert t.to_dict()["epc"] == "300833B2DDD9"
        assert t.to_dict()["rssi"] == -20

    def test_reader_config(self):
        cfg = ReaderConfig(firmware_major=2, firmware_minor=3)
        assert cfg.firmware_version == "v2.3"


# ---------- 读写标签（参数校验） ----------
class TestReadWriteTagValidation:
    def test_write_tag_odd_length(self):
        reader = _setup_reader({})
        with pytest.raises(ValueError, match="对齐"):
            reader.write_tag("300833B2DDD9", write_data=b"\x01")

    def test_kill_tag_password_length(self):
        reader = _setup_reader({})
        with pytest.raises(ValueError, match="4 字节"):
            reader.kill_tag("300833B2DDD9", kill_password=b"\x00\x00")
