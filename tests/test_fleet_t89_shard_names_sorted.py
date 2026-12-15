import pytest
import swarm

def test_정렬된_고유_샤드명_반환():
    """중복을 제거하고 정렬된 샤드명을 반환한다."""
    shards = [{"shard": "b"}, {"shard": "a"}, {"shard": "b"}, {"shard": "c"}]
    assert swarm.shard_names_sorted(shards) == ["a", "b", "c"]

def test_빈_입력_및_잘못된_형식_안전처리():
    """빈 리스트와 잘못된 형식의 레코드를 안전하게 처리한다."""
    assert swarm.shard_names_sorted([]) == []
    assert swarm.shard_names_sorted(None) == []
    assert swarm.shard_names_sorted("not-a-list") == []
    assert swarm.shard_names_sorted([None, "x", 123, {}, {"shard": ""}, {"shard": "  "}, {"shard": 123}]) == []

def test_공백_제거_및_튜플_입력():
    """샤드명의 앞뒤 공백을 제거하고 튜플 입력도 허용한다."""
    shards = ({"shard": "  beta  "}, {"shard": "alpha"}, {"shard": " beta "})
    assert swarm.shard_names_sorted(shards) == ["alpha", "beta"]
