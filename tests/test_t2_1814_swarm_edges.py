"""T2 · swarm 경계 테스트 (1814 사이클4).

네트워크·브라우저 없이 shard_ok_ratio/classify_failure/plan_shards/
build_ops 의 정확한 경계값만 고정한다.
"""
from __future__ import annotations

import json

import swarm


def test_shard_ok_ratio_counts_only_strict_true_over_all_items():
    assert swarm.shard_ok_ratio([]) == 0.0
    assert swarm.shard_ok_ratio([{"ok": True}, {"ok": True}]) == 1.0
    # ok=1·"true" 는 True 가 아니고, 비-dict 항목도 분모에는 들어간다.
    shards = [{"ok": True}, {"ok": 1}, {"ok": "true"}, {"ok": False},
              "broken", None, {}]
    assert swarm.shard_ok_ratio(shards) == 1 / 7
    # tuple 은 받고, 그 외 컨테이너(str·dict·제너레이터)는 빈 목록 취급.
    assert swarm.shard_ok_ratio(({"ok": True}, {"ok": False})) == 0.5
    assert swarm.shard_ok_ratio("ok") == 0.0
    assert swarm.shard_ok_ratio({"ok": True}) == 0.0
    assert swarm.shard_ok_ratio(iter([{"ok": True}])) == 0.0
    assert swarm.shard_ok_ratio(None) == 0.0


def test_classify_failure_priority_selector_then_timeout_then_network():
    # 세 원인이 다 있어도 selector 가 이긴다 (셀렉터 대기가 만든 타임아웃).
    assert swarm.classify_failure(
        {"note": "Timeout waiting for selector, net::ERR_FAILED"}) == "selector"
    # selector 가 없으면 timeout 이 network 보다 먼저다.
    assert swarm.classify_failure(
        {"note": "connection timed out: dns lookup failed"}) == "timeout"
    assert swarm.classify_failure(
        {"note": "연결 실패", "metrics": {"status": "HTTP 504"}}) == "network"
    # findings 쪽 힌트도 note 와 같은 우선순위로 읽힌다.
    rec = {"note": "deadline exceeded",
           "findings": [{"item": "마커 없음", "detail": "home"}]}
    assert swarm.classify_failure(rec) == "selector"
    assert swarm.classify_failure({"note": "알 수 없는 종료"}) == "other"


def _write_matrix(tmp_path, shards):
    matrix = tmp_path / "m.json"
    matrix.write_text(json.dumps({"shards": shards}))
    return matrix


def test_plan_shards_twenty_exact_and_twenty_one_truncates_in_order(
        tmp_path, monkeypatch):
    out = tmp_path / "gho"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    kind = next(iter(swarm.SHARD_RUNNERS))
    exact = [{"shard": f"s{i}", "kind": kind} for i in range(20)]
    assert swarm.plan_shards("", _write_matrix(tmp_path, exact)) == 0
    assert "count=20" in out.read_text()
    assert "names=" + ",".join(f"s{i}" for i in range(20)) in out.read_text()

    out2 = tmp_path / "gho2"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out2))
    over = [{"shard": f"s{i}", "kind": kind} for i in range(21)]
    assert swarm.plan_shards("", _write_matrix(tmp_path, over)) == 0
    text = out2.read_text()
    matrix = json.loads(next(
        line.split("=", 1)[1] for line in text.splitlines()
        if line.startswith("matrix=")))
    # 21번째만 잘리고 앞 20개의 순서가 그대로 유지된다.
    assert [s["shard"] for s in matrix["include"]] == [f"s{i}" for i in range(20)]
    assert "count=20" in text and "s20" not in text


def test_plan_shards_empty_and_lane_kind_matching_is_exact(
        tmp_path, monkeypatch):
    out = tmp_path / "gho"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    # 빈 샤드 목록은 형식은 맞지만 고른 게 없어 rc=1, count=0 을 남긴다.
    assert swarm.plan_shards("", _write_matrix(tmp_path, [])) == 1
    assert "count=0" in out.read_text()

    shards = [{"shard": "alpha", "kind": "ruff"},
              {"shard": "beta", "kind": "없는종류"}]
    matrix = _write_matrix(tmp_path, shards)
    # kind 일치는 정확히 같을 때만: "ruf" 는 이름에도 없어 무매칭.
    out2 = tmp_path / "gho2"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out2))
    assert swarm.plan_shards("ruf", matrix) == 1
    # "ruff" 로 고르면 모르는 종류(beta)는 선택 밖이라 막히지 않는다.
    assert swarm.plan_shards("ruff", matrix) == 0
    assert "names=alpha" in out2.read_text()
    # 모르는 종류를 직접 고르면 출력 파일을 열기 전에 rc=1.
    out3 = tmp_path / "gho3"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out3))
    assert swarm.plan_shards("beta", matrix) == 1
    assert not out3.exists()


def test_build_ops_severity_case_and_secret_exclusion_scope():
    shards = [{"shard": "s", "findings": [
        # 대문자 ERROR 는 error 가 아니므로 큐에 안 들어간다.
        {"severity": "ERROR", "area": "ui", "item": "대문자 심각도", "detail": "d"},
        # quality+비밀만 자동 큐 제외, 다른 area 의 비밀 언급은 포함된다.
        {"severity": "error", "area": "quality", "item": "비밀값 의심", "detail": "d"},
        {"severity": "error", "area": "ui", "item": "비밀 입력란 겹침", "detail": "d"},
        {"severity": "warn", "area": "ui", "item": "경고", "detail": "d"},
    ]}]
    ops = swarm.build_ops(shards)
    assert [a["kind"] for a in ops["actions"]] == ["ui_polish"]
    assert "결함 1건" in ops["actions"][0]["title"]
    # findings 총수는 제외·경고까지 전부 센다.
    assert ops["findings"] == 4 and ops["shards"] == 1
