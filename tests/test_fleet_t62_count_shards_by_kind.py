import pytest
import swarm


def test_kind별_개수를_센다():
    """정상 샤드 목록을 kind별로 정확히 센다."""
    shards = [{"kind": "a"}, {"kind": "b"}, {"kind": "a"}]
    assert swarm.count_shards_by_kind(shards) == {"a": 2, "b": 1}


def test_kind없거나_비정상인_항목은_unknown으로_센다():
    """kind가 없거나 비정상인 항목은 unknown으로 센다."""
    shards = [{}, {"kind": None}, {"kind": "  "}, {"kind": 123}, "x", None, 42]
    assert swarm.count_shards_by_kind(shards) == {"unknown": 7}


def test_kind_문자열_공백을_제거한다():
    """kind 문자열 앞뒤 공백을 제거하고 센다."""
    shards = [{"kind": "  a  "}, {"kind": "a"}, {"kind": "\tb\n"}]
    assert swarm.count_shards_by_kind(shards) == {"a": 2, "b": 1}


def test_리스트가_아닌_입력은_빈_딕트를_반환한다():
    """list/tuple이 아닌 입력은 빈 딕트를 반환한다."""
    assert swarm.count_shards_by_kind(None) == {}
    assert swarm.count_shards_by_kind({"kind": "a"}) == {}
    assert swarm.count_shards_by_kind("a") == {}


def test_빈_목록과_튜플을_처리한다():
    """빈 목록은 빈 딕트, 튜플은 정상 처리한다."""
    assert swarm.count_shards_by_kind([]) == {}
    assert swarm.count_shards_by_kind(({"kind": "x"}, {"kind": "x"})) == {"x": 2}
