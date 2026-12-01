"""Validate data against the official schemas and the referenced article."""

from copy import deepcopy
from functools import lru_cache
import json
from pathlib import Path, PureWindowsPath
from typing import Any

from jsonschema import Draft202012Validator

from src.contracts import (
    ClaimInput, InputError, Paper, PipelineError, Prediction, RetrievalResult,
    ValidationError,
)

SCHEMA_DIR = Path(__file__).resolve().parents[1] / "schemas"
SCHEMA_NAMES = {"paper", "claim_input", "prediction", "student_annotation", "review"}


def _object_without_duplicates(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError(f"duplicate JSON key: {key}")
        obj[key] = value
    return obj


def _reject_constant(value):
    raise ValueError(f"non-finite JSON number: {value}")


def _parse_json(text: str, location: str) -> dict[str, Any]:
    try:
        value = json.loads(text, object_pairs_hook=_object_without_duplicates,
                           parse_constant=_reject_constant)
        if not isinstance(value, dict):
            raise ValueError("expected a JSON object")
        json.dumps(value, allow_nan=False)  # Also reject overflow such as 1e999.
        return value
    except (ValueError, TypeError) as exc:
        raise InputError(f"{location}: {exc}") from exc


def read_json(path: Path) -> dict[str, Any]:
    try:
        return _parse_json(path.read_text(encoding="utf-8-sig"), str(path))
    except (OSError, UnicodeError) as exc:
        raise InputError(f"Cannot read {path}: {exc}") from exc


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    try:
        lines = path.read_text(encoding="utf-8-sig").splitlines()
    except (OSError, UnicodeError) as exc:
        raise InputError(f"Cannot read {path}: {exc}") from exc
    if not lines:
        raise InputError(f"{path}: no records")
    return [_parse_json(line, f"{path}:{number}")
            for number, line in enumerate(lines, 1)]


@lru_cache(maxsize=5)
def _schema(name: str) -> dict[str, Any]:
    if name not in SCHEMA_NAMES:
        raise InputError(f"Unknown schema: {name}")
    value = read_json(SCHEMA_DIR / f"{name}.schema.json")
    Draft202012Validator.check_schema(value)
    return value


def get_schema(name: str) -> dict[str, Any]:
    """Return a copy so callers cannot alter validation for later requests."""
    return deepcopy(_schema(name))


def check_schema(
    value: Any, schema: dict[str, Any], *,
    error_type: type[PipelineError] = ValidationError, label: str = "data",
) -> None:
    try:
        json.dumps(value, allow_nan=False)
    except (ValueError, TypeError) as exc:
        raise error_type(f"{label}: not finite JSON data: {exc}") from exc
    error = next(Draft202012Validator(schema).iter_errors(value), None)
    if error is not None:
        location = ".".join(str(part) for part in error.absolute_path) or "$"
        raise error_type(f"{label}.{location}: {error.message}")


def validate_paper(paper: Paper) -> None:
    check_schema(paper, _schema("paper"), error_type=InputError, label="paper")
    bids = [block["bid"] for block in paper["blocks"]]
    if len(bids) != len(set(bids)):
        raise InputError("paper.blocks: duplicate bid")


def validate_context(item: ClaimInput, paper: Paper) -> None:
    """Check in-memory identity without loading files or human annotations."""
    check_schema(item, _schema("claim_input"), error_type=InputError, label="input")
    validate_paper(paper)
    if item["paper_id"] != paper["paper_id"]:
        raise InputError("input.paper_id does not match paper.paper_id")


def resolve_article_path(article_path: str, *, repo_root: Path) -> Path:
    if Path(article_path).is_absolute() or PureWindowsPath(article_path).drive or PureWindowsPath(article_path).root:
        raise InputError("article_path must be relative to repo_root")
    root = repo_root.resolve()
    path = (root / article_path.replace("\\", "/")).resolve()
    if not path.is_relative_to(root):
        raise InputError("article_path points outside repo_root")
    if not path.is_file():
        raise InputError(f"article_path does not point to a file: {article_path}")
    return path


def validate_input(item: ClaimInput, paper: Paper, *, repo_root: Path) -> None:
    validate_context(item, paper)
    path = resolve_article_path(item["article_path"], repo_root=repo_root)
    if read_json(path) != paper:
        raise InputError("article_path content does not match the supplied paper")


def validate_prediction(
    prediction: Prediction, item: ClaimInput, paper: Paper, *,
    allowed_bids: set[str] | None = None,
) -> None:
    validate_context(item, paper)
    check_schema(prediction, _schema("prediction"), label="prediction")
    if prediction["instance_id"] != item["instance_id"]:
        raise ValidationError("prediction.instance_id does not match input.instance_id")
    bids = set(prediction["predicted_eids"])
    paper_bids = {block["bid"] for block in paper["blocks"]}
    if bids - paper_bids:
        raise ValidationError(f"Unknown paper bid: {sorted(bids - paper_bids)}")
    if allowed_bids is not None and bids - allowed_bids:
        raise ValidationError(f"Evidence outside supplied candidates: {sorted(bids - allowed_bids)}")


def validate_evidence(evidence: RetrievalResult, item: ClaimInput, paper: Paper) -> set[str]:
    """Check ranks, source identity and exact copies of retrieved blocks."""
    validate_context(item, paper)
    nonempty = {"type": "string", "minLength": 1}
    candidate = {
        "type": "object", "additionalProperties": False,
        "required": ["block", "rank", "score"],
        "properties": {
            "block": _schema("paper")["properties"]["blocks"]["items"],
            "rank": {"type": "integer", "minimum": 1},
            "score": {"type": ["number", "null"]},
        },
    }
    schema = {
        "type": "object", "additionalProperties": False,
        "required": ["instance_id", "paper_id", "query", "candidates"],
        "properties": {"instance_id": nonempty, "paper_id": nonempty,
                       "query": {"type": "string", "pattern": r"\S"},
                       "candidates": {"type": "array", "items": candidate}},
    }
    check_schema(evidence, schema, label="evidence")
    if evidence["instance_id"] != item["instance_id"] or evidence["paper_id"] != paper["paper_id"]:
        raise ValidationError("Evidence belongs to a different input or paper")
    blocks = {block["bid"]: block for block in paper["blocks"]}
    seen = set()
    for rank, candidate in enumerate(evidence["candidates"], 1):
        block = candidate["block"]
        bid = block["bid"]
        if bid in seen:
            raise ValidationError(f"Duplicate candidate: {bid}")
        if candidate["rank"] != rank:
            raise ValidationError("Candidate rank must match its position, starting at 1")
        if block != blocks.get(bid):
            raise ValidationError(f"Candidate {bid} is not an exact block of this paper")
        seen.add(bid)
    return seen


def index_records(records: list[dict[str, Any]], *, key: str = "instance_id", label: str = "records") -> dict[str, dict[str, Any]]:
    indexed = {}
    for number, record in enumerate(records, 1):
        value = record.get(key)
        if not isinstance(value, str) or not value.strip():
            raise InputError(f"{label}:{number}: missing or empty {key}")
        if value in indexed:
            raise InputError(f"{label}:{number}: duplicate {key} {value}")
        indexed[value] = record
    return indexed


def load_validation_inputs(path: Path, *, repo_root: Path) -> tuple[dict, dict]:
    """Read inputs for validation tools only, without the retrieval component."""
    items = index_records(read_jsonl(path), label=str(path))
    papers = {}
    for instance_id, item in items.items():
        check_schema(item, _schema("claim_input"), error_type=InputError, label=instance_id)
        paper = read_json(resolve_article_path(item["article_path"], repo_root=repo_root))
        validate_input(item, paper, repo_root=repo_root)
        papers[instance_id] = paper
    return items, papers


def validate_annotation(record: dict, item: ClaimInput, paper: Paper) -> None:
    validate_context(item, paper)
    check_schema(record, _schema("student_annotation"), label="annotation")
    _check_record_links(record, item, paper, "supporting_eids")
    if record["method"] == "manual" and record["changes_from_raw"]:
        raise ValidationError("manual must have empty changes_from_raw")
    if record["method"] == "final":
        if not record["reviewer_id"] or record["reviewer_id"] == record["annotator_id"]:
            raise ValidationError("final needs an independent reviewer")
        if record["review_status"] not in {"agreed", "resolved"}:
            raise ValidationError("final review_status must be agreed or resolved")


def validate_review(record: dict, item: ClaimInput, paper: Paper) -> None:
    validate_context(item, paper)
    check_schema(record, _schema("review"), label="review")
    _check_record_links(record, item, paper, "suggested_eids")
    if record["author_id"] == record["reviewer_id"]:
        raise ValidationError("Review must be performed by another participant")


def _check_record_links(record: dict, item: ClaimInput, paper: Paper, field: str) -> None:
    if record["instance_id"] != item["instance_id"]:
        raise ValidationError("Record instance_id does not match input")
    unknown = set(record.get(field, [])) - {block["bid"] for block in paper["blocks"]}
    if unknown:
        raise ValidationError(f"Unknown paper bid in {field}: {sorted(unknown)}")


def validate_file(kind: str, path: Path, *, repo_root: Path, inputs_path: Path | None = None) -> int:
    if kind == "paper":
        validate_paper(read_json(path))
        return 1
    if kind == "input":
        items, _ = load_validation_inputs(path, repo_root=repo_root)
        return len(items)
    validators = {"prediction": validate_prediction, "annotation": validate_annotation, "review": validate_review}
    if kind not in validators:
        raise InputError(f"Unknown validation kind: {kind}")
    if inputs_path is None:
        raise InputError(f"--inputs is required for {kind} to verify evidence references")
    items, papers = load_validation_inputs(inputs_path, repo_root=repo_root)
    records = index_records(read_jsonl(path), label=str(path))
    for instance_id, record in records.items():
        if instance_id not in items:
            raise ValidationError(f"Unknown instance_id: {instance_id}")
        validators[kind](record, items[instance_id], papers[instance_id])
    return len(records)
