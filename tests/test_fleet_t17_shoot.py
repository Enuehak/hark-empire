import pytest

import ui


def test_shoot_uses_base_and_paths(monkeypatch, tmp_path):
    """shoot이 base와 PATHS를 조합해 URL을 생성하는지 확인"""
    calls = []

    class FakePlaywright:
        class chromium:
            executable_path = "/usr/bin/chromium"

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    monkeypatch.setattr(ui, "sync_playwright", lambda: FakePlaywright())
    monkeypatch.setattr(ui, "PATHS", ["/a", "/b"])
    monkeypatch.setattr(ui, "SHOTS", tmp_path / "shots")
    monkeypatch.setattr(ui, "LH", tmp_path / "lh")
    monkeypatch.setattr(ui, "LIGHTHOUSE", "lighthouse")

    def fake_sh(cmd, timeout=120, env=None):
        calls.append(cmd)
        return 0, 1.0, ""

    monkeypatch.setattr(ui, "sh", fake_sh)
    monkeypatch.setattr(ui.pathlib.Path, "read_text", lambda self: '{"categories": {}}')

    ui.shoot("http://example.com", "t")

    assert any("http://example.com/a" == c[2] for c in calls)
    assert any("http://example.com/b" == c[2] for c in calls)


def test_shoot_handles_missing_report(monkeypatch, tmp_path):
    """리포트 파일이 없으면 lighthouse 점수는 빈 딕셔너리"""
    monkeypatch.setattr(ui, "sync_playwright", lambda: _FakePW())
    monkeypatch.setattr(ui, "PATHS", ["/a"])
    monkeypatch.setattr(ui, "SHOTS", tmp_path / "shots")
    monkeypatch.setattr(ui, "LH", tmp_path / "lh")
    monkeypatch.setattr(ui, "LIGHTHOUSE", "lighthouse")
    monkeypatch.setattr(ui, "sh", lambda cmd, timeout=120, env=None: (0, 1.0, ""))

    class _FakePW:
        class chromium:
            executable_path = "/usr/bin/chromium"

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    res = ui.shoot("http://example.com", "t")
    assert res[0]["lighthouse"] == {}


def test_shoot_rounds_scores(monkeypatch, tmp_path):
    """lighthouse 점수는 0~100 정수로 반올림된다"""
    monkeypatch.setattr(ui, "sync_playwright", lambda: _FakePW2())
    monkeypatch.setattr(ui, "PATHS", ["/a"])
    monkeypatch.setattr(ui, "SHOTS", tmp_path / "shots")
    monkeypatch.setattr(ui, "LH", tmp_path / "lh")
    monkeypatch.setattr(ui, "LIGHTHOUSE", "lighthouse")
    monkeypatch.setattr(ui, "sh", lambda cmd, timeout=120, env=None: (0, 1.0, ""))
    monkeypatch.setattr(
        ui.pathlib.Path,
        "read_text",
        lambda self: '{"categories": {"performance": {"score": 0.856}}}',
    )

    class _FakePW2:
        class chromium:
            executable_path = "/usr/bin/chromium"

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    res = ui.shoot("http://example.com", "t")
    assert res[0]["lighthouse"]["performance"] == 86
