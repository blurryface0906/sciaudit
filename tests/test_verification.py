import json

import pytest

from src.contracts import ContextLimitError, InputError, ValidationError
from src.verification import verify_claim
from tests.fakes import FakeLLMClient, MemoryTrace


@pytest.mark.parametrize("name", ["retrieval", "retrieval_empty"])
def test_verify_uses_only_candidates_in_order(name, fixture_data, official_schema):
    item = fixture_data("input")
    evidence = fixture_data(name)
    prediction = fixture_data("prediction")
    if not evidence["candidates"]:
        prediction.update(verdict="insufficient", predicted_eids=[], rationale_short="No data.")
    client = FakeLLMClient([prediction])
    result = verify_claim(item, evidence, client=client, trace=MemoryTrace(), call_id="verify:0")
    assert result == prediction
    call, = client.calls
    assert call["call_id"] == "verify:0"
    assert call["schema"] == official_schema("prediction")
    assert json.loads(call["messages"][1]["content"]) == {
        "instance_id": item["instance_id"], "claim": item["claim"],
        "blocks": [c["block"] for c in evidence["candidates"]],
    }


@pytest.mark.parametrize("change", [{"predicted_eids": ["b005"]}, {"instance_id": "other"}])
def test_rejects_wrong_references(change, fixture_data):
    client = FakeLLMClient([fixture_data("prediction") | change])
    with pytest.raises(ValidationError):
        verify_claim(fixture_data("input"), fixture_data("retrieval"), client=client,
                     trace=MemoryTrace(), call_id="verify:0")


def test_rejects_foreign_evidence(fixture_data):
    client = FakeLLMClient([])
    with pytest.raises(InputError):
        verify_claim(fixture_data("input"), fixture_data("retrieval") | {"paper_id": "other"},
                     client=client, trace=MemoryTrace(), call_id="verify:0")
    assert client.call_count == 0


def test_context_overflow_propagates(fixture_data):
    client = FakeLLMClient([ContextLimitError("too long")])
    with pytest.raises(ContextLimitError):
        verify_claim(fixture_data("input"), fixture_data("retrieval"), client=client,
                     trace=MemoryTrace(), call_id="verify:0")
    assert client.call_count == 1
