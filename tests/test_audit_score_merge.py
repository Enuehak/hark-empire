"""agent_audit.score_of / merge_deductions: the vote-parsing and deduction-merging steps of run_audit, tested directly."""
import agent_audit
import pytest
from agent_audit import merge_deductions, score_of


@pytest.mark.parametrize("obj,expected", [
    ({"score": 80}, 80),
    ({"score": 0}, 0),
    ({"score": 100}, 100),
    ({"score": 79.9}, 79),
    ({"score": "65"}, 65),
    ({"score": 50, "deductions": [], "strengths": []}, 50),
    ({"score": 50, "deductions": [{"item": "x"}], "strengths": ["a"]}, 50),
])
def test_score_of_accepts_in_range_scores(obj, expected):
    assert score_of(obj) == expected


@pytest.mark.parametrize("obj", [
    None, {}, [], "80", 80,
    {"score": True}, {"score": False},
    {"score": -1}, {"score": 100.5}, {"score": 1000},
    {"score": None}, {"score": "high"}, {"score": float("nan")}, {"score": float("inf")},
    {"score": 10 ** 400},
    {"score": 70, "deductions": "bad"}, {"score": 70, "deductions": ["bad"]},
    {"score": 70, "deductions": None}, {"score": 70, "strengths": "bad"},
])
def test_score_of_rejects_malformed_answers(obj):
    assert score_of(obj) is None


def verdict(family, *items):
    return {"family": family, "deductions": [dict(item=i, why="w-" + i, fix="") for i in items]}  # noqa: C408


def test_one_family_counts_one_vote_per_item_even_if_it_repeats():
    out = merge_deductions([verdict("a", "Latency", "latency", "LATENCY!")])
    assert len(out) == 1 and out[0]["votes"] == 1 and out[0]["families"] == ["a"]


def test_votes_rank_items_and_ties_sort_by_name():
    out = merge_deductions([verdict("a", "zeta", "beta"), verdict("b", "beta", "alpha"), verdict("c", "beta")])
    assert [d["item"] for d in out] == ["beta", "alpha", "zeta"]
    assert [d["votes"] for d in out] == [3, 1, 1]


def test_a_later_family_fills_in_a_missing_fix():
    first = verdict("a", "slow")
    second = {"family": "b", "deductions": [{"item": "slow", "why": "x", "fix": "add cache"}]}
    out = merge_deductions([first, second])
    assert out[0]["fix"] == "add cache" and out[0]["votes"] == 2


def test_an_existing_fix_is_not_overwritten():
    first = {"family": "a", "deductions": [{"item": "slow", "why": "x", "fix": "first"}]}
    second = {"family": "b", "deductions": [{"item": "slow", "why": "y", "fix": "second"}]}
    assert merge_deductions([first, second])[0]["fix"] == "first"


def test_items_with_no_letters_or_digits_are_dropped():
    assert merge_deductions([verdict("a", "", "   ", "!!!", "___")]) == []


def test_limit_caps_the_list_and_defaults_to_eight():
    items = [f"item{i:02d}" for i in range(12)]
    assert len(merge_deductions([verdict("a", *items)])) == 8
    assert len(merge_deductions([verdict("a", *items)], limit=3)) == 3
    assert merge_deductions([verdict("a", *items)], limit=0) == []


def test_empty_input_gives_an_empty_list():
    assert merge_deductions([]) == []
    assert merge_deductions([{"family": "a", "deductions": []}]) == []


def test_keys_are_cut_at_sixty_characters():
    long_a = "x" * 60 + "AAA"
    long_b = "x" * 60 + "BBB"
    out = merge_deductions([verdict("a", long_a), verdict("b", long_b)])
    assert len(out) == 1 and out[0]["votes"] == 2


def test_run_audit_still_uses_both_helpers(monkeypatch, tmp_path):
    import json
    answers = iter([{"score": 90, "deductions": [{"item": "slow", "why": "w", "fix": "f"}]},
                    {"score": 70, "deductions": [{"item": "Slow", "why": "w", "fix": "f"}]}])

    def ask(*a, **k):
        message = {"content": json.dumps(next(answers))}
        return {"ok": True, "body": json.dumps({"choices": [{"message": message, "finish_reason": "stop"}]})}

    monkeypatch.setattr(agent_audit, "panel", lambda: [("t", "m1", "f1"), ("t", "m2", "f2")])
    monkeypatch.setattr(agent_audit, "ask", ask)
    monkeypatch.setattr(agent_audit, "OUT", tmp_path)
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    report = agent_audit.run_audit({}, {})
    assert report["median"] == 80 and report["panel_ok"] == 2
    assert report["deductions"][0]["votes"] == 2
