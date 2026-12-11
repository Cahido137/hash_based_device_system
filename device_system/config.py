from .chaining import ChainedTable
from .hashing import HASH_FUNCTIONS
from .probing import DoubleHashTable, LinearTable, QuadraticTable
from .table import HashTable

STRATEGIES = {"chain": ChainedTable, "linear": LinearTable, "quadratic": QuadraticTable,
              "double": DoubleHashTable}


def make_table(strategy: str, function: str, capacity: int, grow_at: float | None = None) -> HashTable:
    """根据公共选项构造散列表，供终端和实验共用。

    Args:
        strategy: 冲突处理策略名。
        function: 散列函数名。
        capacity: 初始表容量。
        grow_at: 动态扩容阈值，None 表示固定容量。

    Returns:
        空的散列表实例。
    """
    if strategy not in STRATEGIES or function not in HASH_FUNCTIONS:
        raise ValueError("未知的散列表策略或散列函数")
    return STRATEGIES[strategy](capacity, HASH_FUNCTIONS[function], grow_at)
