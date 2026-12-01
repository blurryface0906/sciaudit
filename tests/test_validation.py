from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys

import pytest

from src.contracts import InputError, ValidationError
from src.validation import (
    get_schema, read_json, read_jsonl, resolve_article_path, validate_evidence,
    validate_file, validate_input, validate_paper, validate_prediction,
)


def test_valid_objects_and_current_directory_independence(fixture_data, repo_root, tmp_path, monkeypatch):
    paper, item, prediction = (fixture_data(n) for n in ["paper", "input", "prediction"])
    before = deepcopy((paper, item, prediction))
    monkeypatch.chdir(tmp_path)
    assert validate_paper(paper) is None
    assert validate_input(item, paper, repo_root=repo_root) is None
    assert validate_prediction(prediction, item, paper, allowed_bids={"b003"}) is None
    assert (paper, item, prediction) == before


def test_repeated_bid_rejected(fixture_data):
    paper = fixture_data("paper")
    paper["blocks"].append(deepcopy(paper["blocks"][0]))
    with pytest.raises(InputError, match="duplicate bid"):
        validate_paper(paper)


@pytest.mark.parametrize("field,value", [
    ("confidence", float("nan")), ("confidence", float("inf")),
    ("confidence", -0.1), ("confidence", 1.1), ("confidence", True),
    ("verdict", "error"), ("predicted_eids", ["b003", "b003"]),
    ("predicted_eids", ["missing"]), ("issue_tags", ["invented"]),
    ("instance_id", "someone_else"),
])
def test_invalid_predictions(fixture_data, field, value):
    prediction = fixture_data("prediction")
    prediction[field] = value
    with pytest.raises(ValidationError):
        validate_prediction(prediction, fixture_data("input"), fixture_data("paper"))


def test_candidate_allowlist_and_empty_evidence(fixture_data):
    item, paper, prediction = (fixture_data(n) for n in ["input", "paper", "prediction"])
    with pytest.raises(ValidationError, match="outside supplied"):
        validate_prediction(prediction, item, paper, allowed_bids=set())
    prediction.update(verdict="insufficient", predicted_eids=[])
    validate_prediction(prediction, item, paper, allowed_bids=set())


def test_wrong_paper_and_wrong_file_content(fixture_data, repo_root):
    item, paper = fixture_data("input"), fixture_data("paper")
    paper["paper_id"] = "different"
    with pytest.raises(InputError, match="paper_id"):
        validate_input(item, paper, repo_root=repo_root)
    paper = fixture_data("paper")
    paper["blocks"][0]["text"] = "modified"
    with pytest.raises(InputError, match="content does not match"):
        validate_input(item, paper, repo_root=repo_root)


@pytest.mark.parametrize("path", ["../outside.json", "C:\\other\\paper.json", "missing.json", "/outside.json", "C:paper.json", "\\rooted.json"])
def test_invalid_article_paths(tmp_path, path):
    with pytest.raises(InputError):
        resolve_article_path(path, repo_root=tmp_path)


def test_schema_copy_cannot_change_later_validation(fixture_data):
    schema = get_schema("prediction")
    schema["properties"]["verdict"]["enum"].append("anything")
    prediction = fixture_data("prediction")
    prediction["verdict"] = "anything"
    with pytest.raises(ValidationError):
        validate_prediction(prediction, fixture_data("input"), fixture_data("paper"))


@pytest.mark.parametrize("text", ['{"x":1,"x":2}', '{"x":NaN}', '{"x":1e999}', "[]", "broken"])
def test_strict_json_reader(tmp_path, text):
    path = tmp_path / "bad.json"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(InputError):
        read_json(path)


@pytest.mark.parametrize("text", ["", "\n", '{}\n\n', '{}\nbroken'])
def test_empty_or_malformed_jsonl(tmp_path, text):
    path = tmp_path / "bad.jsonl"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(InputError):
        read_jsonl(path)


def test_evidence_does_not_accept_edited_blocks(fixture_data):
    evidence = fixture_data("retrieval")
    evidence["candidates"][0]["block"]["text"] = "Invented evidence"
    with pytest.raises(ValidationError, match="exact block"):
        validate_evidence(evidence, fixture_data("input"), fixture_data("paper"))


@pytest.mark.parametrize("fault", ["duplicate", "rank", "score", "instance", "paper"])
def test_invalid_retrieval_structure(fixture_data, fault):
    evidence = fixture_data("retrieval")
    if fault == "duplicate":
        evidence["candidates"][1] = deepcopy(evidence["candidates"][0])
        evidence["candidates"][1]["rank"] = 2
    elif fault == "rank":
        evidence["candidates"][0]["rank"] = 2
    elif fault == "score":
        evidence["candidates"][0]["score"] = float("inf")
    else:
        evidence[f"{fault}_id"] = "wrong"
    with pytest.raises(ValidationError):
        validate_evidence(evidence, fixture_data("input"), fixture_data("paper"))


def test_file_validation_rejects_duplicate_ids(fixture_data, repo_root, tmp_path):
    path = tmp_path / "duplicates.jsonl"
    item = fixture_data("input")
    path.write_text((json.dumps(item) + "\n") * 2, encoding="utf-8")
    with pytest.raises(InputError, match="duplicate instance_id"):
        validate_file("input", path, repo_root=repo_root)


def test_validation_cli_from_other_directory(repo_root, tmp_path, fixture_data):
    script = repo_root / "scripts/validate.py"
    cmd = [sys.executable, str(script), "--kind", "input", "--path", "tests/fixtures/contracts/inputs.jsonl"]
    result = subprocess.run(cmd, cwd=tmp_path, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    prediction_path = tmp_path / "predictions.jsonl"
    prediction = fixture_data("prediction")
    prediction["predicted_eids"] = ["missing"]
    prediction_path.write_text(json.dumps(prediction) + "\n", encoding="utf-8")
    result = subprocess.run([sys.executable, str(script), "--kind", "prediction", "--path", str(prediction_path),
                             "--inputs", "tests/fixtures/contracts/inputs.jsonl"], cwd=tmp_path, capture_output=True, text=True)
    assert result.returncode == 1
    assert "Unknown paper bid" in result.stderr
    assert "Traceback" not in result.stderr


def test_prediction_cli_requires_context(repo_root):
    result = subprocess.run([sys.executable, str(repo_root / "scripts/validate.py"), "--kind", "prediction",
                             "--path", "tests/fixtures/contracts/prediction.json"], capture_output=True, text=True)
    assert result.returncode == 1 and "--inputs is required" in result.stderr
