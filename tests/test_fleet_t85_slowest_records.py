import math

import agent_aggregate as agg


def test_slowest_records_orders_desc_then_name():
    records = [{"name": "b", "ms": 10}, {"name": "a", "ms": 10}, {"name": "c", "ms": 30}]
    assert agg.slowest_records(records) == [
        {"name": "c", "ms": 30}, {"name": "a", "ms": 10}, {"name": "b", "ms": 10}]


def test_slowest_records_limit_boundaries():
    records = [{"name": n, "ms": i} for i, n in enumerate("abcd")]
    assert len(agg.slowest_records(records)) == 3
    assert len(agg.slowest_records(records, limit=1)) == 1
    assert agg.slowest_records(records, limit=0) == []
    assert agg.slowest_records(records, limit=-2) == []
    assert len(agg.slowest_records(records, limit=True)) == 3
    assert len(agg.slowest_records(records, limit="2")) == 3


def test_slowest_records_skips_malformed_rows():
    records = ["junk", None, {"ms": 5}, {"name": "  ", "ms": 5},
               {"name": "x", "ms": "5"}, {"name": "y", "ms": True},
               {"name": "ok", "ms": 7}]
    assert agg.slowest_records(records) == [{"name": "ok", "ms": 7}]


def test_slowest_records_non_iterable_never_raises():
    assert agg.slowest_records(42) == []
    assert agg.slowest_records(None) == []


def test_slowest_records_skips_nan_and_inf():
    records = [{"name": "nan", "ms": math.nan}, {"name": "inf", "ms": math.inf},
               {"name": "real", "ms": 5}]
    assert agg.slowest_records(records) == [{"name": "real", "ms": 5}]
