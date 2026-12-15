import random
from dataclasses import replace

import pytest

from device_system.config import HASH_FUNCTIONS, STRATEGIES, make_table
from device_system.model import Device
from device_system.service import DeviceService
from device_system.table import Trace


def device(key):
    return Device(key, f"设备{key}", "南", "电表", "offline")


@pytest.mark.parametrize("strategy", STRATEGIES)
@pytest.mark.parametrize("function", HASH_FUNCTIONS)
def test_crud_against_reference(strategy, function):
    service = DeviceService(make_table(strategy, function, 4, 0.75))
    expected = {}
    rng = random.Random(642)
    for i in range(500):
        key = rng.randrange(48)
        action = rng.choice(["add", "update", "delete", "find"])
        current = replace(device(key), region=f"区{i % 3}")
        if action == "add":
            if key in expected:
                with pytest.raises(ValueError, match="重复"):
                    service.add(current)
            else:
                service.add(current)
                expected[key] = current
        elif action == "find":
            assert service.find(key) == expected.get(key)
        elif key not in expected:
            with pytest.raises(KeyError):
                service.update(current) if action == "update" else service.delete(key)
        elif action == "update":
            service.update(current)
            expected[key] = current
        else:
            assert service.delete(key) == expected.pop(key)
    assert service.table.size == len(expected)
    assert service.search() == [expected[k] for k in sorted(expected)]
    for region in ("区0", "区1", "区2"):
        assert service.search(region=region, device_type="电表") == [
            expected[k] for k in sorted(expected) if expected[k].region == region
        ]


@pytest.mark.parametrize("strategy", STRATEGIES)
def test_failed_import_or_load_keeps_original(tmp_path, strategy):
    store = DeviceService(make_table(strategy, "folding", 8))
    store.add(device(2))
    path = tmp_path / "bad.csv"
    path.write_text("id,name,region,device_type,status\n1,a,r,t,online\n1,b,r,t,offline\n")
    for operation in (store.import_csv, store.load):
        original = store.table
        with pytest.raises(ValueError, match="重复"):
            operation(path)
        assert store.table is original
        assert store.search(region="南") == [device(2)]
        assert store.find(1) is None


def test_full_import_reconfiguration_and_indices(tmp_path):
    service = DeviceService(make_table("chain", "remainder", 2))
    for key in (1, 3, 5):
        service.add(device(key))
    with pytest.raises(ValueError, match="已满"):
        service.rebuild(make_table("linear", "folding", 2))
    assert len(service.search(region="南")) == 3
    path = tmp_path / "记录.csv"
    service.save(path)
    other = DeviceService(make_table("double", "folding", 2, 0.75))
    assert other.import_csv(path) == 3
    other.update(replace(device(3), region="西"))
    assert other.search(region="西") == [other.find(3)]
    other.delete(3)
    assert other.search(region="西") == []
    assert other.load(path) == 3
    assert service.search() == other.search()


def test_failed_save_preserves_existing_file(tmp_path, monkeypatch):
    service = DeviceService(make_table("linear", "remainder", 8))
    service.add(device(12))
    path = tmp_path / "设备.csv"
    path.write_text("old content", encoding="utf-8")

    def fail(_):
        raise OSError("simulated disk failure")

    monkeypatch.setattr("device_system.service.os.fsync", fail)
    with pytest.raises(OSError):
        service.save(path)
    assert path.read_text(encoding="utf-8") == "old content"
    assert list(tmp_path.iterdir()) == [path]


@pytest.mark.parametrize("strategy", ["linear", "chain"])
def test_course_example(strategy):
    store = DeviceService(make_table(strategy, "remainder", 10))
    for key in (12, 22, 32):
        store.add(device(key))
    store.delete(22)
    trace = Trace()
    assert store.find(32, trace) == device(32)
    expected = [2, 3, 4] if strategy == "linear" else [2, 2]
    assert [address for address, _, _ in trace.steps] == expected
