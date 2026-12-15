"""emit() failure-path tests: a shard result must survive disk, path, encoding and stdout problems.

Offline only. Each test would have raised out of swarm.emit() before the guarded writes
and the _console() fallback were added.
"""
import io
import json
import sys

import swarm


def _out(tmp_path, monkeypatch, sub="out"):
    monkeypatch.setattr(swarm, "OUT", tmp_path / sub)
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    return tmp_path / sub


def test_emit_normal_path_still_writes_json_markdown_and_stdout(tmp_path, monkeypatch, capsys):
    out = _out(tmp_path, monkeypatch)
    rec = swarm.emit("demo", "probe", True, {"count": 2}, note="fine")

    assert json.loads((out / "shard-demo.json").read_text(encoding="utf-8")) == rec
    assert "- count: 2" in (out / "shard-demo.md").read_text(encoding="utf-8")
    shown = capsys.readouterr().out
    assert "`demo` (probe)" in shown and "- fine" in shown
    assert "[warn]" not in shown


def test_emit_returns_record_when_out_dir_cannot_be_created(tmp_path, monkeypatch, capsys):
    blocker = tmp_path / "blocker"
    blocker.write_text("i am a file, not a directory")
    monkeypatch.setattr(swarm, "OUT", blocker / "out")
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)

    rec = swarm.emit("demo", "probe", True, {"count": 1})

    assert rec["shard"] == "demo" and rec["metrics"] == {"count": 1}
    shown = capsys.readouterr().out
    assert "[warn] shard json not written" in shown
    assert "[warn] shard summary not written" in shown
    assert "`demo` (probe)" in shown


def test_emit_survives_a_shard_name_that_is_not_a_valid_filename(tmp_path, monkeypatch, capsys):
    out = _out(tmp_path, monkeypatch)

    rec = swarm.emit("a/b", "probe", True, {})

    assert rec["shard"] == "a/b"
    shown = capsys.readouterr().out
    assert "[warn] shard json not written" in shown
    assert not list(out.glob("shard-*.json"))


def test_emit_survives_metrics_that_json_cannot_serialize(tmp_path, monkeypatch, capsys):
    out = _out(tmp_path, monkeypatch)

    rec = swarm.emit("demo", "probe", True, {(1, 2): "tuple key"})

    assert rec["ok"] is True
    assert "[warn] shard json not written: TypeError" in capsys.readouterr().out
    assert not (out / "shard-demo.json").exists()
    assert (out / "shard-demo.md").exists()


def test_emit_keeps_json_when_step_summary_is_unwritable(tmp_path, monkeypatch, capsys):
    out = _out(tmp_path, monkeypatch)
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(tmp_path))  # a directory, open(..., "a") fails

    rec = swarm.emit("demo", "probe", True, {"count": 3})

    assert json.loads((out / "shard-demo.json").read_text(encoding="utf-8")) == rec
    assert "[warn] shard summary not written" in capsys.readouterr().out


def test_emit_survives_an_ascii_only_stdout(tmp_path, monkeypatch):
    _out(tmp_path, monkeypatch)
    raw = io.BytesIO()
    ascii_out = io.TextIOWrapper(raw, encoding="ascii", errors="strict", write_through=True)
    monkeypatch.setattr(sys, "stdout", ascii_out)

    rec = swarm.emit("demo", "probe", True, {"count": 1}, note="한글 메모")

    assert rec["shard"] == "demo"
    text = raw.getvalue().decode("ascii")
    assert "demo" in text and "- count: 1" in text


def test_emit_survives_a_broken_pipe_on_stdout(tmp_path, monkeypatch):
    _out(tmp_path, monkeypatch)

    class BrokenPipe:
        encoding = "utf-8"

        def write(self, _text):
            raise BrokenPipeError(32, "Broken pipe")

        def flush(self):
            raise BrokenPipeError(32, "Broken pipe")

    monkeypatch.setattr(sys, "stdout", BrokenPipe())

    rec = swarm.emit("demo", "probe", False, {})

    assert rec["ok"] is False
    assert (tmp_path / "out" / "shard-demo.json").exists()


def test_emit_survives_a_closed_stdout(tmp_path, monkeypatch):
    _out(tmp_path, monkeypatch)
    closed = io.StringIO()
    closed.close()
    monkeypatch.setattr(sys, "stdout", closed)

    rec = swarm.emit("demo", "probe", True, {})

    assert rec["shard"] == "demo"
    assert (tmp_path / "out" / "shard-demo.json").exists()


def test_console_replaces_characters_the_stream_cannot_encode(monkeypatch):
    raw = io.BytesIO()
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(raw, encoding="ascii", write_through=True))

    swarm._console("ok ✅ 한글")

    assert raw.getvalue().decode("ascii").strip() == "ok ? ??"


def test_console_prints_plain_text_unchanged(capsys):
    swarm._console("plain ✅")

    assert capsys.readouterr().out == "plain ✅\n"


def test_emit_json_and_markdown_files_are_utf8(tmp_path, monkeypatch):
    out = _out(tmp_path, monkeypatch)

    swarm.emit("demo", "probe", True, {"이름": "값"}, note="한글")

    assert "이름" in (out / "shard-demo.json").read_bytes().decode("utf-8")
    assert "한글" in (out / "shard-demo.md").read_bytes().decode("utf-8")
