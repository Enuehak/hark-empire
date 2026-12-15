import agent_aggregate as agg


def test_summary_non_iterable_records_are_empty():
    assert agg.failure_cause_summary(42) == []
    assert agg.failure_cause_summary(3.5) == []


def test_summary_string_and_dict_records_are_empty():
    assert agg.failure_cause_summary("timeout") == []
    assert agg.failure_cause_summary({"error": "timeout"}) == []


def test_summary_accepts_generator_records():
    records = ({"error": text} for text in ["timeout", "dns failure", "timeout"])
    summary = agg.failure_cause_summary(records)
    assert summary[0] == ("timeout", 2, 2 / 3)
    assert summary[1] == ("network", 1, 1 / 3)


def test_summary_non_string_error_falls_to_other():
    assert agg.failure_cause_summary([{"error": 500}, {"error": None}]) == [("other", 2, 1.0)]
