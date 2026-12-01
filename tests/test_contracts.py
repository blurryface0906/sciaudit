"""Check interfaces and synthetic examples without implementing the pipeline."""

from copy import deepcopy
import hashlib
import importlib
import inspect
import json
from typing import get_args

from jsonschema import Draft202012Validator
import pytest

from src import contracts as c


@pytest.mark.parametrize("fixture_name,schema_name", [
    ("paper", "paper"), ("input", "claim_input"),
    ("draft", "prediction"), ("prediction", "prediction"),
])
def test_examples_match_official_schemas(fixture_data, official_schema, fixture_name, schema_name):
    schema = official_schema(schema_name)
    Draft202012Validator.check_schema(schema)
    Draft202012Validator(schema).validate(fixture_data(fixture_name))


@pytest.mark.parametrize("name", ["retrieval", "retrieval_partial", "retrieval_empty"])
def test_retrieval_references_full_original_blocks(fixture_data, name):
    paper, item, result = (fixture_data(n) for n in ["paper", "input", name])
    blocks = {block["bid"]: block for block in paper["blocks"]}
    assert len(blocks) == len(paper["blocks"])
    assert result["paper_id"] == paper["paper_id"] == item["paper_id"]
    assert result["instance_id"] == item["instance_id"]
    ids = [candidate["block"]["bid"] for candidate in result["candidates"]]
    assert len(ids) == len(set(ids))
    for rank, candidate in enumerate(result["candidates"], 1):
        assert candidate["rank"] == rank
        assert candidate["block"] == blocks[candidate["block"]["bid"]]


def test_input_path_and_jsonl(fixture_data, repo_root):
    item = fixture_data("input")
    assert json.loads((repo_root / item["article_path"]).read_text(encoding="utf-8")) == fixture_data("paper")
    lines = (repo_root / "tests/fixtures/contracts/inputs.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    assert json.loads(lines[0]) == item
    assert "predicted_eids" not in item and "verdict" not in item


def test_fixture_demonstrates_a_real_reference_correction(fixture_data):
    draft, final, check = (fixture_data(n) for n in ["draft", "prediction", "self_check"])
    blocks = {b["bid"]: b for b in fixture_data("paper")["blocks"]}
    assert draft["predicted_eids"] == ["b001"]
    assert "82.0" not in blocks["b001"]["text"]
    assert "82.0" in blocks["b003"]["text"]
    assert final["predicted_eids"] == ["b003"]
    assert check["prediction"] == final and final != draft
    assert check["action"] == "revise" and check["issues"] and check["query"] is None


def test_other_self_check_branches(fixture_data):
    accepted = fixture_data("self_check_accept")
    assert accepted == {"action": "accept", "prediction": fixture_data("prediction"),
                        "issues": [], "query": None}
    requested = fixture_data("self_check_retrieve")
    assert requested["action"] == "retrieve"
    assert requested["prediction"] is None and requested["query"].strip() and requested["issues"]


@pytest.mark.parametrize("type_name,schema_name", [
    ("Paper", "paper"), ("ClaimInput", "claim_input"), ("Prediction", "prediction"),
])
def test_typed_dict_keys_match_official_schema(official_schema, type_name, schema_name):
    typ = getattr(c, type_name)
    schema = official_schema(schema_name)
    assert typ.__required_keys__ == set(schema["required"])
    assert set(typ.__annotations__) == set(schema["properties"])


def test_nested_types_and_enums_match_official_schema(official_schema):
    paper = official_schema("paper")
    block = paper["properties"]["blocks"]["items"]
    claim = official_schema("claim_input")["properties"]["claim"]
    for typ, schema in [(c.Block, block), (c.Claim, claim), (c.PaperSource, paper["properties"]["source"])]:
        assert typ.__required_keys__ == set(schema.get("required", []))
        assert set(typ.__annotations__) == set(schema["properties"])
    prediction = official_schema("prediction")["properties"]
    assert set(get_args(c.Verdict)) == set(prediction["verdict"]["enum"])
    assert set(get_args(c.IssueTag)) == set(prediction["issue_tags"]["items"]["enum"])
    assert set(get_args(c.BlockKind)) == set(block["properties"]["kind"]["enum"])


def test_analysis_entities(fixture_data):
    analysis = fixture_data("analysis")
    assert set(analysis["entities"]) == set(c.ClaimEntities.__annotations__)
    assert analysis["query"] == fixture_data("input")["claim"]["text"]
    assert all(isinstance(values, list) for values in analysis["entities"].values())


@pytest.mark.parametrize("module,function,protocol", [
    ("paper_loader", "load_paper", c.PaperLoader),
    ("claim_analysis", "analyze_claim", c.ClaimAnalyzer),
    ("retrieval", "retrieve", c.Retriever),
    ("baseline", "run_baseline", c.Baseline),
    ("verification", "verify_claim", c.Verifier),
    ("self_check", "self_check", c.SelfChecker),
    ("validation", "validate_paper", c.PaperValidator),
    ("validation", "validate_input", c.InputValidator),
    ("validation", "validate_prediction", c.PredictionValidator),
])
def test_function_signatures_match_protocols(module, function, protocol):
    actual = inspect.signature(getattr(importlib.import_module(f"src.{module}"), function))
    expected = inspect.signature(protocol.__call__)
    expected = expected.replace(parameters=list(expected.parameters.values())[1:])
    assert actual == expected


def test_official_schemas_are_unmodified(repo_root):
    manifest = json.loads((repo_root / "docs/template_source.json").read_text(encoding="utf-8"))
    checked = 0
    for file in manifest["files"]:
        if not file["path"].startswith("schemas/"):
            continue
        content = (repo_root / file["path"]).read_bytes()
        digest = hashlib.sha1(b"blob " + str(len(content)).encode() + b"\0" + content).hexdigest()
        assert digest == file["git_blob_sha"]
        checked += 1
    assert checked == 5


def test_fixture_reader_returns_independent_objects(fixture_data):
    item = fixture_data("paper")
    before = deepcopy(item)
    item["blocks"][0]["text"] = "changed"
    assert fixture_data("paper") == before
