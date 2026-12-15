import swarm


def _rec(name, errors=0, warns=0):
    findings = [{"severity": "error"}] * errors + [{"severity": "warn"}] * warns
    return {"shard": name, "findings": findings}


def test_top_error_shards_ranks_by_errors_then_warns_then_name():
    shards = [_rec("b", 1, 5), _rec("a", 2, 0), _rec("c", 1, 5), _rec("d", 0, 9)]
    assert swarm.top_error_shards(shards) == [
        {"shard": "a", "errors": 2, "warnings": 0},
        {"shard": "b", "errors": 1, "warnings": 5},
        {"shard": "c", "errors": 1, "warnings": 5},
    ]


def test_top_error_shards_excludes_clean_and_malformed():
    assert swarm.top_error_shards([_rec("clean"), "junk", None, 7]) == []
    assert swarm.top_error_shards(None) == []
    assert swarm.top_error_shards("not-a-list") == []


def test_top_error_shards_limit_boundaries():
    shards = [_rec("a", 3), _rec("b", 2), _rec("c", 1)]
    assert len(swarm.top_error_shards(shards, limit=1)) == 1
    assert swarm.top_error_shards(shards, limit=0) == []
    assert swarm.top_error_shards(shards, limit=-1) == []
    assert swarm.top_error_shards(shards, limit=True) == []
    assert swarm.top_error_shards(shards, limit="2") == []


def test_top_error_shards_does_not_mutate_input():
    shards = [_rec("b", 1), _rec("a", 2)]
    snapshot = [dict(s, findings=list(s["findings"])) for s in shards]
    swarm.top_error_shards(shards)
    assert shards == snapshot
