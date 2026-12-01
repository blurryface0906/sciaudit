from copy import deepcopy
import inspect
import json

import pytest

from src.contracts import LLMClient, ModelError, ModelOutputError, Trace
from tests.fakes import FakeLLMClient, MemoryTrace


def invoke(client, schema, trace=None, call_id="verify:0"):
    return client.complete_json(
        [{"role": "user", "content": "Synthetic test only"}],
        schema=schema, call_id=call_id, trace=trace or MemoryTrace(),
    )


def test_fakes_match_shared_protocol_signatures():
    assert inspect.signature(FakeLLMClient.complete_json) == inspect.signature(LLMClient.complete_json)
    assert inspect.signature(MemoryTrace.__call__) == inspect.signature(Trace.__call__)


def test_returns_responses_in_order_and_records_calls(fixture_data, official_schema):
    draft, final = fixture_data("draft"), fixture_data("prediction")
    client = FakeLLMClient([draft, final])
    trace = MemoryTrace()
    schema = official_schema("prediction")
    assert invoke(client, schema, trace, "verify:0") == draft
    assert invoke(client, schema, trace, "self-check:0") == final
    assert client.call_count == 2
    assert [call["call_id"] for call in client.calls] == ["verify:0", "self-check:0"]
    assert [event["status"] for event in trace.events] == ["ok", "ok"]
    assert trace.events[0]["details"]["usage"] is None
    assert trace.events[0]["details"]["cost"] is None


def test_no_mutation_between_caller_queue_response_and_logs(fixture_data, official_schema):
    response = fixture_data("prediction")
    expected = deepcopy(response)
    client = FakeLLMClient([response, response])
    response["predicted_eids"].append("changed-after-construction")
    schema = official_schema("prediction")
    messages = [{"role": "user", "content": "original"}]
    trace = MemoryTrace()
    result = client.complete_json(messages, schema=schema, call_id="first", trace=trace)
    result["predicted_eids"].append("changed-after-return")
    messages[0]["content"] = "changed"
    schema["properties"].clear()
    assert client.calls[0]["messages"][0]["content"] == "original"
    assert client.calls[0]["schema"]["properties"]
    assert trace.events[0]["details"]["parsed"] == expected
    assert invoke(client, official_schema("prediction")) == expected


@pytest.mark.parametrize("response", [
    "{broken", "[]", "null", {},
    {"instance_id": "x", "verdict": "invented"},
    '{"number": NaN}', {"number": float("inf")},
])
def test_invalid_response_raises_and_is_logged(response, official_schema):
    client, trace = FakeLLMClient([response]), MemoryTrace()
    with pytest.raises(ModelOutputError):
        invoke(client, official_schema("prediction"), trace)
    assert client.call_count == 1
    assert trace.events[0]["status"] == "error"
    assert trace.events[0]["details"]["error"]["type"] == "ModelOutputError"
    assert trace.events[0]["details"]["parsed"] is None


def test_valid_raw_json_is_parsed(fixture_data, official_schema):
    expected = fixture_data("prediction")
    client = FakeLLMClient([json.dumps(expected)])
    assert invoke(client, official_schema("prediction")) == expected


def test_queue_exhaustion_is_explicit(official_schema):
    client, trace = FakeLLMClient([]), MemoryTrace()
    with pytest.raises(ModelError, match="exhausted"):
        invoke(client, official_schema("prediction"), trace)
    assert client.call_count == 1
    assert trace.events[0]["status"] == "error"


def test_scripted_failure_and_invalid_response_do_not_hide_or_retry(fixture_data, official_schema):
    expected = fixture_data("prediction")
    client = FakeLLMClient([ModelError("simulated timeout"), "broken", expected])
    schema, trace = official_schema("prediction"), MemoryTrace()
    with pytest.raises(ModelError, match="simulated timeout"):
        invoke(client, schema, trace)
    with pytest.raises(ModelOutputError):
        invoke(client, schema, trace)
    assert invoke(client, schema, trace) == expected
    assert client.call_count == 3
    assert [event["status"] for event in trace.events] == ["error", "error", "ok"]


def test_memory_trace_copies_details_and_adds_context():
    trace = MemoryTrace("run-1", "claim-1")
    details = {"ids": ["b001"]}
    trace("retrieval", attempt=1, status="ok", duration_ms=2.0, details=details)
    details["ids"].append("b003")
    event = trace.events[0]
    assert event["details"] == {"ids": ["b001"]}
    assert event["run_id"] == "run-1" and event["instance_id"] == "claim-1"
    assert event["timestamp"].endswith("+00:00")
