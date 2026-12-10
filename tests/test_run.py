"""Batch integration uses synthetic records and writes only to pytest temp dirs."""

from copy import deepcopy
import json

import pytest
import run

from src import agent
from src.contracts import ModelError
from src.validation import get_schema
from tests.fakes import FakeLLMClient
from tests.test_agent_integration import accept, fake_verifier


@pytest.fixture
def batch(tmp_path, fixture_data):
    item = fixture_data("input")
    item["article_path"] = "paper.json"
    (tmp_path / "paper.json").write_text(json.dumps(fixture_data("paper")), encoding="utf-8")
    (tmp_path / "inputs.jsonl").write_text(json.dumps(item) + "\n", encoding="utf-8")
    args = ["--method", "agent", "--repo-root", str(tmp_path), "--input", "inputs.jsonl",
            "--output", "out.jsonl", "--log-dir", "run-logs"]
    return tmp_path, item, args


def read_lines(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


@pytest.mark.parametrize("stage", ["development", "final"])
def test_agent_batch_writes_prediction_and_trace(batch, fixture_data, monkeypatch, stage):
    root, _, args = batch
    if stage == "final":
        args += ["--stage", stage]
    monkeypatch.setattr(agent.verification, "verify_claim", fake_verifier)
    prediction = fixture_data("prediction")
    client = FakeLLMClient([prediction, accept(prediction)])
    assert run.main(args, client=client) == 0
    assert read_lines(root / "out.jsonl") == [prediction]
    assert read_lines(root / "run-logs/errors.jsonl") == []
    events = read_lines(root / "run-logs/events.jsonl")
    assert any(e["stage"] == "retrieval" for e in events)
    assert any(e["stage"] == "self_check" for e in events)
    manifest = json.loads((root / "run-logs/run_manifest.json").read_text(encoding="utf-8"))
    assert manifest["completed"] == 1 and manifest["failed"] == 0
    assert manifest["stage"] == stage
    assert manifest["note"].startswith(stage.capitalize())
    assert manifest["finished_utc"]
    assert manifest["papers_sha256"]["paper.json"] == run.digest(root / "paper.json")
    assert manifest["client_class"] == "FakeLLMClient"


def test_batch_continues_after_model_failure_without_fabricating_prediction(batch, fixture_data, monkeypatch):
    root, first, args = batch
    second = {**deepcopy(first), "instance_id": "SYNTH_C02"}
    (root / "inputs.jsonl").write_text("\n".join(json.dumps(x) for x in [first, second]) + "\n", encoding="utf-8")
    monkeypatch.setattr(agent.verification, "verify_claim", fake_verifier)
    prediction = {**fixture_data("prediction"), "instance_id": second["instance_id"]}
    client = FakeLLMClient([ModelError("synthetic service failure"), prediction, accept(prediction)])
    assert run.main(args, client=client) == 1
    assert read_lines(root / "out.jsonl") == [prediction]
    errors = read_lines(root / "run-logs/errors.jsonl")
    assert len(errors) == 1 and errors[0]["instance_id"] == first["instance_id"]
    assert "verdict" not in errors[0]
    manifest = json.loads((root / "run-logs/run_manifest.json").read_text(encoding="utf-8"))
    assert manifest["completed"] == manifest["failed"] == 1


def test_batch_preserves_existing_output(batch):
    root, _, args = batch
    (root / "out.jsonl").write_bytes(b"existing result")
    assert run.main(args, client=FakeLLMClient([])) == 1
    assert (root / "out.jsonl").read_bytes() == b"existing result"
    assert not (root / "run-logs").exists()


def test_missing_client_does_not_create_fake_results(batch, monkeypatch):
    root, _, args = batch
    def missing(config):
        raise run.PipelineError("client not connected")
    monkeypatch.setattr(run, "build_client", missing)
    assert run.main(args) == 1
    assert not (root / "out.jsonl").exists()
    assert not (root / "run-logs").exists()


def test_baseline_uses_gosha_interface_and_validates_result(batch, fixture_data, monkeypatch):
    root, _, args = batch
    args[1] = "baseline"
    def baseline(item, paper, *, client, trace, call_id):
        return client.complete_json([{"role": "user", "content": json.dumps({"claim": item["claim"], "paper": paper})}],
                                    schema=get_schema("prediction"), call_id=call_id, trace=trace)
    monkeypatch.setattr(run.baseline, "run_baseline", baseline)
    prediction = fixture_data("prediction")
    client = FakeLLMClient([prediction])
    assert run.main(args, client=client) == 0
    assert read_lines(root / "out.jsonl") == [prediction]
    assert client.call_count == 1
    assert "paper" in json.loads(client.calls[0]["messages"][0]["content"])


def test_malformed_item_does_not_crash_batch(batch):
    root, item, args = batch
    del item["article_path"]
    (root / "inputs.jsonl").write_text(json.dumps(item) + "\n", encoding="utf-8")
    assert run.main(args, client=FakeLLMClient([])) == 1
    assert read_lines(root / "out.jsonl") == []
    assert read_lines(root / "run-logs/errors.jsonl")[0]["error"] == "InputError"


@pytest.mark.parametrize("method", ["agent", "baseline"])
def test_cli_constructs_configured_client(batch, fixture_data, monkeypatch, method):
    root, _, args = batch
    args[1] = method
    monkeypatch.setenv("LLM_BASE_URL", "https://example.test/v1")
    monkeypatch.setenv("LLM_MODEL", "env-model")
    config = {"model": "configured-model" if method == "agent" else None, "seed": 42}
    (root / "config.json").write_text(json.dumps(config), encoding="utf-8")
    expected_model = config["model"] or "env-model"
    prediction = fixture_data("prediction")
    replies = [prediction, accept(prediction)] if method == "agent" else [prediction]

    def post(client, body):
        request = json.loads(body)
        assert request["model"] == expected_model
        assert request["seed"] == 42
        choice = {"message": {"content": json.dumps(replies.pop(0))}, "finish_reason": "stop"}
        return {"model": expected_model, "choices": [choice]}

    monkeypatch.setattr(run.ChatCompletionsClient, "_post", post)
    assert run.main(args + ["--config", "config.json"]) == 0
    assert not replies
    assert read_lines(root / "out.jsonl") == [prediction]
    manifest = json.loads((root / "run-logs/run_manifest.json").read_text())
    assert manifest["model"] == expected_model
    assert manifest["model_parameters"]["seed"] == 42


@pytest.mark.parametrize("action", ["revise", "retrieve"])
def test_full_client_agent_paths(batch, fixture_data, monkeypatch, action):
    root, _, args = batch
    monkeypatch.setenv("LLM_BASE_URL", "https://example.test/v1")
    monkeypatch.setenv("LLM_MODEL", "synthetic-model")
    draft, prediction = fixture_data("draft"), fixture_data("prediction")
    if action == "revise":
        replies = [draft, fixture_data("self_check")]
    else:
        replies = [prediction, {"action": "retrieve", "prediction": None,
                   "issues": ["Check the scope"], "query": "No experiments on other datasets"},
                   prediction, accept(prediction)]
    expected_calls = len(replies)
    requests = []

    def post(client, body):
        requests.append(json.loads(body))
        return {"choices": [{"message": {"content": json.dumps(replies.pop(0))},
                             "finish_reason": "stop"}]}

    monkeypatch.setattr(run.ChatCompletionsClient, "_post", post)
    assert run.main(args) == 0
    assert len(requests) == expected_calls and not replies
    assert read_lines(root / "out.jsonl") == [prediction]
    events = read_lines(root / "run-logs/events.jsonl")
    calls = [e for e in events if e["stage"] == "llm"]
    assert len(calls) == expected_calls
    assert len({e["details"]["call_id"] for e in calls}) == expected_calls
    assert read_lines(root / "run-logs/errors.jsonl") == []
    if action == "retrieve":
        assert len([e for e in events if e["stage"] == "retrieval"]) == 2
        assert json.loads(requests[-1]["messages"][-1]["content"])["allow_retrieval"] is False


def test_final_config_pins_endpoint_and_parameters(monkeypatch):
    monkeypatch.setenv("LLM_BASE_URL", "https://different.example/v1")
    monkeypatch.setenv("LLM_MODEL", "different-model")
    config = json.loads((run.ROOT / "config/gemini_final.json").read_text(encoding="utf-8"))
    client = run.build_client(config)
    assert client.endpoint.geturl() == "https://generativelanguage.googleapis.com/v1beta/openai"
    assert client.model == "gemini-4-hydrogen"
    assert client.parameters == {"max_tokens": 4096}
    assert client.timeout == 120
    assert client.max_retries == 0
    assert config["retrieval_top_k"] == 8
    assert config["max_additional_retrievals"] == 1
