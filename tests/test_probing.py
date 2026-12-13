import pytest

from device_system.model import Device
from device_system.probing import DoubleHashTable, LinearTable, QuadraticTable
from device_system.table import TableFull, Trace


def make(key):
    return Device(key, str(key), "南", "温度", "online")


def mod(key, cap):
    return key % cap


@pytest.mark.parametrize("kind", [LinearTable, QuadraticTable, DoubleHashTable])
def test_full_table_and_deleted_slot(kind):
    table = kind(8, mod)
    for key in range(7, 71, 8):
        table.insert(make(key))
    with pytest.raises(TableFull):
        table.insert(make(71))
    table.delete(7)
    assert table.find(31) == make(31)
    with pytest.raises(ValueError, match="重复"):
        table.insert(make(31))
    table.insert(make(71))
    assert table.size == 8
    assert table.find(71) == make(71)


def test_linear_path_through_deleted_slot():
    table = LinearTable(10, mod)
    for key in (12, 22, 32):
        table.insert(make(key))
    table.delete(22)
    trace = Trace()
    assert table.find(32, trace) == make(32)
    assert trace.steps == [(2, 12, "occupied"), (3, None, "deleted"), (4, 32, "occupied")]


def test_quadratic_capacity_constraint():
    with pytest.raises(ValueError, match="2 的幂"):
        QuadraticTable(10, mod)


@pytest.mark.parametrize("kind", [LinearTable, QuadraticTable, DoubleHashTable])
def test_rehash_retains_devices(kind):
    table = kind(2, mod, grow_at=0.75)
    for key in range(15):
        table.insert(make(key))
    assert table.size == 15
    assert all(table.find(key) == make(key) for key in range(15))


@pytest.mark.parametrize("kind", [LinearTable, QuadraticTable, DoubleHashTable])
def test_deleting_last_device_resets_probe_path(kind):
    table = kind(32, mod, grow_at=0.75)
    for key in range(32):
        table.insert(make(key))
        table.delete(key)
    trace = Trace()
    assert table.find(99, trace) is None
    assert trace.steps == [(3, None, "empty")]


@pytest.mark.parametrize("kind", [LinearTable, QuadraticTable, DoubleHashTable])
def test_cleanup_preserves_live_records_and_capacity(kind):
    table = kind(32, mod)
    for key in range(16):
        table.insert(make(key))
    for key in range(8):
        table.delete(key)
    assert (table.size, table.capacity) == (8, 32)
    assert all(table.find(key) == make(key) for key in range(8, 16))
    trace = Trace()
    assert table.find(0, trace) is None
    assert trace.steps == [(0, None, "empty")]
    for key in range(32, 56):
        table.insert(make(key))
    assert table.size == 32
    assert all(table.find(key) == make(key) for key in range(32, 56))
