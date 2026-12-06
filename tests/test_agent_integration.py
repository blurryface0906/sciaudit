"""Real loader, analysis, BM25 and self-check, with verification/LLM faked."""

from copy import deepcopy
import json

import pytest

from src import agent
from src.contracts import InputError, ModelError, ModelOutputError, PipelineError, RetrievalError, ValidationError
from src.validation import get_schema
from tests.fakes import FakeLLMClient, MemoryTrace


def fake_verifier(item, evidence, *, client, trace, call_id):
    """Test adapter for Gosha's interface, without a production prompt or API."""
    return client.complete_json(
        [{"role": "user", "content": json.dumps({"claim": item["claim"], "candidates": evidence["candidates"]})}],
        schema=get_schema("prediction"), call_id=call_id, trace=trace,
    )


def accept(prediction):
    return {"action": "accept", "prediction": prediction, "issues": [], "query": None}


@pytest.fixture
def context(tmp_path, fixture_data):
    paper, item = fixture_data("paper"), fixture_data("input")
    item["article_path"] = "paper.json"
    (tmp_path / "paper.json").write_text(json.dumps(paper), encoding="utf-8")
    return tmp_path, paper, item


def execute(context, responses, **options):
    root, _, item = context
    client, trace = FakeLLMClient(responses), MemoryTrace()
    final = agent.run_agent(item, repo_root=root, client=client, trace=trace,
                            call_id="synthetic-run:SYNTH_C01", verifier=fake_verifier, **options)
    return final, client, trace


@pytest.mark.parametrize("action", ["accept", "revise"])
def test_real_components_accept_or_revise(context, fixture_data, action):
    before = deepcopy(context[2])
    draft, prediction = fixture_data("draft"), fixture_data("prediction")
    check = accept(draft) if action == "accept" else fixture_data("self_check")
    expected = draft if action == "accept" else prediction
    final, client, trace = execute(context, [draft, check])
    assert final == expected and context[2] == before
    assert client.call_count == 2
    assert len({call["call_id"] for call in client.calls}) == 2
    retrieval = next(e["details"]["evidence"] for e in trace.events if e["stage"] == "retrieval")
    assert retrieval["candidates"][0]["block"]["bid"] == "b003"
    assert trace.events[-1]["stage"] == "final"
    assert trace.events[-1]["details"]["prediction"] == expected
    final["confidence"] = 0
    assert trace.events[-1]["details"]["prediction"] == expected


def test_additional_search_merges_context_and_stops_after_four_calls(context, fixture_data):
    first = fixture_data("prediction")
    second = {**first, "predicted_eids": ["b005"], "verdict": "insufficient"}
    request = {"action": "retrieve", "prediction": None, "issues": ["Synthetic missing condition"],
               "query": "No experiments on other datasets"}
    final, client, trace = execute(context, [first, request, second, accept(second)], top_k=1)
    assert final == second and client.call_count == 4
    assert len({call["call_id"] for call in client.calls}) == 4
    searches = [e for e in trace.events if e["stage"] == "retrieval"]
    assert [e["attempt"] for e in searches] == [1, 2]
    assert [e["details"]["evidence"]["candidates"][0]["block"]["bid"] for e in searches] == ["b003", "b005"]
    merged = next(e["details"]["evidence"] for e in trace.events if e["stage"] == "evidence_merge")
    assert [c["block"]["bid"] for c in merged["candidates"]] == ["b003", "b005"]
    assert [c["rank"] for c in merged["candidates"]] == [1, 2]
    assert merged["query"] == request["query"]
    second_verify = json.loads(client.calls[2]["messages"][-1]["content"])
    assert second_verify["candidates"] == merged["candidates"]
    second_check = json.loads(client.calls[3]["messages"][-1]["content"])
    assert second_check["allow_retrieval"] is False
    assert second_check["candidates"] == merged["candidates"]


def test_merge_keeps_first_score_order_and_does_not_alias_inputs(fixture_data):
    paper, item, first = (fixture_data(n) for n in ["paper", "input", "retrieval"])
    second = deepcopy(first)
    second["query"] = "new search"
    second["candidates"] = [
        {"block": paper["blocks"][1], "rank": 1, "score": 999},
        {"block": paper["blocks"][2], "rank": 2, "score": 1},
    ]
    before = deepcopy((first, second))
    result = agent.merge_evidence(first, second, item=item, paper=paper, top_k=2)
    assert [c["block"]["bid"] for c in result["candidates"]] == ["b003", "b001", "b005"]
    assert result["candidates"][0]["score"] == first["candidates"][0]["score"]
    assert [c["rank"] for c in result["candidates"]] == [1, 2, 3]
    result["candidates"][0]["block"]["text"] = "changed"
    assert (first, second) == before


def test_empty_search_can_be_verified_without_inventing_evidence(context, fixture_data):
    context[2]["claim"]["text"] = "zxqvnotfound"
    prediction = {**fixture_data("prediction"), "verdict": "insufficient", "predicted_eids": []}
    final, client, trace = execute(context, [prediction, accept(prediction)])
    assert final == prediction
    assert json.loads(client.calls[0]["messages"][0]["content"])["candidates"] == []


