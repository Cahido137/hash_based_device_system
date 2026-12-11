"""图形界面控制器：同一数据集同步维护拉链法与线性探测两套散列表。"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .config import HASH_FUNCTIONS, make_table
from .model import Device, Status
from .probing import DELETED, Tombstone
from .service import DeviceService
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
        device = self.chain.delete(device_id)
        self.linear.delete(device_id)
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

    def import_csv(self, path: Path) -> int:
        """从 CSV 批量追加设备到两套表。

        Args:
            path: 带表头的 UTF-8 CSV。

        Returns:
            成功导入数量。

        Raises:
            ValueError: 编号重复或数据非法；失败时两套表保持原状。
        """
        from .service import read_devices

        devices = list(read_devices(path))
        for device in devices:
            if device.id in self._devices:
                raise ValueError(f"设备编号重复: {device.id}")
        applied: list[int] = []
        try:
            for device in devices:
                self.chain.add(device)
                self.linear.add(device)
                self._devices[device.id] = device
                self._order.append(device.id)
                applied.append(device.id)
        except Exception:
            for device_id in reversed(applied):
                self.chain.delete(device_id)
                self.linear.delete(device_id)
                del self._devices[device_id]
                self._order.remove(device_id)
            raise
        self._clear_search()
        return len(devices)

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
        self._rebuild_services(self.capacity)
        return len(devices)

    def search(self, **criteria: str) -> list[Device]:
        """按属性组合检索（结果以拉链表索引为准）。"""
        return self.chain.search(**criteria)

    def list_devices(self) -> list[Device]:
        """按插入顺序返回当前全部设备。"""
        return [self._devices[device_id] for device_id in self._order]

    def snapshot(self) -> ComparisonState:
        """占位快照，后续提交补齐冲突统计与桶视图。"""
        empty_c = StrategySnapshot("拉链法", self.capacity, 0, 0.0, [])
        empty_l = StrategySnapshot("线性探测", self.capacity, 0, 0.0, [])
        return ComparisonState(
            self.hash_label,
            self.capacity,
            list(self._order),
            empty_c,
            empty_l,
            0,
        )
