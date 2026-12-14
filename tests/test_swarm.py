"""스웜 순수 로직 테스트 (네트워크·브라우저 없음)."""
import json

import swarm


def test_plan_returns_every_shard_by_default(tmp_path, monkeypatch):
    out = tmp_path / "gho"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    rc = swarm.plan_shards("", swarm.ROOT / ".github/ci/swarm-matrix.json")
    text = out.read_text()
    assert rc == 0
    matrix = json.loads(next(l.split("=", 1)[1] for l in text.splitlines() if l.startswith("matrix=")))
    assert len(matrix["include"]) == 20
    assert "count=20" in text
    # 무료 플랜 동시 잡 한도
    assert len(matrix["include"]) <= 20


def test_plan_filters_lanes_by_name_and_kind(tmp_path, monkeypatch):
    out = tmp_path / "gho"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    assert swarm.plan_shards("probe,ruff", swarm.ROOT / ".github/ci/swarm-matrix.json") == 0
    text = out.read_text()
    matrix = json.loads(next(l.split("=", 1)[1] for l in text.splitlines() if l.startswith("matrix=")))
    names = [s["shard"] for s in matrix["include"]]
    assert names == ["quality-ruff", "probe-endpoints"]
    assert "count=2" in text


def test_plan_returns_one_for_missing_matrix_file(tmp_path, monkeypatch):
    monkeypatch.setenv("GITHUB_OUTPUT", str(tmp_path / "gho"))
    assert swarm.plan_shards("", tmp_path / "missing.json") == 1


def test_build_ops_uses_only_executable_kinds():
    shards = [
        {"shard": "a11y-contrast", "kind": "contrast", "ok": True, "findings": [
            {"severity": "error", "area": "a11y", "item": "대비 1.1:1", "detail": "-", "fix": "-"}]},
        {"shard": "probe-endpoints", "kind": "probe", "ok": True, "findings": [
            {"severity": "error", "area": "probe", "item": "home 실패", "detail": "-", "fix": "-"}]},
        {"shard": "quality-secretscan", "kind": "secrets", "ok": True, "findings": [
            {"severity": "error", "area": "quality", "item": "비밀값 의심 1건", "detail": "-", "fix": "-"}]},
        {"shard": "a11y-touch", "kind": "touch", "ok": True, "findings": [
            {"severity": "warn", "area": "a11y", "item": "44px", "detail": "-", "fix": "-"}]},
    ]
    ops = swarm.build_ops(shards)
    kinds = sorted(a["kind"] for a in ops["actions"])
    assert kinds == ["fleet_deep_check", "ui_polish"]
    # 비밀값은 사람이 회전해야 하므로 자동 큐에 넣지 않는다
    assert all("비밀" not in a["title"] for a in ops["actions"])
    assert all(a["kind"] in ("ui_polish", "fleet_deep_check", "stability_perf_audit", "gate_report")
               for a in ops["actions"])


def test_secret_mask_keeps_the_value_short():
    value = "0123456789abcdefghijklmnopqrs"
    masked = swarm.mask(value)
    assert masked != value and value[:12] not in masked
    assert swarm.mask("short") == "…"


def _err(area, item="결함 x", detail="d", fix="f"):
    return {"severity": "error", "area": area, "item": item, "detail": detail, "fix": fix}


def test_load_shards_dedupes_and_skips_bad_json(tmp_path, monkeypatch):
    monkeypatch.setattr(swarm, "OUT", tmp_path / "none")
    (tmp_path / "shard-a.json").write_text(json.dumps({"shard": "a", "ok": True}))
    sub = tmp_path / "sub"; sub.mkdir()
    (sub / "shard-a2.json").write_text(json.dumps({"shard": "a", "ok": False}))
    (tmp_path / "shard-bad.json").write_text("{깨짐")
    (tmp_path / "shard-b.json").write_text(json.dumps({"shard": "b", "ok": True}))
    recs = swarm.load_shards(tmp_path)
    assert [r["shard"] for r in recs] == ["a", "b"]


