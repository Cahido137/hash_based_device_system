"""图形界面控制器：同一数据集同步维护拉链法与线性探测两套散列表。"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .config import HASH_FUNCTIONS, make_table
from .model import Device, Status
from .probing import DELETED, Tombstone
from .service import DeviceService, ImportResult, _device_brief, iter_device_rows
from .table import Trace


STATUS_LABELS = {
    Status.online: "在线",
    Status.offline: "离线",
    Status.unknown: "未知",
    Status.error: "故障",
}


@dataclass(slots=True)
class BucketView:
    """单个地址上的可视化单元。"""

    address: int
    device_ids: list[int]
    states: list[str]
    # states 与 device_ids 对齐；开放地址空槽用 empty/deleted，拉链空桶为空列表


@dataclass(slots=True)
class StrategySnapshot:
    """一种冲突策略下的表状态与最近一次查找信息。"""

    name: str
    capacity: int
    size: int
    load_factor: float
    buckets: list[BucketView]
    search_count: int | None = None
    visited_ids: list[int] | None = None
    hit_id: int | None = None
    hit_address: int | None = None
    found: bool | None = None
    device: Device | None = None


@dataclass(slots=True)
class ComparisonState:
    """双表对比所需的完整快照。"""

    hash_label: str
    capacity: int
    input_ids: list[int]
    chain: StrategySnapshot
    linear: StrategySnapshot
    conflict_devices: int
    last_result: Device | None = None
    last_success: bool | None = None


class DualHashController:
    """同步维护 zipper(chain) 与 linear 两套 DeviceService。

    所有写操作都会应用到两套表，保证输入数据一致，便于并排对比
    相同散列地址下的不同冲突处理策略。
    """

    def __init__(
        self,
        capacity: int = 10,
        hash_name: str = "remainder",
        grow_at: float | None = None,
    ):
        """初始化双表控制器。

        Args:
            capacity: 初始表容量。
            hash_name: 散列函数名，见 HASH_FUNCTIONS。
            grow_at: 扩容阈值，None 表示固定容量。
        """
        self.hash_name = hash_name
        self.grow_at = grow_at
        self._order: list[int] = []
        self._devices: dict[int, Device] = {}
        self._last_key: int | None = None
        self._last_chain_trace: Trace | None = None
        self._last_linear_trace: Trace | None = None
        self._last_found: bool | None = None
        self._rebuild_services(capacity)

    def _rebuild_services(self, capacity: int) -> None:
        self.capacity = capacity
        self.chain = DeviceService(make_table("chain", self.hash_name, capacity, self.grow_at))
        self.linear = DeviceService(make_table("linear", self.hash_name, capacity, self.grow_at))
        for device_id in self._order:
            device = self._devices[device_id]
            self.chain.add(device)
            self.linear.add(device)

    @property
    def hash_label(self) -> str:
        """返回界面展示用的散列函数表达式。"""
        if self.hash_name == "remainder":
            return f"h(k) = k mod {self.capacity}"
        return f"h(k) = folding(k) mod {self.capacity}"

    def configure(
        self,
        capacity: int | None = None,
        hash_name: str | None = None,
        grow_at: float | None = ...,
    ) -> None:
        """按新配置重建两套空表并迁移现有设备。

        Args:
            capacity: 新容量；None 表示保持。
            hash_name: 新散列函数名；None 表示保持。
            grow_at: 新扩容阈值；传入 Ellipsis 表示保持，None 表示固定容量。

        Raises:
            ValueError: 配置非法或迁移失败。
        """
        if capacity is None:
            capacity = self.capacity
        if hash_name is None:
            hash_name = self.hash_name
        if grow_at is ...:
            grow_at = self.grow_at
        if hash_name not in HASH_FUNCTIONS:
            raise ValueError("未知的散列函数")
        if capacity < 1:
            raise ValueError("容量必须大于 0")
        self.hash_name = hash_name
        self.grow_at = grow_at
        self._clear_search()
        self._rebuild_services(capacity)

    def _clear_search(self) -> None:
        self._last_key = None
        self._last_chain_trace = None
        self._last_linear_trace = None
        self._last_found = None

    def _capacity_for(self, device_count: int) -> int:
        """在固定容量模式下为 device_count 台设备计算足够的表容量。

        启用 grow_at 时仍返回当前容量，插入过程中由散列表自行扩容。
        """
        if device_count < 0:
            raise ValueError("设备数量不能为负")
        if self.grow_at is not None:
            return self.capacity
        capacity = max(self.capacity, 1)
        while capacity < device_count:
            capacity *= 2
        return capacity

    def _sync_capacity_from_tables(self) -> None:
        """以拉链法实际容量为准同步控制器容量（导入/插入可能触发扩容）。"""
        self.capacity = self.chain.table.capacity
        if self.linear.table.capacity != self.capacity:
            raise RuntimeError("双表容量不一致")

    def insert(
        self,
        device_id: int,
        name: str = "温湿度传感器",
        region: str = "默认区域",
        device_type: str = "环境监测",
        status: str = "online",
    ) -> Device:
        """向两套表同步插入设备。

        Args:
            device_id: 设备编号。
            name: 设备名称。
            region: 区域（模型字段）。
            device_type: 设备类型。
            status: 运行状态字符串。

        Returns:
            已插入的设备。

        Raises:
            ValueError: 编号重复或表满。
        """
        # 设计稿「设备类型」对应展示字段；模型仍使用 region / device_type。
        device = Device(device_id, name, region, device_type, Status(status))
        self.chain.add(device)
        try:
            self.linear.add(device)
        except Exception:
            self.chain.delete(device_id)
            raise
        self._devices[device_id] = device
        self._order.append(device_id)
        self._sync_capacity_from_tables()
        self._clear_search()
        return device

    def delete(self, device_id: int) -> Device:
        """从两套表同步删除设备。

        Args:
            device_id: 设备编号。

        Returns:
            被删除的设备。

        Raises:
            KeyError: 设备不存在。
        """
        if device_id not in self._devices:
            raise KeyError(device_id)
        device = self._devices[device_id]
        self.chain.delete(device_id)
        try:
            self.linear.delete(device_id)
        except Exception:
            # 线性表失败时恢复拉链表，避免一侧已删、一侧仍在
            self.chain.add(device)
            raise
        del self._devices[device_id]
        self._order.remove(device_id)
        self._clear_search()
        return device

    def update(self, device: Device) -> Device:
        """同步更新两套表中的同编号设备。

        Args:
            device: 新设备记录。

        Returns:
            更新前的原设备（以拉链表为准）。
        """
        previous = self.chain.update(device)
        self.linear.update(device)
        self._devices[device.id] = device
        self._clear_search()
        return previous

    def find(self, device_id: int) -> tuple[Device | None, Trace, Trace]:
        """在两套表中查找同一编号并保留双方探测路径。

        Args:
            device_id: 设备编号。

        Returns:
            (命中设备或 None, 拉链法 Trace, 线性探测 Trace)。
        """
        chain_trace = Trace()
        linear_trace = Trace()
        device = self.chain.find(device_id, chain_trace)
        linear_device = self.linear.find(device_id, linear_trace)
        if (device is None) != (linear_device is None):
            raise RuntimeError("双表数据不一致")
        self._last_key = device_id
        self._last_chain_trace = chain_trace
        self._last_linear_trace = linear_trace
        self._last_found = device is not None
        return device, chain_trace, linear_trace

    def import_csv(self, path: Path) -> ImportResult:
        """从 CSV 批量追加设备到两套表。

        同编号且字段全等：记入 warnings 并跳过；字段不同：详细报错并整批回滚。
        固定容量不足以容纳时自动扩容后重建双表，避免「散列表已满」并残留删除标记。

        Args:
            path: 带表头的 UTF-8 CSV。

        Returns:
            ImportResult：新写入数量与警告列表。

        Raises:
            ValueError: 编号冲突（字段不同）或数据非法；失败时两套表保持原状。
        """
        warnings: list[str] = []
        to_add: list[Device] = []
        seen_in_batch: dict[int, Device] = {}
        for line_num, device in iter_device_rows(path):
            prior = seen_in_batch.get(device.id)
            source = "本批 CSV"
            if prior is None:
                prior = self._devices.get(device.id)
                source = "现有表"
            if prior is not None:
                if prior == device:
                    warnings.append(
                        f"跳过重复设备 id={device.id}（与{source}字段相同，第 {line_num} 行）"
                    )
                    continue
                raise ValueError(
                    f"设备编号冲突（第 {line_num} 行）: id={device.id} 已存在于{source}但字段不同。"
                    f"已有: {_device_brief(prior)}；冲突行: {_device_brief(device)}"
                )
            seen_in_batch[device.id] = device
            to_add.append(device)

        if not to_add:
            return ImportResult(count=0, warnings=warnings)

        prev_order = list(self._order)
        prev_devices = dict(self._devices)
        prev_capacity = self.capacity
        try:
            for device in to_add:
                self._devices[device.id] = device
                self._order.append(device.id)
            capacity = self._capacity_for(len(self._order))
            self._rebuild_services(capacity)
            self._sync_capacity_from_tables()
        except Exception:
            self._order = prev_order
            self._devices = prev_devices
            self._rebuild_services(prev_capacity)
            self.capacity = prev_capacity
            raise
        self._clear_search()
        return ImportResult(count=len(to_add), warnings=warnings)

    def save_csv(self, path: Path) -> None:
        """将当前数据集保存为 CSV。"""
        self.chain.save(path)

    def load_csv(self, path: Path) -> int:
        """用 CSV 完整替换两套表中的数据集。

        Args:
            path: 先前保存的 CSV。

        Returns:
            恢复的设备数量。
        """
        from .service import read_devices

        devices = list(read_devices(path))
        self._order = [device.id for device in devices]
        self._devices = {device.id: device for device in devices}
        self._clear_search()
        self._rebuild_services(self._capacity_for(len(devices)))
        self._sync_capacity_from_tables()
        return len(devices)

    def search(self, **criteria: str) -> list[Device]:
        """按属性组合检索（结果以拉链表索引为准）。"""
        return self.chain.search(**criteria)

    def list_devices(self) -> list[Device]:
        """按插入顺序返回当前全部设备。"""
        return [self._devices[device_id] for device_id in self._order]

    def conflict_device_count(self) -> int:
        """统计因散列地址冲突而需额外处理的设备数。

        同一初始地址上，首个设备不计冲突，其后每个设备计 1。
        """
        home_counts: dict[int, int] = {}
        hash_fn = HASH_FUNCTIONS[self.hash_name]
        for device_id in self._order:
            home = hash_fn(device_id, self.capacity)
            home_counts[home] = home_counts.get(home, 0) + 1
        return sum(max(0, count - 1) for count in home_counts.values())

    def _chain_buckets(self, highlight: Trace | None) -> list[BucketView]:
        visited: set[int] = set()
        hit_id = None
        if highlight is not None and highlight.steps:
            for address, device_id, state in highlight.steps:
                if state == "occupied" and device_id is not None:
                    visited.add(device_id)
            last = highlight.steps[-1]
            if last[2] == "occupied" and self._last_found:
                hit_id = last[1]
                visited.discard(hit_id)
        views: list[BucketView] = []
        table = self.chain.table
        for address, head in enumerate(table.buckets):
            ids: list[int] = []
            states: list[str] = []
            node = head
            while node is not None:
                device_id = node.device.id
                ids.append(device_id)
                if hit_id is not None and device_id == hit_id:
                    states.append("hit")
                elif device_id in visited:
                    states.append("visited")
                else:
                    states.append("normal")
                node = node.next
            views.append(BucketView(address, ids, states))
        return views

    def _linear_buckets(self, highlight: Trace | None) -> list[BucketView]:
        visited_addresses: set[int] = set()
        hit_address = None
        if highlight is not None and highlight.steps:
            for address, device_id, state in highlight.steps:
                visited_addresses.add(address)
            last = highlight.steps[-1]
            if self._last_found and last[2] == "occupied":
                hit_address = last[0]
                visited_addresses.discard(hit_address)
        views: list[BucketView] = []
        for address, entry in enumerate(self.linear.table.slots):
            if isinstance(entry, Device):
                ids = [entry.id]
                if hit_address is not None and address == hit_address:
                    states = ["hit"]
                elif address in visited_addresses:
                    states = ["visited"]
                else:
                    states = ["normal"]
            elif isinstance(entry, Tombstone) or entry is DELETED:
                ids = []
                states = ["deleted"]
            else:
                ids = []
                states = ["empty"]
            views.append(BucketView(address, ids, states))
        return views

    def _snapshot(
        self,
        name: str,
        service: DeviceService,
        buckets: list[BucketView],
        trace: Trace | None,
    ) -> StrategySnapshot:
        device = None
        found = self._last_found
        hit_id = None
        hit_address = None
        search_count = None
        visited_ids: list[int] = []
        if trace is not None:
            search_count = len(trace.steps)
            for address, device_id, state in trace.steps:
                if state == "occupied" and device_id is not None:
                    visited_ids.append(device_id)
            if found and trace.steps:
                hit_address = trace.steps[-1][0]
                hit_id = trace.steps[-1][1]
                if hit_id is not None:
                    device = service.find(hit_id)
        capacity = service.table.capacity
        size = service.table.size
        return StrategySnapshot(
            name=name,
            capacity=capacity,
            size=size,
            load_factor=size / capacity if capacity else 0.0,
            buckets=buckets,
            search_count=search_count,
            visited_ids=visited_ids,
            hit_id=hit_id,
            hit_address=hit_address,
            found=found,
            device=device,
        )

    def snapshot(self) -> ComparisonState:
        """生成界面刷新所需的双表对比快照。"""
        chain_buckets = self._chain_buckets(self._last_chain_trace)
        linear_buckets = self._linear_buckets(self._last_linear_trace)
        chain = self._snapshot("拉链法", self.chain, chain_buckets, self._last_chain_trace)
        linear = self._snapshot("线性探测法", self.linear, linear_buckets, self._last_linear_trace)
        result = None
        if self._last_found and self._last_key is not None:
            result = self._devices.get(self._last_key)
        return ComparisonState(
            hash_label=self.hash_label,
            capacity=self.capacity,
            input_ids=list(self._order),
            chain=chain,
            linear=linear,
            conflict_devices=self.conflict_device_count(),
            last_result=result,
            last_success=self._last_found,
        )
