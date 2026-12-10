"""Exercise GigaChat through the real CLI and shared client with fake HTTP."""

from copy import deepcopy
import json
import os
from pathlib import Path
import ssl
from unittest.mock import Mock
from uuid import UUID

import pytest
from jsonschema import Draft202012Validator

import run
from src import agent
from src.baseline import run_baseline
from src.claim_analysis import analyze_claim
from src.contracts import InputError, ModelError, ModelOutputError
from src.gigachat_client import GigaChatClient
from src.llm_client import ChatCompletionsClient
from src.paper_loader import load_paper
from src.prediction import complete_contextual_json
from src.retrieval import retrieve
from src.self_check import result_schema
from src.validation import read_jsonl, validate_input
from src.verification import verify_claim
from tests.fakes import MemoryTrace
from tests.test_llm_client import response


CREDENTIALS = "c3ludGhldGljOmNyZWRlbnRpYWxz"
ACCESS_TOKEN = "synthetic-oauth-token"
NOW = 1_800_000_000
MODEL_VERSION = "GigaChat-2-Max:2.0.30.01"
USAGE = {"prompt_tokens": 69, "completion_tokens": 8, "total_tokens": 77}


@pytest.fixture
def transport(monkeypatch):
    monkeypatch.setenv("GIGACHAT_CREDENTIALS", CREDENTIALS)
    monkeypatch.delenv("GIGACHAT_CA_BUNDLE", raising=False)
    monkeypatch.setenv("LLM_API_KEY", "existing-provider-key")
    monkeypatch.setattr("src.gigachat_client.time", lambda: NOW)
    oauth, generation = Mock(), Mock()
    monkeypatch.setattr("src.gigachat_client.HTTPSConnection", oauth)
    monkeypatch.setattr("src.llm_client.HTTPSConnection", generation)
    oauth.return_value.getresponse.return_value = response({
        "access_token": ACCESS_TOKEN, "expires_at": (NOW + 100) * 1000,
    })
    generation.return_value.getresponse.return_value = completion("{}")
    return oauth, generation


def completion(content, reason="stop"):
    return response({
        "model": MODEL_VERSION, "usage": USAGE,
        "choices": [{"finish_reason": reason, "message": {"content": content}}],
    })


def complete(client, trace):
    return client.complete_json([], schema={"type": "object"}, call_id="synthetic", trace=trace)


def test_oauth_request_and_tls(transport, monkeypatch):
    oauth, generation = transport
    context = ssl.create_default_context()
    load_ca = Mock()
    monkeypatch.setattr(context, "load_verify_locations", load_ca)
    monkeypatch.setattr("src.gigachat_client.ssl.create_default_context", lambda: context)
    monkeypatch.setenv("GIGACHAT_CA_BUNDLE", "/synthetic/ca.pem")
    trace = MemoryTrace()
    assert complete(GigaChatClient(timeout=120), trace) == {}
    load_ca.assert_called_once_with(cafile="/synthetic/ca.pem")
    assert context.check_hostname and context.verify_mode == ssl.CERT_REQUIRED
    oauth.assert_called_once_with("ngw.devices.sberbank.ru", 9443, timeout=120, context=context)
    generation.assert_called_once_with("api.giga.chat", None, timeout=120, context=context)
    request = oauth.return_value.request.call_args
    assert request.args == ("POST", "/api/v2/oauth")
    assert request.kwargs["body"] == b"scope=GIGACHAT_API_PERS"
    headers = request.kwargs["headers"]
    assert headers["Authorization"] == f"Basic {CREDENTIALS}"
    assert headers["Content-Type"] == "application/x-www-form-urlencoded"
    assert UUID(headers["RqUID"]).version == 4
    request = generation.return_value.request.call_args
    assert request.args == ("POST", "/v1/chat/completions")
    assert request.kwargs["headers"]["Authorization"] == f"Bearer {ACCESS_TOKEN}"
    assert os.environ["LLM_API_KEY"] == "existing-provider-key"
    oauth.return_value.close.assert_called_once()
    generation.return_value.close.assert_called_once()


