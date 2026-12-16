"""Offline model responses drive the actual draft, judge and retry loop."""
import json

import agent_aggregate as aggregate
import agent_code as code
import pytest


@pytest.mark.parametrize("bad", [
    None, [], 7, "", "not json", '{"a":1, "a":2}', '{"v":NaN}', '{"v":Infinity}',
    '[{"files":[]}]', '```json\n[{"a":1}]\n```', '{"a":1} {"b":2}', '{"a":', r'{"a":"\ud800"}',
])
def test_bad_or_ambiguous_answers_are_rejected(bad):
    assert code.json_of(bad) is None


@pytest.mark.parametrize("wrapper", ["{}", "설명 {} 끝", "```json\n{}\n```"])
def test_nested_answer_with_braces_in_content(wrapper):
    obj = {"files": [{"path": "docs/demo", "content": "{안녕}"}]}
    assert code.json_of(wrapper.format(json.dumps(obj))) == obj


@pytest.mark.parametrize("text,expected", [
    ('{"a": 1} }', {"a": 1}),  # a stray closing brace in trailing prose is not a second answer
    ('설명 {"a": 1} 참고 }', {"a": 1}),
    ('```json\n{"a": 1}\n``` 설명 }', {"a": 1}),
    ('{"a": "}"} trailing }', {"a": "}"}),
])
def test_trailing_prose_brace_does_not_discard_the_answer(text, expected):
    assert code.json_of(text) == expected


@pytest.mark.parametrize("text", [
    '{"a": 1} 설명 {',  # an unfinished second object is still ambiguous
    '{"a": {"x": 1, "x": 2}}',  # duplicate keys are rejected at any depth
    r'{"a": 1, "a": 2}',  # ... including keys that only collide after unescaping
    '{"v": 1e999}',  # a float that overflows to infinity is not a usable answer
])
def test_ambiguous_or_unusable_answers_stay_rejected(text):
    assert code.json_of(text) is None


def candidate(value):
    return {"summary": "update", "files": [{"path": "docs/demo.md", "content": value}]}


@pytest.fixture
def panel(tmp_path, monkeypatch):
    # These tests feed answers from one ordered list and check that each later author sees
    # the earlier rejections, which is the sequential mode. Parallel drafting (the default)
    # is covered in tests/test_parallel_drafts.py.
    monkeypatch.setattr(code, "DRAFT_WORKERS", 1)
    monkeypatch.setattr(code, "ROOT", tmp_path)
    monkeypatch.setattr(code, "OUT", tmp_path)
    monkeypatch.setattr(code, "UI_REPORT", "")
    monkeypatch.setattr(code, "TASK", "update demo")
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    monkeypatch.delenv("AI_TRY_GITHUB", raising=False)
    monkeypatch.setattr(code, "context", lambda: "snapshot")
    monkeypatch.setattr(code, "github_catalog", lambda token: [])
    monkeypatch.setattr(code, "static_analysis", lambda: {"findings": [], "todos": [], "checks": []})
    prompts = []

    def run(responses):
        answers = iter(responses)

        def ask(vendor, model, messages):
            prompts.append((vendor, model, messages[-1]["content"]))
            response = next(answers)
            if isinstance(response, Exception):
                raise response
            body = {"choices": [{"message": {"content": json.dumps(response)}}]}
            return {"ok": True, "body": json.dumps(body)}

        monkeypatch.setattr(code, "ask", ask)
        code.main()
        return prompts, json.loads((tmp_path / "code-report.json").read_text())

    return run


def test_malformed_answers_exhaust_budget_and_remove_stale_output(panel, tmp_path):
    stale = tmp_path / "patch.json"
    stale.write_text("stale")
    prompts, report = panel([TimeoutError(), None] * 3)
    assert not report["patch_ready"] and not stale.exists()
    assert len(prompts) == 6 and len(report["patch"]["attempts"]) == 3
    assert "Rejected" in prompts[1][2]


