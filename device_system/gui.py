"""基于散列表的海量物联网设备信息检索系统 · 图形界面。

布局对齐课程设计稿：顶栏南邮标识与标题、左侧导航、散列表构建页双栏
对比拉链法与开放寻址（线性/二次/双重），并提供设备管理、设备检索与性能分析页。
"""

from __future__ import annotations

import argparse
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from .config import HASH_FUNCTIONS
from .gui_controller import (
    STATUS_LABELS,
    ComparisonState,
    DemoStep,
    StrategySnapshot,
    DualHashController,
    PROBE_LABELS,
    PROBE_STRATEGIES,
)
from .model import Device, Status


# 设计稿配色
COLOR_HEADER = "#002D62"
COLOR_NAV_BG = "#E8EEF5"
COLOR_NAV_ACTIVE = "#1ABC9C"
COLOR_BG = "#F3F5F8"
COLOR_CARD = "#FFFFFF"
COLOR_ORANGE = "#FF9800"
COLOR_GREEN = "#4CAF50"
COLOR_GREEN_SOFT = "#E8F5E9"
COLOR_TEXT = "#1F2A37"
COLOR_MUTED = "#6B7C93"
COLOR_BORDER = "#D5DDE8"
COLOR_PRIMARY_BTN = "#0B3A6E"


NAV_ITEMS = (
    ("devices", "设备管理", "🖥"),
    ("hash", "散列表构建", "▦"),
    ("search", "设备检索", "🔍"),
    ("perf", "性能分析", "📊"),
)



def wheel_delta(event) -> int:
    """统一 Linux 按键滚轮与 macOS/Windows 触控板 delta。

    macOS 触控板常见 delta 为 ±1；此时按 units 跟手滚动。
    Windows 常见为 ±120 的倍数。
    """
    num = getattr(event, "num", None)
    if num == 5:
        return 1
    if num == 4:
        return -1
    raw = int(getattr(event, "delta", 0) or 0)
    if raw == 0:
        return 0
    if abs(raw) >= 120:
        return int(-raw / 120)
    return -raw


def wheel_targets(widget):
    """按从内到外的顺序查找表格、列表和页面画布。"""
    seen = set()
    while widget is not None:
        target = widget if isinstance(widget, (tk.Listbox, ttk.Treeview)) else getattr(
            widget, "_wheel_target", None
        )
        if target is not None and target not in seen:
            seen.add(target)
            yield target
        widget = widget.master


def sync_device_rows(tree: ttk.Treeview, devices: list[Device]) -> None:
    """按设备编号更新行，保留仍存在的选中项和首个可见设备。"""
    previous = tree.get_children()
    remaining = set(previous)
    top_index = int(round(tree.yview()[0] * len(previous)))
    top_id = previous[top_index] if top_index < len(previous) else None
    order = []
    for device in devices:
        iid = str(device.id)
        order.append(iid)
        values = (iid, device.name, device.region, device.device_type, STATUS_LABELS[device.status])
        if iid in remaining:
            remaining.remove(iid)
            if tuple(map(str, tree.item(iid, "values"))) != values:
                tree.item(iid, values=values)
        else:
            tree.insert("", "end", iid=iid, values=values)
    if remaining:
        tree.delete(*remaining)
    if order != list(previous):
        if tuple(order) != tree.get_children():
            tree.set_children("", *order)
        if top_id in order:
            tree.yview_moveto(order.index(top_id) / len(order))


class ScrollableFrame(ttk.Frame):
    """整页垂直滚动容器：Canvas + 滚动条 + 内部 Frame。"""

    def __init__(self, master, background: str = COLOR_BG, **kwargs):
        super().__init__(master, **kwargs)
        self.canvas = tk.Canvas(self, highlightthickness=0, bg=background, bd=0, yscrollincrement=1)
        self.v_scroll = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=self.v_scroll.set)
        self.v_scroll.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.inner = ttk.Frame(self.canvas, style="Content.TFrame")
        self._window = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        # 滚轮路由标记：指针落在页面空白、滚动条或内部控件上时滚本页
        self._wheel_target = self.canvas
        self.canvas._wheel_target = self.canvas
        self.v_scroll._wheel_target = self.canvas
        self.inner.bind("<Configure>", self._on_inner_configure)
        self.canvas.bind("<Configure>", self._on_canvas_configure)

    def _on_inner_configure(self, _event=None) -> None:
        self.update_scrollregion()

    def _on_canvas_configure(self, event) -> None:
        self.canvas.itemconfigure(self._window, width=max(event.width, 1))
        self.update_scrollregion()

    def update_scrollregion(self) -> None:
        self.canvas.update_idletasks()
        bbox = self.canvas.bbox("all")
        self.canvas.configure(scrollregion=bbox if bbox else (0, 0, 0, 0))