@pytest.mark.parametrize("credentials", [None, "", "   ", "Basic dummy"])
def test_missing_or_invalid_credentials(monkeypatch, credentials):
    if credentials is None:
        monkeypatch.delenv("GIGACHAT_CREDENTIALS", raising=False)
    else:
        monkeypatch.setenv("GIGACHAT_CREDENTIALS", credentials)
    with pytest.raises(InputError, match="GIGACHAT_CREDENTIALS"):
        GigaChatClient()


def test_bad_ca_bundle(transport, tmp_path, monkeypatch):
    monkeypatch.setenv("GIGACHAT_CA_BUNDLE", str(tmp_path / "missing.pem"))
    with pytest.raises(InputError, match="GIGACHAT_CA_BUNDLE"):
        GigaChatClient()


@pytest.mark.parametrize("base_url", [
    "http://api.giga.chat/v1",
    "https://example.test/v1",
    "https://api.giga.chat.example.test/v1",
    "https://api.giga.chat:8443/v1",
    "https://api.giga.chat/v2",
])
def test_unofficial_endpoint_rejected(transport, base_url):
    oauth, generation = transport
    with pytest.raises(InputError, match="HTTPS"):
        GigaChatClient(base_url=base_url)
    oauth.assert_not_called()
    generation.assert_not_called()


@pytest.mark.parametrize(("status", "data", "error", "match"), [
    (401, CREDENTIALS.encode(), ModelError, "HTTP 401"),
    (503, ACCESS_TOKEN.encode(), ModelError, "HTTP 503"),
    (200, b"broken JSON", ModelOutputError, "OAuth JSON"),
    (200, b"{}", ModelOutputError, "access_token or expires_at"),
    (200, b'{"access_token":"token","expires_at":true}', ModelOutputError, "expires_at"),
    (200, b'{"access_token":"token","expires_at":1800000000}', ModelOutputError, "expires_at"),
    (200, b'{"access_token":"bad token","expires_at":1800000100000}', ModelOutputError, "access_token"),
])
def test_oauth_failure(transport, status, data, error, match):
    oauth, generation = transport
    oauth.return_value.getresponse.return_value = Mock(status=status, read=Mock(return_value=data))
    trace = MemoryTrace()
    with pytest.raises(error, match=match):
        complete(GigaChatClient(), trace)
    oauth.return_value.close.assert_called_once()
    generation.assert_not_called()
    assert trace.events[0]["status"] == "error"
    assert CREDENTIALS not in json.dumps(trace.events)
    assert ACCESS_TOKEN not in json.dumps(trace.events)


def test_oauth_transport_failure(transport):
    oauth, generation = transport
    oauth.return_value.getresponse.side_effect = TimeoutError(CREDENTIALS)
    trace = MemoryTrace()
    with pytest.raises(ModelError, match="OAuth transport failure"):
        complete(GigaChatClient(), trace)
    oauth.return_value.close.assert_called_once()
    generation.assert_not_called()
    assert CREDENTIALS not in json.dumps(trace.events)


def test_token_cached_and_refreshed_before_expiry(transport, monkeypatch):
    oauth, generation = transport
    client, trace = GigaChatClient(), MemoryTrace()
    complete(client, trace)
    monkeypatch.setattr("src.gigachat_client.time", lambda: NOW + 69)
    complete(client, trace)
    assert oauth.call_count == 1

    monkeypatch.setattr("src.gigachat_client.time", lambda: NOW + 70)
    new_token = "refreshed-oauth-token"
    oauth.return_value.getresponse.return_value = response({
        "access_token": new_token, "expires_at": (NOW + 170) * 1000,
    })
    complete(client, trace)
    assert oauth.call_count == 2
    requests = oauth.return_value.request.call_args_list
    assert requests[0].kwargs["headers"]["RqUID"] != requests[1].kwargs["headers"]["RqUID"]
    assert [r.kwargs["headers"]["Authorization"] for r in generation.return_value.request.call_args_list] == [
        f"Bearer {ACCESS_TOKEN}", f"Bearer {ACCESS_TOKEN}", f"Bearer {new_token}",
    ]


