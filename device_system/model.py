from dataclasses import dataclass
from enum import Enum


class Status(str, Enum):
    online = "online"
    offline = "offline"
    unknown = "unknown"
    error = "error"


@dataclass(frozen=True, slots=True)
class Device:
    id: int
    name: str
    region: str
    device_type: str
    status: Status

    def __post_init__(self) -> None:
        if type(self.id) is not int or self.id < 0:
            raise ValueError("设备编号必须为非负整数")
        for field in ("name", "region", "device_type"):
            value = getattr(self, field)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{field} 不能为空")
            object.__setattr__(self, field, value.strip())
        object.__setattr__(self, "status", Status(self.status))