class HashBuildView(ttk.Frame):
    """散列表构建页：控件栏 + 拉链/开放寻址双栏 + 逐步演示与冲突分析。"""

    def __init__(self, master, app: "DeviceSystemApp"):
        super().__init__(master, style="Content.TFrame")
        self.app = app
        self._demo_steps: tuple[list[DemoStep], list[DemoStep]] = ([], [])
        self._demo_index = 0
        self._demo_timer: str | None = None
        self._migration_batch = 1
        self._state: ComparisonState | None = None
        self._insert_start: ComparisonState | None = None
        self._before_insert: ComparisonState | None = None
        self.scroll = ScrollableFrame(self)
        self.scroll.pack(fill="both", expand=True)
        self._build()

    def _build(self) -> None:
        root = self.scroll.inner
        toolbar = ttk.Frame(root, style="Card.TFrame", padding=(16, 12))
        toolbar.pack(fill="x", padx=16, pady=(16, 8))

        ttk.Label(toolbar, text="散列函数", style="FieldLabel.TLabel").grid(row=0, column=0, sticky="w")
        self.hash_var = tk.StringVar()
        self.hash_combo = ttk.Combobox(
            toolbar,
            textvariable=self.hash_var,
            values=["remainder · 除留余数", "folding · 折叠法"],
            state="readonly",
            width=22,
        )
        self.hash_combo.grid(row=1, column=0, sticky="w", padx=(0, 12))
        self.hash_combo.bind("<<ComboboxSelected>>", lambda _e: self.app.apply_hash_config())

        ttk.Label(toolbar, text="表容量", style="FieldLabel.TLabel").grid(row=0, column=1, sticky="w")
        self.capacity_var = tk.StringVar(value="10")
        ttk.Entry(toolbar, textvariable=self.capacity_var, width=8).grid(row=1, column=1, sticky="w", padx=(0, 12))

        ttk.Label(toolbar, text="冲突处理策略", style="FieldLabel.TLabel").grid(row=0, column=2, sticky="w")
        self.probe_var = tk.StringVar()
        self.probe_combo = ttk.Combobox(
            toolbar,
            textvariable=self.probe_var,
            values=[
                "linear · 线性探测",
                "quadratic · 二次探测",
                "double · 双重散列",
            ],
            state="readonly",
            width=20,
        )
        self.probe_combo.grid(row=1, column=2, sticky="w", padx=(0, 12))
        self.probe_combo.bind("<<ComboboxSelected>>", lambda _e: self.app.apply_hash_config())

        ttk.Label(toolbar, text="设备编号", style="FieldLabel.TLabel").grid(row=0, column=3, sticky="w")
        # 默认留空，避免检索命中后仍显示无关编号导致误删
        self.device_id_var = tk.StringVar(value="")
        ttk.Entry(toolbar, textvariable=self.device_id_var, width=10).grid(row=1, column=3, sticky="w", padx=(0, 12))

        # 操作按钮单独一行，窄窗口（980/1180）下避免与输入框抢宽度被裁切
        btn_row = ttk.Frame(toolbar, style="Card.TFrame")
        btn_row.grid(row=2, column=0, columnspan=4, sticky="ew", pady=(10, 0))
        buttons = (
            ("查找", "Primary.TButton", self.app.on_find),
            ("插入", "Outline.TButton", self.app.on_insert),
            ("删除", "Outline.TButton", self.app.on_delete),
            ("批量导入", "Outline.TButton", self.app.on_import),
            ("应用配置", "Outline.TButton", self.app.apply_hash_config),
        )
        for index, (label, style_name, command) in enumerate(buttons):
            ttk.Button(btn_row, text=label, style=style_name, command=command).grid(
                row=index // 3, column=index % 3, sticky="ew", padx=4, pady=2
            )
        for col in range(3):
            btn_row.columnconfigure(col, weight=1)

        toolbar.columnconfigure(0, weight=1)
        toolbar.columnconfigure(1, weight=1)
        toolbar.columnconfigure(2, weight=1)
        toolbar.columnconfigure(3, weight=1)

        self.input_label = ttk.Label(root, text="输入数据：", style="Muted.TLabel")
        self.input_label.pack(anchor="w", padx=24, pady=(0, 8))

        self.demo_controls = ttk.Frame(root, style="Card.TFrame", padding=(8, 4))
        self.demo_controls.pack(fill="x", padx=16, pady=(0, 4))
        self.demo_progress = tk.StringVar()
        ttk.Label(self.demo_controls, textvariable=self.demo_progress, style="FieldLabel.TLabel").pack(
            side="left", padx=(0, 8)
        )
        self.demo_reset = ttk.Button(self.demo_controls, text="回到开头", command=lambda: self.seek_demo(0))
        self.demo_previous = ttk.Button(
            self.demo_controls, text="上一步", command=lambda: self.seek_demo(self._demo_index - 1)
        )
        self.demo_play = ttk.Button(self.demo_controls, text="播放", command=self.toggle_demo)
        self.demo_next = ttk.Button(
            self.demo_controls, text="下一步", command=lambda: self.seek_demo(self._demo_index + 1)
        )
        self.demo_end = ttk.Button(
            self.demo_controls, text="跳到结果", command=lambda: self.seek_demo(max(map(len, self._demo_steps)) - 1)
        )
        for button in (self.demo_reset, self.demo_previous, self.demo_play, self.demo_next, self.demo_end):
            button.pack(side="left", padx=(0, 4))

        self.tables = mid = ttk.Frame(root, style="Content.TFrame")
        mid.pack(fill="x", padx=16, pady=4)
        mid.columnconfigure(0, weight=1, uniform="tables")
        mid.columnconfigure(1, weight=1, uniform="tables")

        self.chain_card = StrategyCard(mid, "拉链法", chain_mode=True)
        self.chain_card.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        self.probe_card = StrategyCard(mid, "线性探测法", chain_mode=False)
        self.probe_card.grid(row=0, column=1, sticky="nsew", padx=(8, 0))

        bottom = ttk.Frame(root, style="Content.TFrame")
        bottom.pack(fill="x", padx=16, pady=(8, 16))
        bottom.columnconfigure(0, weight=3)
        bottom.columnconfigure(1, weight=2)

        result_card = ttk.Frame(bottom, style="Card.TFrame", padding=12)
        result_card.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        ttk.Label(result_card, text="设备检索结果", style="CardTitle.TLabel").pack(anchor="w", pady=(0, 8))
        columns = ("id", "name", "type", "status")
        self.result_tree = ttk.Treeview(
            result_card, columns=columns, show="headings", height=4, style="Result.Treeview"
        )
        headings = {"id": "设备编号", "name": "设备名称", "type": "设备类型", "status": "运行状态"}
        widths = {"id": 90, "name": 140, "type": 120, "status": 90}
        for key in columns:
            self.result_tree.heading(key, text=headings[key])
            self.result_tree.column(key, width=widths[key], anchor="center")
        self.result_tree.pack(fill="both", expand=True)

        analysis = ttk.Frame(bottom, style="Card.TFrame", padding=12)
        analysis.grid(row=0, column=1, sticky="nsew", padx=(8, 0))
        ttk.Label(analysis, text="冲突处理分析", style="CardTitle.TLabel").pack(anchor="w", pady=(0, 8))
        metrics = ttk.Frame(analysis, style="Card.TFrame")
        metrics.pack(fill="x")
        self.load_factor_var = tk.StringVar(value="—")
        self.conflict_var = tk.StringVar(value="—")
        self.probe_collision_var = tk.StringVar(value="—")
        self.success_var = tk.StringVar(value="等待检索")
        self._metric(metrics, "装填因子", self.load_factor_var, COLOR_NAV_ACTIVE).pack(side="left", padx=(0, 12))
        self._metric(metrics, "同初址额外设备数", self.conflict_var, COLOR_ORANGE).pack(side="left", padx=(0, 12))
        self._metric(metrics, "开放寻址首探冲突", self.probe_collision_var, COLOR_ORANGE).pack(
            side="left", padx=(0, 12)
        )
        success = tk.Label(
            metrics,
            textvariable=self.success_var,
            bg=COLOR_GREEN_SOFT,
            fg=COLOR_GREEN,
            font=("PingFang SC", 12, "bold"),
            padx=14,
            pady=10,
        )
        success.pack(side="right")
        ttk.Label(
            analysis,
            text="ℹ 同初址额外 ≠ 开放寻址首探占用；两侧策略口径见上",
            style="Muted.TLabel",
        ).pack(anchor="w", pady=(12, 0))

    def _metric(self, parent, title: str, variable: tk.StringVar, color: str) -> ttk.Frame:
        box = ttk.Frame(parent, style="Card.TFrame")
        ttk.Label(box, text=title, style="FieldLabel.TLabel").pack(anchor="w")
        tk.Label(box, textvariable=variable, fg=color, bg=COLOR_CARD, font=("Helvetica", 20, "bold")).pack(
            anchor="w"
        )
        return box

    def sync_controls(self, state: ComparisonState) -> None:
        label = "remainder · 除留余数" if self.app.controller.hash_name == "remainder" else "folding · 折叠法"
        self.hash_var.set(label)
        self.capacity_var.set(str(state.capacity))
        probe = state.probe_strategy
        probe_labels = {
            "linear": "linear · 线性探测",
            "quadratic": "quadratic · 二次探测",
            "double": "double · 双重散列",
        }
        self.probe_var.set(probe_labels.get(probe, probe_labels["linear"]))
        shown_ids = 8
        ids = "、".join(str(i) for i in state.input_ids[:shown_ids]) or "（空）"
        if len(state.input_ids) > shown_ids:
            ids += f" 等 {len(state.input_ids)} 台"
        self.input_label.configure(text=f"输入数据：{ids}")

    def _reveal_tables(self) -> None:
        self.update_idletasks()
        reveal_canvas_range(
            self.scroll.canvas, "y", self.demo_controls.winfo_y(),
            self.tables.winfo_y() + self.tables.winfo_height(),
        )

    def _load_demo(self, state: ComparisonState) -> None:
        steps = self.app.controller.last_demo_steps()
        previous = self._demo_steps[0]
        first = steps[0][0] if steps[0] else None
        if first is not (previous[0] if previous else None):
            self.pause_demo()
            self._demo_steps = steps
            self._demo_index = 0
            migrations = max(sum(step.state == "migrate" for step in side) for side in steps)
            self._migration_batch = max(1, (migrations + 11) // 12)
            before = self._insert_start or self._state
            self._insert_start = None
            self._before_insert = (
                before if first and first.op == "insert" and before and
                before.capacity == first.capacity and state.input_ids == [*before.input_ids, first.device_id]
                else None
            )
        self._state = state

    def remember_insert_start(self, state: ComparisonState) -> None:
        self._insert_start = state

    def _render_demo_frame(self, *, follow: bool = False, smooth: bool = False, grouped: int = 1) -> None:
        index = self._demo_index
        total = max(map(len, self._demo_steps))
        if total:
            operation = "查找" if self._demo_steps[0][0].op == "find" else "插入"
            batch = f" · 迁移 {grouped} 步" if grouped > 1 else ""
            self.demo_progress.set(f"{operation} · {index + 1} / {total} 步{batch}")
        else:
            self.demo_progress.set("查找或插入后自动演示")
        advanced = "normal" if index < total - 1 else "disabled"
        previous = "normal" if index > 0 else "disabled"
        self.demo_previous.configure(state=previous)
        self.demo_reset.configure(state=previous)
        self.demo_next.configure(state=advanced)
        self.demo_end.configure(state=advanced)
        self.demo_play.configure(
            state="normal" if total > 1 else "disabled",
            text="暂停" if self._demo_timer is not None else "播放",
        )

        for side, (card, steps) in enumerate(zip((self.chain_card, self.probe_card), self._demo_steps)):
            snapshot = self._state.chain if side == 0 else self._state.probe
            step = steps[min(index, len(steps) - 1)] if steps else None
            pending = None
            if step and step.op == "insert" and step.state != "inserted":
                if self._before_insert and step.state != "resize" and step.capacity == self._before_insert.capacity:
                    snapshot = self._before_insert.chain if side == 0 else self._before_insert.probe
                else:
                    pending = steps[0].device_id
            card.render(snapshot, animate=step is not None)
            card.show_step(step, pending=pending, follow=follow, smooth=smooth)

    def start_demo(self) -> None:
        """从首帧开始自动播放当前操作。"""
        self.seek_demo(0)
        if max(map(len, self._demo_steps)) > 1:
            self._schedule_demo()
            self.demo_play.configure(text="暂停")

    def seek_demo(self, index: int) -> None:
        self.pause_demo()
        total = max(map(len, self._demo_steps))
        self._demo_index = min(max(0, index), max(0, total - 1))
        self.chain_card.resume_follow()
        self.probe_card.resume_follow()
        if total:
            self._reveal_tables()
        self._render_demo_frame(follow=True)

    def toggle_demo(self) -> None:
        if self._demo_timer is not None:
            self.pause_demo()
            self._render_demo_frame()
            return
        total = max(map(len, self._demo_steps))
        if total < 2:
            return
        if self._demo_index == total - 1:
            self._demo_index = 0
        self.chain_card.resume_follow()
        self.probe_card.resume_follow()
        self._reveal_tables()
        self._schedule_demo()
        self._render_demo_frame(follow=True)

    def _schedule_demo(self) -> None:
        self._demo_timer = self.after(650, self._advance_demo)

    def _advance_demo(self) -> None:
        self._demo_timer = None
        first = index = self._demo_index + 1
        last = max(map(len, self._demo_steps)) - 1
        # 只成组播放连续的迁移帧，任何一侧的探测和写入帧都照常保留。
        while index < min(first + self._migration_batch - 1, last) and all(
            (index + 1 >= len(side) or side[index + 1].state == "migrate")
            and (index >= len(side) or side[index].state == "migrate")
            for side in self._demo_steps
        ):
            index += 1
        self._demo_index = index
        if index < last:
            self._schedule_demo()
        self._render_demo_frame(follow=True, smooth=index < last, grouped=index - first + 1)

    def pause_demo(self) -> None:
        if self._demo_timer is not None:
            self.after_cancel(self._demo_timer)
            self._demo_timer = None
            self.demo_play.configure(text="播放")
        self.chain_card.stop_follow()
        self.probe_card.stop_follow()

    def destroy(self) -> None:
        self.pause_demo()
        super().destroy()

    def render(self, state: ComparisonState) -> None:
        self.sync_controls(state)
        self.chain_card.set_title("拉链法")
        self.probe_card.set_title(state.probe.name)
        for item in self.result_tree.get_children():
            self.result_tree.delete(item)
        if state.last_result is not None:
            device = state.last_result
            status = STATUS_LABELS.get(device.status, device.status.value)
            self.result_tree.insert(
                "",
                "end",
                values=(device.id, device.name, device.device_type, status),
                tags=("online",) if device.status == Status.online else (),
            )
            self.result_tree.tag_configure("online", foreground=COLOR_GREEN)
        self.load_factor_var.set(f"{state.chain.load_factor:.2f}")
        self.conflict_var.set(str(state.home_extra_conflicts))
        self.probe_collision_var.set(str(state.probe_insert_collisions))
        if state.last_success is True:
            self.success_var.set("✓ 检索成功")
        elif state.last_success is False:
            self.success_var.set("未找到设备")
        else:
            self.success_var.set("等待检索")
        self._load_demo(state)
        self._render_demo_frame()
        self.scroll.update_scrollregion()


TABLE_HEADER_Y = 18
TABLE_START_Y = 40
TABLE_ROW_HEIGHT = 36
TABLE_BOTTOM_PAD = 12
TABLE_VIEWPORT_HEIGHT = 260


def table_content_height(bucket_count: int) -> int:
    """计算散列表可视化内容高度，覆盖全部地址行。

    Args:
        bucket_count: 桶/地址数量。

    Returns:
        绘制全部地址所需的画布内容高度（像素）。
    """
    return TABLE_START_Y + max(bucket_count, 0) * TABLE_ROW_HEIGHT + TABLE_BOTTOM_PAD


def table_row_top(index: int) -> int:
    """返回第 index 个地址行的顶部 y 坐标。"""
    return TABLE_START_Y + index * TABLE_ROW_HEIGHT


def reveal_canvas_range(canvas: tk.Canvas, axis: str, start: float, end: float) -> None:
    """滚动最少的距离，让给定内容进入视口。"""
    fraction = canvas_reveal_fraction(canvas, axis, start, end)
    if fraction is not None:
        getattr(canvas, f"{axis}view_moveto")(fraction)


def canvas_reveal_fraction(canvas: tk.Canvas, axis: str, start: float, end: float) -> float | None:
    left, top, right, bottom = map(float, canvas.tk.splitlist(canvas.cget("scrollregion")))
    origin, extent, viewport, offset = (
        (top, bottom - top, canvas.winfo_height(), canvas.canvasy(0)) if axis == "y"
        else (left, right - left, canvas.winfo_width(), canvas.canvasx(0))
    )
    if extent <= viewport:
        return None
    if end - start > viewport or start < offset:
        position = start
    elif end > offset + viewport:
        position = end - viewport
    else:
        return None
    return max(0, min((position - origin) / extent, 1 - viewport / extent))


class StrategyCard(ttk.Frame):
    """单侧策略可视化卡片。"""

    def __init__(self, master, title: str, chain_mode: bool):
        super().__init__(master, style="Card.TFrame", padding=12)
        self.chain_mode = chain_mode
        self._snapshot: StrategySnapshot | None = None
        self._animate = False
        self._pending: str | None = None
        self._focus_address: int | None = None
        self._painted_rows: set[int] = set()
        self._follow_suspended = False
        self._follow_timer: str | None = None
        self.title_label = ttk.Label(self, text=title, style="CardTitle.TLabel")
        self.title_label.pack(anchor="w", pady=(0, 4))
        self.step_status = tk.Label(self, text=" ", width=1, height=2, anchor="w",
                                    justify="left", padx=6, bg=COLOR_BG, fg=COLOR_TEXT)
        self.step_status.pack(fill="x", pady=(0, 6))

        body = ttk.Frame(self, style="Card.TFrame")
        body.pack(fill="both", expand=True)
        body.rowconfigure(0, weight=1)
        body.columnconfigure(0, weight=1)

        self.canvas = tk.Canvas(
            body,
            bg=COLOR_CARD,
            highlightthickness=0,
            height=TABLE_VIEWPORT_HEIGHT,
            yscrollincrement=1,
        )
        self.v_scroll = ttk.Scrollbar(body, orient="vertical", command=lambda *args: self._manual_view("y", *args))
        self.h_scroll = ttk.Scrollbar(body, orient="horizontal", command=lambda *args: self._manual_view("x", *args))
        self.canvas.configure(yscrollcommand=self._on_yview, xscrollcommand=self.h_scroll.set)
        self.canvas.bind("<Configure>", lambda _event: self._draw_visible_rows())
        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.v_scroll.grid(row=0, column=1, sticky="ns")
        self.h_scroll.grid(row=1, column=0, sticky="ew")

        # 仅标记滚轮目标，由 DeviceSystemApp 统一路由，避免双栏 bind_all 互相抢绑
        self._wheel_target = self.canvas
        self.canvas._wheel_target = self.canvas
        self.canvas._on_manual_scroll = self.suspend_follow
        body._wheel_target = self.canvas
        self.v_scroll._wheel_target = self.canvas
        self.h_scroll._wheel_target = self.canvas

        self.footer = tk.Label(
            self,
            text="查找次数：—",
            bg=COLOR_GREEN_SOFT,
            fg="#2E7D32",
            font=("PingFang SC", 11),
            anchor="w",
            padx=10,
            pady=6,
        )
        self.footer.pack(fill="x", pady=(8, 0))

    def set_title(self, title: str) -> None:
        """更新卡片标题（右侧策略切换时使用）。"""
        self.title_label.configure(text=title)

    def render(self, snapshot: StrategySnapshot, *, animate: bool = False) -> None:
        if self._snapshot is snapshot and self._animate == animate:
            return
        self._snapshot = snapshot
        self._animate = animate
        self._pending = None
        self._focus_address = None
        self._painted_rows.clear()
        self.stop_follow()
        self.canvas.delete("all")
        viewport_w = max(self.canvas.winfo_width(), 320)
        self.canvas.create_text(
            12,
            TABLE_HEADER_Y,
            text="地址",
            anchor="w",
            fill=COLOR_MUTED,
            font=("PingFang SC", 10),
        )
        right_title = "元素链表 (设备编号)" if self.chain_mode else "设备编号"
        self.canvas.create_text(
            70,
            TABLE_HEADER_Y,
            text=right_title,
            anchor="w",
            fill=COLOR_MUTED,
            font=("PingFang SC", 10),
        )
        max_x = viewport_w
        if self.chain_mode:
            for bucket in snapshot.buckets:
                if bucket.device_ids:
                    width = sum(self._chip_width(str(device_id)) + 8 for device_id in bucket.device_ids)
                    max_x = max(max_x, 86 + width + (len(bucket.device_ids) - 1) * 16)
        elif snapshot.buckets:
            max_x = max(max_x, 94 + max(
                (self._chip_width(str(bucket.device_ids[0])) for bucket in snapshot.buckets if bucket.device_ids),
                default=0,
            ))
        content_h = table_content_height(len(snapshot.buckets))
        self.canvas.configure(scrollregion=(0, 0, max_x, content_h))
        self._draw_visible_rows()
        if snapshot.search_count is None:
            self.footer.configure(text="查找次数：—")
        else:
            self.footer.configure(text=f"查找次数：{snapshot.search_count}")

    def _on_yview(self, first: str, last: str) -> None:
        self.v_scroll.set(first, last)
        self._draw_visible_rows()

    def _draw_visible_rows(self) -> None:
        if self._snapshot is None:
            return
        canvas = self.canvas
        height = canvas.winfo_height()
        if height <= 1:
            height = canvas.winfo_pixels(canvas.cget("height"))
        top = canvas.canvasy(0)
        first = max(0, int((top - TABLE_START_Y) // TABLE_ROW_HEIGHT) - 2)
        last = min(len(self._snapshot.buckets), int((top + height - TABLE_START_Y) // TABLE_ROW_HEIGHT) + 3)
        visible = set(range(first, last))
        if self._focus_address is not None:
            visible.add(self._focus_address)
        for index in self._painted_rows - visible:
            canvas.delete(f"row-{index}")
        for index in sorted(visible - self._painted_rows):
            self._draw_row(index)
        self._painted_rows = visible
        if self._pending:
            canvas.itemconfigure(self._pending, state="hidden")
        canvas.tag_raise("active-step")

    def _draw_row(self, index: int) -> None:
        bucket = self._snapshot.buckets[index]
        y = table_row_top(index)
        tag = f"row-{index}"
        canvas = self.canvas
        canvas.create_text(24, y + 12, text=str(bucket.address), fill=COLOR_TEXT, font=("Helvetica", 11), tags=(tag,))
        x = 70
        if not bucket.device_ids:
            if bucket.states == ["deleted"]:
                self._chip(x, y, "删除标记", "deleted", (tag,))
            else:
                canvas.create_text(x, y + 12, text="—", anchor="w", fill=COLOR_MUTED, tags=(tag,))
            return
        for offset, device_id in enumerate(bucket.device_ids):
            state = bucket.states[offset] if not self._animate and offset < len(bucket.states) else "normal"
            x += self._chip(x, y, str(device_id), state, (tag, f"device-{device_id}", f"entry-{device_id}")) + 8
            if self.chain_mode and offset < len(bucket.device_ids) - 1:
                canvas.create_text(x, y + 12, text="→", fill=COLOR_MUTED, font=("Helvetica", 12),
                                   tags=(tag, f"entry-{bucket.device_ids[offset + 1]}",))
                x += 16

    def show_step(self, step: DemoStep | None, *, pending: int | None, follow: bool, smooth: bool = False) -> None:
        canvas = self.canvas
        canvas.delete("active-step")
        pending_tag = f"entry-{pending}" if pending is not None else None
        if pending_tag != self._pending:
            if self._pending:
                canvas.itemconfigure(self._pending, state="normal")
            if pending_tag:
                canvas.itemconfigure(pending_tag, state="hidden")
            self._pending = pending_tag
        self._focus_address = step.address if step and 0 <= step.address < len(self._snapshot.buckets) else None
        self._draw_visible_rows()
        if step is None:
            self.step_status.configure(text=" ", bg=COLOR_BG)
            return

        color = {
            "hash": "#235A96", "occupied": "#AF5C00", "deleted": "#68788A",
            "resize": "#6940A4", "migrate": "#6940A4", "inserted": "#23813A", "miss": "#A4262C",
        }.get(step.state, COLOR_PRIMARY_BTN)
        if step.action == "命中":
            color = "#23813A"
        detail = f"地址 {step.address}" if step.address >= 0 else ""
        if step.note:
            detail = f"{detail} · {step.note}" if detail else step.note
        self.step_status.configure(text=f"{step.action}\n{detail}", fg=color, bg=COLOR_BG)
        if step.address < 0:
            return

        focus_id = step.seen_id if step.state == "occupied" else step.device_id
        node_step = step.state in ("occupied", "migrate", "inserted")
        node = canvas.bbox(f"device-{focus_id}") if node_step else None
        y = table_row_top(step.address)
        if node:
            left, top, right, bottom = node
        else:
            left, top, right, bottom = 6, y, 114, y + 26
        canvas.create_rectangle(left - 2, top - 2, right + 2, bottom + 2, outline=color,
                                width=3, tags=("active-step",))
        if follow and not self._follow_suspended:
            self._follow_step(left, top, right, bottom, smooth)

    def _manual_view(self, axis: str, *args) -> None:
        self.suspend_follow()
        getattr(self.canvas, f"{axis}view")(*args)

    def suspend_follow(self) -> None:
        self._follow_suspended = True
        self.stop_follow()

    def resume_follow(self) -> None:
        self._follow_suspended = False

    def stop_follow(self) -> None:
        if self._follow_timer is not None:
            self.after_cancel(self._follow_timer)
            self._follow_timer = None

    def _follow_step(self, left: float, top: float, right: float, bottom: float, smooth: bool) -> None:
        self.stop_follow()
        canvas = self.canvas
        movements = []
        for axis, start, end in (("x", max(0, left - 5), right + 8), ("y", top - 5, bottom + 5)):
            destination = canvas_reveal_fraction(canvas, axis, start, end)
            if destination is not None:
                origin = getattr(canvas, f"{axis}view")()[0]
                movements.append((getattr(canvas, f"{axis}view_moveto"), origin, destination))
        if not movements:
            return

        def move(frame: int) -> None:
            self._follow_timer = None
            progress = 1 - (1 - frame / 5) ** 2
            for view, origin, destination in movements:
                view(origin + (destination - origin) * progress)
            if frame < 5:
                self._follow_timer = self.after(16, move, frame + 1)

        move(1 if smooth else 5)

    @staticmethod
    def _chip_width(text: str) -> int:
        return 8 * max(len(text), 2) + 20

    def _chip(self, x: int, y: int, text: str, state: str, tags=()) -> int:
        w = self._chip_width(text)
        h = 26
        if state == "hit":
            fill, outline, fg = "#E8F5E9", COLOR_GREEN, COLOR_GREEN
        elif state == "visited":
            fill, outline, fg = "#FFF3E0", COLOR_ORANGE, COLOR_ORANGE
        elif state == "deleted":
            fill, outline, fg = "#ECEFF1", COLOR_MUTED, COLOR_MUTED
        else:
            fill, outline, fg = "#FFFFFF", COLOR_BORDER, COLOR_TEXT
        self.canvas.create_rectangle(x, y, x + w, y + h, fill=fill, outline=outline, width=2, tags=tags)
        self.canvas.create_text(x + w / 2, y + h / 2, text=text, fill=fg,
                                font=("Helvetica", 11, "bold"), tags=tags)
        return w


class DeviceManageView(ttk.Frame):
    """设备管理页：增删改查列表。"""

    def __init__(self, master, app: "DeviceSystemApp"):
        super().__init__(master, style="Content.TFrame")
        self.app = app
        self._result_version: int | None = None
        self._pending_selection: str | None = None
        self.scroll = ScrollableFrame(self)
        self.scroll.pack(fill="both", expand=True)
        root = self.scroll.inner
        form = ttk.Frame(root, style="Card.TFrame", padding=16)
        form.pack(fill="x", padx=16, pady=16)
        self.vars = {
            "id": tk.StringVar(),
            "name": tk.StringVar(value="温湿度传感器"),
            "region": tk.StringVar(value="默认区域"),
            "device_type": tk.StringVar(value="环境监测"),
            "status": tk.StringVar(value="online"),
        }
        labels = [("id", "设备编号"), ("name", "设备名称"), ("region", "区域"), ("device_type", "设备类型")]
        for col, (key, label) in enumerate(labels):
            ttk.Label(form, text=label, style="FieldLabel.TLabel").grid(row=0, column=col, sticky="w", padx=4)
            ttk.Entry(form, textvariable=self.vars[key], width=16).grid(row=1, column=col, sticky="w", padx=4)
        ttk.Label(form, text="运行状态", style="FieldLabel.TLabel").grid(row=0, column=4, sticky="w", padx=4)
        ttk.Combobox(
            form,
            textvariable=self.vars["status"],
            values=[s.value for s in Status],
            state="readonly",
            width=12,
        ).grid(row=1, column=4, sticky="w", padx=4)
        # 按钮换到下一行自适应网格，避免 980/1180 宽下右侧「导出 CSV」被裁切
        actions = ttk.Frame(form, style="Card.TFrame")
        actions.grid(row=2, column=0, columnspan=5, sticky="ew", pady=(10, 0))
        action_buttons = (
            ("新增", "Primary.TButton", self._add),
            ("更新", "Outline.TButton", self._update),
            ("删除", "Outline.TButton", self._delete),
            ("导出 CSV", "Outline.TButton", self.app.on_export),
        )
        for index, (label, style_name, command) in enumerate(action_buttons):
            ttk.Button(actions, text=label, style=style_name, command=command).grid(
                row=0, column=index, sticky="ew", padx=3, pady=2
            )
            actions.columnconfigure(index, weight=1)

        table_card = ttk.Frame(root, style="Card.TFrame", padding=12)
        table_card.pack(fill="x", padx=16, pady=(0, 16))
        columns = ("id", "name", "region", "device_type", "status")
        self.tree = ttk.Treeview(table_card, columns=columns, show="headings", height=16, selectmode="browse")
        headings = {
            "id": "编号",
            "name": "名称",
            "region": "区域",
            "device_type": "类型",
            "status": "状态",
        }
        for key in columns:
            self.tree.heading(key, text=headings[key])
            self.tree.column(key, width=110, anchor="center")
        self.tree.pack(fill="both", expand=True)
        self.tree.bind("<<TreeviewSelect>>", self._on_select)

    def _parse_device(self) -> Device:
        return Device(
            int(self.vars["id"].get().strip()),
            self.vars["name"].get(),
            self.vars["region"].get(),
            self.vars["device_type"].get(),
            Status(self.vars["status"].get()),
        )

    def _add(self) -> None:
        try:
            device = self._parse_device()
            before = self.app.comparison_state()
            self.app.controller.insert(
                device.id, device.name, device.region, device.device_type, device.status.value
            )
            self.app.remember_insert_start(before)
            self._pending_selection = str(device.id)
            self.app.refresh()
        except Exception as error:
            messagebox.showerror("新增失败", str(error), parent=self)

    def _check_target(self, device_id: int) -> None:
        selected = self.tree.selection()
        if selected and selected != (str(device_id),):
            raise ValueError(f"列表选中的是设备 {selected[0]}，表单编号为 {device_id}。请先选中要操作的设备。")

    def _update(self) -> None:
        try:
            device = self._parse_device()
            self._check_target(device.id)
            self.app.controller.update(device)
            self.app.refresh()
        except Exception as error:
            messagebox.showerror("更新失败", str(error), parent=self)

    def _delete(self) -> None:
        try:
            device_id = int(self.vars["id"].get().strip())
            self._check_target(device_id)
            self.app.controller.delete(device_id)
            self.app.refresh()
        except Exception as error:
            messagebox.showerror("删除失败", str(error), parent=self)

    def show_lookup(self, device_id: int, device: Device | None) -> None:
        """立即更新表单，列表延迟到管理页显示时再定位。"""
        self.tree.selection_remove(*self.tree.selection())
        self.tree.focus("")
        self._pending_selection = str(device_id) if device is not None else None
        self.vars["id"].set(str(device_id))
        self.vars["name"].set(device.name if device else "")
        self.vars["region"].set(device.region if device else "")
        self.vars["device_type"].set(device.device_type if device else "")
        self.vars["status"].set(device.status.value if device else Status.unknown.value)

    def _on_select(self, _event=None) -> None:
        selected = self.tree.selection()
        if not selected:
            return
        values = self.tree.item(selected[0], "values")
        self.vars["id"].set(values[0])
        self.vars["name"].set(values[1])
        self.vars["region"].set(values[2])
        self.vars["device_type"].set(values[3])
        reverse = {label: status.value for status, label in STATUS_LABELS.items()}
        self.vars["status"].set(reverse.get(values[4], values[4]))

    def render(self) -> None:
        version = self.app.controller.data_version
        if self._result_version != version:
            sync_device_rows(self.tree, self.app.controller.list_devices())
            self._result_version = version
            self.scroll.update_scrollregion()
        iid = self._pending_selection
        self._pending_selection = None
        if iid is not None and self.tree.exists(iid):
            self.tree.selection_set(iid)
            self.tree.focus(iid)
            self.tree.see(iid)


class SearchView(ttk.Frame):
    """设备检索页：组合条件检索。

    状态机区分全量 / 属性检索 / 编号查找；零匹配保持空表，
    切页 refresh 时不会偷偷回填全部设备。
    """

    def __init__(self, master, app: "DeviceSystemApp"):
        super().__init__(master, style="Content.TFrame")
        self.app = app
        self.scroll = ScrollableFrame(self)
        self.scroll.pack(fill="both", expand=True)
        root = self.scroll.inner
        card = ttk.Frame(root, style="Card.TFrame", padding=16)
        card.pack(fill="x", padx=16, pady=16)
        self.name_var = tk.StringVar()
        self.region_var = tk.StringVar()
        self.type_var = tk.StringVar()
        # all | criteria | find_id
        self._mode = "all"
        self._criteria: dict[str, str] = {}
        self._find_key: int | None = None
        self._result_version: int | None = None
        for col, (label, var) in enumerate(
            (("名称", self.name_var), ("区域", self.region_var), ("类型", self.type_var))
        ):
            ttk.Label(card, text=label, style="FieldLabel.TLabel").grid(row=0, column=col, sticky="w", padx=4)
            card.columnconfigure(col, weight=1, uniform="criteria")
            ttk.Entry(card, textvariable=var, width=12).grid(row=1, column=col, sticky="ew", padx=4)
        ttk.Button(card, text="检索", style="Primary.TButton", command=self._search).grid(
            row=1, column=3, padx=8, sticky="ew"
        )
        ttk.Label(card, text="设备编号", style="FieldLabel.TLabel").grid(
            row=2, column=0, sticky="w", padx=4, pady=(10, 0)
        )
        self.id_var = tk.StringVar()
        ttk.Entry(card, textvariable=self.id_var, width=12).grid(row=3, column=0, sticky="ew", padx=4)
        ttk.Button(card, text="按编号查找", style="Outline.TButton", command=self._find_id).grid(
            row=3, column=1, sticky="w", padx=4
        )

        table_card = ttk.Frame(root, style="Card.TFrame", padding=12)
        table_card.pack(fill="x", padx=16, pady=(0, 16))
        columns = ("id", "name", "region", "device_type", "status")
        self.tree = ttk.Treeview(table_card, columns=columns, show="headings", height=16)
        for key, text in zip(
            columns, ("编号", "名称", "区域", "类型", "状态"), strict=True
        ):
            self.tree.heading(key, text=text)
            self.tree.column(key, width=110, anchor="center")
        self.tree.pack(fill="both", expand=True)
        self.hint = ttk.Label(table_card, text="", style="Muted.TLabel")
        self.hint.pack(anchor="w", pady=(8, 0))

    def _search(self) -> None:
        criteria = {}
        if self.name_var.get().strip():
            criteria["name"] = self.name_var.get().strip()
        if self.region_var.get().strip():
            criteria["region"] = self.region_var.get().strip()
        if self.type_var.get().strip():
            criteria["device_type"] = self.type_var.get().strip()
        try:
            rows = self.app.controller.search(**criteria) if criteria else self.app.controller.list_devices()
        except Exception as error:
            messagebox.showerror("检索失败", str(error), parent=self)
            return
        self._mode = "criteria" if criteria else "all"
        self._criteria = dict(criteria)
        self._find_key = None
        self._result_version = self.app.controller.data_version
        self._fill(rows)
        if criteria:
            self.hint.configure(text=f"共 {len(rows)} 条匹配")
        else:
            self.hint.configure(text=f"当前共 {len(rows)} 台设备")

    def _find_id(self) -> None:
        try:
            device_id = int(self.id_var.get().strip())
            device = self.app.lookup_device(device_id)
            self._mode = "find_id"
            self._find_key = device_id
            self._criteria = {}
            self._result_version = self.app.controller.data_version
            self._fill([device] if device else [])
            self.hint.configure(text="命中 1 条" if device else "未找到设备")
            self.app.show_page("hash")
            self.app.start_hash_demo()
        except Exception as error:
            messagebox.showerror("查找失败", str(error), parent=self)

    def _fill(self, rows: list[Device]) -> None:
        sync_device_rows(self.tree, rows)

    def _apply_mode(self) -> None:
        """按当前检索模式重求值；零匹配保持空表。"""
        if self._mode == "all":
            rows = self.app.controller.list_devices()
            self._fill(rows)
            self.hint.configure(text=f"当前共 {len(rows)} 台设备")
            return
        if self._mode == "criteria":
            rows = self.app.controller.search(**self._criteria) if self._criteria else self.app.controller.list_devices()
            self._fill(rows)
            self.hint.configure(text=f"共 {len(rows)} 条匹配")
            return
        # find_id：不调用 controller.find，避免刷新时改写构建页探测高亮
        key = self._find_key
        rows = [device for device in self.app.controller.list_devices() if device.id == key]
        self._fill(rows)
        self.hint.configure(text="命中 1 条" if rows else "未找到设备")

    def render(self) -> None:
        version = self.app.controller.data_version
        if self._result_version != version:
            self._apply_mode()
            self._result_version = version
            self.scroll.update_scrollregion()


class PerfView(ttk.Frame):
    """性能分析页：对比两套策略的装填与冲突。"""

    def __init__(self, master, app: "DeviceSystemApp"):
        super().__init__(master, style="Content.TFrame")
        self.app = app
        self._chain_lengths: list[int] = []
        self._max_chain = 1
        self._bar_range: tuple[int, int] | None = None
        self.scroll = ScrollableFrame(self)
        self.scroll.pack(fill="both", expand=True)
        root = self.scroll.inner
        card = ttk.Frame(root, style="Card.TFrame", padding=16)
        card.pack(fill="x", padx=16, pady=16)
        ttk.Label(card, text="性能分析", style="CardTitle.TLabel").pack(anchor="w")
        self.summary = ttk.Label(card, text="", style="Muted.TLabel", justify="left")
        self.summary.pack(anchor="w", pady=12)
        chart = ttk.Frame(card, style="Card.TFrame")
        chart.pack(fill="both", expand=True)
        chart.rowconfigure(0, weight=1)
        chart.columnconfigure(0, weight=1)
        self.canvas = tk.Canvas(chart, bg=COLOR_CARD, highlightthickness=0, height=220)
        self.h_scroll = ttk.Scrollbar(chart, orient="horizontal", command=self.canvas.xview)
        self.canvas.configure(xscrollcommand=self._on_xview)
        self.canvas.bind("<Configure>", lambda _event: self._draw_chart_bars())
        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.h_scroll.grid(row=1, column=0, sticky="ew")
        self.canvas._wheel_target = self.canvas
        self.h_scroll._wheel_target = self.canvas
        chart._wheel_target = self.canvas
        ttk.Button(card, text="重新统计", style="Primary.TButton", command=self.app.refresh).pack(
            anchor="e", pady=(12, 0)
        )

    def render(self, state: ComparisonState) -> None:
        text = (
            f"散列函数：{state.hash_label}\n"
            f"表容量：{state.capacity}\n"
            f"设备数：{len(state.input_ids)}\n"
            f"右侧策略：{state.probe.name}（{state.probe_strategy}）\n"
            f"拉链法装填因子：{state.chain.load_factor:.3f}\n"
            f"{state.probe.name}装填因子：{state.probe.load_factor:.3f}\n"
            f"同初址额外设备数：{state.home_extra_conflicts}\n"
            f"开放寻址首探冲突：{state.probe_insert_collisions}\n"
        )
        if state.chain.search_count is not None:
            text += (
                f"最近查找次数（拉链法）：{state.chain.search_count}\n"
                f"最近查找次数（{state.probe.name}）：{state.probe.search_count}\n"
            )
        self.summary.configure(text=text)
        lengths = [len(bucket.device_ids) for bucket in state.chain.buckets]
        if lengths != self._chain_lengths:
            self._chain_lengths = lengths
            self._max_chain = max(lengths, default=1) or 1
            self._bar_range = None
            width = max(480, 50 + len(lengths) * 28)
            self.canvas.configure(scrollregion=(0, 0, width, 200))
            self._draw_chart_bars()
        if not self.canvas.find_withtag("title"):
            self.canvas.create_text(10, 16, text="拉链法各地址链长", anchor="w", fill=COLOR_TEXT, tags=("title",))
        self.scroll.update_scrollregion()

    def _on_xview(self, first: str, last: str) -> None:
        self.h_scroll.set(first, last)
        self._draw_chart_bars()

    def _draw_chart_bars(self) -> None:
        canvas = self.canvas
        left = canvas.canvasx(0)
        first = max(0, int((left - 30) // 28))
        last = min(len(self._chain_lengths), int((left + canvas.winfo_width() - 30) // 28) + 2)
        if self._bar_range == (first, last):
            return
        self._bar_range = (first, last)
        canvas.delete("bar")
        for index in range(first, last):
            x = 30 + index * 28
            height = int(self._chain_lengths[index] / self._max_chain * 140)
            canvas.create_rectangle(x, 170 - height, x + 24, 170, fill=COLOR_NAV_ACTIVE, outline="", tags=("bar",))
            canvas.create_text(x + 12, 182, text=str(index), fill=COLOR_MUTED, font=("Helvetica", 8), tags=("bar",))


class DeviceSystemApp(tk.Tk):
    """应用主窗口。"""

    def __init__(self, controller: DualHashController):
        super().__init__()
        self.controller = controller
        self.title("基于散列表的海量物联网设备信息检索系统")
        self.geometry("1180x760")
        self.minsize(980, 640)
        self.configure(bg=COLOR_BG)
        self._page = "hash"
        self._frames: dict[str, ttk.Frame] = {}
        self._nav_buttons: dict[str, tk.Label] = {}
        self._comparison: ComparisonState | None = None
        self._comparison_version: int | None = None
        self._rendered_versions: dict[str, int] = {}
        self._init_style()
        self._build_chrome()
        self._bind_mousewheel()

    def _init_style(self) -> None:
        style = ttk.Style(self)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure("Content.TFrame", background=COLOR_BG)
        style.configure("Card.TFrame", background=COLOR_CARD)
        style.configure("Nav.TFrame", background=COLOR_NAV_BG)
        style.configure("FieldLabel.TLabel", background=COLOR_CARD, foreground=COLOR_MUTED, font=("PingFang SC", 10))
        style.configure("Muted.TLabel", background=COLOR_BG, foreground=COLOR_MUTED, font=("PingFang SC", 10))
        style.configure("CardTitle.TLabel", background=COLOR_CARD, foreground=COLOR_TEXT, font=("PingFang SC", 13, "bold"))
        style.configure("Primary.TButton", background=COLOR_PRIMARY_BTN, foreground="#FFFFFF", padding=(12, 6))
        style.map("Primary.TButton", background=[("active", "#0A2F5A")])
        style.configure("Outline.TButton", background="#FFFFFF", foreground=COLOR_PRIMARY_BTN, padding=(12, 6))
        style.configure("Result.Treeview", rowheight=28, font=("PingFang SC", 10))
        style.configure("Treeview", background=COLOR_CARD, fieldbackground=COLOR_CARD, foreground=COLOR_TEXT)

    def _build_chrome(self) -> None:
        header = tk.Frame(self, bg=COLOR_HEADER, height=78)
        header.pack(fill="x")
        header.pack_propagate(False)
        brand = tk.Frame(header, bg=COLOR_HEADER)
        brand.pack(side="left", padx=(26, 0))
        assets = Path(__file__).with_name("assets")
        self._school_emblem_image = tk.PhotoImage(master=self, file=str(assets / "njupt-emblem-white.png"))
        tk.Label(
            brand, image=self._school_emblem_image, bg=COLOR_HEADER,
            borderwidth=0, highlightthickness=0,
        ).pack(side="left", padx=(0, 10))
        school_names = tk.Frame(brand, bg=COLOR_HEADER)
        school_names.pack(side="left")
        self._school_name_image = tk.PhotoImage(master=self, file=str(assets / "njupt-name-zh.png"))
        tk.Label(
            school_names, text="南京邮电大学", image=self._school_name_image, bg=COLOR_HEADER,
            borderwidth=0, highlightthickness=0,
        ).pack(anchor="w")
        tk.Label(
            school_names, text="Nanjing University of Posts\nand Telecommunications",
            justify="left", font=("Arial", -12), fg="#EDF4FF", bg=COLOR_HEADER,
            borderwidth=0, highlightthickness=0, padx=0, pady=0,
        ).pack(anchor="w")
        tk.Frame(header, width=1, height=52, bg="#A4B7CF").pack(side="left", padx=(38, 16))
        title_box = tk.Frame(header, bg=COLOR_HEADER)
        title_box.pack(side="left", expand=True)
        tk.Label(
            title_box,
            text="基于散列表的海量物联网设备信息检索系统",
            bg=COLOR_HEADER,
            fg="#FFFFFF",
            font=("PingFang SC", 18, "bold"),
        ).pack()
        tk.Label(
            title_box,
            text="Hash-based Massive IoT Device Retrieval System",
            bg=COLOR_HEADER,
            fg="#B8C7DC",
            font=("Helvetica", 10),
        ).pack()

        body = ttk.Frame(self, style="Content.TFrame")
        body.pack(fill="both", expand=True)
        nav = ttk.Frame(body, style="Nav.TFrame", width=168)
        nav.pack(side="left", fill="y")
        nav.pack_propagate(False)
        for key, label, icon in NAV_ITEMS:
            item = tk.Label(
                nav,
                text=f"  {icon}  {label}",
                anchor="w",
                bg=COLOR_NAV_BG,
                fg=COLOR_TEXT,
                font=("PingFang SC", 12),
                padx=12,
                pady=14,
                cursor="hand2",
            )
            item.pack(fill="x", padx=10, pady=6)
            item.bind("<Button-1>", lambda _e, k=key: self.show_page(k))
            self._nav_buttons[key] = item

        content = ttk.Frame(body, style="Content.TFrame")
        content.pack(side="left", fill="both", expand=True)
        self._frames["hash"] = HashBuildView(content, self)
        self._frames["devices"] = DeviceManageView(content, self)
        self._frames["search"] = SearchView(content, self)
        self._frames["perf"] = PerfView(content, self)
        self.show_page("hash")

    def _bind_mousewheel(self) -> None:
        # 在控件类绑定之前处理滚轮，让到边界的内层控件把滚动交给整页。
        tag = "DeviceSystemWheel"
        widgets = [self]
        while widgets:
            widget = widgets.pop()
            widget.bindtags((tag, *widget.bindtags()))
            widgets.extend(widget.winfo_children())

        self.bind_class(tag, "<MouseWheel>", self._on_mousewheel)
        self.bind_class(tag, "<Shift-MouseWheel>", lambda event: self._on_mousewheel(event, axis="x"))
        self.bind_class(tag, "<Button-4>", self._on_mousewheel)
        self.bind_class(tag, "<Button-5>", self._on_mousewheel)
        # Tk 9 的触控板会发送独立事件。旧版 Tk 仍使用上面的滚轮绑定。
        if self.tk.call("info", "commands", "::tk::PreciseScrollDeltas"):
            self.bind_class(tag, "<TouchpadScroll>", self._on_touchpad_scroll)

    def _on_mousewheel(self, event, axis="y") -> str | None:
        widget = self._wheel_widget(event)
        if isinstance(widget, ttk.Scrollbar) and widget.cget("orient") == "horizontal":
            axis = "x"
        targets = tuple(wheel_targets(widget))
        if targets:
            self._scroll_wheel(targets, axis, wheel_delta(event))
            return "break"
        return None

    def _on_touchpad_scroll(self, event) -> str | None:
        widget = self._wheel_widget(event)
        dx, dy = self.tk.call("::tk::PreciseScrollDeltas", event.delta)
        targets = tuple(wheel_targets(widget))
        if targets:
            self._scroll_wheel(targets, "x", -int(dx), precise=True)
            self._scroll_wheel(targets, "y", -int(dy), precise=True)
            return "break"
        return None

    def _wheel_widget(self, event):
        return self.winfo_containing(event.x_root, event.y_root) or event.widget

    @staticmethod
    def _scroll_wheel(targets, axis, delta, *, precise=False) -> None:
        if not delta:
            return
        pixels_per_unit = 2 if precise else 32
        remaining = delta * pixels_per_unit
        for target in targets:
            on_manual_scroll = getattr(target, "_on_manual_scroll", None)
            if on_manual_scroll is not None:
                on_manual_scroll()
            view = getattr(target, f"{axis}view")
            before = view()
            first, last = before
            if (remaining < 0 and first <= 0) or (remaining > 0 and last >= 1):
                continue
            # 画布纵向用像素步进；表格和列表保留按行滚动。
            if axis == "y" and isinstance(target, tk.Canvas) and target.winfo_pixels(target.cget("yscrollincrement")) == 1:
                offset = target.canvasy(0)
                view("scroll", remaining, "units")
                amount_used = int(round(target.canvasy(0) - offset))
            else:
                units = (abs(remaining) + pixels_per_unit - 1) // pixels_per_unit
                view("scroll", units if remaining > 0 else -units, "units")
                if view() != before:
                    return
                continue
            if abs(amount_used) >= abs(remaining):
                return
            remaining -= amount_used

    def show_page(self, key: str) -> None:
        if key != "hash":
            self._frames["hash"].pause_demo()
        self._page = key
        for name, frame in self._frames.items():
            if name == key:
                frame.pack(fill="both", expand=True)
            else:
                frame.pack_forget()
        for name, button in self._nav_buttons.items():
            if name == key:
                button.configure(bg=COLOR_NAV_ACTIVE, fg="#FFFFFF")
            else:
                button.configure(bg=COLOR_NAV_BG, fg=COLOR_TEXT)
        self.refresh()

    def refresh(self) -> None:
        frame = self._frames[self._page]
        if self._page in ("devices", "search"):
            frame.render()
            return
        version = self.controller.comparison_version
        if self._rendered_versions.get(self._page) != version:
            frame.render(self.comparison_state())
            self._rendered_versions[self._page] = version

    def comparison_state(self) -> ComparisonState:
        version = self.controller.comparison_version
        if self._comparison is None or self._comparison_version != version:
            self._comparison = self.controller.snapshot()
            self._comparison_version = version
        return self._comparison

    def remember_insert_start(self, state: ComparisonState) -> None:
        self._frames["hash"].remember_insert_start(state)

    def lookup_device(self, device_id: int) -> Device | None:
        """构建页和检索页共用同一条查找、同步路径。"""
        device, _, _ = self.controller.find(device_id)
        if device is None:
            self.sync_operation_device_id(device_id)
        else:
            self.sync_operation_device(device)
        return device

    def sync_operation_device_id(self, device_id: int) -> None:
        """未命中时保留查询编号，清除之前的管理页选中项。"""
        self._frames["hash"].device_id_var.set(str(device_id))
        self._frames["devices"].show_lookup(device_id, None)

    def sync_operation_device(self, device: Device) -> None:
        """同步构建页和管理页的操作对象。"""
        self._frames["hash"].device_id_var.set(str(device.id))
        self._frames["devices"].show_lookup(device.id, device)

    def _parse_device_id(self) -> int:
        raw = self._frames["hash"].device_id_var.get().strip()
        if not raw:
            raise ValueError("请先填写设备编号")
        return int(raw)

    def apply_hash_config(self) -> None:
        try:
            capacity = int(self._frames["hash"].capacity_var.get().strip())
            selected = self._frames["hash"].hash_var.get()
            hash_name = "folding" if selected.startswith("folding") else "remainder"
            probe_selected = self._frames["hash"].probe_var.get()
            probe_strategy = "linear"
            for name in PROBE_STRATEGIES:
                if probe_selected.startswith(name):
                    probe_strategy = name
                    break
            self.controller.configure(
                capacity=capacity, hash_name=hash_name, probe_strategy=probe_strategy
            )
            self.refresh()
        except Exception as error:
            self._frames["hash"].sync_controls(self.comparison_state())
            messagebox.showerror("配置失败", str(error), parent=self)

    def start_hash_demo(self) -> None:
        self._frames["hash"].start_demo()

    def on_find(self) -> None:
        try:
            device_id = self._parse_device_id()
            self.lookup_device(device_id)
            self.refresh()
            self.start_hash_demo()
        except Exception as error:
            messagebox.showerror("查找失败", str(error), parent=self)

    def on_insert(self) -> None:
        try:
            device_id = self._parse_device_id()
            before = self.comparison_state()
            self.controller.insert(device_id)
            self.remember_insert_start(before)
            self.refresh()
            self.start_hash_demo()
        except Exception as error:
            messagebox.showerror("插入失败", str(error), parent=self)

    def on_delete(self) -> None:
        try:
            device_id = self._parse_device_id()
            self.controller.delete(device_id)
            self.refresh()
        except Exception as error:
            messagebox.showerror("删除失败", str(error), parent=self)

    def on_import(self) -> None:
        path = filedialog.askopenfilename(
            parent=self,
            title="批量导入 CSV",
            filetypes=[("CSV", "*.csv"), ("全部文件", "*.*")],
        )
        if not path:
            return
        try:
            result = self.controller.import_csv(Path(path))
            summary = f"成功导入 {result.count} 台设备"
            if result.warnings:
                detail = summary + "\n\n警告:\n" + "\n".join(result.warnings)
                messagebox.showwarning("导入完成（含警告）", detail, parent=self)
            else:
                messagebox.showinfo("导入完成", summary, parent=self)
            self.refresh()
        except Exception as error:
            messagebox.showerror("导入失败", str(error), parent=self)
            self.refresh()

    def on_export(self) -> None:
        path = filedialog.asksaveasfilename(
            parent=self,
            title="导出 CSV",
            defaultextension=".csv",
            filetypes=[("CSV", "*.csv")],
        )
        if not path:
            return
        try:
            self.controller.save_csv(Path(path))
            messagebox.showinfo("导出完成", "已保存当前数据集", parent=self)
        except Exception as error:
            messagebox.showerror("导出失败", str(error), parent=self)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="物联网设备散列表检索图形界面")
    parser.add_argument("--capacity", type=int, default=10)
    parser.add_argument("--hash", choices=list(HASH_FUNCTIONS), default="remainder")
    parser.add_argument("--grow-at", type=float, default=None)
    parser.add_argument("--smoke-test", action="store_true", help=argparse.SUPPRESS)
    return parser


def main(argv: list[str] | None = None) -> int:
    """启动图形界面。

    Args:
        argv: 可选启动参数。

    Returns:
        进程退出码。
    """
    options = build_parser().parse_args(argv)
    controller = DualHashController(options.capacity, options.hash, options.grow_at)
    app = DeviceSystemApp(controller)
    if options.smoke_test:
        try:
            app.update()
            if not app.winfo_viewable():
                raise RuntimeError("Tk 窗口未能显示")
        finally:
            app.destroy()
        return 0
    app.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
