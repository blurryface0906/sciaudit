"""Load a structured article and validate it against the official schema."""

import json
from pathlib import Path
from typing import cast

from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError, ValidationError as SchemaValidationError

from src.contracts import InputError, Paper, PipelineError


_SCHEMA_PATH = Path(__file__).resolve().parents[1] / "schemas" / "paper.schema.json"


def _reject_constant(value: str) -> None:
    raise ValueError(f"{value} is not valid JSON")


def load_paper(article_path: str, *, repo_root: Path) -> Paper:
    if not isinstance(article_path, str) or not article_path.strip():
        raise InputError("article_path must be a nonempty relative path")
    path = Path(article_path)
    if path.is_absolute():
        raise InputError("article_path must be relative to repo_root")

    try:
        root = repo_root.resolve()
        path = (root / path).resolve()
        if not path.is_relative_to(root):
            raise InputError("article_path points outside repo_root")
        paper = json.loads(path.read_text(encoding="utf-8"), parse_constant=_reject_constant)
    except (OSError, RuntimeError, ValueError) as exc:
        raise InputError(f"Cannot read paper {article_path!r}: {exc}") from exc

    try:
        schema = json.loads(_SCHEMA_PATH.read_text(encoding="utf-8"), parse_constant=_reject_constant)
        if not isinstance(schema, dict):
            raise ValueError("Expected a JSON object")
        Draft202012Validator.check_schema(schema)
    except (OSError, ValueError, SchemaError) as exc:
        raise PipelineError(f"Cannot load the official paper schema: {exc}") from exc

    try:
        Draft202012Validator(schema).validate(paper)
    except SchemaValidationError as exc:
        location = ".".join(map(str, exc.absolute_path)) or "<root>"
        raise InputError(f"Invalid paper at {location}: {exc.message}") from exc

    bids = set()
    for block in paper["blocks"]:
        bid = block["bid"]
        if bid in bids:
            raise InputError(f"Duplicate bid: {bid!r}")
        bids.add(bid)
    return cast(Paper, paper)
