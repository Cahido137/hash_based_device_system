import argparse
import csv
import random
import statistics
import sys
import tracemalloc
from dataclasses import asdict, dataclass
from time import perf_counter_ns

from .config import HASH_FUNCTIONS, STRATEGIES, make_table
from .model import Device
from .table import Trace


@dataclass(frozen=True)
class Result:
    strategy: str
    function: str
    distribution: str
    capacity: int
    count: int
    actual_load: float
    insert_ns: int
    hit_ns: int
    miss_ns: int
    collision_rate: float
    hit_visits: float
    miss_visits: float
    table_bytes: int
    occupied_slots: int


def dataset(distribution: str, capacity: int, count: int, seed: int):
    """构造唯一的命中和未命中编号，两组互不重叠。

    Args:
        distribution: sequential、random 或 clustered。
        capacity: 用于构造同余聚集数据的容量。
        count: 每组的编号数。
        seed: 随机种子，相同设置可复现。

    Returns:
        待插入的设备、命中查询编号和未命中查询编号。
    """
    rng = random.Random(seed)
    total = count * 2
    if distribution == "sequential":
        keys = list(range(total))
    elif distribution == "clustered":
        keys = [i * capacity + i % min(8, capacity) for i in range(total)]
    elif distribution == "random":
        keys = rng.sample(range(max(10000, total * 16)), total)
    else:
        raise ValueError(f"未知分布: {distribution}")
    hits, misses = keys[:count], keys[count:]
    rows = [Device(key, str(key), "A", "sensor", "online") for key in hits]
    rng.shuffle(hits)
    rng.shuffle(misses)
    return rows, hits, misses


def query_time(table, keys: list[int]) -> int:
    start = perf_counter_ns()
    for key in keys:
        table.find(key)
    return (perf_counter_ns() - start) // len(keys)


def count_visits(table, keys: list[int]) -> float:
    count = 0
    for key in keys:
        trace = Trace()
        table.find(key, trace)
        count += len(trace.steps)
    return count / len(keys)


def _sample_count(capacity: int, load: float, repeats: int) -> int:
    if not 0 < load <= 1 or repeats < 1 or capacity * load < 1:
        raise ValueError("需至少一个样本、一轮计时，且装填因子在 (0, 1] 内")
    return int(capacity * load)


def measure(strategy: str, function: str, distribution: str, capacity: int, load: float,
            seed: int = 42, repeats: int = 3) -> Result:
    """在同一组输入上独立测量耗时、访问路径和存储开销。

    Args:
        strategy: 冲突处理策略。
        function: 散列函数。
        distribution: 编号分布。
        capacity: 固定表容量。
        load: 目标装填因子，设备数向下取整。
        seed: 数据集的随机种子。
        repeats: 计时轮数，取每轮单次操作耗时的中位数。

    Returns:
        各阶段统计及未计入预生成设备对象的表结构字节数。
    """
    count = _sample_count(capacity, load, repeats)
    rows, hits, misses = dataset(distribution, capacity, count, seed)
    durations = []
    for _ in range(repeats):
        table = make_table(strategy, function, capacity)
        start = perf_counter_ns()
        for row in rows:
            table.insert(row)
        insert_ns = (perf_counter_ns() - start) // count
        durations.append((insert_ns, query_time(table, hits), query_time(table, misses)))

    tracemalloc.start()
    try:
        baseline = tracemalloc.get_traced_memory()[0]
        measured = make_table(strategy, function, capacity)
        for row in rows:
            measured.insert(row)
        table_bytes = tracemalloc.get_traced_memory()[0] - baseline
    finally:
        tracemalloc.stop()

    table = make_table(strategy, function, capacity)
    collisions = 0
    for row in rows:
        trace = Trace()
        table.insert(row, trace)
        collisions += trace.steps[0][2] == "occupied"
    insert_ns, hit_ns, miss_ns = (int(statistics.median(samples)) for samples in zip(*durations))
    return Result(strategy, function, distribution, capacity, count, count / capacity,
                  insert_ns, hit_ns, miss_ns, collisions / count, count_visits(table, hits),
                  count_visits(table, misses), table_bytes, len({addr for addr, _ in table.entries()}))


def main(argv=None) -> int:
    """运行实验矩阵并向标准输出写入 CSV。

    Args:
        argv: 可选命令行参数，包括容量、分布、装填因子和种子。

    Returns:
        成功时返回 0。
    """
    parser = argparse.ArgumentParser(description="散列表对比实验，结果以 CSV 输出")
    parser.add_argument("--capacities", type=int, nargs="+", default=[128, 1024])
    parser.add_argument("--loads", type=float, nargs="+", default=[0.5, 0.8])
    parser.add_argument("--distributions", nargs="+", choices=["random", "sequential", "clustered"],
                        default=["random", "sequential", "clustered"])
    parser.add_argument("--strategies", nargs="+", choices=STRATEGIES, default=list(STRATEGIES))
    parser.add_argument("--functions", nargs="+", choices=HASH_FUNCTIONS, default=list(HASH_FUNCTIONS))
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--repeats", type=int, default=3)
    options = parser.parse_args(argv)
    # 对整个实验矩阵预检，防止后面的非法组合留下不完整的 CSV。
    try:
        for capacity in options.capacities:
            for strategy in options.strategies:
                STRATEGIES[strategy].validate_capacity(capacity)
            for load in options.loads:
                _sample_count(capacity, load, options.repeats)
    except ValueError as error:
        parser.error(str(error))
    writer = csv.DictWriter(sys.stdout, fieldnames=list(Result.__dataclass_fields__), lineterminator="\n")
    writer.writeheader()
    for capacity in options.capacities:
        for load in options.loads:
            for distribution in options.distributions:
                for strategy in options.strategies:
                    for function in options.functions:
                        result = measure(strategy, function, distribution, capacity, load,
                                         options.seed, options.repeats)
                        writer.writerow(asdict(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
