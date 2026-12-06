import json

import pytest

from src.baseline import run_baseline
from src.contracts import ContextLimitError
from tests.fakes import FakeLLMClient, MemoryTrace


def test_baseline_sends_full_paper_in_one_call(fixture_data, official_schema):
    item = fixture_data("input")
    paper = fixture_data("paper")
    expected = fixture_data("prediction")
    client = FakeLLMClient([expected])
    trace = MemoryTrace()

    result = run_baseline(item, paper, client=client, trace=trace, call_id="baseline:0")

    assert result == expected
    assert client.call_count == 1
    call = client.calls[0]
    assert call["call_id"] == "baseline:0"
    assert call["schema"] == official_schema("prediction")
    system, user = call["messages"]
    assert system["role"] == "system"
    assert user["role"] == "user"
    assert json.loads(user["content"]) == {
        "instance_id": item["instance_id"], "claim": item["claim"], "paper": paper,
    }
    assert trace.events[0]["details"]["parsed"] == expected


def test_baseline_propagates_context_limit_without_shortening_paper(fixture_data):
    client = FakeLLMClient([ContextLimitError("Paper exceeds context budget")])
    with pytest.raises(ContextLimitError):
        run_baseline(fixture_data("input"), fixture_data("paper"), client=client,
                     trace=MemoryTrace(), call_id="baseline:0")
    assert client.call_count == 1
