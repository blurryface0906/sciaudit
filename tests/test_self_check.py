from copy import deepcopy
import json

import pytest

from src.contracts import InputError, ModelError, ModelOutputError, ValidationError
from src.self_check import self_check
from tests.fakes import FakeLLMClient, MemoryTrace


def run_check(data, client, trace=None, allow=True, *, draft="draft", evidence="retrieval"):
    return self_check(data("input"), data("paper"), data(evidence), data(draft),
                      client=client, trace=trace or MemoryTrace(), call_id="check:0", allow_retrieval=allow)


def test_revise_one_call_preserves_inputs_and_logs_changes(fixture_data):
    args = [fixture_data(name) for name in ["input", "paper", "retrieval", "draft"]]
    before = deepcopy(args)
    trace = MemoryTrace()
    client = FakeLLMClient([fixture_data("self_check")])
    result = self_check(*args, client=client, trace=trace, call_id="check:0", allow_retrieval=True)
    assert result == fixture_data("self_check") and args == before
    assert client.call_count == 1
    payload = json.loads(client.calls[0]["messages"][1]["content"])
    assert payload["candidates"] == args[2]["candidates"]
    assert payload["draft"] == args[3]
    assert "b005" not in json.dumps(payload)  # The unseen limitations block stays out of context.
    event = trace.events[-1]
    assert event["stage"] == "self_check" and event["status"] == "ok"
    assert "predicted_eids" in event["details"]["changed_fields"]
    assert event["details"]["draft"] == before[3]
    result["prediction"]["predicted_eids"].clear()
    assert event["details"]["result"]["prediction"]["predicted_eids"] == ["b003"]


def test_accept_preserves_correct_prediction(fixture_data):
    client = FakeLLMClient([fixture_data("self_check_accept")])
    result = run_check(fixture_data, client, draft="prediction", allow=False)
    assert result["prediction"] == fixture_data("prediction") and result["issues"] == []


def test_retrieve_returns_query_without_searching(fixture_data):
    client = FakeLLMClient([fixture_data("self_check_retrieve")])
    result = run_check(fixture_data, client, evidence="retrieval_partial")
    assert result["prediction"] is None and result["query"]
    assert client.call_count == 1


def test_retrieve_forbidden_when_budget_used(fixture_data):
    client, trace = FakeLLMClient([fixture_data("self_check_retrieve")]), MemoryTrace()
    with pytest.raises(ModelOutputError):
        run_check(fixture_data, client, trace, allow=False)
    assert client.call_count == 1
    assert trace.events[-1]["status"] == "error"


class UncheckedClient:
    """A deliberately nonvalidating adapter to exercise the module's own checks."""
    def __init__(self, result):
        self.result = result

    def complete_json(self, messages, *, schema, call_id, trace):
        return deepcopy(self.result)


@pytest.mark.parametrize("fault", ["accept_changed", "revise_unchanged", "unknown_bid", "unseen_bid",
                                       "wrong_id", "bad_action", "blank_query", "extra_field", "nan", "list"])
def test_model_cannot_bypass_result_validation(fixture_data, fault):
    result = fixture_data("self_check")
    if fault == "accept_changed":
        result.update(action="accept", issues=[])
    elif fault == "revise_unchanged":
        result["prediction"] = fixture_data("draft")
    elif fault in {"unknown_bid", "unseen_bid"}:
        result["prediction"]["predicted_eids"] = ["b999" if fault == "unknown_bid" else "b005"]
    elif fault == "wrong_id":
        result["prediction"]["instance_id"] = "another"
    elif fault == "bad_action":
        result["action"] = "continue"
    elif fault == "blank_query":
        result = {**fixture_data("self_check_retrieve"), "query": "  "}
    elif fault == "extra_field":
        result["hidden"] = "extra"
    elif fault == "nan":
        result["prediction"]["confidence"] = float("nan")
    else:
        result = []
    with pytest.raises(ModelOutputError):
        run_check(fixture_data, UncheckedClient(result))


def test_unchecked_adapter_cannot_request_forbidden_search(fixture_data):
    with pytest.raises(ModelOutputError):
        run_check(fixture_data, UncheckedClient(fixture_data("self_check_retrieve")), allow=False)


@pytest.mark.parametrize("fault", ["draft_id", "draft_bid", "paper", "candidate_text"])
def test_invalid_input_stops_before_model(fixture_data, fault):
    item, paper, evidence, draft = [fixture_data(n) for n in ["input", "paper", "retrieval", "draft"]]
    if fault == "draft_id":
        draft["instance_id"] = "other"
    elif fault == "draft_bid":
        draft["predicted_eids"] = ["b005"]
    elif fault == "paper":
        paper["paper_id"] = "other"
    else:
        evidence["candidates"][0]["block"]["text"] = "invented"
    client, trace = FakeLLMClient([]), MemoryTrace()
    with pytest.raises((InputError, ValidationError)):
        self_check(item, paper, evidence, draft, client=client, trace=trace, call_id="check:0", allow_retrieval=True)
    assert client.call_count == 0
    assert trace.events[-1]["stage"] == "validation" and trace.events[-1]["status"] == "error"


def test_empty_retrieval_can_request_more_evidence(fixture_data):
    draft = fixture_data("draft")
    draft.update(verdict="insufficient", predicted_eids=[])
    result = self_check(fixture_data("input"), fixture_data("paper"), fixture_data("retrieval_empty"), draft,
                        client=FakeLLMClient([fixture_data("self_check_retrieve")]),
                        trace=MemoryTrace(), call_id="empty:0", allow_retrieval=True)
    assert result["action"] == "retrieve"


def test_failure_does_not_turn_into_insufficient(fixture_data):
    trace, client = MemoryTrace(), FakeLLMClient([ModelError("timeout")])
    with pytest.raises(ModelError, match="timeout"):
        run_check(fixture_data, client, trace)
    assert client.call_count == 1 and trace.events[-1]["status"] == "error"
    assert "result" not in trace.events[-1]["details"]


@pytest.mark.parametrize("claim,verdict,tag", [
    ("Method Z reaches 92.0% accuracy on Dataset A.", "contradicted", "numerical_inconsistency"),
    ("Method Z reaches 82.0% accuracy on every dataset.", "overclaimed", "unsupported_generalization"),
])
def test_numeric_and_scope_scenarios_pass_through_without_losing_conditions(fixture_data, claim, verdict, tag):
    item = fixture_data("input")
    item["claim"]["text"] = claim
    result = fixture_data("self_check")
    result["prediction"].update(verdict=verdict, issue_tags=[tag])
    client = FakeLLMClient([result])
    actual = self_check(item, fixture_data("paper"), fixture_data("retrieval"), fixture_data("draft"),
                        client=client, trace=MemoryTrace(), call_id="conditions:0", allow_retrieval=False)
    assert actual == result
    payload = json.loads(client.calls[0]["messages"][1]["content"])
    assert payload["claim"]["text"] == claim
    assert "82.0%" in payload["candidates"][0]["block"]["text"]
