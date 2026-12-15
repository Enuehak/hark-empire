"""Exercise the two patch entry points against disposable local checkouts."""
import agent_aggregate as aggregate
import agent_code as code
import patch_guard
import pytest


def entry(path, content):
    return {"path": path, "content": content}


@pytest.mark.parametrize("size, allowed", [(79999, True), (80000, True), (80001, False)])
def test_per_file_limit_uses_utf8_bytes(size, allowed):
    content = "한" + "x" * (size - 3)
    assert code.gate_patch({"files": [entry("docs/a", content)]})["ok"] is allowed


@pytest.mark.parametrize("size, allowed", [(199999, True), (200000, True), (200001, False)])
def test_total_limit(size, allowed):
    files = [entry("docs/a", "a" * 80000), entry("docs/b", "b" * 80000),
             entry("docs/c", "c" * (size - 160000))]
    assert code.gate_patch({"files": files})["ok"] is allowed


@pytest.mark.parametrize("count", [9, 10, 11])
def test_reject_instead_of_truncating(count):
    files = [entry(f"docs/{n}", "value") for n in range(count)]
    result = code.gate_patch({"files": files})
    assert result["ok"] == (count <= 10)
    assert result["files"] == (files if count <= 10 else [])


@pytest.mark.parametrize("path", ["docs/./a", "docs/a", "./docs/a"])
def test_duplicate_normalized_paths_reject_whole_patch(path):
    files = [entry("docs/a", "one"), entry(path, "two")]
    for gate in (code.gate_patch, aggregate.validate_patch):
        result = gate({"files": files})
        assert not result["ok"] and not result["files"]


@pytest.fixture
def checkout(tmp_path, monkeypatch):
    for module in (code, aggregate):
        monkeypatch.setattr(module, "ROOT", tmp_path)
    (tmp_path / "scripts").mkdir()
    target = tmp_path / "scripts/sample.py"
    target.write_bytes(b"local = 3\r\n")
    return target


def test_overwrite_and_alias_are_rejected_before_any_write(checkout, monkeypatch):
    alias = checkout.with_name("alias.py")
    alias.symlink_to(checkout)
    for module in (code, aggregate):
        monkeypatch.setattr(module, "run", lambda *a, **kw: pytest.fail("ran rejected patch"))
    for path in ("scripts/sample.py", "scripts/alias.py"):
        files = [entry("docs/new", "hello"), entry(path, "replacement = 1\n")]
        assert not code.apply_and_verify(files)["ok"]
        assert not aggregate.validate_patch({"files": files})["ok"]
    assert checkout.read_bytes() == b"local = 3\r\n"
    assert not (checkout.parents[1] / "docs").exists()


@pytest.mark.parametrize("rc", [1, 4, 5, 124])
@pytest.mark.parametrize("module", [code, aggregate])
def test_failed_suite_is_final_and_worktree_is_untouched(checkout, monkeypatch, rc, module):
    calls = []

    def run(cmd, *, cwd, **kwargs):
        assert cwd != checkout.parents[1]
        assert (cwd / "scripts/sample.py").read_text().endswith("added = 1\n")
        if "pytest" in cmd:
            calls.append(cwd)
            assert "--ignore=tests/test_e2e.py" in cmd
            return {"rc": rc, "out": "failed suite"}
        return {"rc": 0, "out": ""}

    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    monkeypatch.setattr(module, "run", run)
    files = [entry("scripts/sample.py", "local = 3\r\nadded = 1\n")]
    result = (code.apply_and_verify(files) if module is code
              else aggregate.validate_patch({"files": files}))
    assert not result["ok"]
    assert len(calls) == 1 and not calls[0].exists()
    assert checkout.read_bytes() == b"local = 3\r\n"


def test_partial_copy_error_cannot_damage_local_edits(checkout):
    result = code.apply_and_verify([entry("scripts/sample.py", "local = 3\r\nvalue = 2\n"),
                                    entry("scripts/sample.py/bad.py", "x = 1")])
    assert not result["ok"]
    assert checkout.read_bytes() == b"local = 3\r\n"


@pytest.mark.parametrize("summary", ["1 skipped", "1 passed, 1 xfailed", "1 xpassed"])
def test_skipped_cases_do_not_count_as_passing_evidence(checkout, monkeypatch, summary):
    def run(cmd, **kwargs):
        return {"rc": 0, "out": summary if "tests/test_demo.py" in cmd else ""}

    monkeypatch.setattr(code, "run", run)
    test = entry("tests/test_demo.py", "def test_demo():\n    assert bool(1)\n")
    result = code.apply_and_verify([test])
    assert not result["ok"]
    assert result["results"][-1]["name"] == "patch_tests"
    assert summary in result["results"][-1]["out"]


def test_append_cannot_shadow_an_existing_function(checkout):
    checkout.write_text("def value():\n    return 1\n")
    content = checkout.read_text() + "def value():\n    return 2\n"
    result = code.gate_patch({"files": [entry("scripts/sample.py", content)]})
    assert not result["ok"] and "duplicate definition" in result["problems"][0]


@pytest.mark.parametrize("stub", ["pass", "...", "'to be implemented'"])
def test_reject_empty_implementations(checkout, stub):
    files = [entry("scripts/pending.py", f"def pending():\n    {stub}\n")]
    result = code.apply_and_verify(files)
    assert not result["ok"] and "stub" in result["results"][0]["out"]


@pytest.mark.parametrize("removed, rejected", [(0, False), (2, False), (3, True), (10, True)])
def test_surgical_edit_threshold(checkout, removed, rejected):
    lines = [f"v{i} = {i}\n" for i in range(10)]
    checkout.write_text("".join(lines))
    patch = entry("scripts/sample.py", "".join(lines[removed:]) + "extra = 1\n")
    assert bool(patch_guard.edit_problems(checkout.parents[1], [patch])) == rejected