@pytest.mark.parametrize("reply,error", [
    (response({"error": ACCESS_TOKEN}, 401), ModelError),
    (completion("invalid JSON"), ModelOutputError),
    (completion("[]"), ModelOutputError),
    (completion("{}", reason="length"), ModelOutputError),
])
def test_generation_failure(transport, reply, error):
    _, generation = transport
    generation.return_value.getresponse.return_value = reply
    trace = MemoryTrace()
    with pytest.raises(error):
        complete(GigaChatClient(max_retries=0), trace)
    generation.assert_called_once()
    assert trace.events[0]["status"] == "error"
    assert ACCESS_TOKEN not in json.dumps(trace.events)


@pytest.mark.parametrize(("content", "message"), [
    ("```json\n{}\n```\nExplanation: synthetic response", "Invalid JSON object"),
    ('{"value":"wrong type"}', "does not match the requested schema"),
])
def test_structured_output_still_validates_locally(transport, content, message):
    _, generation = transport
    generation.return_value.getresponse.return_value = completion(content)
    trace = MemoryTrace()
    schema = {"type": "object", "required": ["value"], "properties": {"value": {"type": "integer"}}}
    with pytest.raises(ModelOutputError, match=message):
        GigaChatClient().complete_json([], schema=schema, call_id="synthetic", trace=trace)
    generation.assert_called_once()
    assert trace.events[0]["status"] == "error"
    assert trace.events[0]["details"]["raw_text"] == content


@pytest.mark.parametrize("method", ["baseline", "agent"])
def test_gigachat_development_cli(method, transport, fixture_data, official_schema, tmp_path):
    oauth, generation = transport
    replies = [fixture_data("prediction")]
    if method == "agent":
        replies.append(fixture_data("self_check_accept"))
    generation.return_value.getresponse.side_effect = [completion(json.dumps(item)) for item in replies]
    output = tmp_path / "output.jsonl"
    log_dir = tmp_path / "logs"
    assert run.main([
        "--method", method, "--stage", "development", "--config", "config/gigachat_dev.json",
        "--input", "tests/fixtures/contracts/inputs.jsonl", "--output", str(output),
        "--log-dir", str(log_dir),
    ]) == 0
    assert json.loads(output.read_text()) == replies[0]
    manifest = json.loads((log_dir / "run_manifest.json").read_text())
    assert manifest["stage"] == "development"
    assert manifest["client_class"] == "GigaChatClient"
    assert manifest["model_parameters"] == {"max_tokens": 4096}
    events = [json.loads(line) for line in (log_dir / "events.jsonl").read_text().splitlines()]
    calls = [event["details"] for event in events if event["stage"] == "llm"]
    assert len(calls) == len(replies)
    assert all(call["model"] == MODEL_VERSION and call["usage"] == USAGE for call in calls)
    schemas = [official_schema("prediction")]
    if method == "agent":
        schemas.append(result_schema(allow_retrieval=True))
    for request, call, schema, reply in zip(
        generation.return_value.request.call_args_list, calls, schemas, replies, strict=True,
    ):
        expected = {"type": "json_schema", "schema": schema, "strict": True}
        assert json.loads(request.kwargs["body"])["response_format"] == expected
        assert call["parameters"]["response_format"] == expected
        assert call["raw_text"] == json.dumps(reply)
    oauth.assert_called_once()
    for path in [output, *log_dir.iterdir()]:
        logged = path.read_text()
        assert CREDENTIALS not in logged
        assert ACCESS_TOKEN not in logged
        assert "existing-provider-key" not in logged


@pytest.mark.parametrize("provider", [{}, {"provider": "openai_compatible"}])
def test_openai_compatible_provider(provider, transport, monkeypatch):
    oauth, generation = transport
    monkeypatch.setenv("LLM_BASE_URL", "https://example.test/v1")
    monkeypatch.setenv("LLM_MODEL", "legacy-model")
    client = run.build_client(provider)
    assert type(client) is ChatCompletionsClient
    assert client.model == "legacy-model"
    complete(client, MemoryTrace())
    oauth.assert_not_called()
    request = generation.return_value.request.call_args
    assert request.kwargs["headers"]["Authorization"] == "Bearer existing-provider-key"
    assert "response_format" not in json.loads(request.kwargs["body"])