def test_rejected_checks_trigger_fresh_consensus_with_feedback(panel, tmp_path, monkeypatch):
    def verify(files):
        passed = files[0]["content"] == "fixed"
        return {"ok": passed, "files": ["docs/demo.md"], "results": [
            {"name": "pytest", "rc": 0 if passed else 1, "out": "expected fixed"}]}

    monkeypatch.setattr(code, "apply_and_verify", verify)
    prompts, report = panel([candidate("bad")] * 2 + [candidate("fixed")] * 2)
    assert report["patch_ready"]
    assert [attempt["verified"] for attempt in report["patch"]["attempts"]] == [False, True]
    assert all("expected fixed" in prompt for _, _, prompt in prompts[2:])
    verified = json.loads((tmp_path / "patch.json").read_text())
    assert verified["files"] == candidate("fixed")["files"]
    assert {m for _, m, _ in prompts} == {"openai", "openai-fast"}
    assert aggregate.approved_patch(report, verified)
    verified["files"][0]["content"] = "unreviewed"
    assert not aggregate.approved_patch(report, verified)


def test_repeated_author_cannot_supply_both_votes(monkeypatch):
    author = ("provider", "same", "family")
    calls = []
    monkeypatch.setattr(code, "panel_call", lambda *args: calls.append(args) or candidate("ok"))
    draft, errors = code.select_patch([author, author], [], "prompt", [], 0)
    assert len(calls) == 1
    assert draft is None and "independent" in errors[0]


def test_invalid_judge_never_promotes_first_draft_and_retries_rotate(panel, monkeypatch):
    monkeypatch.setattr(code, "github_catalog", lambda token: ["openai/a", "meta/b", "cohere/c"])
    monkeypatch.setattr(code, "apply_and_verify", lambda files: pytest.fail("no valid vote"))
    prompts, report = panel([candidate("a"), candidate("b"), {"choice": "maybe"}] * 3)
    assert not report["patch_ready"]
    assert [p[1] for p in prompts[:3]] == ["openai/a", "meta/b", "cohere/c"]
    assert prompts[3][1] == "meta/b" and "invalid vote" in prompts[3][2]


def test_judge_selects_only_exact_reviewed_files(panel, monkeypatch, tmp_path):
    monkeypatch.setattr(code, "github_catalog", lambda token: ["openai/a", "meta/b", "cohere/c"])
    monkeypatch.setattr(code, "apply_and_verify", lambda files: {
        "ok": True, "files": [entry["path"] for entry in files], "results": []})
    _, report = panel([candidate("a"), candidate("b"), {"choice": "B", **candidate("unseen")}])
    assert report["patch_ready"]
    assert json.loads((tmp_path / "patch.json").read_text())["files"] == candidate("b")["files"]


def test_exact_edit_must_be_unique(tmp_path, monkeypatch):
    monkeypatch.setattr(code, "ROOT", tmp_path)
    (tmp_path / "README.md").write_text("one two one\n")
    edit = {"path": "README.md", "find": "two", "replace": "three"}
    assert code.expand_edits({"files": [edit]})["files"][0]["content"] == "one three one\n"
    for bad in ("missing", "one", ""):
        with pytest.raises(ValueError):
            code.expand_edits({"files": [{**edit, "find": bad}]})


@pytest.mark.parametrize("test", ["def test_x():\n    assert True\n",
                                  "def helper():\n    assert bool(1)\n"])
def test_empty_tests_cannot_justify_script_changes(panel, monkeypatch, test):
    monkeypatch.setattr(code, "apply_and_verify", lambda files: pytest.fail("invalid tests"))
    weak = {"summary": "update", "files": [
        {"path": "scripts/tool.py", "content": "x = 1"},
        {"path": "tests/test_tool.py", "content": test}]}
    prompts, report = panel([weak] * 6)
    assert not report["patch_ready"]
    assert "meaningful test assertion" in prompts[1][2]


def test_unchanged_failure_is_rejected_without_spending_another_suite(panel, monkeypatch):
    verified = []

    def verify(files):
        verified.append(files[0]["content"])
        passed = verified[-1] == "fixed"
        return {"ok": passed, "files": ["docs/demo.md"], "results": [
            {"name": "unit_tests", "rc": 0 if passed else 1, "out": "expected 42"}]}

    monkeypatch.setattr(code, "apply_and_verify", verify)
    repeated = dict(candidate("bad"), summary="reworded")
    prompts, report = panel([candidate("bad")] * 2 + [repeated] * 2 + [candidate("fixed")] * 2)
    assert verified == ["bad", "fixed"]
    assert report["patch_ready"]
    assert "unchanged" in report["patch"]["attempts"][1]["gate"][0]
    assert all("expected 42" in prompt for _, _, prompt in prompts[-2:])


