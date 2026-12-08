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
        self.slots[position] = device

    def _erase(self, position: int) -> None:
        self.slots[position] = DELETED

    def entries(self) -> Iterator[tuple[int, Device]]:
        for address, entry in enumerate(self.slots):
            if isinstance(entry, Device):
                yield address, entry

    def _adopt(self, replacement) -> None:
        self.slots = replacement.slots