@pytest.mark.parametrize("provider", ["unknown", None, []])
def test_unknown_provider(provider):
    with pytest.raises(InputError, match="Unknown provider"):
        run.build_client({"provider": provider})


@pytest.mark.parametrize("config_name, constrained", [
    ("gigachat_evidence_dev.json", True), ("gigachat_dev.json", False),
])
def test_baseline_schema_includes_all_mixed_format_ids(
    config_name, constrained, transport, fixture_data, official_schema, repo_root,
):
    _, generation = transport
    config = json.loads((run.ROOT / "config" / config_name).read_text())
    client = run.build_client(config)
    item = next(item for item in read_jsonl(repo_root / "tests/fixtures/gigachat_acceptance/inputs.jsonl")
                if item["instance_id"] == "SYNTH_GIGA_WIDE_C01")
    paper = load_paper(item["article_path"], repo_root=repo_root)
    ids = ["b001", "p0004-b003", "appendix:table-A"] + [f"note_{n:04d}" for n in range(300)]
    reply = {
        **fixture_data("prediction"), "instance_id": item["instance_id"],
        "predicted_eids": ["p0004-b003"], "rationale_short": "The outlet reached 12 °C after 5 min.",
    }
    generation.return_value.getresponse.return_value = completion(json.dumps(reply))
    trace = MemoryTrace()
    assert run_baseline(item, paper, client=client, trace=trace, call_id="wide") == reply

    body = json.loads(generation.return_value.request.call_args.kwargs["body"])
    sent = body["response_format"]["schema"]
    original = official_schema("prediction")
    assert body["messages"][0]["content"].endswith(json.dumps(original))
    if constrained:
        assert sent["properties"]["predicted_eids"]["items"]["enum"] == ids
        assert sent["properties"]["instance_id"]["enum"] == [item["instance_id"]]
    else:
        assert sent == original
    assert trace.events[0]["details"]["parameters"]["response_format"] == body["response_format"]


def test_acceptance_fixtures_have_intended_retrieval_contexts(repo_root):
    source = repo_root / "tests/fixtures/gigachat_acceptance/inputs.jsonl"
    contexts = {}
    for item in read_jsonl(source):
        paper = load_paper(item["article_path"], repo_root=repo_root)
        validate_input(item, paper, repo_root=repo_root)
        initial = retrieve(paper, item, query=analyze_claim(item)["query"])
        contexts[item["paper_id"]] = {c["block"]["bid"] for c in initial["candidates"]}
        if item["paper_id"] == "SYNTH_GIGA_RETRIEVE":
            additional = retrieve(paper, item, query="ZEPHYRLEDGER")
            assert {c["block"]["bid"] for c in additional["candidates"]} == {"overview-8", "p0004-b003"}
    assert "p0004-b003" in contexts["SYNTH_GIGA_NORMAL"]
    assert {"summary-A", "p0004-b003"} <= contexts["SYNTH_GIGA_REVISE"]
    assert contexts["SYNTH_GIGA_RETRIEVE"] == {f"overview-{n}" for n in range(1, 9)}
    assert not contexts["SYNTH_GIGA_EMPTY"]
    assert "p0004-b003" in contexts["SYNTH_GIGA_WIDE"]


