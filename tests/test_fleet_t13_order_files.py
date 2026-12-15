"""Offline boundary tests for agent_code.order_files()."""

from agent_code import order_files


def test_order_files_keeps_requested_file_order_then_remaining_files():
    all_files = [
        "README.md",
        "scripts/agent_code.py",
        "tests/test_agent_code.py",
        "scripts/common.py",
    ]

    assert order_files(
        ["scripts/agent_code.py", "tests/test_agent_code.py"], all_files
    ) == [
        "scripts/agent_code.py",
        "tests/test_agent_code.py",
        "README.md",
        "scripts/common.py",
    ]


def test_order_files_matches_basenames_and_preserves_all_matching_paths():
    all_files = [
        "scripts/agent_code.py",
        "tests/agent_code.py",
        "scripts/common.py",
    ]

    assert order_files(["agent_code.py"], all_files) == [
        "scripts/agent_code.py",
        "tests/agent_code.py",
        "scripts/common.py",
    ]


def test_order_files_ignores_missing_names_and_deduplicates_requested_matches():
    all_files = ["README.md", "scripts/agent_code.py", "tests/test_agent_code.py"]

    assert order_files(
        ["missing.py", "agent_code.py", "scripts/agent_code.py"], all_files
    ) == ["scripts/agent_code.py", "README.md", "tests/test_agent_code.py"]
