"""Boundary tests for agent_code.gate_patch(): file count, per-file size, total size, paths, secrets.

No network, no model calls, no writes outside pytest's tmp dir. Secret-looking strings are
assembled at run time so this file itself never contains a literal that the secret scan matches.
"""
import importlib
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
FILE_LIMIT = 80_000
TOTAL_LIMIT = 200_000


@pytest.fixture(scope="module")
def gate(tmp_path_factory):
    """Import agent_code with OUT_DIR in a temp dir (the module creates it at import time)."""
    patcher = pytest.MonkeyPatch()
    patcher.setenv("OUT_DIR", str(tmp_path_factory.mktemp("agent_out")))
    patcher.syspath_prepend(str(SCRIPTS))
    sys.modules.pop("agent_code", None)
    module = importlib.import_module("agent_code")
    yield module.gate_patch
    sys.modules.pop("agent_code", None)
    patcher.undo()


def entry(path="scripts/a.py", size=10, fill="a"):
    return {"path": path, "content": fill * size}


def problems_of(result):
    return " | ".join(result["problems"])


# ---------------------------------------------------------------- shape of the candidate

@pytest.mark.parametrize("candidate", [None, [], "files", 5, {}, {"files": None}, {"files": []},
                                       {"files": "x"}, {"files": {"path": "a"}}])
def test_missing_or_malformed_file_list_is_refused(gate, candidate):
    assert gate(candidate) == {"ok": False, "problems": ["model returned no files"], "files": []}


def test_valid_single_file_is_accepted_unchanged(gate):
    content = "  x = 1\n\n"  # leading/trailing whitespace is kept, only emptiness is checked
    result = gate({"files": [{"path": "scripts/a.py", "content": content}]})
    assert result == {"ok": True, "problems": [], "files": [{"path": "scripts/a.py", "content": content}]}


def test_accepted_entries_carry_only_path_and_content(gate):
    item = {"path": "tests/t.py", "content": "pass", "note": "extra"}
    assert gate({"files": [item]})["files"] == [{"path": "tests/t.py", "content": "pass"}]


@pytest.mark.parametrize("junk", [None, "scripts/a.py", 5, ["scripts/a.py"]])
def test_non_object_entry_is_a_problem_but_others_survive(gate, junk):
    result = gate({"files": [junk, entry("scripts/ok.py")]})
    assert result["ok"] is False
    assert result["problems"] == ["file entry is not an object"]
    assert result["files"] == []  # one bad entry rejects the whole patch


# ---------------------------------------------------------------- 10-file boundary

def test_ten_files_are_accepted(gate):
    result = gate({"files": [entry(f"tests/t{i}.py") for i in range(10)]})
    assert result["ok"] is True
    assert [f["path"] for f in result["files"]] == [f"tests/t{i}.py" for i in range(10)]


def test_eleventh_file_rejects_the_patch_instead_of_vanishing(gate):
    """An oversized patch is refused whole; silently dropping entry 11 would ship half a change."""
    result = gate({"files": [entry(f"tests/t{i}.py") for i in range(11)]})
    assert result == {"ok": False, "problems": ["patch exceeds the 10 file limit"], "files": []}


def test_entries_after_the_tenth_are_still_inspected(gate):
    files = [entry(f"tests/t{i}.py") for i in range(10)]
    files += [{"path": "/etc/passwd", "content": ""}, None, entry(".github/workflows/x.yml")]
    result = gate({"files": files})
    assert result["ok"] is False and result["files"] == []
    assert "off limits" in problems_of(result)


def test_invalid_entries_count_toward_the_ten_file_limit(gate):
    files = [{"path": "../x", "content": "a"}] * 3 + [entry(f"tests/t{i}.py") for i in range(8)]
    result = gate({"files": files})
    assert result == {"ok": False, "problems": ["patch exceeds the 10 file limit"], "files": []}
    within = gate({"files": files[:10]})
    assert len(within["problems"]) == 3 and within["files"] == []


# ---------------------------------------------------------------- per-file size (80,000 bytes)

def test_file_of_exactly_the_limit_is_accepted(gate):
    result = gate({"files": [entry(size=FILE_LIMIT)]})
    assert result["ok"] is True and len(result["files"][0]["content"]) == FILE_LIMIT


def test_file_one_byte_over_the_limit_is_refused_with_its_size(gate):
    result = gate({"files": [entry(size=FILE_LIMIT + 1)]})
    assert result["ok"] is False
    assert "scripts/a.py: 80001 bytes, over the 80KB limit" in result["problems"]
    assert result["files"] == []


