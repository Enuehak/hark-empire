import pytest
import agent_code


def test_repo_map_indexes_modules_and_duplicate_symbols(tmp_path, monkeypatch):
    """모듈·심볼·중복 심볼 인덱스가 올바르게 생성되는지 검증한다."""
    root = tmp_path / "repo"
    scripts = root / "scripts"
    tests = root / "tests"
    scripts.mkdir(parents=True)
    tests.mkdir()

    (scripts / "a.py").write_text(
        "import os\n"
        "def shared():\n"
        "    return os.getcwd()\n"
        "class Thing:\n"
        "    def method(self):\n"
        "        pass\n"
    )
    (tests / "b.py").write_text(
        "def shared():\n"
        "    return 1\n"
    )

    monkeypatch.setattr(agent_code, "ROOT", root)
    monkeypatch.setattr(agent_code, "OUT", root / "out")

    result = agent_code.repo_map()

    assert set(result["modules"]) == {"scripts/a.py", "tests/b.py"}
    assert result["modules"]["scripts/a.py"]["imports"] == ["os"]
    assert result["modules"]["scripts/a.py"]["symbols"][0]["name"] == "shared"
    assert result["modules"]["scripts/a.py"]["symbols"][1]["name"] == "Thing"
    assert result["modules"]["scripts/a.py"]["symbols"][1]["methods"] == ["method"]
    assert result["symbol_index"]["shared"] == ["scripts/a.py", "tests/b.py"]


def test_repo_map_reports_syntax_errors_without_aborting(tmp_path, monkeypatch):
    """문법 오류가 있는 모듈을 오류 정보로 기록하는지 검증한다."""
    root = tmp_path / "repo"
    scripts = root / "scripts"
    tests = root / "tests"
    scripts.mkdir(parents=True)
    tests.mkdir()

    broken = "def broken(:\n"
    (scripts / "broken.py").write_text(broken)
    (tests / "valid.py").write_text("def valid():\n    return True\n")

    monkeypatch.setattr(agent_code, "ROOT", root)
    monkeypatch.setattr(agent_code, "OUT", root / "out")

    result = agent_code.repo_map()

    assert result["modules"]["scripts/broken.py"] == {
        "error": "SyntaxError line 1",
        "bytes": len(broken),
    }
    assert result["modules"]["tests/valid.py"]["symbols"][0]["name"] == "valid"


def test_repo_map_writes_output_file(tmp_path, monkeypatch):
    """repo-map.json 파일과 반환 결과가 함께 생성되는지 검증한다."""
    root = tmp_path / "repo"
    out = root / "out"
    root.mkdir()
    out.mkdir()

    monkeypatch.setattr(agent_code, "ROOT", root)
    monkeypatch.setattr(agent_code, "OUT", out)

    result = agent_code.repo_map()
    output_path = out / "repo-map.json"

    assert output_path.exists()
    content = output_path.read_text()
    assert '"generated"' in content
    assert '"modules"' in content
    assert result["modules"] == {}
    assert result["symbol_index"] == {}
