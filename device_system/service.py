from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path

from .csv_store import FIELDS, CsvStore, iter_device_rows, read_devices
from .model import Device
from .table import HashTable, TableFull, Trace

INDEX_FIELDS = ("name", "region", "device_type")

# 保留已有的 CSV 读取入口，调用者无需随存储模块拆分而修改导入路径。
__all__ = [
    "DeviceService", "ImportResult", "FIELDS", "INDEX_FIELDS",
    "iter_device_rows", "read_devices", "prepare_import",
]


@dataclass(frozen=True, slots=True)
class ImportResult:
    """CSV 批量追加结果：新写入数量与可忽略的重复警告。"""

    count: int
    warnings: list[str] = field(default_factory=list)


def _device_brief(device: Device) -> str:
    return (
        f"id={device.id}, name={device.name}, region={device.region}, "
        f"device_type={device.device_type}, status={device.status.value}"
    )


def prepare_import(
    rows: Iterable[tuple[int, Device]], lookup: Callable[[int], Device | None]
) -> tuple[list[Device], list[str]]:
    """在写入前检查整批数据，两个入口共用相同的重复编号规则。"""
    warnings: list[str] = []
    to_add: list[Device] = []
    seen_in_batch: dict[int, Device] = {}
    for line_num, device in rows:
        prior = seen_in_batch.get(device.id)
        source = "本批 CSV"
        if prior is None:
            prior = lookup(device.id)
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
    return to_add, warnings


class DeviceService:
    def __init__(self, table: HashTable):
        self.table = table
        self._csv = CsvStore()
        self.index = {field: {} for field in INDEX_FIELDS}
        for _, device in table.entries():
            self._index_add(device)

    def _index_add(self, device: Device) -> None:
        for field, groups in self.index.items():
            groups.setdefault(getattr(device, field), set()).add(device.id)

    def _index_remove(self, device: Device) -> None:
        for field, groups in self.index.items():
            value = getattr(device, field)
            groups[value].remove(device.id)
            if not groups[value]:
                del groups[value]

    def add(self, device: Device, trace: Trace | None = None) -> None:
        """录入设备并同步可检索属性。

        Args:
            device: 具有唯一编号的设备。
            trace: 可选的散列表访问记录。

        Raises:
            ValueError: 编号重复或表已满。
        """
        self.table.insert(device, trace)
        self._index_add(device)

    def update(self, device: Device, trace: Trace | None = None) -> None:
        """替换原设备并重新建立对应的属性索引。

        Args:
            device: 同编号的新设备记录。
            trace: 可选的散列表访问记录。

        Raises:
            KeyError: 设备编号不存在。
        """
        previous = self.table.update(device, trace)
        self._index_remove(previous)
        self._index_add(device)

    def delete(self, key: int, trace: Trace | None = None) -> Device:
        """移除设备及对应的索引项。

        Args:
            key: 待移除的设备编号。
            trace: 可选的散列表访问记录。

        Returns:
            已移除的设备。
        """
        device = self.table.delete(key, trace)
        self._index_remove(device)
        return device

    def find(self, key: int, trace: Trace | None = None) -> Device | None:
        """按编号检索设备。

        Args:
            key: 设备编号。
            trace: 可选的散列表访问记录。

        Returns:
            命中的设备，或在未命中时返回 None。
        """
        return self.table.find(key, trace)

    def search(self, **criteria: str) -> list[Device]:
        """取各属性倒排索引的交集。

        Args:
            **criteria: 名称、类型、区域上的精确匹配条件。

        Returns:
            按设备编号升序排列的匹配记录。

        Raises:
            ValueError: 条件名称不属于可检索属性。
        """
        if not criteria:
            return sorted((item for _, item in self.table.entries()), key=lambda item: item.id)
        if criteria.keys() - self.index.keys():
            raise ValueError("可检索属性: " + ", ".join(INDEX_FIELDS))
        groups = sorted((self.index[k].get(v, set()) for k, v in criteria.items()), key=len)
        ids = groups[0].intersection(*groups[1:])
        return [self.table.find(key) for key in sorted(ids)]

    def rebuild(self, target: HashTable, additions: Iterable[Device] = ()) -> int:
        """在独立表中迁移现有记录并验证整批新增设备。

        Args:
            target: 新配置的空表。
            additions: 要追加的设备，支持惰性 CSV 迭代。

        Returns:
            新增设备数。全部成功后才替换当前表和索引。
        """
        if target.size or target is self.table:
            raise ValueError("需要独立的空表")
        candidate = DeviceService(target)
        for _, device in self.table.entries():
            candidate.add(device)
        count = 0
        for device in additions:
            candidate.add(device)
            count += 1
        self.table, self.index = candidate.table, candidate.index
        return count

    def _empty_table_for(self, device_count: int) -> HashTable:
        capacity = self.table.capacity
        if self.table.grow_at is None:
            while capacity < device_count:
                capacity *= 2
        return self.table.empty_copy(capacity)

    def import_csv(self, path: Path) -> ImportResult:
        """批量追加设备；同号同字段记警告并跳过，同号异字段整批回滚。

        Args:
            path: 带表头的 CSV 文件。

        Returns:
            ImportResult：新写入数量与警告列表。

        固定容量不足以容纳新增设备时，重建目标表容量按 2 倍扩展。

        Raises:
            ValueError: 表头/字段非法，或编号已存在但字段不同；失败时保留原表及索引。
        """
        with self._csv.reading(path) as rows:
            to_add, warnings = prepare_import(rows, self.find)
            if not to_add:
                return ImportResult(count=0, warnings=warnings)
            target = self._empty_table_for(self.table.size + len(to_add))
            count = self.rebuild(target, to_add)
            return ImportResult(count=count, warnings=warnings)

    def load(self, path: Path) -> int:
        """使用文件内容完整替换当前数据集。

        开放寻址表空间不足时扩展候选表，全部记录验证成功后才替换当前数据。

        Args:
            path: 先前保存的 CSV 路径。

        Returns:
            恢复的设备数量。
        """
        candidate = DeviceService(self.table.empty_copy())
        with self._csv.reading(path) as rows:
            for _, device in rows:
                try:
                    candidate.add(device)
                except TableFull:
                    target = candidate._empty_table_for(candidate.table.size + 1)
                    candidate.rebuild(target, (device,))
            self.table, self.index = candidate.table, candidate.index
        return self.table.size

    def save(self, path: Path) -> None:
        """仅在磁盘版本未变时原子替换目标 CSV。"""
        self._csv.save(path, (item for _, item in self.table.entries()))
