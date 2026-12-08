import pytest

from device_system.chaining import ChainedTable
from device_system.hashing import folding, remainder
from device_system.model import Device
from device_system.table import Trace


def make(key):
    return Device(key, str(key), "北", "传感器", "online")


@pytest.mark.parametrize(("key", "capacity", "mod", "fold"), [(0, 1, 0, 0), (123456, 10, 6, 9),
                                                              (123456789, 13, 1, 3)])
def test_hashes(key, capacity, mod, fold):
    assert remainder(key, capacity) == mod
    assert folding(key, capacity) == fold


@pytest.mark.parametrize("removed", [12, 22, 32])
def test_delete_chain_node(removed):
    table = ChainedTable(10, remainder)
    for key in (12, 22, 32):
        table.insert(make(key))
    table.delete(removed)
    visited = Trace()
    assert table.find(42, visited) is None
    assert [key for _, key, _ in visited.steps] == [i for i in (12, 22, 32) if i != removed]
    assert table.size == 2


def test_chain_resize_records_addresses():
    table = ChainedTable(2, remainder, grow_at=1.0)
    table.insert(make(3))
    trace = Trace()
    table.insert(make(5), trace)
    assert (table.capacity, trace.migrations) == (4, [(3, 1, 3)])
