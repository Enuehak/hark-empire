"""swarm 집계 경로 테스트 — emit/load_shards/build_ops/aggregate/plan_shards 경계 (네트워크·브라우저·gh 없음)."""
import json

import pytest

import swarm


@pytest.fixture
def sandbox(tmp_path, monkeypatch):
    """ROOT/OUT 을 임시 폴더로 돌려서 docs/·govern/ 쓰기가 저장소를 건드리지 않게 한다."""
    out = tmp_path / "out"
    out.mkdir()
    monkeypatch.setattr(swarm, "ROOT", tmp_path)
    monkeypatch.setattr(swarm, "OUT", out)
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    return tmp_path


def shard(name, kind="ui", ok=True, findings=None, metrics=None):
    return {"shard": name, "kind": kind, "ok": ok, "metrics": metrics or {}, "findings": findings or []}


def err(item, area="ui", detail="d", fix="f"):
    return {"severity": "error", "area": area, "item": item, "detail": detail, "fix": fix}


def warn(item, area="ui"):
    return {"severity": "warn", "area": area, "item": item, "detail": "d", "fix": ""}


# ───────────────────────── finding / emit ─────────────────────────
def test_finding_truncates_and_defaults_to_warn():
    f = swarm.finding("ui", "item", "x" * 1000, "y" * 1000)
    assert len(f["detail"]) == 600 and len(f["fix"]) == 400
    assert f["severity"] == "warn"


@pytest.mark.parametrize("ok, findings, head", [
    (True, [], "✅"),
    (True, [err("a")], "⚠️"),
    (False, [], "⛔"),
])
def test_emit_header_reflects_ok_and_errors(sandbox, ok, findings, head):
    rec = swarm.emit("s1", "ui", ok, {"load_ms": 5}, findings)
    assert rec["ok"] is ok
    md = (swarm.OUT / "shard-s1.md").read_text()
    assert md.startswith(f"### {head} `s1`")
    assert json.loads((swarm.OUT / "shard-s1.json").read_text())["shard"] == "s1"


def test_emit_counts_errors_and_warnings_and_appends_step_summary(sandbox, monkeypatch):
    step = sandbox / "step.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(step))
    swarm.emit("s2", "ui", True, {}, [err("a"), warn("b"), warn("c")], note="메모")
    md = (swarm.OUT / "shard-s2.md").read_text()
    assert "**발견 3건** (오류 1 / 경고 2)" in md
    assert "- 메모" in md
    assert step.read_text().count("s2") >= 1


# ───────────────────────── mask ─────────────────────────
def test_mask_length_boundary_and_whitespace():
    assert swarm.mask("12345678") == "…"
    assert swarm.mask("123456789") == "1234…(9자)"
    assert swarm.mask("  123456789  ") == "1234…(9자)"
    assert swarm.mask("") == "…"


# ───────────────────────── load_shards ─────────────────────────
def test_load_shards_dedupes_skips_bad_json_and_falls_back_to_stem(sandbox):
    art = sandbox / "art"
    (art / "a").mkdir(parents=True)
    (art / "b").mkdir()
    (art / "a" / "shard-x.json").write_text(json.dumps({"shard": "x", "v": 1}))
    (art / "b" / "shard-bad.json").write_text("not json")
    (art / "shard-nokey.json").write_text("{}")
    (swarm.OUT / "shard-x.json").write_text(json.dumps({"shard": "x", "v": 2}))
    (swarm.OUT / "shard-y.json").write_text(json.dumps({"shard": "y", "v": 3}))
    got = swarm.load_shards(art)
    assert [r.get("v") for r in got] == [1, None, 3]  # 같은 샤드는 첫 번째(artifacts)만, 깨진 JSON은 건너뜀


def test_load_shards_missing_artifacts_dir_reads_only_out(sandbox):
    (swarm.OUT / "shard-z.json").write_text(json.dumps({"shard": "z"}))
    assert [r["shard"] for r in swarm.load_shards(sandbox / "nope")] == ["z"]
    assert swarm.load_shards(sandbox / "nope") != []


