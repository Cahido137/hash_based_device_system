"""两个入口共用的设备 CSV 解析、版本校验与原子保存。"""

import csv
import hashlib
import os
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from io import BytesIO, TextIOWrapper
from pathlib import Path
from tempfile import NamedTemporaryFile

from .model import Device, Status

FIELDS = ("id", "name", "region", "device_type", "status")


def iter_device_rows(path: Path) -> Iterator[tuple[int, Device]]:
    """读取带表头的 UTF-8 CSV，产出 (行号, 设备)。

    Args:
        path: 输入 CSV 路径，允许 UTF-8 BOM。

    Yields:
        (CSV 物理行号, 校验过的设备记录)。

    Raises:
        ValueError: 表头、字段或编号不合法；信息带行号。
    """
    with path.open(encoding="utf-8-sig", newline="") as source:
        yield from _parse_device_rows(source)


def _parse_device_rows(source: Iterable[str]) -> Iterator[tuple[int, Device]]:
    reader = csv.reader(source, strict=True)
    try:
        header = next(reader, [])
        if sorted(header) != sorted(FIELDS):
            raise ValueError("CSV 表头应包含 " + ",".join(FIELDS))
        for values in reader:
            if not values:
                continue
            if len(values) != len(header):
                raise ValueError("字段数量不匹配")
            row = dict(zip(header, values))
            yield reader.line_num, Device(
                int(row["id"]), row["name"], row["region"],
                row["device_type"], Status(row["status"]),
            )
    except (ValueError, csv.Error) as error:
        raise ValueError(f"CSV 第 {max(reader.line_num, 1)} 行: {error}") from error


def read_devices(path: Path) -> Iterator[Device]:
    """读取带表头的 UTF-8 CSV，保留带引号的逗号和换行。

    Args:
        path: 输入 CSV 路径，允许 UTF-8 BOM。

    Yields:
        校验过的设备记录。

    Raises:
        ValueError: 表头、字段或编号不合法。
    """
    for _, device in iter_device_rows(path):
        yield device


def _digest(path: Path) -> bytes | None:
    digest = hashlib.sha256()
    try:
        with path.open("rb") as source:
            for block in iter(lambda: source.read(1024 * 1024), b""):
                digest.update(block)
    except FileNotFoundError:
        return None
    return digest.digest()


@contextmanager
def _directory_lock(directory: Path) -> Iterator[None]:
    """替换 CSV 会改变文件本身，锁定同目录下稳定的对象。"""
    if os.name == "nt":
        import msvcrt

        # 保留锁文件，避免另一进程在等待时锁住不同的文件。
        with (directory / ".hash-device.lock").open("a+b") as lock:
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_LOCK, 1)
            try:
                yield
            finally:
                lock.seek(0)
                msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
    else:
        import fcntl

        fd = os.open(directory, os.O_RDONLY)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield
        finally:
            os.close(fd)


class CsvStore:
    """一个会话持有各文件上次成功读取或写入的内容摘要。"""

    def __init__(self):
        self._versions: dict[Path, bytes] = {}

    @contextmanager
    def reading(self, path: Path) -> Iterator[Iterator[tuple[int, Device]]]:
        """解析和计算摘要使用同一份字节，整批提交成功后才更新基线。"""
        path = Path(path).resolve()
        data = path.read_bytes()
        version = hashlib.sha256(data).digest()
        with TextIOWrapper(BytesIO(data), encoding="utf-8-sig", newline="") as source:
            yield _parse_device_rows(source)
        self._versions[path] = version

    def save(self, path: Path, devices: Iterable[Device]) -> None:
        path = Path(path).resolve()
        expected = self._versions[path] if path in self._versions else _digest(path)
        temporary = None
        try:
            with NamedTemporaryFile(mode="w", encoding="utf-8", newline="", dir=path.parent,
                                    prefix=".device-", delete=False) as target:
                temporary = Path(target.name)
                writer = csv.writer(target)
                writer.writerow(FIELDS)
                for item in devices:
                    writer.writerow((item.id, item.name, item.region, item.device_type, item.status.value))
                target.flush()
                os.fsync(target.fileno())
            version = _digest(temporary)
            if version is None:
                raise FileNotFoundError(temporary)
            with _directory_lock(path.parent):
                if _digest(path) != expected:
                    raise ValueError("CSV 文件已被其他会话修改或删除，请重新载入或另存为")
                temporary.replace(path)
                self._versions[path] = version
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
