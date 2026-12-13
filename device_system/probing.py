from collections.abc import Iterator
from math import gcd

from .model import Device
from .table import HashFunction, HashTable, TableFull, Trace


class Tombstone:
    pass


DELETED = Tombstone()


class LinearTable(HashTable[int | None]):
    def __init__(self, capacity: int, hash_fn: HashFunction, grow_at: float | None = None):
        super().__init__(capacity, hash_fn, grow_at)
        self.slots: list[Device | Tombstone | None] = [None] * capacity
        self._deleted_count = 0

    def _addresses(self, key: int) -> Iterator[int]:
        start = self.hash_fn(key, self.capacity)
        for offset in range(self.capacity):
            yield (start + offset) % self.capacity

    def _locate(self, key: int, trace: Trace | None) -> tuple[int | None, Device | None]:
        """探测到目标或空槽，保留第一个可复用的删除槽。

        Args:
            key: 设备编号。
            trace: 可选的逐槽访问记录。

        Returns:
            命中或可插入的槽位，以及命中的设备。表满未命中时两者均为空。
        """
        first_deleted = None
        for address in self._addresses(key):
            entry = self.slots[address]
            if isinstance(entry, Device):
                if trace is not None:
                    trace.visit(address, entry.id, "occupied")
                if entry.id == key:
                    return address, entry
            elif entry is DELETED:
                if trace is not None:
                    trace.visit(address, None, "deleted")
                if first_deleted is None:
                    first_deleted = address
            else:
                if trace is not None:
                    trace.visit(address, None, "empty")
                return first_deleted if first_deleted is not None else address, None
        return first_deleted, None

    def _write(self, position: int | None, device: Device) -> None:
        if position is None:
            raise TableFull("散列表已满")
        if self.slots[position] is DELETED:
            self._deleted_count -= 1
        self.slots[position] = device

    def _erase(self, position: int) -> None:
        # 基类在 _erase 返回后才递减 size。空表无需保留任何探测路径。
        if self.size == 1:
            if self._deleted_count:
                self.slots = [None] * self.capacity
                self._deleted_count = 0
            else:
                self.slots[position] = None
            return
        # 删除标记达到容量的四分之一时同容量重建，小表保留首次删除的演示。
        if self._deleted_count + 1 >= max(2, (self.capacity + 3) // 4):
            replacement = self.empty_copy()
            for address, device in self.entries():
                if address != position:
                    replacement.insert(device)
            self._adopt(replacement)
            return
        self.slots[position] = DELETED
        self._deleted_count += 1

    def entries(self) -> Iterator[tuple[int, Device]]:
        for address, entry in enumerate(self.slots):
            if isinstance(entry, Device):
                yield address, entry

    def _adopt(self, replacement) -> None:
        self.slots = replacement.slots
        self._deleted_count = replacement._deleted_count


class QuadraticTable(LinearTable):
    @staticmethod
    def validate_capacity(capacity: int) -> None:
        if capacity < 1 or capacity & (capacity - 1):
            raise ValueError("二次探测使用三角数偏移，容量必须为 2 的幂")

    def _addresses(self, key: int) -> Iterator[int]:
        """按三角数偏移探测，覆盖二次幂容量下的所有槽位。

        Args:
            key: 设备编号。

        Yields:
            依次访问的槽位下标。
        """
        address = self.hash_fn(key, self.capacity)
        for step in range(1, self.capacity + 1):
            yield address
            address = (address + step) % self.capacity


class DoubleHashTable(LinearTable):
    def _addresses(self, key: int) -> Iterator[int]:
        """选择与容量互素的第二步长，保证探测可以遍历全表。

        Args:
            key: 设备编号。

        Yields:
            依次访问的槽位下标。
        """
        start = self.hash_fn(key, self.capacity)
        step = 1 + (key // self.capacity) % max(1, self.capacity - 1)
        while gcd(step, self.capacity) != 1:
            step += 1
        for offset in range(self.capacity):
            yield (start + step * offset) % self.capacity
