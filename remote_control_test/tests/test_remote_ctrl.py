"""遥控器业务层测试."""

import sys
import struct
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from remote_ctrl.remote_ctrl import (
    RemoteCtrl, KeyState,
    Word1Bit, Word2Bit, Word3Bit,
    REGISTER_WORD1, REGISTER_WORD2, REGISTER_WORD3,
)


class TestRegisterAddresses:
    """寄存器地址常量正确."""

    def test_addresses_zero_based(self):
        assert REGISTER_WORD1 == 0  # PLC 40001
        assert REGISTER_WORD2 == 1  # PLC 40002
        assert REGISTER_WORD3 == 2  # PLC 40003


class TestBitMasks:
    """位掩码定义验证."""

    def test_word1_bits(self):
        assert Word1Bit.ESTOP    == 0x0100  # bit8
        assert Word1Bit.UP       == 0x0200  # bit9
        assert Word1Bit.DOWN     == 0x0400  # bit10
        assert Word1Bit.LEFT     == 0x0800  # bit11
        assert Word1Bit.RIGHT    == 0x1000  # bit12
        assert Word1Bit.SPEED_UP == 0x2000  # bit13
        assert Word1Bit.SPEED_DN == 0x4000  # bit14
        assert Word1Bit.DOOR_A   == 0x8000  # bit15
        assert Word1Bit.COMM_OK  == 0x0080  # bit7 (LOW byte)

    def test_word2_bits(self):
        assert Word2Bit.DOOR_B == 0x01
        assert Word2Bit.DOOR_C == 0x02
        assert Word2Bit.DOOR_D == 0x04

    def test_word3_bits(self):
        assert Word3Bit.START == 0x02  # bit1


class TestParseKeys:
    """寄存器值 → 按键状态解析."""

    def test_all_keys_released(self):
        """全 0 → 所有按键未按下，通讯状态位按值."""
        keys = RemoteCtrl.parse_keys(0, 0, 0)
        assert isinstance(keys, KeyState)
        assert keys.estop is False
        assert keys.up is False
        assert keys.down is False
        assert keys.comm_ok is False
        assert keys.door_b is False
        assert keys.start is False
        assert keys.heartbeat_raw == 0

    def test_estop_pressed(self):
        """急停按下（bit8 = 1）."""
        word1 = Word1Bit.ESTOP
        keys = RemoteCtrl.parse_keys(word1, 0, 0)
        assert keys.estop is True
        assert keys.up is False
        assert keys.down is False

    def test_direction_keys(self):
        """方向键同时按下."""
        word1 = Word1Bit.UP | Word1Bit.LEFT | Word1Bit.RIGHT
        keys = RemoteCtrl.parse_keys(word1, 0, 0)
        assert keys.up is True
        assert keys.left is True
        assert keys.right is True
        assert keys.down is False

    def test_comm_ok(self):
        """通讯状态位=1."""
        word1 = Word1Bit.COMM_OK
        keys = RemoteCtrl.parse_keys(word1, 0, 0)
        assert keys.comm_ok is True

    def test_heartbeat_low_byte(self):
        """心跳计数器占 word1 低字节."""
        word1 = 0x0042  # 低字节 0x42
        keys = RemoteCtrl.parse_keys(word1, 0, 0)
        assert keys.heartbeat_raw == 0x42

    def test_door_bcd(self):
        """B/C/D 门."""
        word2 = Word2Bit.DOOR_B | Word2Bit.DOOR_D
        keys = RemoteCtrl.parse_keys(0, word2, 0)
        assert keys.door_b is True
        assert keys.door_c is False
        assert keys.door_d is True

    def test_start(self):
        """START 键."""
        word3 = Word3Bit.START
        keys = RemoteCtrl.parse_keys(0, 0, word3)
        assert keys.start is True

    def test_complex_state(self):
        """综合状态: 前进+加速+通讯正常+心跳低字节+B门+C门+START."""
        # 注意: 心跳计数器占低字节 bit0-6, bit7 是 comm_ok
        # 所以低字节整体读为 0xB7 = 0x80(comm_ok) | 0x37(heartbeat)
        word1 = Word1Bit.UP | Word1Bit.SPEED_UP | Word1Bit.COMM_OK | 0x37
        word2 = Word2Bit.DOOR_B | Word2Bit.DOOR_C
        word3 = Word3Bit.START
        keys = RemoteCtrl.parse_keys(word1, word2, word3)

        assert keys.up is True
        assert keys.speed_up is True
        assert keys.comm_ok is True
        # 心跳只占 bit0~6（0x7F），0xB7 & 0x7F = 0x37 = 55
        assert keys.heartbeat_raw == 0x37
        assert keys.door_b is True
        assert keys.door_c is True
        assert keys.door_d is False
        assert keys.start is True
        assert keys.down is False
        assert keys.door_a is False


class TestHeartbeatDelta:
    """心跳增量追踪."""

    def test_increment(self):
        from conftest import MockSerial
        from remote_ctrl.crc import append_crc

        # 第一次: word1=0x0001, 4 个寄存器
        resp1 = append_crc(bytes([5, 0x03, 8]) + struct.pack(">HHHH", 0x0001, 0, 0, 0))
        # 第二次: word1=0x0005 (增量4), 4 个寄存器
        resp2 = append_crc(bytes([5, 0x03, 8]) + struct.pack(">HHHH", 0x0005, 0, 0, 0))

        mock = MockSerial()
        mock.default_response = resp1  # 先给 resp1

        ctrl = RemoteCtrl(port="MOCK", slave_id=5)
        with patch.object(ctrl.client, "_ser", mock):
            d1 = ctrl.read_all()
            assert d1.keys.heartbeat_raw == 1
            assert d1.keys.heartbeat_delta == 0

            mock.default_response = resp2
            d2 = ctrl.read_all()
            assert d2.keys.heartbeat_raw == 5
            assert d2.keys.heartbeat_delta == 4