# ───────────────────────── build_ops ─────────────────────────
def test_build_ops_empty_input():
    ops = swarm.build_ops([])
    assert ops["actions"] == [] and ops["shards"] == 0 and ops["findings"] == 0


def test_build_ops_merges_areas_into_one_kind_and_formats_title():
    ops = swarm.build_ops([
        shard("a", findings=[err("겹침 12px", "ui")]),
        shard("b", "contrast", findings=[err("대비 1.1:1", "a11y", fix="")]),
    ])
    assert [a["kind"] for a in ops["actions"]] == ["ui_polish"]
    action = ops["actions"][0]
    assert action["title"] == "[스웜] 겹침, 대비 — 결함 2건 정리"
    assert "- 겹침 12px: d → f" in action["prompt"]
    assert "- 대비 1.1:1: d\n" in action["prompt"] + "\n"  # fix 가 비면 화살표를 붙이지 않는다
    assert "→" not in action["prompt"].split("- 대비 1.1:1")[1]


def test_build_ops_ignores_warnings_and_secret_findings_and_maps_unknown_area():
    ops = swarm.build_ops([
        shard("w", findings=[warn("경고만")]),
        shard("s", "secrets", findings=[err("비밀값 의심 1건", "quality")]),
        shard("q", "pytest", findings=[err("테스트 실패", "quality")]),
        shard("u", findings=[{"severity": "error", "item": "영역없음", "detail": "d"}]),
        shard("none", findings=None),
    ])
    assert [a["kind"] for a in ops["actions"]] == ["gate_report"]
    assert {i["item"] for i in ops["actions"][0]["items"]} == {"테스트 실패", "영역없음"}
    assert ops["findings"] == 4  # 경고·비밀 포함 전체 발견 수


def test_build_ops_caps_items_at_eight_but_counts_all():
    ops = swarm.build_ops([shard("a", findings=[err(f"결함{i}") for i in range(10)])])
    action = ops["actions"][0]
    assert len(action["items"]) == 8
    assert "결함 10건" in action["title"]


def test_build_ops_action_kinds_are_within_schema():
    areas = ["ui", "a11y", "perf", "probe", "quality", "intel", "other"]
    ops = swarm.build_ops([shard(a, findings=[err(f"{a}-x", a)]) for a in areas])
    assert {a["kind"] for a in ops["actions"]} <= {"ui_polish", "fleet_deep_check", "stability_perf_audit", "gate_report"}
    assert {a["kind"] for a in ops["actions"]} == {"ui_polish", "fleet_deep_check", "stability_perf_audit", "gate_report"}


# ───────────────────────── aggregate ─────────────────────────
def test_aggregate_without_shards_returns_1(sandbox, capsys):
    assert swarm.aggregate(sandbox / "nope", publish=False) == 1
    assert "샤드 결과가 없습니다" in capsys.readouterr().out
    assert not (swarm.OUT / "swarm-summary.json").exists()


def write_shards(recs):
    for r in recs:
        (swarm.OUT / f"shard-{r['shard']}.json").write_text(json.dumps(r))


def test_aggregate_writes_summary_report_ops_and_intel(sandbox, monkeypatch):
    step = sandbox / "step.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(step))
    write_shards([
        shard("ui-a", "ui", True, [err("겹침")], {"zzz": 1, "up_of": "6/6", "status": 200}),
        shard("probe-a", "probe", False),
        shard("ui-b", "ui", True, [warn("느림")]),
    ])
    (swarm.OUT / "intel-ai.md").write_text("# ai 인텔\n- 저장소 A\n")
    assert swarm.aggregate(sandbox / "none", publish=False) == 0

    summary = json.loads((swarm.OUT / "swarm-summary.json").read_text())
    assert summary["shards"] == 3 and summary["ok"] == 2
    assert summary["failed_shards"] == ["probe-a"]
    assert summary["errors"] == 1 and summary["warnings"] == 1
    assert summary["kinds"] == {"ui": 2, "probe": 1}
    assert summary["ops_actions"] == ["ui_polish"]

    report = (swarm.OUT / "swarm-report.md").read_text()
    assert "**2/3**" in report
    assert "up_of=6/6" in report  # 핵심 측정은 허용 목록 중 먼저 나온 키
    assert "## 오류" in report and "## 경고" in report and "## 개선 큐로 보낸 항목" in report
    assert step.read_text() == report

    ops_files = list((sandbox / "govern" / "ops-requests").glob("*.json"))
    assert len(ops_files) == 1
    assert json.loads(ops_files[0].read_text())["actions"][0]["kind"] == "ui_polish"
    latest = sandbox / "docs" / "swarm-intel" / "latest.md"
    assert "# ai 인텔" in latest.read_text()
    assert len(list((sandbox / "docs" / "swarm-intel").glob("*.md"))) == 2  # 시각 스탬프본 + latest


