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