def test_timeout_can_recover_with_identical_files(panel, monkeypatch):
    results = iter([124, 0])

    def verify(files):
        rc = next(results)
        return {"ok": not rc, "files": [], "results": [
            {"name": "unit_tests", "rc": rc, "out": "deadline"}]}

    monkeypatch.setattr(code, "apply_and_verify", verify)
    _, report = panel([candidate("valid")] * 4)
    assert report["patch_ready"]


def test_nested_task_module_is_available_to_models(tmp_path, monkeypatch):
    module = tmp_path / "scripts/hark_tasks/background.py"
    module.parent.mkdir(parents=True)
    module.write_text("def run_background():\n    return 42\n")
    monkeypatch.setattr(code, "ROOT", tmp_path)
    monkeypatch.setattr(code, "OUT", tmp_path)
    monkeypatch.setattr(code, "TASK", "fix hark_tasks/background.py")
    monkeypatch.setenv("AI_CONTEXT_BUDGET", "invalid")
    assert "return 42" in code.context()
    assert "scripts/hark_tasks/background.py" in code.repo_map()["modules"]


def test_failed_check_feedback_survives_a_round_lost_to_malformed_drafts(panel, monkeypatch):
    def verify(files):
        passed = files[0]["content"] == "fixed"
        return {"ok": passed, "files": ["docs/demo.md"], "results": [
            {"name": "pytest", "rc": 0 if passed else 1, "out": "expected fixed"}]}

    monkeypatch.setattr(code, "apply_and_verify", verify)
    prompts, report = panel([candidate("bad")] * 2 + [None] * 2 + [candidate("fixed")] * 2)
    assert [attempt["verified"] for attempt in report["patch"]["attempts"]] == [False, False, True]
    assert report["patch_ready"]
    third_round = [prompt for _, _, prompt in prompts[4:]]
    assert len(third_round) == 2
    assert all("expected fixed" in prompt and "two valid independent drafts required" in prompt
               for prompt in third_round)


def test_unwritable_job_summary_keeps_the_report(panel, tmp_path, monkeypatch):
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(tmp_path / "missing-dir" / "summary.md"))
    _, report = panel([None] * 6)
    assert report["kind"] == "code-agent" and not report["patch_ready"]
    assert (tmp_path / "code-result.md").is_file()


@pytest.mark.parametrize("text", [
    '{"a":1e999}',          # overflow to inf must not pass as a usable answer
    b'{"a":1}',             # bytes are not a model text answer
    '{"a":1,}',             # trailing comma
    '{a:1}',                # unquoted key
])
def test_more_unusable_answers_are_rejected(text):
    assert code.json_of(text) is None


def test_braces_inside_strings_and_trailing_list_are_kept():
    assert code.json_of('{"a":"} {"}') == {"a": "} {"}
    assert code.json_of('{"a":1} [1,2]') == {"a": 1}


def test_deeply_nested_answer_is_kept():
    depth = 100
    text = '{"a":' + "[" * depth + "]" * depth + "}"
    obj = code.json_of(text)
    assert obj is not None and isinstance(obj["a"], list)


@pytest.mark.parametrize("text", [
    '형식 {key: value} 로 답합니다. {"a": 1}',  # a placeholder brace in the prose
    '{참고} {"a": 1}',
    '{{참고}} {"a": 1}',
    '설명 [참고] {메모} {"a": 1}',  # balanced brackets and a prose brace together
])
def test_prose_braces_before_the_answer_do_not_hide_it(text):
    assert code.json_of(text) == {"a": 1}


@pytest.mark.parametrize("text", [
    '{"a": 1} {참고}',
    '{"a": 1} 형식은 {key: value} 입니다',
    '```json\n{"a": 1}\n```\n{자리표시자} 설명',
])
def test_prose_braces_after_the_answer_do_not_discard_it(text):
    assert code.json_of(text) == {"a": 1}


@pytest.mark.parametrize("text", [
    '{"a": } {"b": 2}',  # a malformed object attempt is not prose to skip past
    '{"a": 1, "a": 2} {"b": 2}',  # neither is an ambiguous duplicate-key answer
    '{"a": 1} {}',  # a second, empty object is still a second answer
    '{"a": 1} { }',
    '[{참고}, {"a": 1}]',  # prose braces do not unwrap an array answer
    '설명 [{참고}, {"a": 1}]',  # ... even when the array sits inside prose
    '{참고} [{"a": 1}]',
])
def test_object_attempts_stay_ambiguous_or_wrapped(text):
    assert code.json_of(text) is None


