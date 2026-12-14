"""깨진 아티팩트를 만나도 스웜 집계가 끝까지 살아남는지 고정한다.

집계는 마지막 보고자다. 샤드 한 장(JSON 리스트·이름 없는 레코드·문자열 findings)이
형식을 어겼다고 나머지 19장의 실측을 잃으면 안 된다.
"""
import json

import pytest
import swarm


@pytest.fixture
def sandbox(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    root.mkdir()
    out = tmp_path / "out"
    monkeypatch.setattr(swarm, "ROOT", root)
    monkeypatch.setattr(swarm, "OUT", out)
    return tmp_path


def write(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False))
    return path


def record(shard="a", ok=True, findings=None, metrics=None, **extra):
    return {"shard": shard, "kind": "probe", "ok": ok,
            "findings": findings if findings is not None else [],
            "metrics": metrics if metrics is not None else {}, **extra}


# ---------------------------------------------------------------- load_shards
def test_load_shards_skips_an_object_less_json_file_instead_of_raising(sandbox):
    art = sandbox / "artifacts"
    write(art / "shard-list.json", [1, 2])
    (art / "shard-null.json").write_text("null")
    (art / "shard-text.json").write_text('"text"')
    write(art / "shard-good.json", record("good"))
    skipped = []

    shards = swarm.load_shards(art, skipped)

    assert [s["shard"] for s in shards] == ["good"]
    assert {entry["file"] for entry in skipped} == {
        "shard-list.json", "shard-null.json", "shard-text.json"}
    assert all(entry["reason"].startswith("not a JSON object") for entry in skipped)


def test_load_shards_reports_unreadable_files_with_a_reason(sandbox):
    art = sandbox / "artifacts"
    art.mkdir(parents=True)
    (art / "shard-bad.json").write_text("{ 깨진 json")
    write(art / "shard-ok.json", record("ok"))
    skipped = []

    assert [s["shard"] for s in swarm.load_shards(art, skipped)] == ["ok"]
    assert skipped[0]["file"] == "shard-bad.json"
    assert skipped[0]["reason"].startswith("unreadable")


def test_load_shards_keeps_a_record_without_a_shard_key_unchanged(sandbox):
    art = sandbox / "artifacts"
    payload = {"kind": "probe", "findings": []}
    write(art / "shard-nameless.json", payload)

    shards = swarm.load_shards(art)

    assert shards == [payload]           # 레코드를 고치지 않는다
    assert "shard" not in shards[0]


def test_load_shards_dedupes_nameless_records_by_file_stem(sandbox):
    art = sandbox / "artifacts"
    write(art / "shard-nameless.json", {"kind": "probe"})
    write(art / "shard-alias.json", {"shard": "shard-nameless"})

    assert len(swarm.load_shards(art)) == 1


def test_load_shards_accepts_no_skipped_list(sandbox):
    art = sandbox / "artifacts"
    write(art / "shard-list.json", [])
    write(art / "shard-good.json", record("good"))

    assert [s["shard"] for s in swarm.load_shards(art)] == ["good"]


def test_load_shards_does_not_report_the_same_file_twice_as_a_duplicate(sandbox):
    """OUT_DIR 와 ARTIFACTS_DIR 를 같은 폴더로 둔 실행 — 같은 파일을 두 번 읽을 뿐이다."""
    art = sandbox / "artifacts"
    write(art / "shard-a.json", record("a"))
    skipped = []

    shards = swarm.load_shards(art, skipped)

    assert [s["shard"] for s in shards] == ["a"]
    assert skipped == []


# ---------------------------------------------------------------- 방어적 접근자
@pytest.mark.parametrize("rec,expected", [
    ({"shard": "ui-desktop"}, "ui-desktop"),
    ({"shard": "  ui  "}, "ui"),
    ({"shard": ""}, "?"),
    ({"shard": 7}, "?"),
    ({}, "?"),
    ("not-a-record", "?"),
])
def test_record_name_never_raises(rec, expected):
    assert swarm.record_name(rec) == expected


def test_record_findings_keeps_only_objects():
    assert swarm.record_findings({"findings": ["boom", {"item": "x"}, None]}) == [{"item": "x"}]
    assert swarm.record_findings({"findings": "boom"}) == []
    assert swarm.record_findings("boom") == []


def test_record_metrics_falls_back_to_an_empty_dict():
    assert swarm.record_metrics({"metrics": {"up": 1}}) == {"up": 1}
    assert swarm.record_metrics({"metrics": "broken"}) == {}
    assert swarm.record_metrics({}) == {}


@pytest.mark.parametrize("finding,expected", [
    ({"severity": "error"}, "error"),
    ({"severity": "info"}, "info"),
    ({"severity": ""}, "warn"),
    ({"severity": None}, "warn"),
    ({}, "warn"),
    ("boom", "warn"),
])
def test_severity_of_defaults_to_warn(finding, expected):
    assert swarm.severity_of(finding) == expected


