import random
from dataclasses import replace

import pytest

from device_system.config import HASH_FUNCTIONS, STRATEGIES, make_table
from device_system.model import Device
from device_system.service import DeviceService, ImportResult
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
    original = store.table
    with pytest.raises(ValueError, match="冲突"):
        store.import_csv(path)
    assert store.table is original
    assert store.search(region="南") == [device(2)]
    assert store.find(1) is None
    with pytest.raises(ValueError, match="重复"):
        store.load(path)
    assert store.table is original
    assert store.search(region="南") == [device(2)]
    assert store.find(1) is None


def test_duplicate_after_load_growth_keeps_original(tmp_path):
    service = DeviceService(make_table("quadratic", "remainder", 2))
    service.add(device(99))
    original = service.table
    path = tmp_path / "duplicate-after-growth.csv"
    path.write_text(
        "id,name,region,device_type,status\n"
        "1,a,r,t,online\n2,b,r,t,online\n3,c,r,t,online\n1,a,r,t,online\n",
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="重复"):
        service.load(path)
    assert service.table is original
    assert service.search(region="南", device_type="电表") == [device(99)]
    assert service.search(region="r") == []


def test_import_identical_duplicate_warns_and_succeeds(tmp_path):
    store = DeviceService(make_table("chain", "remainder", 8))
    store.add(device(2))
    path = tmp_path / "same.csv"
    path.write_text(
        "id,name,region,device_type,status\n"
        "2,设备2,南,电表,offline\n"
        "7,设备7,南,电表,offline\n"
        "7,设备7,南,电表,offline\n",
        encoding="utf-8",
    )
    result = store.import_csv(path)
    assert isinstance(result, ImportResult)
    assert result.count == 1
    assert store.find(2) == device(2)
    assert store.find(7) == device(7)
    assert len(result.warnings) == 2
    assert all("字段相同" in item for item in result.warnings)
    assert "id=2" in result.warnings[0]
    assert "现有表" in result.warnings[0]
    assert "id=7" in result.warnings[1]
    assert "本批 CSV" in result.warnings[1]


def test_import_conflict_with_existing_rolls_back(tmp_path):
    store = DeviceService(make_table("linear", "remainder", 8))
    store.add(device(2))
    path = tmp_path / "conflict.csv"
    path.write_text(
        "id,name,region,device_type,status\n"
        "9,新设备,东,温湿度,online\n"
        "2,别的名字,北,门锁,error\n",
        encoding="utf-8",
    )
    original = store.table
    with pytest.raises(ValueError, match=r"设备编号冲突.*id=2.*已有:.*冲突行:") as caught:
        store.import_csv(path)
    message = str(caught.value)
    assert "第 3 行" in message
    assert "现有表" in message
    assert "别的名字" in message
    assert store.table is original
    assert store.find(2) == device(2)
    assert store.find(9) is None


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
    result = other.import_csv(path)
    assert result.count == 3
    assert result.warnings == []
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

    monkeypatch.setattr("os.fsync", fail)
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


def test_failed_csv_read_does_not_accept_external_version(tmp_path):
    service = DeviceService(make_table("chain", "remainder", 4))
    service.add(device(1))
    path = tmp_path / "shared.csv"
    service.save(path)
    changed = "id,name,region,device_type,status\n1,B,东,温度,online\n1,C,南,温度,offline\n"
    path.write_text(changed, encoding="utf-8")
    for operation in (service.import_csv, service.load):
        with pytest.raises(ValueError):
            operation(path)
        with pytest.raises(ValueError, match="另存"):
            service.save(path)
        assert path.read_text(encoding="utf-8") == changed
    assert not list(tmp_path.glob(".device-*"))
