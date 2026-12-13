from abc import ABC, abstractmethod
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from typing import Generic, TypeVar

from .model import Device

HashFunction = Callable[[int, int], int]
Position = TypeVar("Position")


def reaches_growth_threshold(size: int, capacity: int, threshold: float) -> bool:
    """判断指定设备数的装填因子是否达到扩容阈值。"""
    return size / capacity >= threshold


@dataclass(slots=True)
class Trace:
    steps: list[tuple[int, int | None, str]] = field(default_factory=list)
    migrations: list[tuple[int, int, int]] = field(default_factory=list)
    resize_step: int | None = None

    def visit(self, address: int, device_id: int | None, state: str) -> None:
        """记录一次实际桶或槽位访问。

        Args:
            address: 当前桶或槽位的下标。
            device_id: 被访问设备的编号，空槽或删除槽用 None。
            state: occupied、empty 或 deleted。
        """
        self.steps.append((address, device_id, state))


class TableFull(ValueError):
    pass


class HashTable(ABC, Generic[Position]):
    @staticmethod
    def validate_capacity(capacity: int) -> None:
        """无需分配表空间即可检查容量，供构造函数与实验预检共用。"""
        if capacity < 1:
            raise ValueError("容量必须大于 0")

    def __init__(self, capacity: int, hash_fn: HashFunction, grow_at: float | None = None):
        self.validate_capacity(capacity)
        if grow_at is not None and not 0 < grow_at <= 1:
            raise ValueError("扩容阈值应在 (0, 1] 内")
        self.capacity = capacity
        self.hash_fn = hash_fn
        self.grow_at = grow_at
        self.size = 0

    @abstractmethod
    def _locate(self, key: int, trace: Trace | None) -> tuple[Position, Device | None]:
        """定位已有设备，或返回待插入的位置。"""

    @abstractmethod
    def _write(self, position: Position, device: Device) -> None:
        """在定位结果处写入设备。"""

    @abstractmethod
    def _erase(self, position: Position) -> None:
        """移除已定位的设备。"""

    @abstractmethod
    def entries(self) -> Iterator[tuple[int, Device]]:
        """依存储位置迭代 (地址, 设备)。"""

    @abstractmethod
    def _adopt(self, replacement) -> None:
        """接收同策略新表的存储。"""

    def empty_copy(self, capacity: int | None = None):
        return type(self)(self.capacity if capacity is None else capacity, self.hash_fn, self.grow_at)

    def find(self, key: int, trace: Trace | None = None) -> Device | None:
        """按编号查找设备。

        Args:
            key: 设备编号。
            trace: 可选访问记录，传入时记录真实路径。

        Returns:
            匹配的设备，未命中时返回 None。
        """
        return self._locate(key, trace)[1]

    def insert(self, device: Device, trace: Trace | None = None) -> None:
        """插入唯一设备，按配置在达到阈值时扩容。

        Args:
            device: 待插入的设备。
            trace: 可选的探测和迁移记录。

        Raises:
            ValueError: 编号重复，或固定容量表没有可用槽位。
        """
        position, existing = self._locate(device.id, trace)
        if existing is not None:
            raise ValueError(f"设备编号重复: {device.id}")
        next_size = self.size + 1
        if self.grow_at is not None and reaches_growth_threshold(next_size, self.capacity, self.grow_at):
            capacity = self.capacity * 2
            while reaches_growth_threshold(next_size, capacity, self.grow_at):
                capacity *= 2
            if trace is not None:
                trace.resize_step = len(trace.steps)
            self._resize(capacity, trace)
            position, _ = self._locate(device.id, trace)
        self._write(position, device)
        self.size = next_size

    def _resize(self, capacity: int, trace: Trace | None) -> None:
        """重算地址并将现有记录迁入新表。

        Args:
            capacity: 新表容量。
            trace: 可选记录，包含设备编号、旧地址和新地址。
        """
        replacement = self.empty_copy(capacity)
        for old_address, device in self.entries():
            visits = Trace() if trace is not None else None
            replacement.insert(device)
            if trace is not None and visits is not None:
                replacement.find(device.id, visits)
                trace.migrations.append((device.id, old_address, visits.steps[-1][0]))
        self._adopt(replacement)
        self.capacity = capacity

    def update(self, device: Device, trace: Trace | None = None) -> Device:
        """替换同编号设备。

        Args:
            device: 新设备信息。
            trace: 可选访问记录。

        Returns:
            被替换的原设备。

        Raises:
            KeyError: 设备不存在。
        """
        position, previous = self._locate(device.id, trace)
        if previous is None:
            raise KeyError(device.id)
        self._write(position, device)
        return previous

    def delete(self, key: int, trace: Trace | None = None) -> Device:
        """删除指定设备。

        Args:
            key: 设备编号。
            trace: 可选访问记录。

        Returns:
            被删除的设备。

        Raises:
            KeyError: 设备不存在。
        """
        position, previous = self._locate(key, trace)
        if previous is None:
            raise KeyError(key)
        self._erase(position)
        self.size -= 1
        return previous
