import pytest
import swarm


def test_종류별_개수를_세고_정렬한다():
    """kind별 개수를 세고 키 오름차순으로 반환한다."""
    result = swarm.shard_kind_counts([{"kind": "b"}, {"kind": "a"}, {"kind": "b"}])
    assert result == {"a": 1, "b": 2}
    assert list(result.keys()) == ["a", "b"]


def test_비dict와_kind누락은_unknown으로_센다():
    """비dict 레코드와 kind 누락·빈 문자열은 unknown으로 센다."""
    result = swarm.shard_kind_counts([{"kind": "x"}, {}, {"kind": "  "}, {"kind": None}, "y", 1, None])
    assert result == {"unknown": 6, "x": 1}


def test_kind_공백을_제거하고_비문자열은_unknown이다():
    """문자열 kind는 strip하고 비문자열 kind는 unknown으로 센다."""
    result = swarm.shard_kind_counts([{"kind": "  a  "}, {"kind": 123}, {"kind": ["a"]}])
    assert result == {"a": 1, "unknown": 2}


def test_리스트가_아닌_입력은_빈_딕트를_반환한다():
    """list/tuple이 아닌 입력은 예외 없이 빈 딕트를 반환한다."""
    assert swarm.shard_kind_counts(None) == {}
    assert swarm.shard_kind_counts({"kind": "a"}) == {}
    assert swarm.shard_kind_counts("a") == {}
    assert swarm.shard_kind_counts([]) == {}
    assert swarm.shard_kind_counts(({"kind": "a"},)) == {"a": 1}
