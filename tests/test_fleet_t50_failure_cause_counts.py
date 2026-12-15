import pytest
import agent_aggregate


def test_none_레코드면_모든_원인이_0이다():
    """None 입력 시 네 가지 원인 카운트가 모두 0인지 검증한다."""
    assert agent_aggregate.failure_cause_counts(None) == {"timeout": 0, "network": 0, "selector": 0, "other": 0}


def test_ok_레코드와_비딕트_레코드는_건너뛴다(monkeypatch):
    """ok가 참인 레코드와 dict가 아닌 레코드는 집계에서 제외되는지 검증한다."""
    monkeypatch.setattr(agent_aggregate, "classify_failure", lambda text: "other")
    records = [{"ok": True, "error": "timeout"}, {"ok": 1, "error": "network"}, "bad", None, 42, ["x"]]
    assert agent_aggregate.failure_cause_counts(records) == {"timeout": 0, "network": 0, "selector": 0, "other": 0}


def test_error와_detail_폴백으로_원인을_집계한다(monkeypatch):
    """error 우선, 없으면 detail 텍스트로 classify_failure 결과를 집계하는지 검증한다."""
    seen = []

    def fake_classify(text):
        seen.append(text)
        return {"t": "timeout", "n": "network", "s": "selector"}.get(text, "other")

    monkeypatch.setattr(agent_aggregate, "classify_failure", fake_classify)
    records = [
        {"ok": False, "error": "t", "detail": "n"},
        {"ok": False, "error": "", "detail": "n"},
        {"ok": False, "detail": "s"},
        {"ok": False},
        {"error": "unknown"},
    ]
    assert agent_aggregate.failure_cause_counts(records) == {"timeout": 1, "network": 1, "selector": 1, "other": 2}
    assert seen == ["t", "n", "s", "", "unknown"]


def test_빈_리스트면_모든_원인이_0이다():
    """빈 리스트 입력 시 네 가지 원인 카운트가 모두 0인지 검증한다."""
    assert agent_aggregate.failure_cause_counts([]) == {"timeout": 0, "network": 0, "selector": 0, "other": 0}
