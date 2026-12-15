import pytest
import swarm


def test_실패_샤드_이름_정렬_중복제거():
    """실패 샤드 이름이 정렬되고 중복이 제거되는지 검증한다."""
    shards = [
        {"shard": "b", "ok": False},
        {"shard": "a", "ok": False},
        {"shard": "b", "ok": False},
        {"shard": "c", "ok": True},
    ]
    assert swarm.failed_shard_names(shards) == ["a", "b"]


def test_비dict와_이름없는_레코드_건너뜀():
    """비dict 레코드와 이름이 없거나 빈 문자열인 레코드는 건너뛰는지 검증한다."""
    shards = [
        None,
        "x",
        123,
        {"ok": False},
        {"shard": "", "ok": False},
        {"shard": "   ", "ok": False},
        {"shard": 123, "ok": False},
        {"shard": "ok-shard", "ok": False},
    ]
    assert swarm.failed_shard_names(shards) == ["ok-shard"]


def test_빈입력_및_None_처리():
    """빈 리스트와 None 입력 시 빈 리스트를 반환하는지 검증한다."""
    assert swarm.failed_shard_names([]) == []
    assert swarm.failed_shard_names(None) == []


def test_ok_누락_또는_falsy_실패로_간주():
    """ok 키가 없거나 falsy인 레코드는 실패로 간주하는지 검증한다."""
    shards = [
        {"shard": "no-ok"},
        {"shard": "none-ok", "ok": None},
        {"shard": "zero-ok", "ok": 0},
        {"shard": "true-ok", "ok": True},
    ]
    assert swarm.failed_shard_names(shards) == ["no-ok", "none-ok", "zero-ok"]
