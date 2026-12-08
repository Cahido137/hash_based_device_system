from collections.abc import Iterator
from dataclasses import dataclass

from .model import Device
from .table import HashFunction, HashTable, Trace


@dataclass(slots=True)
class Node:
    device: Device
    next: "Node | None" = None


@dataclass(slots=True)
class ChainPosition:
    bucket: int
    previous: Node | None
    current: Node | None


class ChainedTable(HashTable[ChainPosition]):
    def __init__(self, capacity: int, hash_fn: HashFunction, grow_at: float | None = None):
        super().__init__(capacity, hash_fn, grow_at)
        self.buckets: list[Node | None] = [None] * capacity

    def _locate(self, key: int, trace: Trace | None) -> tuple[ChainPosition, Device | None]:
        """沿链查找编号，并保留前驱以支持删除和尾插。

        Args:
            key: 设备编号。
            trace: 可选的链节点访问记录。

        Returns:
            节点位置和命中设备，未命中时位置指向链尾。
        """
        bucket = self.hash_fn(key, self.capacity)
        current = self.buckets[bucket]
        previous = None
        if current is None and trace is not None:
            trace.visit(bucket, None, "empty")
        while current is not None:
            if trace is not None:
                trace.visit(bucket, current.device.id, "occupied")
            if current.device.id == key:
                return ChainPosition(bucket, previous, current), current.device
            previous, current = current, current.next
        return ChainPosition(bucket, previous, None), None

    def _write(self, position: ChainPosition, device: Device) -> None:
        if position.current is not None:
            position.current.device = device
        elif position.previous is None:
            self.buckets[position.bucket] = Node(device)
        else:
            position.previous.next = Node(device)

    def _erase(self, position: ChainPosition) -> None:
        successor = position.current.next
        if position.previous is None:
            self.buckets[position.bucket] = successor
        else:
            position.previous.next = successor

    def _adopt(self, replacement) -> None:
        self.buckets = replacement.buckets

    def entries(self) -> Iterator[tuple[int, Device]]:
        for bucket, current in enumerate(self.buckets):
            while current is not None:
                yield bucket, current.device
                current = current.next
