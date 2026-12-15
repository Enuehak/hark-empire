import pytest
import swarm


def test_오류가_있는_샤드_이름만_추출한다():
    """오류 severity가 1개 이상인 샤드 이름을 중복 없이 순서대로 반환한다."""
    shards = [
        {"shard": "shard_a", "findings": [{"severity": "error"}]},
        {"shard": "shard_b", "findings": [{"severity": "warning"}]},
        {"shard": "shard_c", "findings": [{"severity": "error"}, {"severity": "info"}]},
    ]
    result = swarm.shards_with_error_findings(shards)
    assert result == ["shard_a", "shard_c"]


def test_조건에_부합하지_않는_레코드는_건너뛴다():
    """dict가 아니거나 shard 이름이 없거나 findings가 list가 아닌 경우 건너뛴다."""
    shards = [
        "not_a_dict",
        {"shard": "", "findings": [{"severity": "error"}]},
        {"shard": "shard_d", "findings": "not_a_list"},
        {"shard": "shard_e", "findings": [{"severity": "error"}]},
    ]
    result = swarm.shards_with_error_findings(shards)
    assert result == ["shard_e"]


def test_빈_입력과_중복_이름은_처리한다():
    """None, 빈 리스트, 중복된 샤드 이름은 올바르게 처리한다."""
    shards = [
        None,
        {"shard": "shard_f", "findings": [{"severity": "error"}]},
        {"shard": "shard_f", "findings": [{"severity": "error"}]},
        {"shard": "shard_g", "findings": []},
    ]
    result = swarm.shards_with_error_findings(shards)
    assert result == ["shard_f"]
