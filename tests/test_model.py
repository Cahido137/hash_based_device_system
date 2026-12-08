import pytest

from device_system.model import Device, Status


def test_device_normalizes_fields():
    device = Device(12, " A ", " 北 ", "温度", "online")
    assert (device.id, device.name, device.region, device.status) == (12, "A", "北", Status.online)


@pytest.mark.parametrize("args", [(-1, "a", "b", "c", "online"), (True, "a", "b", "c", "online"),
                                  (2, " ", "b", "c", "online"), (2, "a", "b", "c", "bad")])
def test_reject_invalid_device(args):
    with pytest.raises(ValueError):
        Device(*args)