def test_aggregate_clean_run_creates_no_docs_and_publish_is_a_noop(sandbox, capsys):
    write_shards([shard("ui-a", "ui", True), shard("ui-b", "ui", True)])
    assert swarm.aggregate(sandbox / "none", publish=True) == 0  # gh 호출 전에 끝난다
    assert "게시할 변경이 없습니다" in capsys.readouterr().out
    assert not (sandbox / "govern").exists() and not (sandbox / "docs").exists()
    assert "## 오류" not in (swarm.OUT / "swarm-report.md").read_text()


def test_aggregate_publish_false_prints_notice(sandbox, capsys):
    write_shards([shard("ui-a", "ui", True, [err("겹침")])])
    assert swarm.aggregate(sandbox / "none", publish=False) == 0
    assert "publish=false" in capsys.readouterr().out


# ───────────────────────── plan_shards ─────────────────────────
@pytest.fixture
def gho(tmp_path, monkeypatch):
    path = tmp_path / "gho"
    monkeypatch.setenv("GITHUB_OUTPUT", str(path))
    return path


def write_matrix(tmp_path, shards, wrap=True):
    p = tmp_path / "matrix.json"
    p.write_text(json.dumps({"shards": shards} if wrap else shards))
    return p


def test_plan_caps_at_twenty_shards(tmp_path, gho):
    matrix = write_matrix(tmp_path, [{"shard": f"ui-{i}", "kind": "ui"} for i in range(25)])
    assert swarm.plan_shards("", matrix) == 0
    assert "count=20" in gho.read_text()


def test_plan_accepts_bare_list_and_is_case_insensitive(tmp_path, gho):
    matrix = write_matrix(tmp_path, [{"shard": "UI-Mobile-Home", "kind": "ui"},
                                     {"shard": "probe-endpoints", "kind": "probe"}], wrap=False)
    assert swarm.plan_shards("ui-MOBILE", matrix) == 0
    assert "names=UI-Mobile-Home\n" in gho.read_text()


def test_plan_lane_can_match_kind_exactly_and_splits_on_commas_and_spaces(tmp_path, gho):
    matrix = write_matrix(tmp_path, [{"shard": "a11y-touch-targets", "kind": "touch"},
                                     {"shard": "probe-endpoints", "kind": "probe"},
                                     {"shard": "quality-ruff", "kind": "ruff"}])
    assert swarm.plan_shards("touch, ruff", matrix) == 0
    assert "names=a11y-touch-targets,quality-ruff\n" in gho.read_text()


def test_plan_no_match_unknown_kind_and_bad_json_return_1(tmp_path, gho):
    ok = write_matrix(tmp_path, [{"shard": "ui-a", "kind": "ui"}])
    assert swarm.plan_shards("nothing-matches", ok) == 1
    bad_kind = write_matrix(tmp_path, [{"shard": "x", "kind": "nope"}])
    assert swarm.plan_shards("", bad_kind) == 1
    broken = tmp_path / "broken.json"
    broken.write_text("{")
    assert swarm.plan_shards("", broken) == 1


def test_plan_appends_to_existing_github_output(tmp_path, gho):
    gho.write_text("keep=1\n")
    assert swarm.plan_shards("", write_matrix(tmp_path, [{"shard": "ui-a", "kind": "ui"}])) == 0
    text = gho.read_text()
    assert text.startswith("keep=1\n") and "count=1" in text