def test_limit_counts_utf8_bytes_not_characters(gate):
    three_bytes = "한"
    assert len(three_bytes.encode()) == 3
    fits = gate({"files": [{"path": "docs/a.md", "content": three_bytes * 26_666}]})  # 79,998 bytes
    assert fits["ok"] is True
    over = gate({"files": [{"path": "docs/a.md", "content": three_bytes * 26_667}]})  # 80,001 bytes
    assert over["ok"] is False and "80001 bytes" in problems_of(over)


# ---------------------------------------------------------------- total size (200,000 bytes)

def test_total_of_exactly_the_cap_is_accepted(gate):
    files = [entry("tests/a.py", FILE_LIMIT), entry("tests/b.py", FILE_LIMIT), entry("tests/c.py", 40_000)]
    result = gate({"files": files})
    assert result["ok"] is True and len(result["files"]) == 3


def test_total_one_byte_over_the_cap_is_refused_and_stops_the_scan(gate):
    files = [entry("tests/a.py", FILE_LIMIT), entry("tests/b.py", FILE_LIMIT),
             entry("tests/c.py", 40_001), entry("tests/d.py", 5)]
    result = gate({"files": files})
    assert result["ok"] is False
    assert "patch is 200001 bytes, over the 200KB cap" in result["problems"]
    assert result["files"] == []  # nothing from an oversized patch is applied


def test_ten_files_of_twenty_thousand_bytes_fit_exactly(gate):
    result = gate({"files": [entry(f"tests/t{i}.py", 20_000) for i in range(10)]})
    assert result["ok"] is True


def test_file_refused_for_size_does_not_count_toward_the_total(gate):
    files = [entry("tests/big.py", FILE_LIMIT + 1), entry("tests/a.py", FILE_LIMIT),
             entry("tests/b.py", FILE_LIMIT), entry("tests/c.py", 40_000)]
    result = gate({"files": files})
    assert result["ok"] is False
    assert [p for p in result["problems"] if "cap" in p] == []
    assert result["files"] == []


def test_file_refused_for_a_secret_still_counts_toward_the_total(gate):
    secret = "sk-" + "a" * 20
    files = [{"path": "tests/s.py", "content": secret + "b" * (FILE_LIMIT - len(secret))},
             entry("tests/a.py", FILE_LIMIT), entry("tests/b.py", 40_001)]
    result = gate({"files": files})
    assert any("200KB cap" in p for p in result["problems"])
    assert result["files"] == []


# ---------------------------------------------------------------- secrets

def _secret_cases():
    return {
        "github classic token": "ghp_" + "A" * 20,
        "github fine-grained": "github_pat_" + "A" * 20,
        "sk key": "sk-" + "a" * 20,
        "aws key id": "AK" + "IA" + "A" * 16,
        "private key header": "-----BEGIN RSA " + "PRIVATE KEY-----",
        "mcp header": "x-mcp" + "-token",
        "mcp env": "EXT_MCP" + "_TOKEN = abc",
        "password literal": "pass" + "word" + ' = "' + "1" * 8 + '"',
    }


@pytest.mark.parametrize("name", list(_secret_cases()))
def test_secret_looking_content_is_refused(gate, name):
    content = "value = 1\n# " + _secret_cases()[name] + "\n"
    result = gate({"files": [{"path": "scripts/a.py", "content": content}]})
    assert result["ok"] is False
    assert "looks like it contains a secret" in problems_of(result)
    assert result["files"] == []


def test_secret_in_one_file_rejects_the_clean_file_too(gate):
    bad = {"path": "scripts/bad.py", "content": "t = '" + "ghp_" + "A" * 20 + "'"}
    result = gate({"files": [bad, entry("scripts/good.py")]})
    assert result["ok"] is False
    assert result["files"] == []


@pytest.mark.parametrize("content", [
    "ghp_" + "A" * 19,                       # one character short
    "github_pat_" + "A" * 19,
    "task-" + "a" * 30,                      # sk- must start a word
    "sk-" + "a" * 19,
    "AKIA" + "A" * 15,
    "AKIA" + "a" * 16,                       # lower case is not an AWS key id
    "pass" + "word" + ' = "' + "1" * 7 + '"',  # a 7-character value is below the pattern's minimum
    "pass" + "word" + " = os.environ",         # no quoted literal
])
def test_near_miss_secret_shapes_are_accepted(gate, content):
    assert gate({"files": [{"path": "scripts/a.py", "content": content}]})["ok"] is True