# ---------------------------------------------------------------- emit
def test_emit_survives_a_finding_without_a_severity(sandbox, capsys):
    rec = swarm.emit("s1", "probe", True, {"up": 1}, [{"item": "진짜 결함", "detail": "d"}])

    md = (swarm.OUT / "shard-s1.md").read_text()
    assert rec["findings"] == [{"item": "진짜 결함", "detail": "d"}]
    assert "[warn] 진짜 결함" in md
    assert json.loads((swarm.OUT / "shard-s1.json").read_text())["findings"][0]["item"] == "진짜 결함"


def test_emit_drops_non_object_findings(sandbox):
    rec = swarm.emit("s2", "probe", False, {}, ["boom", {"item": "x", "severity": "error"}])

    assert [f["item"] for f in rec["findings"]] == ["x"]
    assert rec["ok"] is False


# ---------------------------------------------------------------- aggregate
def test_aggregate_counts_a_record_without_a_name_without_crashing(sandbox, capsys):
    art = sandbox / "artifacts"
    write(art / "shard-nameless.json", {"ok": True, "findings": [], "metrics": {}})
    write(art / "shard-ok.json", record("ok", metrics={"up": "6/6"}))

    assert swarm.aggregate(art, publish=False) == 0

    summary = json.loads((swarm.OUT / "swarm-summary.json").read_text())
    assert summary["shards"] == 2 and summary["ok"] == 2
    assert [d["shard"] for d in summary["detail"]] == ["?", "ok"]
    assert "`?`" in (swarm.OUT / "swarm-report.md").read_text()


def test_aggregate_ignores_string_findings_and_counts_only_objects(sandbox):
    art = sandbox / "artifacts"
    write(art / "shard-a.json", record("a", findings=["boom", {"item": "진짜", "area": "ui",
                                                             "severity": "error"}]))
    write(art / "shard-b.json", record("b", findings=[{"item": "경고", "area": "ui"}]))

    assert swarm.aggregate(art, publish=False) == 0

    summary = json.loads((swarm.OUT / "swarm-summary.json").read_text())
    assert summary["errors"] == 1 and summary["warnings"] == 1
    assert summary["detail"][0]["findings"] == [{"item": "진짜", "area": "ui",
                                                 "severity": "error"}]


def test_aggregate_lists_skipped_artifacts_in_the_report_and_summary(sandbox):
    art = sandbox / "artifacts"
    write(art / "shard-list.json", ["not", "a", "record"])
    write(art / "shard-a.json", record("a"))

    assert swarm.aggregate(art, publish=False) == 0

    md = (swarm.OUT / "swarm-report.md").read_text()
    summary = json.loads((swarm.OUT / "swarm-summary.json").read_text())
    assert "건너뛴 아티팩트 1장" in md and "shard-list.json" in md
    assert summary["skipped_artifacts"][0]["file"] == "shard-list.json"


def test_aggregate_failure_document_has_one_table_and_per_shard_evidence(sandbox):
    art = sandbox / "artifacts"
    write(art / "shard-timeout.json", record("timeout-shard", ok=False,
                                             note="Timeout 30000ms exceeded waiting for load"))
    write(art / "shard-net.json", record("net-shard", ok=False, note="net::ERR_CONNECTION_RESET"))
    write(art / "shard-ok.json", record("ok"))

    assert swarm.aggregate(art, publish=False) == 0

    doc = (sandbox / "repo" / "docs" / "swarm-intel" / "failures" / "latest.md").read_text()
    assert doc.count("# 스웜 실패 원인 분류") == 1
    assert doc.count("| 원인 | 샤드 수 | 샤드 |") == 1
    assert "| 타임아웃 | 1 | `timeout-shard` |" in doc
    assert "| 네트워크 | 1 | `net-shard` |" in doc
    assert "| 샤드 | 원인 | 근거 |" in doc


# ---------------------------------------------------------------- 실패 분류
@pytest.mark.parametrize("rec,cause", [
    ({"note": "Timeout 30000ms exceeded"}, "timeout"),
    ({"note": "waiting for selector '#hkl-dock'"}, "selector"),
    ({"note": "net::ERR_NAME_NOT_RESOLVED"}, "network"),
    ({"note": ""}, "other"),
    ({}, "other"),
    ("not-a-record", "other"),
])
def test_classify_failure_covers_every_cause(rec, cause):
    assert swarm.classify_failure(rec) == cause


def test_summarize_failures_always_returns_the_four_causes():
    summary = swarm.summarize_failures([
        {"shard": "a", "ok": False, "note": "Timeout"},
        {"shard": "b", "ok": True},
        "broken",
    ])

    assert set(summary) == {"timeout", "network", "selector", "other"}
    assert summary["timeout"] == ["a"]
    assert summary["other"] == []


# ---------------------------------------------------------------- 개선 큐
def test_build_ops_tolerates_findings_without_item_or_detail():
    ops = swarm.build_ops([{"findings": [{"area": "ui", "severity": "error"}]}])

    assert ops["actions"][0]["kind"] == "ui_polish"
    assert "결함 1건" in ops["actions"][0]["title"]
