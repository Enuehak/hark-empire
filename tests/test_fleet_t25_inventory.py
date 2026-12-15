"""Offline boundary tests for agent_code.inventory(): formatting and caps, with repo_map() replaced."""
import importlib
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


@pytest.fixture(scope="module")
def agent_code(tmp_path_factory):
    """Import agent_code with OUT_DIR in a temp dir (the module creates it at import time)."""
    patcher = pytest.MonkeyPatch()
    patcher.setenv("OUT_DIR", str(tmp_path_factory.mktemp("out")))
    patcher.syspath_prepend(str(SCRIPTS))
    sys.modules.pop("agent_code", None)
    module = importlib.import_module("agent_code")
    yield module
    sys.modules.pop("agent_code", None)
    patcher.undo()


def use_map(agent_code, monkeypatch, modules, symbol_index=None):
    rm = {"modules": modules}
    if symbol_index is not None:
        rm["symbol_index"] = symbol_index
    monkeypatch.setattr(agent_code, "repo_map", lambda: rm)
    return agent_code.inventory()


def fn(name, a=1, b=2, methods=None):
    item = {"name": name, "kind": "function", "lines": [a, b]}
    if methods is not None:
        item["methods"] = methods
    return item


def test_empty_map_gives_an_empty_string(agent_code, monkeypatch):
    assert use_map(agent_code, monkeypatch, {}) == ""


def test_module_without_symbols_or_imports_is_one_row(agent_code, monkeypatch):
    assert use_map(agent_code, monkeypatch, {"a.py": {"lines": 3}}) == "- a.py (3L): "
    assert use_map(agent_code, monkeypatch, {"a.py": {"lines": 3, "symbols": None}}) == "- a.py (3L): "


def test_broken_module_shows_its_error_and_nothing_else(agent_code, monkeypatch):
    modules = {"bad.py": {"error": "SyntaxError: line 3", "lines": 9, "imports": ["os"], "symbols": [fn("f")]}}
    assert use_map(agent_code, monkeypatch, modules) == "- bad.py: SyntaxError: line 3"


def test_constants_use_the_at_form_and_functions_use_ranges(agent_code, monkeypatch):
    modules = {"a.py": {"lines": 40, "symbols": [{"name": "LIMIT", "kind": "const", "line": 7}, fn("run", 10, 25)]}}
    assert use_map(agent_code, monkeypatch, modules) == "- a.py (40L): LIMIT@7, run(10-25)"


def test_class_methods_are_listed_and_empty_method_lists_are_not(agent_code, monkeypatch):
    modules = {"a.py": {"lines": 9, "symbols": [fn("Box", 1, 8, ["open", "close"]), fn("Empty", 9, 9, []),
                                               fn("Plain", 10, 12)]}}
    assert use_map(agent_code, monkeypatch, modules) == "- a.py (9L): Box(1-8)[cls:open,close], Empty(9-9), Plain(10-12)"


def test_symbol_list_is_capped_at_twelve(agent_code, monkeypatch):
    modules = {"a.py": {"lines": 1, "symbols": [fn(f"f{i}", i, i) for i in range(20)]}}
    row = use_map(agent_code, monkeypatch, modules)
    assert row.count("(") == 12 + 1  # twelve ranges plus the "(1L)" size
    assert "f11(" in row and "f12(" not in row


def test_imports_get_their_own_row_and_are_capped_at_eight(agent_code, monkeypatch):
    modules = {"a.py": {"lines": 1, "symbols": [], "imports": [f"m{i}" for i in range(12)]}}
    rows = use_map(agent_code, monkeypatch, modules).split("\n")
    assert rows[1] == "    imports: m0, m1, m2, m3, m4, m5, m6, m7"


def test_empty_import_list_adds_no_row(agent_code, monkeypatch):
    out = use_map(agent_code, monkeypatch, {"a.py": {"lines": 1, "symbols": [], "imports": []}})
    assert "\n" not in out


def test_modules_keep_the_order_of_the_map(agent_code, monkeypatch):
    modules = {"z.py": {"lines": 1}, "a.py": {"lines": 2}, "m.py": {"error": "boom"}}
    assert use_map(agent_code, monkeypatch, modules).split("\n") == ["- z.py (1L): ", "- a.py (2L): ", "- m.py: boom"]


def test_shared_symbols_row_is_joined_and_capped_at_twelve(agent_code, monkeypatch):
    index = {f"s{i}": ["a.py", "b.py"] for i in range(15)}
    row = use_map(agent_code, monkeypatch, {}, index)
    assert row.startswith("- shared symbols (reuse, do not redefine): s0→a.py/b.py, s1→a.py/b.py")
    assert "s11→" in row and "s12→" not in row


def test_empty_symbol_index_adds_no_row(agent_code, monkeypatch):
    assert use_map(agent_code, monkeypatch, {"a.py": {"lines": 1}}, {}) == "- a.py (1L): "


def test_korean_names_are_kept_as_they_are(agent_code, monkeypatch):
    modules = {"문서.py": {"lines": 2, "symbols": [fn("처리", 1, 2)]}}
    assert use_map(agent_code, monkeypatch, modules) == "- 문서.py (2L): 처리(1-2)"


def test_missing_line_count_raises_key_error(agent_code, monkeypatch):
    with pytest.raises(KeyError):
        use_map(agent_code, monkeypatch, {"a.py": {"symbols": []}})


def test_result_is_a_string_without_a_trailing_newline(agent_code, monkeypatch):
    out = use_map(agent_code, monkeypatch, {"a.py": {"lines": 1, "imports": ["os"]}}, {"x": ["a.py"]})
    assert isinstance(out, str) and not out.endswith("\n")
