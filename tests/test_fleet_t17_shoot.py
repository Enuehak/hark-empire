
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


class _FakePlaywright:
    class chromium:
        executable_path = "/usr/bin/chromium"

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def _configure_shoot(monkeypatch, tmp_path, paths, report_text, fake_sh):
    monkeypatch.setattr(ui, "sync_playwright", _FakePlaywright)
    monkeypatch.setattr(ui, "PATHS", paths)
    monkeypatch.setattr(ui, "SHOTS", tmp_path / "shots")
    monkeypatch.setattr(ui, "LH", tmp_path / "lh")
    monkeypatch.setattr(ui, "LIGHTHOUSE", "lighthouse")
    monkeypatch.setattr(ui, "sh", fake_sh)
    monkeypatch.setattr(ui.pathlib.Path, "read_text", lambda self: report_text)


def test_shoot_with_no_paths_returns_empty_without_running_tools(monkeypatch, tmp_path):
    calls = []
    _configure_shoot(
        monkeypatch,
        tmp_path,
        [],
        '{"categories": {}}',
        lambda *args, **kwargs: calls.append(args),
    )

    assert ui.shoot("https://example.test", "empty") == []
    assert calls == []


def test_shoot_normalizes_trailing_base_slashes_for_root_path(monkeypatch, tmp_path):
    commands = []

    def fake_sh(cmd, timeout=120, env=None):
        commands.append(cmd)
        return 0, 0.1, ""

    _configure_shoot(
        monkeypatch,
        tmp_path,
        ["/"],
        '{"categories": {"seo": {"score": 1.0}}}',
        fake_sh,
    )

    result = ui.shoot("https://example.test///", "root")

    assert result[0]["url"] == "https://example.test/"
    assert commands[0][2] == "https://example.test/"
    assert commands[1][1] == "https://example.test/"


def test_shoot_preserves_partial_report_when_tools_return_nonzero(monkeypatch, tmp_path):
    commands = []

    def fake_sh(cmd, timeout=120, env=None):
        commands.append(cmd)
        rc = 7 if len(commands) == 1 else 9
        return rc, 0.2, "tool failed"

    _configure_shoot(
        monkeypatch,
        tmp_path,
        ["/page"],
        '{"categories": {"accessibility": {"score": 0.5}}}',
        fake_sh,
    )

    result = ui.shoot("https://example.test", "partial")[0]

    assert result["screenshot_rc"] == 7
    assert result["lighthouse_rc"] == 9
    assert result["lighthouse"] == {"accessibility": 50}
    assert len(commands) == 2


def test_shoot_ignores_malformed_lighthouse_json(monkeypatch, tmp_path):
    _configure_shoot(
        monkeypatch,
        tmp_path,
        ["/page"],
        "{not valid JSON",
        lambda *args, **kwargs: (0, 0.1, ""),
    )

    result = ui.shoot("https://example.test", "malformed")[0]

    assert result["lighthouse"] == {}


def test_shoot_maps_missing_and_zero_category_scores_to_zero(monkeypatch, tmp_path):
    _configure_shoot(
        monkeypatch,
        tmp_path,
        ["/page"],
        '{"categories": {"performance": {}, "accessibility": {"score": 0}}}',
        lambda *args, **kwargs: (0, 0.1, ""),
    )

    result = ui.shoot("https://example.test", "zero-score")[0]

    assert result["lighthouse"] == {"performance": 0, "accessibility": 0}


def test_shoot_keeps_results_for_each_path_in_input_order(monkeypatch, tmp_path):
    def report_text(path):
        if "first" in path.name:
            return "{broken"
        return '{"categories": {"seo": {"score": 1.0}}}'

    monkeypatch.setattr(ui, "sync_playwright", _FakePlaywright)
    monkeypatch.setattr(ui, "PATHS", ["/first", "/second"])
    monkeypatch.setattr(ui, "SHOTS", tmp_path / "shots")
    monkeypatch.setattr(ui, "LH", tmp_path / "lh")
    monkeypatch.setattr(ui, "LIGHTHOUSE", "lighthouse")
    monkeypatch.setattr(ui, "sh", lambda *args, **kwargs: (0, 0.1, ""))
    monkeypatch.setattr(ui.pathlib.Path, "read_text", report_text)

    results = ui.shoot("https://example.test", "ordered")

    assert [result["url"] for result in results] == [
        "https://example.test/first",
        "https://example.test/second",
    ]
    assert [result["lighthouse"] for result in results] == [
        {},
        {"seo": 100},
    ]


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
