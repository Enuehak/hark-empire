import swarm


def test_summary_line_clean_record():
    rec = {"shard": "ui-home", "kind": "ui", "ok": True, "findings": []}
    assert swarm.shard_summary_line(rec) == "✅ ui-home (ui) 오류 0 / 경고 0"


def test_summary_line_counts_errors_and_warns():
    rec = {"shard": "secrets", "kind": "secrets", "ok": True,
           "findings": [{"severity": "error"}, {"severity": "warn"}, {"severity": "warn"}]}
    assert swarm.shard_summary_line(rec) == "⚠️ secrets (secrets) 오류 1 / 경고 2"


def test_summary_line_not_ok_record():
    rec = {"shard": "pytest", "kind": "pytest", "ok": False, "findings": []}
    assert swarm.shard_summary_line(rec) == "⛔ pytest (pytest) 오류 0 / 경고 0"


def test_summary_line_malformed_record_never_raises():
    assert swarm.shard_summary_line(None) == "⛔ ? (?) 오류 0 / 경고 0"
    assert swarm.shard_summary_line({"shard": "  ", "findings": "x"}) == "⛔ ? (?) 오류 0 / 경고 0"