def test_load_shards_missing_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(swarm, "OUT", tmp_path / "none")
    assert swarm.load_shards(tmp_path / "없음") == []


def test_build_ops_empty_and_warn_only():
    assert swarm.build_ops([])["actions"] == []
    warn = [{"shard": "s", "findings": [{"severity": "warn", "area": "ui", "item": "x", "detail": "d"}]}]
    ops = swarm.build_ops(warn)
    assert ops["actions"] == [] and ops["findings"] == 1 and ops["shards"] == 1


def test_build_ops_groups_by_area_and_caps_items():
    shards = [{"shard": "s", "findings": [_err("ui", f"겹침 {i}") for i in range(12)]
               + [_err("perf", "느림 1"), _err("모르는영역", "기타 1")]}]
    ops = swarm.build_ops(shards)
    by_kind = {a["kind"]: a for a in ops["actions"]}
    assert set(by_kind) == {"ui_polish", "stability_perf_audit", "gate_report"}
    assert len(by_kind["ui_polish"]["items"]) == 8
    assert "결함 12건" in by_kind["ui_polish"]["title"]


def test_plan_caps_at_twenty(tmp_path, monkeypatch):
    out = tmp_path / "gho"; monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    kind = next(iter(swarm.SHARD_RUNNERS))
    matrix = tmp_path / "m.json"
    matrix.write_text(json.dumps({"shards": [{"shard": f"s{i}", "kind": kind} for i in range(25)]}))
    assert swarm.plan_shards("", matrix) == 0
    assert "count=20" in out.read_text()


def test_plan_no_match_returns_one(tmp_path, monkeypatch):
    out = tmp_path / "gho"; monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    assert swarm.plan_shards("없는레인zzz", swarm.ROOT / ".github/ci/swarm-matrix.json") == 1
    assert "count=0" in out.read_text()


def test_plan_lane_case_insensitive(tmp_path, monkeypatch):
    out = tmp_path / "gho"; monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    assert swarm.plan_shards("RUFF", swarm.ROOT / ".github/ci/swarm-matrix.json") == 0
    assert "quality-ruff" in out.read_text()


def test_aggregate_no_shards_returns_one(tmp_path, monkeypatch):
    monkeypatch.setattr(swarm, "OUT", tmp_path / "none")
    assert swarm.aggregate(tmp_path / "없음", publish=False) == 1


def test_mask_boundaries():
    assert swarm.mask("") == "…"
    assert swarm.mask("12345678") == "…"
    long = "a" * 40
    assert long not in swarm.mask(long)


def test_plan_rejects_malformed_matrix_without_a_traceback(tmp_path, monkeypatch):
    out = tmp_path / "gho"; monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    matrix = tmp_path / "m.json"
    for body in ('{"shards": 5}', '{"shards": [{"kind": "ui"}]}',
                 '{"shards": [{"shard": "a"}]}', '{"nosuch": []}',
                 '[{"kind": "ui"}]', '[{"shard": "a"}]', 'null'):
        matrix.write_text(body)
        assert swarm.plan_shards("", matrix) == 1, body
    assert not out.exists()  # 실패한 계획은 matrix 를 하나도 내보내지 않는다


def test_plan_rejects_non_string_shard_name(tmp_path, monkeypatch):
    out = tmp_path / "gho"; monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    matrix = tmp_path / "m.json"
    matrix.write_text(json.dumps({"shards": [{"shard": 7, "kind": "ui"}]}))
    assert swarm.plan_shards("", matrix) == 1
    assert not out.exists()


def test_plan_accepts_a_valid_matrix_on_the_new_guard(tmp_path, monkeypatch):
    out = tmp_path / "gho"; monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    matrix = tmp_path / "m.json"
    matrix.write_text(json.dumps({"shards": [{"shard": "a", "kind": "ruff"}]}))
    assert swarm.plan_shards("", matrix) == 0
    assert "a" in out.read_text()


def test_finding_defaults():
    f = swarm.finding("ui", "항목", "상세")
    assert f == {"area": "ui", "item": "항목", "detail": "상세", "fix": "", "severity": "warn"}
