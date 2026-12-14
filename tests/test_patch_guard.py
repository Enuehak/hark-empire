"""patch_guard — 경로·크기·비밀값 규칙 단위 테스트.

두 게이트(agent_code.gate_patch / agent_aggregate.validate_patch)가 같은 규칙을 쓰는지,
그리고 `scripts/../../x` 같은 경로가 allowlist 를 통과하지 못하는지를 고정한다.
"""
import patch_guard as pg
import pytest


# ---------------------------------------------------------------- normalize_repo_path
@pytest.mark.parametrize("raw,expected", [
    ("scripts/swarm.py", "scripts/swarm.py"),
    ("./scripts/swarm.py", "scripts/swarm.py"),
    ("scripts//swarm.py", "scripts/swarm.py"),
    ("scripts/./a/../swarm.py", None),          # 상위 이동은 정규화하지 않고 거부한다
    ("  tests/test_ops.py  ", "tests/test_ops.py"),
    ("scripts/a/b/c.py", "scripts/a/b/c.py"),
    ("tests/test_a.py", "tests/test_a.py"),
])
def test_normalize_accepts_plain_repo_paths(raw, expected):
    assert pg.normalize_repo_path(raw) == expected


@pytest.mark.parametrize("raw", [
    "", "   ", None, 42, [], b"scripts/x.py",
    "/etc/passwd", "C:\\Windows\\x.py", "C:/Windows/x.py",
    "scripts\\x.py",                    # 윈도 구분자는 POSIX 에서 traversal 을 숨긴다
    "../x.py", "scripts/../x.py", "scripts/../../x.py", "..",
    "scripts/x.py\x00", "scripts/\nx.py",
])
def test_normalize_rejects_anything_untrusted(raw):
    assert pg.normalize_repo_path(raw) is None


def test_normalize_strips_trailing_slash_and_repeated_separators():
    assert pg.normalize_repo_path("scripts/sub/") == "scripts/sub"
    assert pg.normalize_repo_path("scripts///sub///a.py") == "scripts/sub/a.py"


# ---------------------------------------------------------------- is_allowed
def test_is_allowed_uses_prefixes_and_exact_files():
    prefixes = ("scripts/", "tests/")
    assert pg.is_allowed("scripts/a.py", prefixes, ("README.md",)) is True
    assert pg.is_allowed("README.md", prefixes, ("README.md",)) is True
    assert pg.is_allowed("README.md.bak", prefixes, ("README.md",)) is False
    assert pg.is_allowed("docs/a.md", prefixes) is False


def test_is_allowed_accepts_a_bare_string_as_a_single_prefix():
    assert pg.is_allowed("scripts/a.py", "scripts/") is True


def test_is_allowed_rejects_empty_and_non_string_paths():
    assert pg.is_allowed("", ("scripts/",)) is False
    assert pg.is_allowed(None, ("scripts/",)) is False


# ---------------------------------------------------------------- resolve_within
def test_resolve_within_keeps_paths_inside_the_root(tmp_path):
    (tmp_path / "scripts").mkdir()
    assert pg.resolve_within(tmp_path, "scripts/a.py") == (tmp_path / "scripts/a.py").resolve()


def test_resolve_within_refuses_escape_and_absolute_paths(tmp_path):
    assert pg.resolve_within(tmp_path, "../outside.py") is None
    assert pg.resolve_within(tmp_path, "/etc/passwd") is None
    assert pg.resolve_within(tmp_path, "") is None


# ---------------------------------------------------------------- check_files
def test_check_files_normalizes_and_keeps_order():
    accepted, problems = pg.check_files(
        [{"path": "./scripts/b.py", "content": "b = 1\n"},
         {"path": "scripts/a.py", "content": "a = 1\n"}],
        prefixes=("scripts/",))
    assert [f["path"] for f in accepted] == ["scripts/b.py", "scripts/a.py"]
    assert problems == []


def test_check_files_reports_each_kind_of_problem():
    accepted, problems = pg.check_files(
        [
            "not-an-object",
            {"path": "scripts/../../etc/x", "content": "x = 1\n"},
            {"path": "docs/readme.md", "content": "x\n"},
            {"path": "scripts/empty.py", "content": "   \n"},
            {"path": "scripts/dup.py", "content": "x = 1\n"},
            {"path": "scripts/dup.py", "content": "y = 1\n"},
            {"path": "scripts/big.py", "content": "x" * 80_001},
            {"path": "scripts/secret.py", "content": "password = \"supersecretvalue123\"\n"},
        ],
        prefixes=("scripts/",), secret_patterns=(r"(?i)\b(password)\s*=\s*\"[^\"]{12,}\"",))
    assert [f["path"] for f in accepted] == ["scripts/dup.py"]   # 첫 번째 것만 통과
    joined = " | ".join(problems)
    assert "not an object" in joined
    assert "unusable path" in joined
    assert "outside the writable area" in joined
    assert "empty content" in joined
    assert "duplicated" in joined
    assert "over the 80KB limit" in joined
    assert "looks like it contains a secret" in joined


def test_check_files_caps_the_whole_patch_not_just_one_file():
    big = "x" * 60_000
    accepted, problems = pg.check_files(
        [{"path": f"scripts/f{i}.py", "content": big} for i in range(4)],
        prefixes=("scripts/",))
    assert len(accepted) == 3
    assert any("over the 200KB cap" in problem for problem in problems)


def test_check_files_rejects_a_non_list_payload():
    assert pg.check_files({"path": "scripts/a.py"}, prefixes=("scripts/",)) == (
        [], ["patch files are not a list"])
    assert pg.check_files(None, prefixes=("scripts/",))[0] == []


def test_check_files_empty_list_is_not_an_error():
    assert pg.check_files([], prefixes=("scripts/",)) == ([], [])


# ---------------------------------------------------------------- agent_code 게이트 공유
import agent_code


def test_gate_patch_normalizes_a_leading_dot_slash():
    gate = agent_code.gate_patch({"files": [{"path": "./tests/test_x.py",
                                             "content": "def test_x():\n    pass\n"}]})

    assert gate["ok"] is True
    assert [f["path"] for f in gate["files"]] == ["tests/test_x.py"]


def test_gate_patch_rejects_a_traversal_path_that_starts_with_an_allowed_prefix():
    gate = agent_code.gate_patch({"files": [{"path": "scripts/../../escape.py",
                                             "content": "x = 1\n"}]})

    assert gate["ok"] is False
    assert any("unusable path" in problem for problem in gate["problems"])
    assert gate["files"] == []


def test_gate_patch_rejects_workflow_and_outside_paths():
    workflow = agent_code.gate_patch({"files": [{"path": ".github/workflows/x.yml",
                                                 "content": "on: push\n"}]})
    outside = agent_code.gate_patch({"files": [{"path": "secrets.txt", "content": "x\n"}]})

    assert workflow["ok"] is False and "off limits" in " ".join(workflow["problems"])
    assert outside["ok"] is False and "outside" in " ".join(outside["problems"])


def test_gate_patch_still_lets_readme_through():
    gate = agent_code.gate_patch({"files": [{"path": "README.md", "content": "# 제목\n"}]})

    assert gate["ok"] is True
