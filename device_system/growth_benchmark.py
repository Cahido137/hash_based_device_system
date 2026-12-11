import argparse
import csv
import math
import statistics
import sys
from time import perf_counter_ns

from .benchmark import dataset
from .config import HASH_FUNCTIONS, STRATEGIES, make_table


def measure_growth(strategy: str, function: str, capacity: int, threshold: float, repeats: int):
    """比较相同数据下触发扩容的一次插入和固定容量插入。

    Args:
        strategy: 冲突处理策略。
        function: 散列函数。
        capacity: 初始容量。
        threshold: 触发扩容的装填因子。
        repeats: 重复计时的次数。

    Returns:
        对照组和扩容组的最终容量、单次插入耗时中位数。
    """
    if capacity < 2 or not 0 < threshold <= 1 or repeats < 1:
        raise ValueError("容量至少为 2，阈值应在 (0,1]，至少测量一轮")
    count = math.ceil(capacity * threshold)
    rows, _, _ = dataset("random", capacity, count, 42)
    results = []
    for grow_at in (None, threshold):
        samples = []
        for _ in range(repeats):
            table = make_table(strategy, function, capacity, grow_at)
            for row in rows[:-1]:
                table.insert(row)
            start = perf_counter_ns()
            table.insert(rows[-1])
            samples.append(perf_counter_ns() - start)
        results.append((table.capacity, int(statistics.median(samples))))
    return results


def main():
    parser = argparse.ArgumentParser(description="对比触发扩容和固定容量下的单次插入")
    parser.add_argument("--capacity", type=int, default=1024)
    parser.add_argument("--threshold", type=float, default=0.75)
    parser.add_argument("--repeats", type=int, default=5)
    args = parser.parse_args()
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(("strategy", "function", "fixed_capacity", "fixed_insert_ns", "grown_capacity", "grow_insert_ns"))
    for strategy in STRATEGIES:
        for function in HASH_FUNCTIONS:
            try:
                fixed, grown = measure_growth(strategy, function, args.capacity, args.threshold, args.repeats)
            except ValueError as error:
                parser.error(str(error))
            writer.writerow((strategy, function, *fixed, *grown))


if __name__ == "__main__":
    main()
