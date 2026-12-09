import pytest

from device_system.benchmark import dataset, measure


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
    from device_system.growth_benchmark import measure_growth

    fixed, grown = measure_growth("linear", "remainder", 16, 0.75, 2)
    assert (fixed[0], grown[0]) == (16, 32)
    assert fixed[1] > 0 and grown[1] > 0
