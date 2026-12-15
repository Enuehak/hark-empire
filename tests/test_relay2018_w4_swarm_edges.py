"""relay2018 w4: swarm 경계 테스트 (intel_items/classify_failure 제외).

네트워크·브라우저 없이 순수 함수 경계만 고정한다:
plan_shards 선별 규칙, build_ops 캡/그룹핑, record_*·severity_of,
mask/_pem_header_only, count_shards_by_kind/shard_ok_ratio, failure_text.
"""
import json

import swarm


def test_plan_shards_lane_substring_name_but_exact_kind_and_unpicked_unknown_ok(
    tmp_path, monkeypatch, capsys
):
    monkeypatch.delenv("GITHUB_OUTPUT", raising=False)
    matrix = tmp_path / "matrix.json"
    matrix.write_text(json.dumps({"shards": [
        {"shard": "alpha", "kind": "ui"},          # kind 정확 일치
        {"shard": "beta", "kind": "uix"},          # kind 부분 일치는 선별 안 됨
        {"shard": "quick-UI-x", "kind": "probe"},  # 이름 부분 일치(대소문자 무시)
        {"shard": "gamma", "kind": "nope-kind"},   # 미선별 unknown kind 는 실패 아님
    ]}), encoding="utf-8")

    assert swarm.plan_shards("ui", matrix) == 0
    out = capsys.readouterr().out
    assert "count=2" in out
    assert "names=alpha,quick-UI-x" in out


def test_build_ops_caps_title_bits_and_prompt_items_but_counts_all():
    findings = [
        {"severity": "error", "area": "ui", "item": f"tok{i} detail", "detail": f"d{i}"}
        for i in range(10)
    ]
    findings += [
        {"severity": "warn", "area": "ui", "item": "warnonly x", "detail": "w"},
        {"severity": "error", "area": "mystery", "item": "odd x", "detail": "o"},
        {"severity": "error", "area": "quality", "item": "비밀 의심", "detail": "s"},
        {"severity": "error", "area": "quality", "item": "lint x", "detail": "q"},
    ]
    ops = swarm.build_ops([{"shard": "s1", "findings": findings}, "junk", {}])

    assert ops["shards"] == 3
    assert ops["findings"] == len(findings)  # warn 포함, 비dict 샤드는 0건
    by_kind = {a["kind"]: a for a in ops["actions"]}
    assert set(by_kind) == {"ui_polish", "gate_report"}
    ui = by_kind["ui_polish"]
    assert ui["title"].endswith("결함 10건 정리")
    # title_bits 는 정렬된 첫 토큰 최대 4개만
    assert ui["title"] == "[스웜] tok0, tok1, tok2, tok3 — 결함 10건 정리"
    assert len(ui["items"]) == 8
    assert ui["prompt"].count("\n- tok") == 8
    # unknown area 와 quality(비밀 아님)는 gate_report 로, 비밀 finding 은 제외
    gate_items = {i["item"] for i in by_kind["gate_report"]["items"]}
    assert gate_items == {"odd x", "lint x"}


def test_record_helpers_and_severity_of_edges():
    assert swarm.record_name({"shard": "  padded  "}) == "padded"
    assert swarm.record_name({"shard": "   "}) == "?"
    assert swarm.record_name({"shard": 123}) == "?"
    assert swarm.record_name(None) == "?"
    assert swarm.record_name("shard-name") == "?"

    kept = {"item": "a"}
    assert swarm.record_findings({"findings": [kept, "x", None, []]}) == [kept]
    assert swarm.record_findings({"findings": {"item": "a"}}) == []
    assert swarm.record_findings(None) == []

    metrics = {"up": "1/1"}
    assert swarm.record_metrics({"metrics": metrics}) is metrics
    assert swarm.record_metrics({"metrics": [1, 2]}) == {}
    assert swarm.record_metrics({}) == {}

    assert swarm.severity_of({"severity": "error"}) == "error"
    assert swarm.severity_of({"severity": ""}, default="info") == "info"
    assert swarm.severity_of({"severity": None}) == "warn"
    assert swarm.severity_of({"severity": 3}, default="info") == "info"
    assert swarm.severity_of(None, default="info") == "info"
    # 공백만 있는 severity 는 비어 있지 않으므로 그대로 반환된다
    assert swarm.severity_of({"severity": " "}) == " "


def test_mask_and_pem_header_only_length_boundaries():
    assert swarm.mask("12345678") == "…"
    assert swarm.mask("  12345678  ") == "…"
    assert swarm.mask("123456789") == "1234…(9자)"
    assert swarm.mask("") == "…"

    header = "-----BEGIN PRIVATE KEY-----"
    end = len(header)
    # 같은 줄 본문 런 39자 미만이면 헤더뿐, 40자면 실제 본문으로 본다
    assert swarm._pem_header_only([header + " " + "A" * 39], 0, end) is True
    assert swarm._pem_header_only([header + " " + "A" * 40], 0, end) is False
    # 다음 4줄 안의 본문 줄(fullmatch)만 귀속된다
    assert swarm._pem_header_only([header, "x", "y", "z", "A" * 40], 0, end) is False
    assert swarm._pem_header_only([header, "x", "y", "z", "w", "A" * 40], 0, end) is True
    # END 를 만나면 그 뒤 본문은 보지 않는다
    assert swarm._pem_header_only(
        [header, "-----END PRIVATE KEY-----", "A" * 40], 0, end) is True
    # 본문 줄이 다른 텍스트와 섞이면 fullmatch 가 아니라 헤더뿐으로 본다
    assert swarm._pem_header_only([header, "note " + "A" * 40], 0, end) is True


def test_count_shards_by_kind_and_ok_ratio_edges():
    shards = [
        {"kind": " ui ", "ok": True},
        {"kind": "ui", "ok": 1},       # ok is True 가 아니므로 비율에서 제외
        {"kind": "UI", "ok": True},    # kind 대소문자는 구분한다
        {"kind": "  ", "ok": False},
        {"kind": None},
        "junk",
        None,
    ]
    assert swarm.count_shards_by_kind(shards) == {"ui": 2, "UI": 1, "unknown": 4}
    assert swarm.count_shards_by_kind(({"kind": "a"},)) == {"a": 1}
    assert swarm.count_shards_by_kind({"kind": "a"}) == {}
    assert swarm.count_shards_by_kind("ui") == {}

    assert swarm.shard_ok_ratio(shards) == 2 / 7
    assert swarm.shard_ok_ratio(({"ok": True}, {"ok": "true"})) == 0.5
    assert swarm.shard_ok_ratio([]) == 0.0
    assert swarm.shard_ok_ratio(None) == 0.0


def test_failure_text_metric_zero_and_non_list_findings():
    rec = {
        "note": "Note",
        "findings": [{"item": "Item", "detail": "Detail"}, "skip", None],
        "metrics": {"error": "", "reason": False, "status": 0, "other": "ignored"},
    }
    # error=""·reason=False·status=0 은 None 이 아니므로 모두 포함, 소문자화된다
    assert swarm.failure_text(rec) == "note item detail  false 0"

    # findings 가 dict 면 키(문자열)만 순회해 전부 버려진다
    assert swarm.failure_text({"note": "x", "findings": {"item": "y"}}) == "x"
    # note=0 은 falsy 라 빈 문자열, metrics 비dict 는 무시
    assert swarm.failure_text({"note": 0, "metrics": [("status", 500)]}) == ""
    assert swarm.failure_text({}) == ""
