"""common.finish 경계 테스트 (T2) — 파일 출력은 tmp_path 안에서만."""
import json

import common


def _setup(tmp_path, monkeypatch, task="", worker="1", targets=()):
    monkeypatch.setattr(common, "OUT", tmp_path)
    monkeypatch.setattr(common, "TASK", task)
    monkeypatch.setattr(common, "WORKER", worker)
    monkeypatch.setattr(common, "TARGETS", list(targets))
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)


def _read(tmp_path):
    md = (tmp_path / "result.md").read_text(encoding="utf-8")
    data = json.loads((tmp_path / "result.json").read_text(encoding="utf-8"))
    return md, data


def test_finish_empty_lines_and_data(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    common.finish("ops", "빈 결과", [], {})
    md, data = _read(tmp_path)
    assert "**Task:** (none)" in md
    assert "**Targets:** (none)" in md
    assert data == {
        "department": "ops",
        "worker": "1",
        "task": "",
        "targets": [],
        "results": {},
    }


def test_finish_reflects_task_worker_and_targets(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch, task="점검", worker="3",
           targets=["a.example", "b.example"])
    common.finish("qa", "제목", ["- 한 줄"], {"ok": True})
    md, data = _read(tmp_path)
    assert md.startswith("# 제목 — worker 3\n")
    assert "**Task:** 점검" in md
    assert "**Targets:** a.example, b.example" in md
    assert data["worker"] == "3"
    assert data["targets"] == ["a.example", "b.example"]
    assert data["results"] == {"ok": True}


def test_finish_unicode_kept_unescaped_in_json(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    common.finish("qa", "한글", ["- 본문"], {"메모": "값"})
    raw = (tmp_path / "result.json").read_text(encoding="utf-8")
    assert "메모" in raw and "\\u" not in raw
    assert json.loads(raw)["results"] == {"메모": "값"}


def test_finish_non_serializable_data_falls_back_to_str(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    common.finish("qa", "t", [], {"path": tmp_path, "pair": (1, 2)})
    _, data = _read(tmp_path)
    assert data["results"]["path"] == str(tmp_path)
    assert data["results"]["pair"] == [1, 2]


def test_finish_accepts_generator_lines_and_none_data(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    common.finish("qa", "t", (f"- {i}" for i in range(3)), None)
    md, data = _read(tmp_path)
    assert "- 0\n- 1\n- 2" in md
    assert data["results"] is None


def test_finish_overwrites_previous_results(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    common.finish("qa", "첫째", ["- old"], {"n": 1})
    common.finish("qa", "둘째", ["- new"], {"n": 2})
    md, data = _read(tmp_path)
    assert "둘째" in md and "old" not in md
    assert data["results"] == {"n": 2}


def test_finish_appends_to_step_summary_when_set(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    summary = tmp_path / "summary.md"
    summary.write_text("기존\n", encoding="utf-8")
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    common.finish("qa", "요약", ["- 줄"], {})
    text = summary.read_text(encoding="utf-8")
    assert text.startswith("기존\n# 요약")
    assert "- 줄" in text


def test_finish_long_output_truncates_summary_and_stdout(
        tmp_path, monkeypatch, capsys):
    _setup(tmp_path, monkeypatch)
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    common.finish("qa", "긴 결과", ["x" * 70000], {})
    md, _ = _read(tmp_path)
    assert len(md) > 70000  # result.md 자체는 자르지 않는다
    assert len(summary.read_text(encoding="utf-8")) == 60000
    assert len(capsys.readouterr().out) == 4001  # 4000자 + 개행
