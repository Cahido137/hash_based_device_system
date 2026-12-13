import subprocess
import sys

import pytest

from device_system.cli import Terminal
from device_system.config import make_table
from device_system.service import DeviceService


def test_terminal_collision_and_persistence(tmp_path):
    terminal = Terminal(DeviceService(make_table("linear", "remainder", 10)))
    for key in (12, 22, 32):
        terminal.execute(f'add {key} "设备 {key}" 北 温度 online')
    terminal.execute("delete 22")
    assert "[2] 12 → [3] 删除标记 → [4] 32" in terminal.execute("find 32")
    path = tmp_path / "带 空格.csv"
    terminal.execute(f'save "{path}"')
    terminal.execute("config chain folding 16")
    terminal.execute("delete 32")
    terminal.execute(f'load "{path}"')
    assert "设备 32" in terminal.execute("search region=北 device_type=温度")
    assert "设备 22" not in terminal.execute("search")
    assert "无匹配" in terminal.execute("search region=西")
    assert terminal.execute("exit") is None


@pytest.mark.parametrize("line", ["bad", "add 1", "find nope", "search name", "config quadratic folding 10"])
def test_invalid_commands(line):
    terminal = Terminal(DeviceService(make_table("chain", "remainder", 4)))
    with pytest.raises(ValueError):
        terminal.execute(line)


def test_script_entry_point():
    result = subprocess.run([sys.executable, "-m", "device_system"], input="help\ntable\nquit\n",
                            text=True, capture_output=True)
    assert result.returncode == 0
    assert "容量 16" in result.stdout
    assert "config" in result.stdout


def test_fold_calculation_and_resize_trace():
    terminal = Terminal(DeviceService(make_table("linear", "folding", 2, 1.0)))
    terminal.execute("add 123456 温度计 北 温度 online")
    output = terminal.execute("add 223456 电表 北 电力 online")
    assert "初始地址 (223 + 456) % 2 = 1" in output
    assert "容量 2 → 4" in output
    assert "迁移 123456: [1] → [3]" in output
    assert "扩容后路径" in output

def test_import_prints_warnings_for_identical_duplicates(tmp_path):
    terminal = Terminal(DeviceService(make_table("chain", "remainder", 8)))
    terminal.execute('add 2 设备2 南 电表 offline')
    path = tmp_path / "batch.csv"
    path.write_text(
        "id,name,region,device_type,status\n"
        "2,设备2,南,电表,offline\n"
        "3,设备3,南,电表,offline\n",
        encoding="utf-8",
    )
    output = terminal.execute(f'import "{path}"')
    assert "跳过重复设备 id=2" in output
    assert "字段相同" in output
    assert "导入 1 台设备" in output
    assert "设备3" in terminal.execute("search")

