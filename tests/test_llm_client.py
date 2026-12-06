import json
from unittest.mock import Mock

import pytest

from src.baseline import run_baseline
from src.contracts import ContextLimitError, ModelError, ModelOutputError
from src.llm_client import ChatCompletionsClient
from src.verification import verify_claim
from tests.fakes import MemoryTrace


@pytest.fixture
def transport(monkeypatch):
    conn = Mock()
    monkeypatch.setattr("src.llm_client.HTTPSConnection", Mock(return_value=conn))
    monkeypatch.setattr("src.llm_client.sleep", lambda _: None)
    monkeypatch.setenv("LLM_API_KEY", "synthetic-token")
    return conn


@pytest.fixture
def client():
    return ChatCompletionsClient(base_url="https://example.test/v1", model="test", seed=7)


def response(body, status=200):
    return Mock(status=status, read=Mock(return_value=json.dumps(body).encode()))


def completion(content, reason="stop", **message_fields):
    return response({
        "model": "actual-v1", "usage": {"total_tokens": 17, "cost": 0.001},
        "choices": [{"finish_reason": reason, "message": {"content": content, **message_fields}}],
    })


@pytest.mark.parametrize("stage", ["baseline", "verify"])
def test_component_through_client(stage, fixture_data, client, transport):
    expected = fixture_data("prediction")
    transport.getresponse.return_value = completion(json.dumps(expected))
    trace = MemoryTrace()
    fn, data = (run_baseline, "paper") if stage == "baseline" else (verify_claim, "retrieval")
    assert fn(fixture_data("input"), fixture_data(data), client=client,
              trace=trace, call_id=stage) == expected
    request = transport.request.call_args
    assert request.args == ("POST", "/v1/chat/completions")
    body = json.loads(request.kwargs["body"])
    details = trace.events[0]["details"]
    assert details["messages"] == body["messages"]
    assert body["seed"] == 7
    assert details["call_id"] == stage
    assert details["model"] == "actual-v1"
    assert details["parsed"] == expected
    assert json.loads(details["raw_text"]) == expected
    assert details["usage"]["total_tokens"] == 17
    assert details["cost"] == 0.001
    assert "synthetic-token" not in json.dumps(trace.events)


@pytest.mark.parametrize("reply,error", [
    (completion("not JSON"), ModelOutputError),
    (completion('{"value": false}'), ModelOutputError),
    (completion('{"value": 1}', reason="length"), ModelOutputError),
    (completion(None, refusal="Declined"), ModelOutputError),
    (response({"choices": []}), ModelOutputError),
    (response({"error": {"code": "context_length_exceeded"}}, 400), ContextLimitError),
    (response({"error": "unauthorized"}, 401), ModelError),
])
def test_terminal_errors_do_not_retry(client, transport, reply, error):
    transport.getresponse.return_value = reply
    trace = MemoryTrace()
    schema = {"type": "object", "properties": {"value": {"type": "integer"}}}
    with pytest.raises(error):
        client.complete_json([], schema=schema, trace=trace, call_id="verify:0")
    assert [event["status"] for event in trace.events] == ["error"]
    assert transport.request.call_count == 1


@pytest.mark.parametrize("succeeds", [True, False])
def test_timeout_retries_same_request(client, transport, succeeds):
    transport.getresponse.side_effect = [
        TimeoutError(), completion("{}") if succeeds else response({}, 503),
    ]
    trace = MemoryTrace()
    messages = [{"role": "system", "content": "Assess"}]
    kwargs = dict(schema={"type": "object"}, trace=trace, call_id="retry:0")
    if succeeds:
        assert client.complete_json(messages, **kwargs) == {}
    else:
        with pytest.raises(ModelError):
            client.complete_json(messages, **kwargs)
    first, second = transport.request.call_args_list
    assert first == second
    assert messages == [{"role": "system", "content": "Assess"}]
    assert [event["attempt"] for event in trace.events] == [1, 2]
    assert [event["status"] for event in trace.events] == ["retry", "ok" if succeeds else "error"]
    assert "TimeoutError" in trace.events[0]["details"]["error"]["message"]


@pytest.mark.parametrize("content", [
    '{"value": 0, "value": 1}',
    '{"nested": {"value": 0, "value": 1}}',
])
def test_duplicate_keys_are_rejected_without_retry(client, transport, content):
    transport.getresponse.return_value = completion(content)
    trace = MemoryTrace()
    with pytest.raises(ModelOutputError):
        client.complete_json([], schema={"type": "object"}, trace=trace, call_id="duplicate")
    assert transport.request.call_count == 1
    assert trace.events[0]["status"] == "error"
    assert trace.events[0]["details"]["raw_text"] == content
