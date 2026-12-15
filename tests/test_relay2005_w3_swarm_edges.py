"""T2 relay2005 w3 · swarm 경로 경계 테스트 (기존 스위트와 중복 없는 것만).

대상: plan_shards 의 matrix/GITHUB_OUTPUT 경로 경계와
load_shards 의 artifacts/OUT 탐색 깊이·파일명 패턴·skipped 컨테이너 경계.
네트워크·브라우저 없이 tmp 경로만 쓴다.
"""
from __future__ import annotations

import json

import swarm


def _matrix(tmp_path, shards=None):
    path = tmp_path / "m.json"
    path.write_text(json.dumps(
        {"shards": shards if shards is not None
         else [{"shard": "s1", "kind": "ruff"}]}))
    return path


def _shard_file(path, record):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(record))
    return path


def test_plan_shards_matrix_path_is_a_directory_returns_one(
        tmp_path, monkeypatch, capsys):
    out = tmp_path / "gho"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    # 없는 파일이 아니라 디렉터리를 matrix 로 줘도 예외 없이 rc=1,
    # 출력 파일은 열리기 전에 막혀 만들어지지 않는다.
    assert swarm.plan_shards("", tmp_path) == 1
    assert "matrix 파일을 읽을 수 없습니다" in capsys.readouterr().out
    assert not out.exists()


def test_plan_shards_github_output_parent_missing_returns_one(
        tmp_path, monkeypatch, capsys):
    target = tmp_path / "no-such-dir" / "gho"
    monkeypatch.setenv("GITHUB_OUTPUT", str(target))
    # 부모 디렉터리가 없으면 자동으로 만들지 않고 rc=1 로 보고만 한다.
    assert swarm.plan_shards("", _matrix(tmp_path)) == 1
    assert "GITHUB_OUTPUT 에 쓸 수 없습니다" in capsys.readouterr().out
    assert not target.parent.exists()


def test_load_shards_artifacts_recursive_but_out_flat_and_pattern_exact(
        tmp_path, monkeypatch):
    out = tmp_path / "out"
    monkeypatch.setattr(swarm, "OUT", out)
    art = tmp_path / "art"
    # artifacts 는 rglob 이라 깊이 중첩돼도 읽힌다.
    _shard_file(art / "a" / "b" / "shard-deep.json",
                {"shard": "deep", "ok": True})
    # 파일명 패턴은 정확히 shard-*.json (소문자)만: 대문자 확장자·접두사·
    # .bak 꼬리는 전부 제외된다.
    _shard_file(art / "shard-top.JSON", {"shard": "upper", "ok": True})
    _shard_file(art / "xshard-x.json", {"shard": "prefix", "ok": True})
    _shard_file(art / "shard-x.json.bak", {"shard": "bak", "ok": True})
    # OUT 은 glob 이라 한 단계 아래 중첩 파일은 읽히지 않는다.
    _shard_file(out / "sub" / "shard-outnested.json",
                {"shard": "outnested", "ok": True})
    _shard_file(out / "shard-outtop.json", {"shard": "outtop", "ok": True})

    names = [rec["shard"] for rec in swarm.load_shards(art)]
    assert names == ["deep", "outtop"]


def test_load_shards_artifacts_path_is_a_file_reads_only_out(
        tmp_path, monkeypatch):
    out = tmp_path / "out"
    monkeypatch.setattr(swarm, "OUT", out)
    _shard_file(out / "shard-outtop.json", {"shard": "outtop", "ok": True})
    # artifacts 가 shard-*.json 이름의 일반 파일이어도 그 파일 자체는
    # 샤드로 읽지 않고 OUT 쪽만 읽는다.
    single = _shard_file(tmp_path / "shard-file.json",
                         {"shard": "fileart", "ok": True})
    names = [rec["shard"] for rec in swarm.load_shards(single)]
    assert names == ["outtop"]


def test_load_shards_non_list_skipped_container_is_ignored(
        tmp_path, monkeypatch):
    out = tmp_path / "out"
    out.mkdir()
    monkeypatch.setattr(swarm, "OUT", out)
    art = tmp_path / "art"
    _shard_file(art / "shard-good.json", {"shard": "good", "ok": True})
    (art / "shard-bad.json").write_text("{oops")
    # skipped 가 list 가 아니면 내부 빈 리스트로 대체돼, 깨진 파일이
    # 있어도 죽지 않고 넘긴 객체는 건드리지 않는다.
    for skipped in ("x", ("y",), 42, None):
        assert [rec["shard"] for rec in swarm.load_shards(art, skipped)] == ["good"]
    marker = ("y",)
    swarm.load_shards(art, marker)
    assert marker == ("y",)
    # list 를 주면 그때만 건너뜀 사유가 쌓인다.
    collected: list = []
    swarm.load_shards(art, collected)
    assert collected == [{"file": "shard-bad.json",
                          "reason": "unreadable (JSONDecodeError)"}]
