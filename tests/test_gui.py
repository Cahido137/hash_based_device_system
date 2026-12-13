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
    assert controller.probe.table.size == 3
    # 除留余数下三者均落在地址 1；拉链同桶，线性探测顺延
    chain_ids = [device.id for address, device in controller.chain.table.entries() if address == 1]
    assert chain_ids == [101, 111, 121]
    slots = {
        address: device.id
        for address, device in controller.probe.table.entries()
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
    assert state.probe.search_count == 3
    assert state.last_success is True
    assert state.last_result.name == "温湿度传感器"
    # 拉链：同地址链上 101/111 为 visited，121 为 hit
    bucket = state.chain.buckets[1]
    assert bucket.device_ids == [101, 111, 121]
    assert bucket.states == ["visited", "visited", "hit"]
    # 线性：地址 1/2 visited，3 hit
    assert state.probe.buckets[1].states == ["visited"]
    assert state.probe.buckets[2].states == ["visited"]
    assert state.probe.buckets[3].states == ["hit"]


def test_configure_rebuilds_both_tables(controller: DualHashController):
    controller.insert(12)
    controller.insert(22)
    controller.configure(capacity=16, hash_name="folding")
    assert controller.capacity == 16
    assert controller.hash_name == "folding"
    assert controller.chain.table.capacity == 16
    assert controller.probe.table.capacity == 16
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
        # 设计稿关键控件存在；设备编号默认可为空，查找同步后再填
        assert hasattr(app._frames["hash"], "device_id_var")
        assert app._frames["hash"].chain_card.title_label.cget("text") == "拉链法"
        assert app._frames["hash"].chain_card.footer.cget("text") == "查找次数：3"
        assert app._frames["hash"].probe_card.footer.cget("text") == "查找次数：3"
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
    assert len(state.probe.buckets) == controller.capacity
    assert [b.address for b in state.chain.buckets] == list(range(controller.capacity))
    assert [b.address for b in state.probe.buckets] == list(range(controller.capacity))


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


def test_import_100_auto_expands_without_tombstone_residue(controller: DualHashController):
    path = Path("experiments/sample-import-100.csv")
    result = controller.import_csv(path)
    assert result.count == 100
    assert controller.chain.table.size == 100
    assert controller.probe.table.size == 100
    assert controller.capacity >= 100
    assert controller.chain.table.capacity == controller.capacity
    assert controller.probe.table.capacity == controller.capacity
    assert len(controller.list_devices()) == 100
    state = controller.snapshot()
    assert len(state.input_ids) == 100
    # 成功导入后不应因回滚残留而出现「整表删除标记」
    deleted = sum(1 for b in state.probe.buckets if b.states == ["deleted"])
    occupied = sum(1 for b in state.probe.buckets if b.device_ids)
    assert occupied == 100
    assert deleted == 0


def test_import_failure_keeps_tables_synced(controller: DualHashController, tmp_path: Path):
    controller.insert(1)
    # 构造会在解析后写入阶段失败的场景已较少；用冲突触发失败，确认无残留不同步
    path = tmp_path / "conflict.csv"
    path.write_text(
        "id,name,region,device_type,status\n"
        "1,不同名字,北,温,online\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="冲突"):
        controller.import_csv(path)
    assert [d.id for d in controller.list_devices()] == [1]
    assert controller.chain.table.size == 1
    assert controller.probe.table.size == 1
    assert controller.chain.find(1) is not None
    assert controller.probe.find(1) is not None


def test_delete_keeps_dual_tables_and_list_synced(controller: DualHashController):
    for device_id in (101, 111, 121):
        controller.insert(device_id)
    controller.delete(111)
    assert [d.id for d in controller.list_devices()] == [101, 121]
    assert controller.chain.table.size == 2
    assert controller.probe.table.size == 2
    assert controller.chain.find(111) is None
    assert controller.probe.find(111) is None
    state = controller.snapshot()
    assert state.input_ids == [101, 121]
    # 线性探测在删除位保留 tombstone，仅该地址显示删除标记
    deleted_addrs = [b.address for b in state.probe.buckets if b.states == ["deleted"]]
    assert deleted_addrs == [2]
    occupied_ids = [b.device_ids[0] for b in state.probe.buckets if b.device_ids]
    assert occupied_ids == [101, 121]


def test_wheel_delta_macos_and_windows():
    from device_system.gui import wheel_delta

    assert wheel_delta(type("E", (), {"num": 4, "delta": 0})()) == -1
    assert wheel_delta(type("E", (), {"num": 5, "delta": 0})()) == 1
    assert wheel_delta(type("E", (), {"num": None, "delta": 120})()) == -1
    assert wheel_delta(type("E", (), {"num": None, "delta": -240})()) == 2
    # macOS 触控板常见 ±1，应按绝对值跟手
    assert wheel_delta(type("E", (), {"num": None, "delta": 1})()) == -1
    assert wheel_delta(type("E", (), {"num": None, "delta": -3})()) == 3


def test_scrollable_frame_and_page_wheel_targets():
    pytest.importorskip("tkinter")
    import tkinter as tk
    from tkinter import ttk

    from device_system.gui import (
        DeviceSystemApp,
        HashBuildView,
        ScrollableFrame,
        StrategyCard,
        wheel_targets,
        wheel_delta,
    )
    from device_system.gui_controller import DualHashController

    app = DeviceSystemApp(DualHashController(capacity=8, hash_name="remainder"))
    app.withdraw()
    try:
        host = ttk.Frame(app)
        host.pack()
        frame = ScrollableFrame(host)
        frame.pack(fill="both", expand=True)
        inner_label = tk.Label(frame.inner, text="content")
        inner_label.pack()
        frame.inner.update_idletasks()
        frame.update_scrollregion()
        assert frame.canvas.winfo_exists()
        assert getattr(frame, "_wheel_target") is frame.canvas
        assert getattr(frame.canvas, "_wheel_target") is frame.canvas
        assert getattr(frame.v_scroll, "_wheel_target") is frame.canvas
        assert frame.canvas.cget("scrollregion")

        card = StrategyCard(host, "拉链法", chain_mode=True)
        assert getattr(card, "_wheel_target") is card.canvas
        assert getattr(card.canvas, "_wheel_target") is card.canvas
        assert getattr(card.v_scroll, "_wheel_target") is card.canvas
        assert getattr(card.h_scroll, "_wheel_target") is card.canvas
        assert not hasattr(card, "_activate_mousewheel")
        assert not hasattr(card, "_deactivate_mousewheel")

        assert next(wheel_targets(card.canvas)) is card.canvas
        assert next(wheel_targets(card.v_scroll)) is card.canvas
        assert next(wheel_targets(inner_label)) is frame.canvas

        tree = ttk.Treeview(frame.inner)
        tree.pack()
        assert list(wheel_targets(tree)) == [tree, frame.canvas]

        hash_page = app._frames["hash"]
        assert isinstance(hash_page, HashBuildView)
        assert isinstance(hash_page.scroll, ScrollableFrame)
        assert getattr(hash_page.scroll.canvas, "_wheel_target") is hash_page.scroll.canvas
        for key in ("devices", "search", "perf"):
            assert hasattr(app._frames[key], "scroll")
            assert isinstance(app._frames[key].scroll, ScrollableFrame)

        target = hash_page.chain_card.canvas
        target.configure(scrollregion=(0, 0, 200, 2400))
        before = float(target.yview()[0])
        assert wheel_delta(type("E", (), {"num": 5, "delta": 0})()) == 1
        target.yview_scroll(1, "units")
        after = float(target.yview()[0])
        assert after >= before

        hash_page.scroll.update_scrollregion()
        assert hash_page.scroll.canvas.cget("scrollregion")
    finally:
        app.destroy()


def test_global_wheel_routing_prefers_strategy_canvas():
    pytest.importorskip("tkinter")
    import tkinter as tk

    from device_system.gui import DeviceSystemApp, wheel_targets
    from device_system.gui_controller import DualHashController

    app = DeviceSystemApp(DualHashController(capacity=8, hash_name="remainder"))
    app.withdraw()
    try:
        page = app._frames["hash"]
        chain = page.chain_card.canvas
        page_canvas = page.scroll.canvas
        assert list(wheel_targets(chain)) == [chain, page_canvas]
        assert list(wheel_targets(page.chain_card.h_scroll)) == [chain, page_canvas]
        # 页面空白区（scroll canvas 自身）滚整页
        assert list(wheel_targets(page_canvas)) == [page_canvas]
        # 结果表可以滚动时优先滚动自身。
        assert list(wheel_targets(page.result_tree)) == [page.result_tree, page_canvas]
    finally:
        app.destroy()

def test_configure_shrink_failure_keeps_both_tables_and_export(
    controller: DualHashController, tmp_path: Path
):
    """缩容迁移失败时双表、列表与导出必须与失败前一致。"""
    for device_id in (12, 22, 32, 42):
        controller.insert(device_id)
    before_ids = [d.id for d in controller.list_devices()]
    before_cap = controller.capacity
    before_hash = controller.hash_name
    from device_system.table import TableFull

    with pytest.raises(TableFull, match="已满"):
        controller.configure(capacity=2, hash_name="folding", grow_at=None)
    assert [d.id for d in controller.list_devices()] == before_ids
    assert controller.capacity == before_cap
    assert controller.hash_name == before_hash
    assert sorted(d.id for _, d in controller.chain.table.entries()) == before_ids
    assert sorted(d.id for _, d in controller.probe.table.entries()) == before_ids
    path = tmp_path / "export.csv"
    controller.save_csv(path)
    lines = path.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 1 + len(before_ids)


def test_update_rolls_back_chain_if_probe_fails(
    controller: DualHashController, monkeypatch: pytest.MonkeyPatch
):
    controller.insert(1, name="原名", region="东", device_type="环境监测", status="online")
    updated = Device(1, "新名", "西", "安防", Status.offline)

    def boom(device, trace=None):
        raise KeyError(device.id)

    monkeypatch.setattr(controller.probe, "update", boom)
    with pytest.raises(KeyError):
        controller.update(updated)
    assert controller.chain.find(1).name == "原名"
    assert controller.probe.find(1).name == "原名"
    assert controller.list_devices()[0].name == "原名"


def test_find_compares_full_device_fields(controller: DualHashController, monkeypatch: pytest.MonkeyPatch):
    controller.insert(5, name="A", region="北", device_type="温", status="online")
    mismatched = Device(5, "B", "南", "门", Status.offline)
    monkeypatch.setattr(controller.probe, "find", lambda key, trace=None: mismatched)
    with pytest.raises(RuntimeError, match="不一致"):
        controller.find(5)


def test_load_csv_duplicate_keeps_original(controller: DualHashController, tmp_path: Path):
    controller.insert(99, name="保留", region="中", device_type="环境监测", status="online")
    path = tmp_path / "dup_ids.csv"
    path.write_text(
        "id,name,region,device_type,status\n"
        "1,A,东,温,online\n"
        "1,B,西,门,offline\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="重复"):
        controller.load_csv(path)
    assert [d.id for d in controller.list_devices()] == [99]
    assert controller.chain.find(99) is not None
    assert controller.probe.find(99) is not None


def test_save_rejects_stale_baseline_when_file_changed(
    controller: DualHashController, tmp_path: Path
):
    controller.insert(101, name="A", region="北", device_type="温", status="online")
    path = tmp_path / "shared.csv"
    controller.save_csv(path)
    # 另一会话加载后写入新内容
    other = DualHashController(capacity=10)
    other.load_csv(path)
    other.insert(202, name="B", region="南", device_type="门", status="offline")
    other.save_csv(path)
    # 本会话仍持有旧快照，保存应被拒绝
    with pytest.raises(ValueError, match="其他会话|重新载入|另存"):
        controller.save_csv(path)
    # 重新载入后应可保存
    controller.load_csv(path)
    controller.save_csv(path)
    reloaded = DualHashController(capacity=10)
    assert reloaded.load_csv(path) == 2
    assert [d.id for d in reloaded.list_devices()] == [101, 202]


def test_configure_success_syncs_capacity_label(controller: DualHashController):
    controller.insert(1)
    controller.configure(capacity=8, hash_name="remainder", grow_at=0.75)
    # 成功路径后公式使用实际表容量
    assert controller.capacity == controller.chain.table.capacity
    assert str(controller.capacity) in controller.hash_label


def test_search_find_syncs_delete_target(controller: DualHashController):
    pytest.importorskip("tkinter")
    from device_system.gui import DeviceSystemApp

    for device_id in (101, 111, 121):
        controller.insert(device_id)
    app = DeviceSystemApp(controller)
    app.withdraw()
    try:
        # 模拟默认曾停留在 121 的误导场景
        app._frames["hash"].device_id_var.set("121")
        app._frames["search"].id_var.set("101")
        app._frames["search"]._find_id()
        assert app._frames["hash"].device_id_var.get() == "101"
        assert app._frames["devices"].vars["id"].get() == "101"
        assert app._page == "hash"
        app.on_delete()
        assert [d.id for d in controller.list_devices()] == [111, 121]
        assert controller.chain.find(101) is None
        assert controller.probe.find(101) is None
        assert controller.chain.find(121) is not None
    finally:
        app.destroy()


def test_search_zero_match_not_refilled_as_all(controller: DualHashController):
    pytest.importorskip("tkinter")
    from device_system.gui import DeviceSystemApp

    controller.insert(1, name="温湿度传感器", region="东", device_type="环境监测")
    controller.insert(2, name="门锁", region="西", device_type="安防")
    app = DeviceSystemApp(controller)
    app.withdraw()
    try:
        search = app._frames["search"]
        search.name_var.set("不存在的设备名")
        search._search()
        assert search.tree.get_children() == ()
        assert "0" in search.hint.cget("text")
        # 切页 refresh 不得把空结果偷偷回填成全量
        app.show_page("hash")
        app.show_page("search")
        assert search.tree.get_children() == ()
        assert search._mode == "criteria"
        assert "0" in search.hint.cget("text")
    finally:
        app.destroy()


@pytest.mark.parametrize(("name_filter", "matched_names"), [
    ("旧名", []),
    ("新名", ["新名"]),
    ("", ["新名"]),
])
def test_active_search_refreshes_when_device_renamed(controller, name_filter, matched_names):
    pytest.importorskip("tkinter")
    from device_system.gui import DeviceSystemApp

    device = controller.insert(101, name="旧名", region="东")
    controller.insert(102, name="无关设备", region="西")
    app = DeviceSystemApp(controller)
    app.withdraw()
    try:
        app.show_page("search")
        search = app._frames["search"]
        search.name_var.set(name_filter)
        search.region_var.set("东")
        search._search()
        assert len(search.tree.get_children()) == (0 if name_filter == "新名" else 1)

        app.show_page("devices")
        app.sync_operation_device(device)
        manage = app._frames["devices"]
        manage.vars["name"].set("新名")
        manage._update()
        app.show_page("search")

        assert search.name_var.get() == name_filter
        assert [search.tree.item(item, "values")[1]
                for item in search.tree.get_children()] == matched_names
        assert search.hint.cget("text") == f"共 {len(matched_names)} 条匹配"
    finally:
        app.destroy()


def test_action_buttons_visible_at_narrow_widths(controller: DualHashController):
    """在最小和默认窗口下检查操作按钮、检索输入框是否完整可见。"""
    pytest.importorskip("tkinter")
    from device_system.gui import DeviceSystemApp

    app = DeviceSystemApp(controller)
    try:
        for width in (980, 1180):
            app.geometry(f"{width}x760")
            app.update_idletasks()
            app.show_page("hash")
            app.update_idletasks()
            hash_page = app._frames["hash"]
            # 通过遍历查找按钮文本
            def button_right_edges(widget, labels):
                found = {}
                stack = [widget]
                while stack:
                    current = stack.pop()
                    try:
                        cls = current.winfo_class()
                    except Exception:
                        continue
                    if cls == "TButton":
                        text = str(current.cget("text"))
                        if text in labels:
                            found[text] = current.winfo_rootx() + current.winfo_width()
                    stack.extend(list(current.winfo_children()))
                return found

            labels = {"查找", "插入", "删除", "批量导入", "应用配置"}
            edges = button_right_edges(hash_page, labels)
            assert labels <= edges.keys()
            window_right = app.winfo_rootx() + app.winfo_width()
            for name, right in edges.items():
                assert right <= window_right + 2, f"{name} clipped at width={width}: {right}>{window_right}"

            app.show_page("search")
            app.update()
            search = app._frames["search"]
            canvas = search.scroll.canvas
            content_right = canvas.winfo_rootx() + canvas.winfo_width()
            edges = button_right_edges(search, {"检索", "按编号查找"})
            assert edges.keys() == {"检索", "按编号查找"}
            assert max(edges.values()) <= content_right
            entries = [widget for card in search.scroll.inner.winfo_children()
                       for widget in card.winfo_children() if widget.winfo_class() == "TEntry"]
            assert len(entries) == 4
            for entry in entries:
                assert entry.winfo_ismapped()
                assert entry.winfo_rootx() + entry.winfo_width() <= content_right

            app.show_page("devices")
            app.update_idletasks()
            device_labels = {"新增", "更新", "删除", "导出 CSV"}
            edges = button_right_edges(app._frames["devices"], device_labels)
            assert device_labels <= edges.keys()
            for name, right in edges.items():
                assert right <= window_right + 2, f"{name} clipped at width={width}: {right}>{window_right}"
    finally:
        app.destroy()


def test_configure_probe_strategy_quadratic_and_double():
    """切换右侧开放寻址策略后插入/查找成功，快照策略字段正确。"""
    controller = DualHashController(capacity=8, hash_name="remainder", probe_strategy="linear")
    controller.insert(1)
    controller.configure(probe_strategy="quadratic")
    assert controller.probe_strategy == "quadratic"
    controller.insert(9)  # 与 1 同初址 1
    device, chain_trace, probe_trace = controller.find(9)
    assert device is not None
    assert len(probe_trace.steps) >= 1
    state = controller.snapshot()
    assert state.probe_strategy == "quadratic"
    assert state.probe.strategy == "quadratic"
    assert "二次" in state.probe.name

    controller.configure(capacity=8, probe_strategy="double")
    assert controller.probe_strategy == "double"
    controller.insert(17)
    assert controller.find(17)[0] is not None
    state = controller.snapshot()
    assert state.probe.strategy == "double"
    assert "双重" in state.probe.name


def test_configure_rejects_unknown_probe_strategy(controller: DualHashController):
    with pytest.raises(ValueError, match="冲突处理策略"):
        controller.configure(probe_strategy="robin")


def test_auto_grow_updates_hash_label_to_actual_capacity():
    """自动扩容后 hash_label / 冲突统计使用表实际容量。"""
    controller = DualHashController(
        capacity=2, hash_name="remainder", grow_at=0.75, probe_strategy="linear"
    )
    # 插满触发扩容：容量 2、阈值 0.75，第 2 台前就会翻倍
    controller.insert(0)
    controller.insert(1)
    assert controller.capacity >= 4
    assert str(controller.capacity) in controller.hash_label
    # 再按题述场景：初始 10、grow_at=0.75，插 0,1,4 后 configure(capacity=2) 成功则实际容量为 8
    controller = DualHashController(
        capacity=10, hash_name="remainder", grow_at=0.75, probe_strategy="linear"
    )
    for device_id in (0, 1, 4):
        controller.insert(device_id)
    controller.configure(capacity=2)
    assert controller.capacity == 8
    assert controller.hash_label == "h(k) = k mod 8"
    # 0,1,4 对模 8 初址互不相同，同初址额外应为 0
    assert controller.home_extra_conflict_count() == 0
    assert controller.snapshot().home_extra_conflicts == 0


def test_demo_steps_for_textbook_find_121(controller: DualHashController):
    """题图 101/111/121 查找后逐步演示非空且含地址。"""
    for device_id in (101, 111, 121):
        controller.insert(device_id)
    controller.find(121)
    chain_steps, probe_steps = controller.last_demo_steps()
    assert chain_steps
    assert probe_steps
    assert any(step.address >= 0 for step in chain_steps)
    assert any(step.address >= 0 for step in probe_steps)
    assert any(step.device_id == 121 for step in probe_steps)


def test_demo_steps_note_capacity_change_on_grow():
    """插入触发扩容时演示步骤含容量变化说明。"""
    controller = DualHashController(
        capacity=2, hash_name="remainder", grow_at=0.5, probe_strategy="linear"
    )
    controller.insert(1)
    controller.insert(2)
    chain_steps, probe_steps = controller.last_demo_steps()
    assert any(step.state == "resize" for step in chain_steps)
    assert any(step.state == "resize" for step in probe_steps)
    assert any("→" in step.note for step in probe_steps)


def test_conflict_metrics_expose_home_extra_and_probe_collisions(controller: DualHashController):
    """冲突指标同时暴露同初址额外与开放寻址首探冲突。"""
    for device_id in (101, 111, 121):
        controller.insert(device_id)
    state = controller.snapshot()
    assert state.home_extra_conflicts == 2
    assert state.conflict_devices == state.home_extra_conflicts
    # 线性探测下 111、121 首探均占用，首探冲突为 2
    assert state.probe_insert_collisions == 2
    assert hasattr(state, "probe_insert_collisions")


def test_gui_probe_strategy_combo_and_inline_demo(controller: DualHashController):
    """动画直接呈现在双表画布，切换二次探测后标题更新。"""
    pytest.importorskip("tkinter")
    from device_system.gui import DeviceSystemApp

    app = DeviceSystemApp(controller)
    try:
        hash_page = app._frames["hash"]
        assert hasattr(hash_page, "probe_var")
        for device_id in (101, 111, 121):
            controller.insert(device_id)
        controller.find(121)
        app.refresh()
        for card in (hash_page.chain_card, hash_page.probe_card):
            assert "计算初始地址" in card.step_status.cget("text")
            assert card.canvas.find_withtag("active-step")

        # 二次探测要求 2 的幂容量
        hash_page.capacity_var.set("8")
        hash_page.probe_var.set("quadratic · 二次探测")
        app.apply_hash_config()
        assert controller.probe_strategy == "quadratic"
        assert "二次" in hash_page.probe_card.title_label.cget("text")
        assert hash_page.conflict_var.get() == "0"
        assert hash_page.probe_collision_var.get() == "0"

        controller.insert(109)  # 与 101 同初址
        app.refresh()
        assert hash_page.conflict_var.get() == "1"
        assert hash_page.probe_collision_var.get() == "1"
    finally:
        app.destroy()



def test_demo_uses_actual_capacity_and_reuses_first_deleted_slot():
    growing = DualHashController(capacity=4, hash_name="folding", grow_at=0.75)
    for key in (1001, 2000, 1005):
        growing.insert(key)
    for side in growing.last_demo_steps():
        assert side[0].state == "hash"
        assert side[0].note == "(1 + 005) mod 4 = 2"
        resize = next(i for i, step in enumerate(side) if step.state == "resize")
        assert [step.state for step in side[resize:resize + 4]] == ["resize", "migrate", "migrate", "hash"]
        assert {step.capacity for step in side[:resize]} == {4}
        assert {step.capacity for step in side[resize:]} == {8}
        assert side[-1].state == "inserted" and side[-1].address == 6

    fixed = DualHashController(capacity=4)
    fixed.insert(0)
    fixed.insert(4)
    fixed.delete(0)
    fixed.insert(8)
    chain, probe = fixed.last_demo_steps()
    assert [step.state for step in probe] == ["hash", "deleted", "occupied", "empty", "inserted"]
    assert probe[-1].address == 0
    assert chain[-1].action == "接入链尾"
    fixed.find(12)
    assert all(side[-1].state == "miss" for side in fixed.last_demo_steps())


def test_find_autoplays_inside_both_tables_and_follows_active_node(monkeypatch):
    pytest.importorskip("tkinter")
    from device_system.gui import DeviceSystemApp

    controller = DualHashController(capacity=40)
    ids = [30 + 40 * i for i in range(13)]
    for key in ids:
        controller.insert(key)
    app = DeviceSystemApp(controller)
    try:
        app.geometry("980x640")
        app.update()
        page = app._frames["hash"]
        cards = (page.chain_card, page.probe_card)
        scheduled = {}
        tokens = iter(range(100))

        def schedule(_delay, callback):
            token = str(next(tokens))
            scheduled[token] = callback
            return token

        monkeypatch.setattr(page, "after", schedule)
        monkeypatch.setattr(page, "after_cancel", scheduled.pop)
        page.device_id_var.set(str(ids[-1]))
        app.on_find()
        assert page.demo_play.cget("text") == "暂停"
        assert page.scroll.canvas.yview()[0] > 0
        assert all(card.canvas.yview()[0] > 0 for card in cards)
        assert "计算初始地址" in cards[0].step_status.cget("text")

        scheduled.pop(page._demo_timer)()
        assert f"已有设备 {ids[0]}" in cards[0].step_status.cget("text")
        page.demo_play.invoke()
        assert not scheduled
        page.demo_play.invoke()
        while scheduled:
            scheduled.pop(page._demo_timer)()
        for card in cards:
            assert "命中" in card.step_status.cget("text")
            left, top, right, bottom = card.canvas.bbox("active-step")
            assert card.canvas.canvasx(0) <= left < right <= card.canvas.canvasx(card.canvas.winfo_width())
            assert card.canvas.canvasy(0) <= top < bottom <= card.canvas.canvasy(card.canvas.winfo_height())
        assert cards[0].canvas.xview()[0] > 0
        assert "地址 30" in cards[0].step_status.cget("text")
        assert "地址 2" in cards[1].step_status.cget("text")
        assert [device.id for device in controller.list_devices()] == ids

        page.demo_play.invoke()
        app.show_page("devices")
        assert not scheduled
        app.show_page("search")
        search = app._frames["search"]
        search.id_var.set(str(ids[0]))
        search._find_id()
        assert app._page == "hash" and scheduled
    finally:
        app.destroy()


def test_insert_replay_switches_canvas_capacity_after_resize():
    pytest.importorskip("tkinter")
    from device_system.gui import DeviceSystemApp, table_content_height

    controller = DualHashController(capacity=4, grow_at=0.75)
    controller.insert(0)
    controller.insert(4)
    app = DeviceSystemApp(controller)
    try:
        page = app._frames["hash"]
        page.device_id_var.set("8")
        app.on_insert()
        card = page.probe_card
        canvas = card.canvas
        assert float(canvas.cget("scrollregion").split()[-1]) == table_content_height(4)
        resize = next(i for i, step in enumerate(controller.last_demo_steps()[1]) if step.state == "resize")
        page.seek_demo(resize)
        assert "4 → 8" in card.step_status.cget("text")
        assert float(canvas.cget("scrollregion").split()[-1]) == table_content_height(8)
        assert canvas.itemcget("device-8", "state") == "hidden"
        page.seek_demo(999)
        assert canvas.itemcget("device-8", "state") == "normal"
        assert canvas.find_withtag("active-step")
    finally:
        app.destroy()


def test_wheel_events_over_content_and_nested_canvas():
    pytest.importorskip("tkinter")
    from device_system.gui import DeviceSystemApp

    app = DeviceSystemApp(DualHashController(capacity=20))
    try:
        app.geometry("1000x640")
        app.update()
        page = app._frames["hash"]
        outer = page.scroll.canvas
        inner = page.chain_card.canvas

        def wheel(widget, sequence="<MouseWheel>", delta=-120):
            widget.event_generate(sequence, rootx=widget.winfo_rootx() + 8,
                                  rooty=widget.winfo_rooty() + 8, delta=delta)
            app.update()

        wheel(page.input_label)
        assert outer.yview()[0] > 0
        outer.yview_moveto(0)
        app.update()
        wheel(inner)
        assert inner.yview()[0] > 0 and outer.yview()[0] == 0
        inner.yview_moveto(1)
        app.update()
        wheel(inner)
        assert outer.yview()[0] > 0

        inner.yview("scroll", -5, "units")
        outer.yview_moveto(0)
        app.update()
        start = inner.canvasy(0)
        wheel(inner)
        assert inner.canvasy(0) == start + 5
        assert outer.canvasy(0) == 27

        outer.yview_moveto(0)
        app.update()
        if app.tk.call("info", "commands", "::tk::PreciseScrollDeltas"):
            wheel(page.input_label, "<TouchpadScroll>", 65535)  # dy=-1
            assert outer.yview()[0] > 0
    finally:
        app.destroy()


def test_hidden_pages_are_lazy_and_scroll_reaches_last_address(monkeypatch):
    pytest.importorskip("tkinter")
    from device_system.gui import DeviceSystemApp

    controller = DualHashController(capacity=2000)
    controller.insert(1999)
    app = DeviceSystemApp(controller)
    try:
        page = app._frames["hash"]
        card = page.chain_card
        chart = app._frames["perf"].canvas
        app.update()
        assert not chart.find_all()
        assert len(card.canvas.find_all()) < 100
        card.canvas.yview_moveto(1)
        app.update()
        assert card.canvas.find_withtag("device-1999")

        snapshot = controller.snapshot
        calls = []

        def count_snapshots():
            calls.append(controller.comparison_version)
            return snapshot()

        monkeypatch.setattr(controller, "snapshot", count_snapshots)
        app.show_page("devices")
        controller.insert(3)
        app.refresh()
        app.show_page("search")
        assert calls == []
        app.show_page("perf")
        app.update()
        assert len(calls) == 1
        chart.xview_moveto(1)
        app.update()
        assert len(chart.find_all()) < 100
        assert any(chart.type(item) == "text" and chart.itemcget(item, "text") == "1999"
                   for item in chart.find_withtag("bar"))

        app.show_page("hash")
        assert len(calls) == 1
        controller.configure(capacity=2100)
        app.refresh()
        assert len(calls) == 2
        assert card._snapshot.capacity == 2100
    finally:
        app.destroy()


def test_device_rows_preserve_selection_and_viewport_after_update():
    pytest.importorskip("tkinter")
    from device_system.gui import DeviceSystemApp

    controller = DualHashController(capacity=64)
    for device_id in range(50):
        controller.insert(device_id)
    app = DeviceSystemApp(controller)
    try:
        app.show_page("devices")
        app.update()
        manage = app._frames["devices"]
        tree = manage.tree
        tree.selection_set("16")
        tree.yview("scroll", 12, "units")
        app.update()
        top = tree.yview()[0]
        assert 0 < top < 1

        app.show_page("hash")
        app.show_page("devices")
        manage.vars["name"].set("新名称")
        manage._update()
        app.update()
        assert tree.selection() == ("16",)
        assert tree.item("16", "values")[1] == "新名称"
        assert tree.yview()[0] == top

        controller.delete(2)
        app.refresh()
        app.update()
        assert tree.selection() == ("16",)
        rows = tree.get_children()
        assert rows[round(tree.yview()[0] * len(rows))] == "12"
    finally:
        app.destroy()


def test_management_insert_replays_previous_capacity_and_devices():
    pytest.importorskip("tkinter")
    from device_system.gui import DeviceSystemApp, table_content_height

    controller = DualHashController(capacity=4, grow_at=0.75)
    app = DeviceSystemApp(controller)
    try:
        app.show_page("devices")
        manage = app._frames["devices"]
        for device_id in (0, 4, 8):
            manage.vars["id"].set(str(device_id))
            manage._add()
        app.show_page("hash")
        page = app._frames["hash"]
        canvas = page.chain_card.canvas
        assert int(canvas.cget("scrollregion").split()[-1]) == table_content_height(4)
        assert canvas.find_withtag("device-4")
        assert not canvas.find_withtag("device-8")
        page.demo_end.invoke()
        assert int(canvas.cget("scrollregion").split()[-1]) == table_content_height(8)
        assert canvas.find_withtag("device-8")
    finally:
        app.destroy()


def test_large_migration_batch_preserves_key_frames_and_single_step(monkeypatch):
    pytest.importorskip("tkinter")
    from device_system.gui import DeviceSystemApp

    controller = DualHashController(capacity=128, grow_at=0.75)
    for device_id in range(95):
        controller.insert(device_id)
    app = DeviceSystemApp(controller)
    try:
        page = app._frames["hash"]
        scheduled = {}

        def schedule(_delay, callback):
            scheduled["next"] = callback
            return "next"

        monkeypatch.setattr(page, "after", schedule)
        monkeypatch.setattr(page, "after_cancel", scheduled.pop)
        page.device_id_var.set("95")
        app.on_insert()
        sides = controller.last_demo_steps()
        visited = {page._demo_index}
        while scheduled:
            scheduled.pop("next")()
            visited.add(page._demo_index)
        all_key_frames = {i for side in sides for i, step in enumerate(side) if step.state != "migrate"}
        assert all_key_frames <= visited
        assert len(visited) < len(sides[1]) // 2

        resize = next(i for i, step in enumerate(sides[1]) if step.state == "resize")
        page.seek_demo(resize)
        page.demo_next.invoke()
        assert page._demo_index == resize + 1
        assert "重散列迁移" in page.probe_card.step_status.cget("text")
        page.demo_end.invoke()
        assert page._demo_index == max(map(len, sides)) - 1
        assert not scheduled
    finally:
        app.destroy()


def test_manual_scroll_cancels_and_suspends_animated_follow():
    pytest.importorskip("tkinter")
    from device_system.gui import DeviceSystemApp
    from device_system.gui_controller import DemoStep

    app = DeviceSystemApp(DualHashController(capacity=128))
    try:
        app.update()
        card = app._frames["hash"].chain_card
        step = DemoStep("find", 108, "chain", 128, 108, "hash", "计算初始地址")
        card.show_step(step, pending=None, follow=True, smooth=True)
        assert card._follow_timer is not None
        start = card.canvas.canvasy(0)
        app._scroll_wheel((card.canvas,), "y", -1)
        assert card._follow_timer is None
        manual = card.canvas.canvasy(0)
        assert manual < start
        card.show_step(step, pending=None, follow=True, smooth=True)
        assert card.canvas.canvasy(0) == manual
        card.resume_follow()
        card.show_step(step, pending=None, follow=True)
        assert card.canvas.canvasy(0) > manual
    finally:
        app.destroy()


@pytest.mark.parametrize("already_present", [False, True])
def test_gui_import_tracks_source_across_reconfiguration(controller, tmp_path, already_present):
    path = tmp_path / "shared.csv"
    original = "id,name,region,device_type,status\n1,A,东,温度,online\n"
    path.write_text(original, encoding="utf-8-sig")
    if already_present:
        controller.insert(1, name="A", region="东", device_type="温度")
    assert controller.import_csv(path).count == int(not already_present)
    controller.configure(capacity=16, probe_strategy="quadratic")
    controller.insert(3)
    external = original + "2,B,北,温度,offline\n"
    path.write_text(external, encoding="utf-8")
    with pytest.raises(ValueError, match="另存"):
        controller.save_csv(path)
    assert path.read_text(encoding="utf-8") == external
    assert [d.id for d in controller.list_devices()] == [1, 3]
    controller.save_csv(tmp_path / "other.csv")
    path.unlink()
    with pytest.raises(ValueError, match="删除"):
        controller.save_csv(path)
    assert not path.exists()


def test_management_selection_follows_lookup_and_blocks_different_id(monkeypatch):
    pytest.importorskip("tkinter")
    from device_system.gui import DeviceSystemApp

    controller = DualHashController(capacity=64)
    for key in range(101, 141):
        controller.insert(key, name=f"设备{key}")
    app = DeviceSystemApp(controller)
    errors = []
    monkeypatch.setattr("device_system.gui.messagebox.showerror",
                        lambda title, message, **kw: errors.append(message))
    try:
        manage = app._frames["devices"]
        search = app._frames["search"]
        app.show_page("devices")
        app.update()
        manage.tree.selection_set("121")
        manage.tree.see("121")
        app.update()
        for key in ("101", "140"):
            app.show_page("search")
            search.id_var.set(key)
            search._find_id()
            app.show_page("devices")
            app.update()
            assert manage.tree.selection() == (key,)
            assert manage.tree.focus() == key
            assert manage.tree.bbox(key)
            assert manage.vars["id"].get() == key
            assert manage.vars["name"].get() == f"设备{key}"
        assert not errors
        manage.vars["id"].set("121")
        manage._update()
        manage._delete()
        assert len(errors) == 2
        assert all("121" in error and "140" in error for error in errors)
        assert controller.find(121)[0].name == "设备121"
        manage.vars["id"].set("140")
        manage._delete()
        app.update()
        assert controller.find(140)[0] is None
        assert controller.find(101)[0] is not None

        manage.tree.selection_set("121")
        app.update()
        app.show_page("search")
        search.id_var.set("999")
        search._find_id()
        app.show_page("devices")
        app.update()
        assert not manage.tree.selection()
        assert not manage.tree.focus()
        assert manage.vars["id"].get() == "999"
        assert not manage.vars["name"].get()

        app.show_page("hash")
        app._frames["hash"].device_id_var.set("101")
        app.on_find()
        app.show_page("devices")
        app.update()
        assert manage.tree.selection() == ("101",)
        assert manage.vars["id"].get() == "101"
    finally:
        app.destroy()


def test_failed_config_restores_all_displayed_options(controller, monkeypatch):
    pytest.importorskip("tkinter")
    from device_system.gui import DeviceSystemApp

    controller.insert(1)
    controller.insert(11)
    app = DeviceSystemApp(controller)
    errors = []
    monkeypatch.setattr("device_system.gui.messagebox.showerror",
                        lambda title, message, **kw: errors.append(message))
    try:
        page = app._frames["hash"]
        original = page.hash_var.get(), page.capacity_var.get(), page.probe_var.get()
        for capacity, probe in [("10", 1), ("1", 2), ("abc", 0)]:
            page.capacity_var.set(capacity)
            page.hash_combo.current(1)
            page.probe_combo.current(probe)
            app.apply_hash_config()
            assert (page.hash_var.get(), page.capacity_var.get(), page.probe_var.get()) == original
            assert controller.capacity == 10
            assert controller.probe_strategy == "linear"
            assert controller.hash_name == "remainder"
        assert len(errors) == 3
        page.capacity_var.set("16")
        page.probe_combo.current(1)
        app.apply_hash_config()
        assert controller.probe_strategy == "quadratic"
        assert page.capacity_var.get() == "16"
    finally:
        app.destroy()
