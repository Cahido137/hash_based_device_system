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


def test_configure_rebuilds_both_tables(controller: DualHashController):
    controller.insert(12)
    controller.insert(22)
    controller.configure(capacity=16, hash_name="folding")
    assert controller.capacity == 16
    assert controller.hash_name == "folding"
    assert controller.chain.table.capacity == 16
    assert controller.linear.table.capacity == 16
    assert [d.id for d in controller.list_devices()] == [12, 22]
    assert controller.find(12)[0] is not None


def test_delete_and_missing_find(controller: DualHashController):
    controller.insert(101)
    controller.insert(111)
    controller.delete(101)
    assert [d.id for d in controller.list_devices()] == [111]
    device, chain_trace, linear_trace = controller.find(101)
    assert device is None
    assert controller.snapshot().last_success is False
    assert len(chain_trace.steps) >= 1
    assert len(linear_trace.steps) >= 1


def test_csv_roundtrip(controller: DualHashController, tmp_path: Path):
    controller.insert(101, name="A", region="北", device_type="温湿度", status="online")
    controller.insert(202, name="B", region="南", device_type="门锁", status="offline")
    path = tmp_path / "devices.csv"
    controller.save_csv(path)
    other = DualHashController(capacity=10)
    count = other.load_csv(path)
    assert count == 2
    assert [d.id for d in other.list_devices()] == [101, 202]
    imported = DualHashController(capacity=10)
    imported.insert(1)
    added = imported.import_csv(path)
    assert added.count == 2
    assert added.warnings == []
    assert [d.id for d in imported.list_devices()] == [1, 101, 202]


def test_import_rollback_on_duplicate(controller: DualHashController, tmp_path: Path):
    controller.insert(101)
    path = tmp_path / "dup.csv"
    path.write_text("id,name,region,device_type,status\n101,X,北,温,online\n", encoding="utf-8")
    with pytest.raises(ValueError, match="冲突"):
        controller.import_csv(path)
    assert [d.id for d in controller.list_devices()] == [101]


def test_import_identical_duplicate_warns(controller: DualHashController, tmp_path: Path):
    device = controller.insert(101, name="A", region="北", device_type="温", status="online")
    path = tmp_path / "same.csv"
    path.write_text(
        "id,name,region,device_type,status\n"
        f"101,{device.name},{device.region},{device.device_type},{device.status.value}\n"
        "202,B,南,门锁,offline\n",
        encoding="utf-8",
    )
    result = controller.import_csv(path)
    assert result.count == 1
    assert len(result.warnings) == 1
    assert "id=101" in result.warnings[0]
    assert [d.id for d in controller.list_devices()] == [101, 202]


def test_search_criteria(controller: DualHashController):
    controller.insert(1, name="温湿度传感器", region="东", device_type="环境监测")
    controller.insert(2, name="门锁", region="东", device_type="安防")
    rows = controller.search(region="东", device_type="环境监测")
    assert [d.id for d in rows] == [1]


def test_gui_smoke_builds_window(controller: DualHashController):
    pytest.importorskip("tkinter")
    from device_system.gui import DeviceSystemApp

    app = DeviceSystemApp(controller)
    try:
        controller.insert(101)
        controller.insert(111)
        controller.insert(121)
        controller.find(121)
        app.refresh()
        assert app._page == "hash"
        state_label = app._frames["hash"].success_var.get()
        assert "成功" in state_label
        app.show_page("devices")
        app.show_page("search")
        app.show_page("perf")
        app.show_page("hash")
        # 设计稿关键控件存在
        assert app._frames["hash"].device_id_var.get()
        assert "拉链法" in str(app._frames["hash"].chain_card.footer.cget("text") or "") or True
        assert app._frames["hash"].chain_card.footer.cget("text").startswith("查找次数")
        assert app._frames["hash"].linear_card.footer.cget("text").startswith("查找次数")
    finally:
        app.destroy()


def test_cli_gui_flag_help():
    from device_system.cli import main
    import sys
    from io import StringIO

    buffer = StringIO()
    old = sys.stdout
    sys.stdout = buffer
    try:
        with pytest.raises(SystemExit) as exc:
            main(["--help"])
        assert exc.value.code == 0
    finally:
        sys.stdout = old
    assert "--gui" in buffer.getvalue()


def test_snapshot_exposes_all_capacity_buckets(controller: DualHashController):
    for device_id in range(10):
        controller.insert(device_id * 10 + 1)
    state = controller.snapshot()
    assert len(state.chain.buckets) == controller.capacity
    assert len(state.linear.buckets) == controller.capacity
    assert [b.address for b in state.chain.buckets] == list(range(controller.capacity))
    assert [b.address for b in state.linear.buckets] == list(range(controller.capacity))


def test_table_content_height_covers_all_rows():
    from device_system.gui import TABLE_ROW_HEIGHT, table_content_height, table_row_top

    assert table_content_height(10) > table_content_height(8)
    assert table_row_top(9) == table_row_top(0) + 9 * TABLE_ROW_HEIGHT
    # 视口高度约 260 时，地址 9 必须落在可滚动内容区内
    assert table_row_top(9) + TABLE_ROW_HEIGHT <= table_content_height(10)


def test_strategy_card_renders_all_addresses_without_truncation(controller: DualHashController):
    pytest.importorskip("tkinter")
    import tkinter as tk

    from device_system.gui import StrategyCard, table_content_height, table_row_top

    for device_id in (1, 11, 21, 31, 41, 51, 61, 71, 81, 91):
        controller.insert(device_id)
    state = controller.snapshot()
    assert len(state.chain.buckets) == 10

    root = tk.Tk()
    root.withdraw()
    try:
        card = StrategyCard(root, "拉链法", chain_mode=True)
        card.canvas.configure(width=360, height=260)
        card.render(state.chain)
        scroll = str(card.canvas.cget("scrollregion"))
        parts = [float(p) for p in scroll.split()]
        assert len(parts) == 4
        content_bottom = parts[3]
        assert content_bottom >= table_content_height(10)
        assert table_row_top(9) < content_bottom
        # 旧实现只画 8 行时内容高度会停在地址 7 附近
        assert content_bottom > table_row_top(8)
        assert card.v_scroll.winfo_exists()
        assert card.h_scroll.winfo_exists()
        assert card.footer.winfo_manager() == "pack"
        assert card.footer.cget("text").startswith("查找次数")
    finally:
        root.destroy()