# ---------------------------------------------------------------- paths

@pytest.mark.parametrize("path", ["scripts/a.py", "tests/a.py", "docs/a.md", ".github/ci/check.sh", "README.md"])
def test_writable_locations_are_accepted(gate, path):
    result = gate({"files": [entry(path)]})
    assert result["ok"] is True and result["files"][0]["path"] == path


@pytest.mark.parametrize("path", ["src/a.py", "README.md.bak", "readme.md", "scripts", "tests", "docs",
                                  "scriptsx/a.py", "a.py", "Makefile", ".github/CODEOWNERS"])
def test_paths_outside_the_writable_area_are_refused(gate, path):
    result = gate({"files": [entry(path)]})
    assert result["ok"] is False
    assert f"{path}: outside the writable area" in result["problems"]


@pytest.mark.parametrize("path", [".github/workflows/ci.yml", ".github/workflows/new.yaml", ".git/config",
                                  ".git/hooks/pre-commit"])
def test_workflow_and_git_files_are_off_limits(gate, path):
    result = gate({"files": [entry(path)]})
    assert result["ok"] is False
    assert f"{path}: workflow/control files are off limits for the agent" in result["problems"]


@pytest.mark.parametrize("path", ["../x.py", "scripts/../../x.py", "scripts/../.github/workflows/x.yml",
                                  "/etc/passwd", "C:/x.py", "scripts\\a.py", "scripts/a\x00.py",
                                  "", "   ", "./", None, 5, ["scripts/a.py"]])
def test_unusable_paths_are_refused_before_any_allowlist(gate, path):
    result = gate({"files": [{"path": path, "content": "x"}]})
    assert result["ok"] is False
    assert "unusable path" in problems_of(result)
    assert result["files"] == []


@pytest.mark.parametrize("raw, clean", [("./scripts/a.py", "scripts/a.py"), ("scripts//a.py", "scripts/a.py"),
                                        ("  tests/a.py  ", "tests/a.py"), ("scripts/./b/../a.py", None)])
def test_paths_are_normalised_before_they_are_checked(gate, raw, clean):
    result = gate({"files": [{"path": raw, "content": "x"}]})
    if clean is None:  # a parent reference stays refused even when it would resolve inside
        assert result["ok"] is False
    else:
        assert result["ok"] is True and result["files"][0]["path"] == clean


def test_long_bad_path_is_truncated_in_the_message(gate):
    result = gate({"files": [{"path": "/" + "a" * 300, "content": "x"}]})
    assert len(result["problems"][0]) < 100


# ---------------------------------------------------------------- content

@pytest.mark.parametrize("content", ["", "   ", "\n\n\t", None, 5, b"x", ["x"]])
def test_empty_or_non_string_content_is_refused(gate, content):
    result = gate({"files": [{"path": "scripts/a.py", "content": content}]})
    assert result["ok"] is False
    assert "scripts/a.py: empty content" in result["problems"]


def test_missing_content_key_is_empty_content(gate):
    result = gate({"files": [{"path": "scripts/a.py"}]})
    assert "scripts/a.py: empty content" in result["problems"]


def test_workflow_rule_applies_even_to_empty_content(gate):
    result = gate({"files": [{"path": ".github/workflows/x.yml", "content": ""}]})
    assert result["ok"] is False and "off limits" in problems_of(result)


def test_ok_is_true_only_when_there_are_no_problems(gate):
    result = gate({"files": [entry("scripts/a.py"), entry("src/b.py")]})
    assert result["ok"] is False and result["files"] == []
    assert result["problems"] == ["src/b.py: outside the writable area"]


# ---------------------------------------------------------------- constants the gate relies on

def test_gate_constants_match_the_documented_policy(gate):
    module = sys.modules["agent_code"]
    assert module.ALLOWED_PREFIX == ("scripts/", "tests/", ".github/ci/", "docs/")
    assert module.ALLOWED_FILES == ("README.md",)
    assert module.RUFF_FATAL == ("--select", "E9,F63,F7,F82")


def test_duplicate_path_in_one_patch_is_refused(gate):
    result = gate({"files": [entry(), entry()]})
    assert result["ok"] is False
    assert "duplicated in the same patch" in problems_of(result)


def test_duplicate_path_after_normalisation_is_refused(gate):
    result = gate({"files": [entry(), entry(path="scripts/./a.py")]})
    assert result["ok"] is False
    assert "duplicated in the same patch" in problems_of(result)
