def remainder(key: int, capacity: int) -> int:
    """使用除留余数法计算桶号。

    Args:
        key: 非负整数设备编号。
        capacity: 正整数表容量。

    Returns:
        范围为 [0, capacity) 的地址。
    """
    return key % capacity


def folding(key: int, capacity: int) -> int:
    """从低位起每三位分组，累加后对容量取余。

    Args:
        key: 非负整数设备编号。
        capacity: 正整数表容量。

    Returns:
        折叠后的散列地址。
    """
    if key < 0:
        raise ValueError("设备编号不能为负数")
    total = 0
    while key:
        key, group = divmod(key, 1000)
        total += group
    return total % capacity


HASH_FUNCTIONS = {"remainder": remainder, "folding": folding}
