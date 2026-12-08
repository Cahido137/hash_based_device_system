import pytest

from device_system.service import read_devices


def test_accept_bom_reordered_columns_and_quoted_name(tmp_path):
    path = tmp_path / "devices.csv"
    path.write_text('status,id,region,device_type,name\nonline,12,北,温度,"A,B"\n', encoding="utf-8-sig")
    device, = read_devices(path)
    assert (device.id, device.name) == (12, "A,B")


@pytest.mark.parametrize("data", ["id,name\n", "id,name,region,device_type,status\na,x,z,t,online\n",
                                  "id,name,region,device_type,status\n1,x,z\n"])
def test_invalid_csv(tmp_path, data):
    path = tmp_path / "devices.csv"
    path.write_text(data, encoding="utf-8")
    with pytest.raises(ValueError):
        list(read_devices(path))
