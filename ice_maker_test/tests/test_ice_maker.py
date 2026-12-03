"""IceMaker 高层 API 测试."""

from unittest.mock import MagicMock, call

import pytest

from ice_maker_protocol.ice_maker import (
    DispenseStatus,
    IceMaker,
    IceMakerStatus,
    MachineState,
    REGISTER_MAP,
)


@pytest.fixture
def maker():
    client = MagicMock()
    return IceMaker(client)


class TestRegisterMap:
    def test_all_registers_defined(self):
        for addr in range(1, 19):
            assert addr in REGISTER_MAP, f"寄存器 {addr} 未定义"

    def test_register_names(self):
        assert REGISTER_MAP[1]["name"] == "高水位状态"
        assert REGISTER_MAP[3]["name"] == "冰满"
        assert REGISTER_MAP[7]["name"] == "开关机"
        assert REGISTER_MAP[10]["name"] == "出冰电磁阀"
        assert REGISTER_MAP[14]["name"] == "单次时间出冰"
        assert REGISTER_MAP[16]["name"] == "故障复位操作"
        assert REGISTER_MAP[17]["name"] == "单次重量出冰"
        assert REGISTER_MAP[18]["name"] == "出冰完成状态"

    def test_readonly_registers(self):
        for addr in [1, 2, 3, 4, 5, 6, 8, 9, 15, 18]:
            assert "W" not in REGISTER_MAP[addr]["rw"]

    def test_writable_registers(self):
        for addr in [7, 10, 11, 12, 13, 14, 16, 17]:
            assert "W" in REGISTER_MAP[addr]["rw"]


class TestIceMakerControl:
    def test_power_on(self, maker):
        maker.power_on()
        maker.client.write_single_register.assert_called_once_with(7, 1)

    def test_power_off(self, maker):
        maker.power_off()
        maker.client.write_single_register.assert_called_once_with(7, 0)

    def test_open_ice_valve(self, maker):
        maker.open_ice_valve()
        maker.client.write_single_register.assert_called_once_with(10, 1)

    def test_close_ice_valve(self, maker):
        maker.close_ice_valve()
        maker.client.write_single_register.assert_called_once_with(10, 0)

    def test_open_water_inlet(self, maker):
        maker.open_water_inlet()
        maker.client.write_single_register.assert_called_once_with(11, 1)

    def test_close_water_inlet(self, maker):
        maker.close_water_inlet()
        maker.client.write_single_register.assert_called_once_with(11, 0)

    def test_open_water_pump1(self, maker):
        maker.open_water_pump1()
        maker.client.write_single_register.assert_called_once_with(12, 1)

    def test_close_water_pump1(self, maker):
        maker.close_water_pump1()
        maker.client.write_single_register.assert_called_once_with(12, 0)

    def test_open_water_pump3(self, maker):
        maker.open_water_pump3()
        maker.client.write_single_register.assert_called_once_with(13, 1)

    def test_close_water_pump3(self, maker):
        maker.close_water_pump3()
        maker.client.write_single_register.assert_called_once_with(13, 0)

    def test_dispense_by_time(self, maker):
        # 2 秒 = 0x0014 = 20
        maker.dispense_by_time(20)
        maker.client.write_single_register.assert_called_once_with(14, 20)

    def test_dispense_by_time_infinite(self, maker):
        maker.dispense_by_time(0)
        maker.client.write_single_register.assert_called_once_with(14, 0)

    def test_dispense_by_time_invalid(self, maker):
        with pytest.raises(ValueError):
            maker.dispense_by_time(0x10000)

    def test_dispense_by_weight(self, maker):
        maker.dispense_by_weight(100)
        maker.client.write_single_register.assert_called_once_with(17, 100)

    def test_dispense_by_weight_too_low(self, maker):
        with pytest.raises(ValueError, match="不能低于 20g"):
            maker.dispense_by_weight(19)

    def test_dispense_by_weight_minimum(self, maker):
        # 20g 是最小值
        maker.dispense_by_weight(20)
        maker.client.write_single_register.assert_called_once_with(17, 20)

    def test_reset_fault(self, maker):
        maker.reset_fault()
        maker.client.write_single_register.assert_called_once_with(16, 1)


class TestIceMakerStatus:
    def test_read_status(self, maker):
        # 模拟连续读取 1~13 + 15 + 18
        block1 = [0, 1, 0, 0, 0, 0, 1, 1, 1, 0, 0, 0, 0]
        maker.client.read_holding_registers.side_effect = [block1, [0], [1]]
        s = maker.read_status()
        assert s.power == 1
        assert s.is_on is True
        assert s.high_water == 0
        assert s.low_water == 1
        assert s.ice_full == 0
        assert s.compressor == 1
        assert s.motor == 1
        assert s.ice_valve == 0
        assert s.ice_full_switch_fault == 0
        assert s.dispense_status == 1

    def test_status_has_fault(self):
        s = IceMakerStatus(water_inlet_fault=1)
        assert s.has_fault is True
        assert "进水故障" in s.faults_text

    def test_status_no_fault(self):
        s = IceMakerStatus()
        assert s.has_fault is False
        assert s.faults_text == []

    def test_status_dispense_timeout_fault(self):
        s = IceMakerStatus(dispense_status=DispenseStatus.TIMEOUT)
        assert s.has_fault is True
        assert "出冰超时异常" in s.faults_text

    def test_status_to_dict(self):
        s = IceMakerStatus(power=1, ice_full=1)
        d = s.to_dict()
        assert d["power"] == 1
        assert d["is_on"] is True
        assert d["ice_full"] == 1


class TestIceMakerRegisterAccess:
    def test_read_register(self, maker):
        maker.client.read_holding_registers.return_value = [1]
        val = maker.read_register(10)
        assert val == 1
        maker.client.read_holding_registers.assert_called_once_with(10, 1)

    def test_read_unknown_register(self, maker):
        with pytest.raises(ValueError):
            maker.read_register(99)

    def test_write_register(self, maker):
        maker.write_register(10, 1)
        maker.client.write_single_register.assert_called_once_with(10, 1)

    def test_write_readonly_register(self, maker):
        with pytest.raises(ValueError, match="只读"):
            maker.write_register(1, 1)

    def test_write_unknown_register(self, maker):
        with pytest.raises(ValueError):
            maker.write_register(99, 1)


class TestEnums:
    def test_dispense_status(self):
        assert DispenseStatus.NONE == 0
        assert DispenseStatus.SUCCESS == 1
        assert DispenseStatus.TIMEOUT == 2

    def test_machine_state(self):
        assert MachineState.OFF == 0
        assert MachineState.ON == 1
