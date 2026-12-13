import pytest

from device_system import growth_benchmark
from device_system.benchmark import dataset, measure
from device_system.config import make_table


@pytest.mark.parametrize("distribution", ["sequential", "clustered", "random"])
def test_same_serials_for_every_strategy(distribution):
    sample = dataset(distribution, 64, 32, 42)
    assert sample == dataset(distribution, 64, 32, 42)
    rows, hits, misses = sample
    assert {device.id for device in rows} == set(hits)
    assert len(set(hits + misses)) == 64


def test_no_collisions_on_sequential_small_ids():
    result = measure("chain", "remainder", "sequential", 16, 0.5, repeats=1)
    assert (result.count, result.occupied_slots) == (8, 8)
    assert result.collision_rate == 0
    assert result.hit_visits == result.miss_visits == 1
    assert result.table_bytes > 0


def test_clustered_keys_increase_chain_work():
    result = measure("chain", "remainder", "clustered", 64, 0.5, repeats=1)
    assert result.occupied_slots == 8
    assert result.collision_rate == 0.75
    assert result.hit_visits == 2.5
    assert result.miss_visits == 4


def test_growth_benchmark_compares_same_threshold_insert():
    fixed, grown = growth_benchmark.measure_growth("linear", "remainder", 16, 0.75, 2)
    assert (fixed[0], grown[0]) == (16, 32)
    assert fixed[1] > 0 and grown[1] > 0


def test_growth_benchmark_times_first_resize_at_fractional_threshold(monkeypatch):
    tables = []
    timed_states = []

    def track_table(*args):
        table = make_table(*args)
        tables.append(table)
        return table

    def clock():
        table = tables[-1]
        timed_states.append((table.size, table.capacity))
        return len(timed_states)

    monkeypatch.setattr(growth_benchmark, "make_table", track_table)
    monkeypatch.setattr(growth_benchmark, "perf_counter_ns", clock)

    growth_benchmark.measure_growth("linear", "remainder", 100, 0.14, 1)

    assert timed_states == [(13, 100), (14, 100), (13, 100), (14, 200)]


@pytest.mark.parametrize("options", [
    ["--capacities", "10"], ["--capacities", "8", "10"],
    ["--capacities", "8", "--loads", "0.5", "0.001"],
    ["--loads", "0.5", "inf"], ["--repeats", "0"],
])
def test_invalid_matrix_leaves_stdout_empty(options, capsys):
    from device_system.benchmark import main

    with pytest.raises(SystemExit) as error:
        main(options)
    assert error.value.code == 2
    assert capsys.readouterr().out == ""


def test_benchmark_accepts_non_power_of_two_without_quadratic(capsys):
    from device_system.benchmark import main

    assert main(["--capacities", "10", "--strategies", "chain", "linear", "double"]) == 0
    assert len(capsys.readouterr().out.splitlines()) == 1 + 2 * 3 * 3 * 2


def test_invalid_growth_matrix_leaves_stdout_empty(monkeypatch, capsys):
    monkeypatch.setattr("sys.argv", ["growth_benchmark", "--capacity", "10"])
    with pytest.raises(SystemExit) as error:
        growth_benchmark.main()
    assert error.value.code == 2
    assert capsys.readouterr().out == ""