@pytest.mark.parametrize("context, bad_fields", [
    ("retrieval", {}),
    ("retrieval_empty", {}),
    ("retrieval_empty", {"predicted_eids": ["p0004-b003"]}),
    ("retrieval_empty", {"instance_id": "SYNTH_OTHER"}),
])
def test_empty_evidence_respects_verification_context(transport, fixture_data, context, bad_fields):
    _, generation = transport
    item, evidence, prediction = (
        fixture_data(name) for name in ("input", context, "prediction")
    )
    item["instance_id"] = evidence["instance_id"] = "SYNTH_EMPTY_C03"
    prediction.update(instance_id=item["instance_id"], verdict="insufficient", predicted_eids=[])
    prediction.update(bad_fields)
    generation.return_value.getresponse.return_value = completion(json.dumps(prediction))
    trace = MemoryTrace()
    client = GigaChatClient(constrain_evidence_ids=True)
    if bad_fields:
        with pytest.raises(ModelOutputError, match="does not match the requested schema"):
            verify_claim(item, evidence, client=client, trace=trace, call_id="empty")
    else:
        assert verify_claim(item, evidence, client=client, trace=trace, call_id="empty") == prediction
    schema = trace.events[0]["details"]["parameters"]["response_format"]["schema"]
    eids = schema["properties"]["predicted_eids"]
    if context == "retrieval_empty":
        assert eids["maxItems"] == 0
        assert "enum" not in eids["items"]
    else:
        assert eids["items"]["enum"] == ["b003", "b001"]
        assert eids.get("minItems", 0) == 0
    generation.assert_called_once()


@pytest.mark.parametrize("invalid_bid", ["c003", "b005"])
def test_verification_rejects_id_outside_context_without_repair(transport, fixture_data, invalid_bid):
    _, generation = transport
    prediction = fixture_data("prediction")
    prediction["predicted_eids"] = [invalid_bid]
    generation.return_value.getresponse.return_value = completion(json.dumps(prediction))
    trace = MemoryTrace()
    with pytest.raises(ModelOutputError, match="does not match the requested schema"):
        verify_claim(
            fixture_data("input"), fixture_data("retrieval"),
            client=GigaChatClient(constrain_evidence_ids=True), trace=trace, call_id="unknown-id",
        )
    details = trace.events[0]["details"]
    assert details["parsed"]["predicted_eids"] == [invalid_bid]
    assert details["parameters"]["response_format"]["schema"]["properties"]["predicted_eids"][
        "items"
    ]["enum"] == ["b003", "b001"]
    generation.assert_called_once()


def test_dynamic_schemas_follow_retrieval_and_merge(transport, fixture_data, repo_root, monkeypatch):
    _, generation = transport
    first = fixture_data("retrieval_partial")
    second = fixture_data("retrieval")
    searches = iter([first, second])
    monkeypatch.setattr(agent, "retrieve", lambda *args, **kwargs: next(searches))

    prediction = fixture_data("prediction")
    replies = [fixture_data(name) for name in (
        "draft", "self_check_retrieve", "prediction", "self_check_accept",
    )]
    generation.return_value.getresponse.side_effect = [completion(json.dumps(reply)) for reply in replies]
    trace = MemoryTrace()
    assert agent.run_agent(
        fixture_data("input"), repo_root=repo_root, trace=trace, call_id="merge",
        client=GigaChatClient(constrain_evidence_ids=True),
    ) == prediction
    merges = [event for event in trace.events if event["stage"] == "evidence_merge"]
    assert len(merges) == 1
    merged = merges[0]["details"]["evidence"]["candidates"]
    assert [candidate["block"]["bid"] for candidate in merged] == ["b001", "b003"]
    checks = [event["details"]["result"] for event in trace.events if event["stage"] == "self_check"]
    assert [check["action"] for check in checks] == ["retrieve", "accept"]
    assert checks[-1]["prediction"] == replies[2]
    calls = [e["details"] for e in trace.events if e["stage"] == "llm"]
    for i, (call, ids) in enumerate(zip(
        calls, [["b001"], ["b001"], ["b001", "b003"], ["b001", "b003"]], strict=True,
    )):
        schema = call["parameters"]["response_format"]["schema"]
        if i % 2:
            schema = schema["properties"]["prediction"]["oneOf"][0]
        assert schema["properties"]["predicted_eids"]["items"]["enum"] == ids
        assert schema["properties"]["instance_id"]["enum"] == ["SYNTH_C01"]


