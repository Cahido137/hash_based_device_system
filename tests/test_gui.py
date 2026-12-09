"""图形界面控制器与窗口冒烟测试。"""

from pathlib import Path

import pytest

from device_system.gui_controller import DualHashController
from device_system.model import Device, Status


@pytest.fixture
def controller() -> DualHashController:
    return DualHashController(capacity=10, hash_name="remainder")


def test_dual_insert_keeps_tables_synced(controller: DualHashController):
    for device_id in (101, 111, 121):
        controller.insert(device_id)
    assert [d.id for d in controller.list_devices()] == [101, 111, 121]
    assert controller.chain.table.size == 3
    assert controller.linear.table.size == 3
    # 除留余数下三者均落在地址 1；拉链同桶，线性探测顺延
    chain_ids = [device.id for address, device in controller.chain.table.entries() if address == 1]
    assert chain_ids == [101, 111, 121]
    slots = {
        address: device.id
        for address, device in controller.linear.table.entries()
    }
    assert slots[1] == 101
    assert slots[2] == 111
    assert slots[3] == 121


def test_find_101_111_121_comparison(controller: DualHashController):
    for device_id in (101, 111, 121):
        controller.insert(device_id, name="温湿度传感器", device_type="环境监测")
    device, chain_trace, linear_trace = controller.find(121)
    assert device is not None
    assert device.id == 121
    assert len(chain_trace.steps) == 3
    assert len(linear_trace.steps) == 3
    state = controller.snapshot()
    assert state.conflict_devices == 2
    assert abs(state.chain.load_factor - 0.30) < 1e-9
    assert state.chain.search_count == 3
    assert state.linear.search_count == 3
    assert state.last_success is True
    assert state.last_result.name == "温湿度传感器"
    # 拉链：同地址链上 101/111 为 visited，121 为 hit
    bucket = state.chain.buckets[1]
    assert bucket.device_ids == [101, 111, 121]
    assert bucket.states == ["visited", "visited", "hit"]
    # 线性：地址 1/2 visited，3 hit
    assert state.linear.buckets[1].states == ["visited"]
    assert state.linear.buckets[2].states == ["visited"]
    assert state.linear.buckets[3].states == ["hit"]


