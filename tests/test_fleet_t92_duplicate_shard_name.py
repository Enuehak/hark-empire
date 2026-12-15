import pytest
import swarm


def test_중복_샤드_이름만_정렬해_반환한다():
    shards = [{"shard": "b"}, {"shard": "a"}, {"shard": "b"}, {"shard": "c"}, {"shard": "a"}]
    assert swarm.duplicate_shard_names(shards) == ["a", "b"]


def test_none_입력과_깨진_레코드는_무시한다():
    assert swarm.duplicate_shard_names(None) == []
    assert swarm.duplicate_shard_names(["x", 123, {"shard": ""}, {"shard": "   "}, {"shard": 1}, {"other": "y"}]) == []


def test_대소문자와_공백_이름을_처리한다():
    shards = [{"shard": "A"}, {"shard": "a"}, {"shard": "A"}, {"shard": "  "}]
    assert swarm.duplicate_shard_names(shards) == ["A"]