def test_additional_search_with_no_hits_keeps_original_candidates(context, fixture_data):
    prediction = fixture_data("prediction")
    request = {"action": "retrieve", "prediction": None, "issues": ["Check synthetic condition"], "query": "zxqvnotfound"}
    final, _, trace = execute(context, [prediction, request, prediction, accept(prediction)], top_k=1)
    assert final == prediction
    merged = next(e["details"]["evidence"] for e in trace.events if e["stage"] == "evidence_merge")
    assert [c["block"]["bid"] for c in merged["candidates"]] == ["b003"]


@pytest.mark.parametrize("max_extra", [0, 1])
def test_self_check_cannot_exceed_search_budget(context, fixture_data, max_extra):
    root, _, item = context
    prediction = fixture_data("prediction")
    request = {"action": "retrieve", "prediction": None, "issues": ["Need another block"], "query": "other datasets"}
    responses = [prediction, request] * (max_extra + 1)
    client, trace = FakeLLMClient(responses), MemoryTrace()
    with pytest.raises(ModelOutputError):
        agent.run_agent(item, repo_root=root, client=client, trace=trace, call_id="budget",
                        verifier=fake_verifier, max_additional_retrievals=max_extra)
    assert client.call_count == 2 * (max_extra + 1)
    assert not any(e["stage"] == "final" for e in trace.events)


def test_unknown_to_context_prediction_is_rejected_before_self_check(context, fixture_data):
    root, _, item = context
    # b001 exists in the article, but BM25 top-1 supplies b003 only.
    client, trace = FakeLLMClient([fixture_data("draft")]), MemoryTrace()
    with pytest.raises(ValidationError, match="outside supplied candidates"):
        agent.run_agent(item, repo_root=root, client=client, trace=trace, call_id="bad-evidence",
                        verifier=fake_verifier, top_k=1)
    assert client.call_count == 1
    assert trace.events[-1]["status"] == "error"


@pytest.mark.parametrize("options", [{"top_k": 0}, {"top_k": True}, {"max_additional_retrievals": 2},
                                    {"max_additional_retrievals": True}, {"call_id": " "}])
def test_bad_config_fails_before_model(context, options):
    root, _, item = context
    client = FakeLLMClient([])
    with pytest.raises(InputError):
        agent.run_agent(item, repo_root=root, client=client, trace=MemoryTrace(),
                        verifier=fake_verifier, **{"call_id": "config", **options})
    assert client.call_count == 0


def test_no_human_annotations_in_runtime(context):
    root, _, item = context
    item["manual"] = {"verdict": "warranted"}
    client = FakeLLMClient([])
    with pytest.raises(InputError):
        agent.run_agent(item, repo_root=root, client=client, trace=MemoryTrace(), call_id="leak")
    assert client.call_count == 0


def test_missing_verifier_is_an_explicit_error(context, monkeypatch):
    def missing(*args, **kwargs):
        raise NotImplementedError("Synthetic missing implementation")
    monkeypatch.setattr(agent.verification, "verify_claim", missing)
    root, _, item = context
    client, trace = FakeLLMClient([]), MemoryTrace()
    with pytest.raises(PipelineError, match="not implemented"):
        agent.run_agent(item, repo_root=root, client=client, trace=trace, call_id="missing")
    assert client.call_count == 0
    assert trace.events[-1]["details"]["failed_stage"] == "verification"


def test_default_verifier_uses_the_existing_gosha_interface(context, fixture_data, monkeypatch):
    monkeypatch.setattr(agent.verification, "verify_claim", fake_verifier)
    root, _, item = context
    prediction = fixture_data("prediction")
    client = FakeLLMClient([prediction, accept(prediction)])
    result = agent.run_agent(item, repo_root=root, client=client, trace=MemoryTrace(), call_id="default")
    assert result == prediction and client.call_count == 2


@pytest.mark.parametrize("error", [ModelError("synthetic service unavailable"), TimeoutError("synthetic timeout")])
def test_model_failure_is_not_a_scientific_verdict(context, error):
    root, _, item = context
    def fail(*args, **kwargs):
        raise error
    trace = MemoryTrace()
    with pytest.raises(ModelError):
        agent.run_agent(item, repo_root=root, client=FakeLLMClient([]), trace=trace, call_id="failure", verifier=fail)
    assert not any(e["stage"] == "final" for e in trace.events)
    assert trace.events[-1]["status"] == "error"


def test_second_retrieval_failure_propagates(context, fixture_data, monkeypatch):
    actual = agent.retrieve
    count = 0
    def fail_second(*args, **kwargs):
        nonlocal count
        count += 1
        if count == 2:
            raise RetrievalError("synthetic index unavailable")
        return actual(*args, **kwargs)
    monkeypatch.setattr(agent, "retrieve", fail_second)
    root, _, item = context
    client = FakeLLMClient([fixture_data("prediction"), fixture_data("self_check_retrieve")])
    trace = MemoryTrace()
    with pytest.raises(RetrievalError):
        agent.run_agent(item, repo_root=root, client=client, trace=trace, call_id="search-failure", verifier=fake_verifier)
    assert count == 2 and client.call_count == 2
    assert not any(e["stage"] == "final" for e in trace.events)
