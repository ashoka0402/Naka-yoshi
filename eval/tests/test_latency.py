import pytest

from services.room.latency import summarize_ms


def test_nearest_rank_percentiles_and_empty_samples():
    assert summarize_ms(list(range(1, 101))) == {"n": 100, "p50": 50, "p95": 95, "p99": 99}
    assert summarize_ms([]) == {"n": 0, "p50": None, "p95": None, "p99": None}


def test_invalid_latency_is_rejected():
    with pytest.raises(ValueError):
        summarize_ms([-1])
