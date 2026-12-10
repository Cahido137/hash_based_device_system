"""基于散列表的海量物联网设备信息检索系统 · 图形界面。

布局对齐课程设计稿：顶栏南邮标识与标题、左侧导航、散列表构建页双栏
对比拉链法与开放寻址（线性/二次/双重），并提供设备管理、设备检索与性能分析页。
"""

from __future__ import annotations

import argparse
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from .config import HASH_FUNCTIONS
from .gui_controller import (
    STATUS_LABELS,
    ComparisonState,
    DemoStep,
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
            ("查看动画", "Outline.TButton", self.show_demo),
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

        mid = ttk.Frame(root, style="Content.TFrame")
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

        self.demo_panel = ttk.Frame(root, style="Card.TFrame", padding=12)
        self.demo_panel.pack(fill="x", padx=16, pady=(0, 16))
        demo_head = ttk.Frame(self.demo_panel, style="Card.TFrame")
        demo_head.pack(fill="x")
        ttk.Label(demo_head, text="操作动画", style="CardTitle.TLabel").pack(side="left")
        self.demo_progress = tk.StringVar()
        ttk.Label(demo_head, textvariable=self.demo_progress, style="FieldLabel.TLabel").pack(
            side="left", padx=12
        )

        controls = ttk.Frame(self.demo_panel, style="Card.TFrame")
        controls.pack(fill="x", pady=(8, 0))
        self.demo_reset = ttk.Button(controls, text="回到开头", command=lambda: self.seek_demo(0))
        self.demo_previous = ttk.Button(
            controls, text="上一步", command=lambda: self.seek_demo(self._demo_index - 1)
        )
        self.demo_play = ttk.Button(controls, text="播放", command=self.toggle_demo)
        self.demo_next = ttk.Button(
            controls, text="下一步", command=lambda: self.seek_demo(self._demo_index + 1)
        )
        for button in (self.demo_reset, self.demo_previous, self.demo_play, self.demo_next):
            button.pack(side="left", padx=(0, 4))

        demo_body = ttk.Frame(self.demo_panel, style="Card.TFrame")
        demo_body.pack(fill="both", expand=True, pady=(8, 0))
        for column in range(2):
            demo_body.columnconfigure(column, weight=1, uniform="demo")
        ttk.Label(demo_body, text="拉链法", style="FieldLabel.TLabel").grid(row=0, column=0, sticky="w")
        self.demo_probe_title = ttk.Label(demo_body, text="开放寻址", style="FieldLabel.TLabel")
        self.demo_probe_title.grid(row=0, column=1, sticky="w")

        self.demo_cards = []
        self.demo_paths = []
        step_lists = []
        for column in range(2):
            card = tk.Label(demo_body, height=3, width=1, anchor="w", justify="left",
                            padx=10, bg=COLOR_BG, fg=COLOR_TEXT)
            card.grid(row=1, column=column, sticky="ew", padx=4, pady=(4, 8))
            card.bind("<Configure>", lambda event: event.widget.configure(wraplength=max(1, event.width - 20)))
            self.demo_cards.append(card)
            path = tk.Canvas(demo_body, height=44, width=1, highlightthickness=0, bg=COLOR_CARD)
            path.grid(row=2, column=column, sticky="ew", padx=4, pady=(0, 4))
            path.bind("<Configure>", lambda event, side=column: self._render_demo_path(side))
            self.demo_paths.append(path)
            steps = tk.Listbox(demo_body, height=5, width=1, activestyle="none", exportselection=False)
            steps.grid(row=3, column=column, sticky="nsew", padx=4)
            steps.bind("<<ListboxSelect>>", self._select_demo_step)
            step_lists.append(steps)
        self.demo_chain_list, self.demo_probe_list = step_lists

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
        ids = "、".join(str(i) for i in state.input_ids) if state.input_ids else "（空）"
        self.input_label.configure(text=f"输入数据：{ids}")

    def show_demo(self) -> None:
        self.update_idletasks()
        canvas = self.scroll.canvas
        bounds = canvas.bbox("all")
        if bounds:
            canvas.yview_moveto(self.demo_panel.winfo_y() / max(1, bounds[3] - bounds[1]))

    @staticmethod
    def _format_demo_step(step: DemoStep) -> str:
        address = f"  地址={step.address}" if step.address >= 0 else ""
        note = f" · {step.note}" if step.note else ""
        return f"设备 {step.device_id}  容量={step.capacity}{address}  {step.action}{note}"

    def refresh_demo_steps(self) -> None:
        steps = self.app.controller.last_demo_steps()
        self.demo_probe_title.configure(text=self.app.controller.probe_label)
        previous = self._demo_steps[0]
        if (steps[0][0] if steps[0] else None) is not (previous[0] if previous else None):
            self.pause_demo()
            self._demo_steps = steps
            self._demo_index = 0
            for history, side in zip((self.demo_chain_list, self.demo_probe_list), steps):
                history.delete(0, "end")
                if side:
                    history.insert("end", *(self._format_demo_step(step) for step in side))
        self._render_demo_frame()

    @staticmethod
    def _demo_color(step: DemoStep) -> str:
        if step.action == "命中":
            return COLOR_GREEN_SOFT
        return {
            "hash": "#E5EFFB", "occupied": "#FFF3E0", "deleted": "#ECEFF1",
            "resize": "#EEE8FA", "migrate": "#EEE8FA", "inserted": COLOR_GREEN_SOFT, "miss": "#FCE8E6",
        }.get(step.state, COLOR_BG)

    def _render_demo_path(self, side: int) -> None:
        canvas = self.demo_paths[side]
        canvas.delete("all")
        steps = self._demo_steps[side]
        end = min(self._demo_index, len(steps) - 1)
        cell_width = (canvas.winfo_width() - 36) / 3
        if end < 0 or cell_width < 24:
            return
        labels = {
            "hash": "初始地址", "occupied": "比较", "empty": "空地址", "deleted": "删除标记",
            "resize": "扩容", "migrate": "迁移", "inserted": "写入", "miss": "未命中",
        }
        for column, step_index in enumerate(range(max(0, end - 2), end + 1)):
            step = steps[step_index]
            x = 2 + column * (cell_width + 16)
            if column:
                canvas.create_line(x - 14, 22, x - 3, 22, arrow="last", fill=COLOR_MUTED)
            active = step_index == end
            canvas.create_rectangle(
                x, 3, x + cell_width, 41, fill=self._demo_color(step),
                outline=COLOR_PRIMARY_BTN if active else COLOR_BORDER,
                width=2 if active else 1, tags=("current",) if active else (),
            )
            title = "命中" if step.action == "命中" else labels[step.state]
            value = str(step.address) if step.address >= 0 else str(step.capacity)
            canvas.create_text(x + cell_width / 2, 22, text=f"{title}\n{value}", justify="center")

    def _render_demo_frame(self) -> None:
        index = self._demo_index
        total = max(map(len, self._demo_steps))
        if total:
            operation = "查找" if self._demo_steps[0][0].op == "find" else "插入"
            self.demo_progress.set(f"{operation} · 第 {index + 1} / {total} 步")
        else:
            self.demo_progress.set("查找或插入设备后可播放")
        advanced = "normal" if index < total - 1 else "disabled"
        previous = "normal" if index > 0 else "disabled"
        self.demo_previous.configure(state=previous)
        self.demo_reset.configure(state=previous)
        self.demo_next.configure(state=advanced)
        self.demo_play.configure(
            state="normal" if total > 1 else "disabled",
            text="暂停" if self._demo_timer is not None else "播放",
        )

        for side, (card, history, steps) in enumerate(zip(
            self.demo_cards, (self.demo_chain_list, self.demo_probe_list), self._demo_steps
        )):
            self._render_demo_path(side)
            history.selection_clear(0, "end")
            if not steps:
                card.configure(text="等待操作", bg=COLOR_BG)
                continue
            current = min(index, len(steps) - 1)
            step = steps[current]
            history.selection_set(current)
            history.see(current)
            done = "已完成  ·  " if index >= len(steps) else ""
            detail = f"设备 {step.device_id} · 容量 {step.capacity}"
            if step.address >= 0:
                detail += f" · 地址 {step.address}"
            if step.note:
                detail += f" · {step.note}"
            card.configure(text=f"{done}{step.action}\n{detail}", bg=self._demo_color(step))

    def _select_demo_step(self, event) -> None:
        selection = event.widget.curselection()
        if selection:
            self.seek_demo(selection[0])

    def seek_demo(self, index: int) -> None:
        self.pause_demo()
        total = max(map(len, self._demo_steps))
        self._demo_index = min(max(0, index), max(0, total - 1))
        self._render_demo_frame()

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
        self._demo_timer = self.after(650, self._advance_demo)
        self._render_demo_frame()

    def _advance_demo(self) -> None:
        self._demo_timer = None
        self._demo_index += 1
        if self._demo_index < max(map(len, self._demo_steps)) - 1:
            self._demo_timer = self.after(650, self._advance_demo)
        self._render_demo_frame()

    def pause_demo(self) -> None:
        if self._demo_timer is not None:
            self.after_cancel(self._demo_timer)
            self._demo_timer = None

    def destroy(self) -> None:
        self.pause_demo()
        super().destroy()

    def render(self, state: ComparisonState) -> None:
        self.sync_controls(state)
        self.chain_card.set_title("拉链法")
        self.probe_card.set_title(state.probe.name)
        self.chain_card.render(state.chain)
        self.probe_card.render(state.probe)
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
        self.refresh_demo_steps()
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


class StrategyCard(ttk.Frame):
    """单侧策略可视化卡片。"""

    def __init__(self, master, title: str, chain_mode: bool):
        super().__init__(master, style="Card.TFrame", padding=12)
        self.chain_mode = chain_mode
        self.title_label = ttk.Label(self, text=title, style="CardTitle.TLabel")
        self.title_label.pack(anchor="w", pady=(0, 8))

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
        self.v_scroll = ttk.Scrollbar(body, orient="vertical", command=self.canvas.yview)
        self.h_scroll = ttk.Scrollbar(body, orient="horizontal", command=self.canvas.xview)
        self.canvas.configure(yscrollcommand=self.v_scroll.set, xscrollcommand=self.h_scroll.set)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.v_scroll.grid(row=0, column=1, sticky="ns")
        self.h_scroll.grid(row=1, column=0, sticky="ew")

        # 仅标记滚轮目标，由 DeviceSystemApp 统一路由，避免双栏 bind_all 互相抢绑
        self._wheel_target = self.canvas
        self.canvas._wheel_target = self.canvas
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

    def render(self, snapshot) -> None:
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
        for index, bucket in enumerate(snapshot.buckets):
            y = table_row_top(index)
            self.canvas.create_text(
                24,
                y + 12,
                text=str(bucket.address),
                fill=COLOR_TEXT,
                font=("Helvetica", 11),
            )
            x = 70
            if not bucket.device_ids and (not bucket.states or bucket.states == ["empty"]):
                self.canvas.create_text(x, y + 12, text="—", anchor="w", fill=COLOR_MUTED)
                max_x = max(max_x, x + 24)
            elif bucket.states == ["deleted"]:
                chip_w = self._chip(x, y, "删除标记", "deleted")
                max_x = max(max_x, x + chip_w + 16)
            else:
                for offset, device_id in enumerate(bucket.device_ids):
                    state = bucket.states[offset] if offset < len(bucket.states) else "normal"
                    chip_w = self._chip(x, y, str(device_id), state)
                    x += chip_w + 8
                    if self.chain_mode and offset < len(bucket.device_ids) - 1:
                        self.canvas.create_text(x, y + 12, text="→", fill=COLOR_MUTED, font=("Helvetica", 12))
                        x += 16
                max_x = max(max_x, x + 16)
        content_h = table_content_height(len(snapshot.buckets))
        self.canvas.configure(scrollregion=(0, 0, max(max_x, viewport_w), content_h))
        if snapshot.search_count is None:
            self.footer.configure(text="查找次数：—")
        else:
            self.footer.configure(text=f"查找次数：{snapshot.search_count}")

    def _chip(self, x: int, y: int, text: str, state: str) -> int:
        pad_x = 10
        text_w = 8 * max(len(text), 2)
        w = text_w + pad_x * 2
        h = 26
        if state == "hit":
            fill, outline, fg = "#E8F5E9", COLOR_GREEN, COLOR_GREEN
        elif state == "visited":
            fill, outline, fg = "#FFF3E0", COLOR_ORANGE, COLOR_ORANGE
        elif state == "deleted":
            fill, outline, fg = "#ECEFF1", COLOR_MUTED, COLOR_MUTED
        else:
            fill, outline, fg = "#FFFFFF", COLOR_BORDER, COLOR_TEXT
        self.canvas.create_rectangle(x, y, x + w, y + h, fill=fill, outline=outline, width=2)
        self.canvas.create_text(x + w / 2, y + h / 2, text=text, fill=fg, font=("Helvetica", 11, "bold"))
        return w


class DeviceManageView(ttk.Frame):
    """设备管理页：增删改查列表。"""

    def __init__(self, master, app: "DeviceSystemApp"):
        super().__init__(master, style="Content.TFrame")
        self.app = app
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
        self.tree = ttk.Treeview(table_card, columns=columns, show="headings", height=16)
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
            self.app.controller.insert(
                device.id, device.name, device.region, device.device_type, device.status.value
            )
            self.app.refresh()
        except Exception as error:
            messagebox.showerror("新增失败", str(error), parent=self)

    def _update(self) -> None:
        try:
            self.app.controller.update(self._parse_device())
            self.app.refresh()
        except Exception as error:
            messagebox.showerror("更新失败", str(error), parent=self)

    def _delete(self) -> None:
        try:
            self.app.controller.delete(int(self.vars["id"].get().strip()))
            self.app.refresh()
        except Exception as error:
            messagebox.showerror("删除失败", str(error), parent=self)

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

    def render(self, state: ComparisonState) -> None:
        for item in self.tree.get_children():
            self.tree.delete(item)
        for device in self.app.controller.list_devices():
            self.tree.insert(
                "",
                "end",
                values=(
                    device.id,
                    device.name,
                    device.region,
                    device.device_type,
                    STATUS_LABELS.get(device.status, device.status.value),
                ),
            )
        self.scroll.update_scrollregion()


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
        self._data_token: tuple[int, ...] | None = None
        for col, (label, var) in enumerate(
            (("名称", self.name_var), ("区域", self.region_var), ("类型", self.type_var))
        ):
            ttk.Label(card, text=label, style="FieldLabel.TLabel").grid(row=0, column=col, sticky="w", padx=4)
            ttk.Entry(card, textvariable=var, width=18).grid(row=1, column=col, sticky="w", padx=4)
        ttk.Button(card, text="检索", style="Primary.TButton", command=self._search).grid(
            row=1, column=3, padx=8
        )
        ttk.Button(card, text="按编号查找", style="Outline.TButton", command=self._find_id).grid(
            row=1, column=4, padx=4
        )
        self.id_var = tk.StringVar()
        ttk.Entry(card, textvariable=self.id_var, width=10).grid(row=1, column=5, padx=4)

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
        self._data_token = tuple(d.id for d in self.app.controller.list_devices())
        self._fill(rows)
        if criteria:
            self.hint.configure(text=f"共 {len(rows)} 条匹配")
        else:
            self.hint.configure(text=f"当前共 {len(rows)} 台设备")

    def _find_id(self) -> None:
        try:
            device_id = int(self.id_var.get().strip())
            device, _, _ = self.app.controller.find(device_id)
            self._mode = "find_id"
            self._find_key = device_id
            self._criteria = {}
            self._data_token = tuple(d.id for d in self.app.controller.list_devices())
            # 命中后同步构建页与设备管理页的操作编号，避免仍删默认 121
            if device is not None:
                self.app.sync_operation_device(device)
            else:
                self.app.sync_operation_device_id(device_id)
            self._fill([device] if device else [])
            self.hint.configure(text="命中 1 条" if device else "未找到设备")
            self.app.show_page("hash")
        except Exception as error:
            messagebox.showerror("查找失败", str(error), parent=self)

    def _fill(self, rows: list[Device]) -> None:
        for item in self.tree.get_children():
            self.tree.delete(item)
        for device in rows:
            self.tree.insert(
                "",
                "end",
                values=(
                    device.id,
                    device.name,
                    device.region,
                    device.device_type,
                    STATUS_LABELS.get(device.status, device.status.value),
                ),
            )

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

    def render(self, state: ComparisonState) -> None:
        token = tuple(state.input_ids)
        if self._data_token != token:
            self._data_token = token
            self._apply_mode()
        elif self._mode == "all":
            self._apply_mode()
        self.scroll.update_scrollregion()


class PerfView(ttk.Frame):
    """性能分析页：对比两套策略的装填与冲突。"""

    def __init__(self, master, app: "DeviceSystemApp"):
        super().__init__(master, style="Content.TFrame")
        self.app = app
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
        self.canvas.configure(xscrollcommand=self.h_scroll.set)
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
        self.canvas.delete("all")
        # 简单柱状：各地址链长 / 占用；横向可滚动浏览全部地址
        viewport_w = max(self.canvas.winfo_width(), 480)
        height = 200
        base = height - 30
        n = max(len(state.chain.buckets), state.capacity, 1)
        bar_w = 24
        max_chain = max((len(b.device_ids) for b in state.chain.buckets), default=1) or 1
        for i, bucket in enumerate(state.chain.buckets):
            x = 30 + i * (bar_w + 4)
            h = int((len(bucket.device_ids) / max_chain) * (height - 60))
            self.canvas.create_rectangle(x, base - h, x + bar_w, base, fill=COLOR_NAV_ACTIVE, outline="")
            self.canvas.create_text(x + bar_w / 2, base + 12, text=str(i), fill=COLOR_MUTED, font=("Helvetica", 8))
        content_w = max(viewport_w, 30 + n * (bar_w + 4) + 20)
        self.canvas.configure(scrollregion=(0, 0, content_w, height))
        self.canvas.create_text(10, 16, text="拉链法各地址链长", anchor="w", fill=COLOR_TEXT)
        self.scroll.update_scrollregion()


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
        self._init_style()
        self._build_chrome()
        self._bind_mousewheel()
        self.refresh()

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
        logo = tk.Canvas(header, width=52, height=52, bg=COLOR_HEADER, highlightthickness=0)
        logo.pack(side="left", padx=(18, 8), pady=12)
        logo.create_oval(4, 4, 48, 48, outline="#FFFFFF", width=2)
        logo.create_text(26, 26, text="南邮", fill="#FFFFFF", font=("PingFang SC", 11, "bold"))
        school = tk.Frame(header, bg=COLOR_HEADER)
        school.pack(side="left")
        tk.Label(school, text="南京邮电大学", bg=COLOR_HEADER, fg="#FFFFFF", font=("PingFang SC", 12, "bold")).pack(
            anchor="w"
        )
        tk.Label(
            school,
            text="NANJING UNIVERSITY OF POSTS AND TELECOMMUNICATIONS",
            bg=COLOR_HEADER,
            fg="#B8C7DC",
            font=("Helvetica", 7),
        ).pack(anchor="w")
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
        for target in targets:
            view = getattr(target, f"{axis}view")
            before = view()
            first, last = before
            if (delta < 0 and first <= 0) or (delta > 0 and last >= 1):
                continue
            # 画布纵向用像素步进；表格和列表保留按行滚动。
            amount = delta
            if axis == "y" and isinstance(target, tk.Canvas) and target.winfo_pixels(target.cget("yscrollincrement")) == 1:
                amount *= 2 if precise else 32
            view("scroll", amount, "units")
            if view() != before:
                return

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
        state = self.controller.snapshot()
        for frame in self._frames.values():
            if hasattr(frame, "render"):
                frame.render(state)

    def sync_operation_device_id(self, device_id: int) -> None:
        """将构建页（及设备管理表单）的操作编号同步为指定值。"""
        self._frames["hash"].device_id_var.set(str(device_id))
        manage = self._frames.get("devices")
        if manage is not None and hasattr(manage, "vars"):
            manage.vars["id"].set(str(device_id))

    def sync_operation_device(self, device: Device) -> None:
        """同步操作编号，并尽量填充设备管理表单字段。"""
        self.sync_operation_device_id(device.id)
        manage = self._frames.get("devices")
        if manage is None or not hasattr(manage, "vars"):
            return
        manage.vars["name"].set(device.name)
        manage.vars["region"].set(device.region)
        manage.vars["device_type"].set(device.device_type)
        manage.vars["status"].set(device.status.value)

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
            messagebox.showerror("配置失败", str(error), parent=self)

    def on_find(self) -> None:
        try:
            device_id = self._parse_device_id()
            self.controller.find(device_id)
            self.refresh()
        except Exception as error:
            messagebox.showerror("查找失败", str(error), parent=self)

    def on_insert(self) -> None:
        try:
            device_id = self._parse_device_id()
            self.controller.insert(device_id)
            self.refresh()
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
            result = self.controller.import_csv(__import__("pathlib").Path(path))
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
            self.controller.save_csv(__import__("pathlib").Path(path))
            messagebox.showinfo("导出完成", "已保存当前数据集", parent=self)
        except Exception as error:
            messagebox.showerror("导出失败", str(error), parent=self)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="物联网设备散列表检索图形界面")
    parser.add_argument("--capacity", type=int, default=10)
    parser.add_argument("--hash", choices=list(HASH_FUNCTIONS), default="remainder")
    parser.add_argument("--grow-at", type=float, default=None)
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
    app.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
