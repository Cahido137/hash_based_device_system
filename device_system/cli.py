import argparse
import inspect
import shlex
import sys
from pathlib import Path

from .config import HASH_FUNCTIONS, STRATEGIES, make_table
from .model import Device
from .service import DeviceService
from .table import Trace


def format_device(device: Device) -> str:
    return f"{device.id}\t{device.name}\t{device.region}\t{device.device_type}\t{device.status.value}"


class Terminal:
    def __init__(self, service: DeviceService):
        self.service = service

    def add(self, key, name, region, device_type, status):
        """add 编号 名称 区域 类型 状态 — 录入设备"""
        return self._change(self.service.add, Device(int(key), name, region, device_type, status))

    def update(self, key, name, region, device_type, status):
        """update 编号 名称 区域 类型 状态 — 修改已有设备"""
        return self._change(self.service.update, Device(int(key), name, region, device_type, status))

    def delete(self, key):
        """delete 编号 — 删除设备"""
        return self._change(self.service.delete, int(key))

    def find(self, key):
        """find 编号 — 查找设备并显示访问路径"""
        trace = Trace()
        key = int(key)
        device = self.service.find(key, trace)
        result = format_device(device) if device else "未找到设备"
        return result + "\n" + self._path(trace, key, self.service.table.capacity)

    def _change(self, operation, value):
        trace = Trace()
        capacity = self.service.table.capacity
        key = value.id if isinstance(value, Device) else value
        operation(value, trace)
        return "操作成功\n" + self._path(trace, key, capacity)

    def _path(self, trace: Trace, key: int, capacity: int) -> str:
        states = {"deleted": "删除标记", "empty": "空"}
        steps = [f"[{addr}] {item if state == 'occupied' else states[state]}"
                 for addr, item, state in trace.steps]
        expression = str(key)
        if self.service.table.hash_fn is HASH_FUNCTIONS["folding"]:
            digits = str(key)
            groups = [digits[max(0, end - 3):end] for end in range(len(digits), 0, -3)]
            expression = "(" + " + ".join(reversed(groups)) + ")"
        address = trace.steps[0][0]
        lines = [f"初始地址 {expression} % {capacity} = {address}"]
        if trace.resize_step is None:
            lines.append("路径 " + " → ".join(steps))
        else:
            lines.append("扩容前路径 " + " → ".join(steps[:trace.resize_step]))
            lines.append(f"容量 {capacity} → {self.service.table.capacity}")
            for item, old, new in trace.migrations:
                lines.append(f"迁移 {item}: [{old}] → [{new}]")
            lines.append("扩容后路径 " + " → ".join(steps[trace.resize_step:]))
        return "\n".join(lines)

    def search(self, *filters):
        """search [name=名称] [region=区域] [device_type=类型] — 组合检索，无条件时列出设备"""
        criteria = {}
        for item in filters:
            field, sep, value = item.partition("=")
            if not sep or not value or field in criteria:
                raise ValueError(f"检索条件无效: {item}")
            criteria[field] = value
        rows = self.service.search(**criteria)
        return "\n".join(map(format_device, rows)) or "无匹配设备"

    def table(self):
        """table — 显示容量、装填因子和非空桶中的设备"""
        table = self.service.table
        rows = [f"容量 {table.capacity} | 设备 {table.size} | 装填因子 {table.size / table.capacity:.3f}"]
        buckets = {}
        for address, device in table.entries():
            buckets.setdefault(address, []).append(str(device.id))
        rows.extend(f"[{address}] " + " → ".join(keys) for address, keys in buckets.items())
        return "\n".join(rows)

    def config(self, strategy, function, capacity, grow_at=None):
        """config 策略 函数 容量 [阈值] — 保留数据，切换散列表配置"""
        table = make_table(strategy, function, int(capacity), None if grow_at is None else float(grow_at))
        self.service.rebuild(table)
        return self.table()

    def import_csv(self, path):
        """import 文件 — 从 CSV 批量追加设备"""
        result = self.service.import_csv(Path(path))
        lines = list(result.warnings)
        lines.append(f"导入 {result.count} 台设备")
        return "\n".join(lines)

    def save(self, path):
        """save 文件 — 保存当前数据集"""
        self.service.save(Path(path))
        return "已保存"

    def load(self, path):
        """load 文件 — 使用 CSV 恢复整个数据集"""
        return f"恢复 {self.service.load(Path(path))} 台设备"

    def help(self):
        """help — 显示命令和配置选项"""
        return "\n".join(command.__doc__ for command in self.commands().values()) + (
            "\nquit / exit — 退出\n策略: " + ", ".join(STRATEGIES)
            + "\n散列函数: " + ", ".join(HASH_FUNCTIONS) + "\n状态: online, offline, unknown, error"
        )

    def commands(self):
        return {"add": self.add, "update": self.update, "delete": self.delete, "find": self.find,
                "search": self.search, "table": self.table, "config": self.config, "import": self.import_csv,
                "save": self.save, "load": self.load, "help": self.help}

    def execute(self, line: str) -> str | None:
        """执行一条终端命令，支持用引号包含空格。

        Args:
            line: 完整命令行。

        Returns:
            输出文本；退出命令返回 None。

        Raises:
            ValueError: 命令、参数个数或设备数据无效。
        """
        parts = shlex.split(line)
        if not parts:
            return ""
        name, *args = parts
        if name in ("quit", "exit"):
            return None
        command = self.commands().get(name)
        if command is None:
            raise ValueError(f"未知命令 {name}，输入 help 查看命令")
        try:
            inspect.signature(command).bind(*args)
        except TypeError as error:
            raise ValueError(command.__doc__) from error
        return command(*args)


def main(argv: list[str] | None = None) -> int:
    """启动终端会话，也可从标准输入读取逐行命令。

    Args:
        argv: 可选的启动参数。

    Returns:
        正常退出返回 0，非交互脚本出现错误时返回 1。
    """
    parser = argparse.ArgumentParser(description="物联网设备散列表检索终端")
    parser.add_argument("--gui", action="store_true", help="启动图形界面（也可用 python -m device_system.gui）")
    parser.add_argument("--strategy", choices=STRATEGIES, default="chain")
    parser.add_argument("--hash", choices=HASH_FUNCTIONS, default="remainder")
    parser.add_argument("--capacity", type=int, default=16)
    parser.add_argument("--grow-at", type=float)
    options = parser.parse_args(argv)
    if options.gui:
        from .gui import main as gui_main
        gui_argv = []
        # 图形界面默认并排对比 zipper+linear，仅透传容量/散列/扩容
        gui_argv.extend(["--capacity", str(options.capacity)])
        gui_argv.extend(["--hash", options.hash])
        if options.grow_at is not None:
            gui_argv.extend(["--grow-at", str(options.grow_at)])
        return gui_main(gui_argv)
    try:
        table = make_table(options.strategy, options.hash, options.capacity, options.grow_at)
    except ValueError as error:
        parser.error(str(error))
    terminal = Terminal(DeviceService(table))
    interactive = sys.stdin.isatty()
    if interactive:
        print("设备检索终端 · 输入 help 查看命令，quit 退出")
    while True:
        try:
            line = input("device> " if interactive else "")
        except EOFError:
            return 0
        try:
            result = terminal.execute(line)
            if result is None:
                return 0
            if result:
                print(result)
        except (ValueError, OSError, KeyError) as error:
            print(f"错误: {error}", file=sys.stderr)
            if not interactive:
                return 1