def test_dynamic_self_check_revision_reaches_final_prediction(
    transport, fixture_data, repo_root, monkeypatch,
):
    _, generation = transport
    evidence = fixture_data("retrieval")
    monkeypatch.setattr(agent, "retrieve", lambda *args, **kwargs: evidence)
    draft, revision = (fixture_data(name) for name in ("draft", "self_check"))
    generation.return_value.getresponse.side_effect = [
        completion(json.dumps(reply)) for reply in (draft, revision)
    ]
    trace = MemoryTrace()
    final = agent.run_agent(
        fixture_data("input"), repo_root=repo_root, trace=trace, call_id="revise",
        client=GigaChatClient(constrain_evidence_ids=True),
    )
    assert final == revision["prediction"] and final != draft
    calls = [e["details"] for e in trace.events if e["stage"] == "llm"]
    properties = calls[1]["parameters"]["response_format"]["schema"]["properties"]
    assert properties["prediction"]["oneOf"][0]["properties"]["predicted_eids"]["items"][
        "enum"
    ] == ["b001", "b003"]
    assert [e["details"]["prediction"] for e in trace.events if e["stage"] == "final"] == [final]


@pytest.mark.parametrize("annotations", ["original", "changed", "absent", "unreadable"])
def test_dynamic_schema_ignores_human_annotations(
    annotations, transport, fixture_data, tmp_path, monkeypatch,
):
    _, generation = transport
    item, paper, evidence, prediction, accepted = (
        fixture_data(name) for name in ("input", "paper", "retrieval", "prediction", "self_check_accept")
    )
    item["article_path"] = "paper.json"
    (tmp_path / "paper.json").write_text(json.dumps(paper), encoding="utf-8")
    submission = tmp_path / "data/submission"
    submission.mkdir(parents=True)
    filenames = {"manual.jsonl", "final_annotations.jsonl", "reviews.jsonl"}
    for filename in filenames:
        path = submission / filename
        if annotations == "unreadable":
            path.mkdir()
        elif annotations != "absent":
            record = {"instance_id": f"annotation_{annotations}", "supporting_eids": [annotations]}
            path.write_text(json.dumps(record) + "\n", encoding="utf-8")

    original_open = Path.open

    def reject_annotation_reads(path, *args, **kwargs):
        if path.name in filenames:
            raise AssertionError(f"Runtime opened an annotation file: {path.name}")
        return original_open(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", reject_annotation_reads)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(agent, "retrieve", lambda *args, **kwargs: evidence)
    generation.return_value.getresponse.side_effect = [
        completion(json.dumps(reply)) for reply in (prediction, prediction, accepted)
    ]
    trace = MemoryTrace()
    client = GigaChatClient(constrain_evidence_ids=True)
    assert run_baseline(item, paper, client=client, trace=trace, call_id="full") == prediction
    assert agent.run_agent(
        item, repo_root=tmp_path, trace=trace, call_id="subset", client=client,
    ) == prediction

    schemas = [event["details"]["parameters"]["response_format"]["schema"]
               for event in trace.events if event["stage"] == "llm"]
    baseline, verification, checked = schemas
    nested = checked["properties"]["prediction"]["oneOf"][0]
    for schema, ids in (
        (baseline, ["b001", "b003", "b005"]),
        (verification, ["b003", "b001"]),
        (nested, ["b001", "b003"]),
    ):
        properties = schema["properties"]
        assert properties["predicted_eids"]["items"]["enum"] == ids
        assert properties["instance_id"]["enum"] == ["SYNTH_C01"]


@pytest.mark.parametrize("self_check", [False, True])
def test_contextual_schema_never_mutates_input(transport, official_schema, self_check):
    _, generation = transport
    schema = result_schema(allow_retrieval=True) if self_check else official_schema("prediction")
    original = deepcopy(schema)
    trace = MemoryTrace()
    with pytest.raises(ModelOutputError):
        complete_contextual_json(
            GigaChatClient(constrain_evidence_ids=True), [], schema=schema,
            instance_id="SYNTH_ISOLATED", bids=[], call_id="immutability", trace=trace,
            self_check=self_check,
        )
    assert schema == original
    sent = json.loads(generation.return_value.request.call_args.kwargs["body"])["response_format"]["schema"]
    assert sent != original
    Draft202012Validator.check_schema(sent)