@pytest.mark.parametrize("text", [
    '설명 ] [{"a": 1}]',  # a stray "]" must not cancel the "[" wrapping the object
    '][{"a": 1}]',
    '설명 ] [참고 [{"a": 1}]',  # nor may it cancel a later, still-unclosed "["
])
def test_stray_closing_bracket_does_not_unwrap_an_array_answer(text):
    assert code.json_of(text) is None


@pytest.mark.parametrize("text", [
    '설명 ] {"a": 1}',  # a stray closing bracket alone is just prose
    '설명 ][참고] {"a": 1}',  # and a balanced aside after it stays prose
])
def test_stray_closing_bracket_alone_does_not_hide_the_answer(text):
    assert code.json_of(text) == {"a": 1}


@pytest.mark.parametrize("text", [
    '설명 "[참고" {"a": 1}',  # a quoted "[" is prose, not an array wrapping the answer
    '설명 "[" {"a": 1}',
    r'설명 "[\" ]" {"a": 1}',  # an escaped quote does not end the quoted aside early
    '"{"a": 1}"',  # a quoted answer itself still counts (its quote closes after it)
])
def test_quoted_brackets_before_the_answer_do_not_hide_it(text):
    assert code.json_of(text) == {"a": 1}


@pytest.mark.parametrize("text", [
    '설명 [ " ] " {"a": 1}]',  # a quoted "]" must not unwrap an array answer
    '설명 "[ ]" [{"a": 1}]',  # nor does a quoted pair cancel the real "["
    '설명 "인용 [ {"a": 1}',  # an unterminated quote proves nothing; "[" still wraps
])
def test_quoted_brackets_do_not_unwrap_an_array_answer(text):
    assert code.json_of(text) is None


@pytest.mark.parametrize("text", [
    '설명 `[` {"a": 1}',  # a code-span "[" is prose, not an array wrapping the answer
    "설명 '[' {\"a\": 1}",
    '설명 “[” {"a": 1}',  # typographic quotes quote brackets too
    '설명 ‘[’ {"a": 1}',
    '설명 「[」 {"a": 1}',  # ... and Korean quotation brackets
    '설명 『[』 {"a": 1}',
])
def test_other_quoted_brackets_before_the_answer_do_not_hide_it(text):
    assert code.json_of(text) == {"a": 1}


@pytest.mark.parametrize("text", [
    '설명 [ `]` {"a": 1}]',  # a code-span "]" must not unwrap an array answer
    "설명 [ ']' {\"a\": 1}]",
    '설명 [ “]” {"a": 1}]',
    '설명 [ 「]」 {"a": 1}]',
    "don't wrap [{\"a\": 1}]",  # a lone apostrophe proves nothing; "[" still wraps
    '설명 `미완성 [ {"a": 1}',  # an unterminated code span proves nothing either
    "설명 '미완성 [ {\"a\": 1}",
])
def test_other_quoted_brackets_do_not_unwrap_an_array_answer(text):
    assert code.json_of(text) is None


@pytest.mark.parametrize("text", [
    r'설명 \[ {"a": 1}',  # an escaped "[" is prose, not an array wrapping the answer
    r'설명 \\\[ {"a": 1}',  # three backslashes: the last one still escapes the "["
    r'설명 [ \\] {"a": 1}',  # a doubled backslash escapes itself; "]" really closes
    "설명 '\\'[ ' {\"a\": 1}",  # an escaped quote does not end the quoted aside early
    r'설명 `\`[ ` {"a": 1}',  # ... and neither does an escaped backtick
])
def test_escaped_brackets_and_closers_do_not_hide_the_answer(text):
    assert code.json_of(text) == {"a": 1}


@pytest.mark.parametrize("text", [
    r'설명 [ \] {"a": 1}]',  # an escaped "]" must not unwrap an array answer
    r'설명 \\[{"a": 1}]',  # a doubled backslash leaves "[" wrapping the object
    r'설명 \`[ \` {"a": 1}]',  # escaped backticks open no code span to hide "["
    r'설명 \"[ \" {"a": 1}]',  # escaped double quotes quote nothing either
    "설명 \\'[ \\' {\"a\": 1}]",  # ... and neither do escaped single quotes
])
def test_escaped_openers_do_not_unwrap_an_array_answer(text):
    assert code.json_of(text) is None


def test_trailing_array_after_the_object_is_kept():
    assert code.json_of('{"a": 1} [1]') == {"a": 1}


def test_empty_object_and_null_values_are_kept():
    assert code.json_of("{}") == {}
    assert code.json_of('{"a": null}') == {"a": None}
