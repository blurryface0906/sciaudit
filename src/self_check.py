"""One model audit of a draft. The caller owns retries and additional retrieval."""

from copy import deepcopy
import hashlib
import json
from pathlib import Path
from time import perf_counter
from typing import Any, cast

from src.contracts import (
    ClaimInput, InputError, LLMClient, ModelError, ModelOutputError, Paper,
    PipelineError, Prediction, RetrievalResult, SelfCheckResult, Trace, ValidationError,
)
from src.prediction import complete_contextual_json
from src.validation import check_schema, get_schema, validate_evidence, validate_prediction

PROMPT_PATH = Path(__file__).resolve().parents[1] / "config/prompts/self_check.txt"


def result_schema(*, allow_retrieval: bool) -> dict[str, Any]:
    """Describe only the actions permitted for this particular call."""
    text = {"type": "string", "pattern": r"\S"}
    properties = {"action": {"type": "string"},
                  "prediction": {"oneOf": [get_schema("prediction"), {"type": "null"}]},
                  "issues": {"type": "array", "items": text},
                  "query": {"oneOf": [text, {"type": "null"}]}}
    variants = [
        {"properties": {"action": {"const": "accept"}, "prediction": {"type": "object"},
                        "issues": {"maxItems": 0}, "query": {"type": "null"}}},
        {"properties": {"action": {"const": "revise"}, "prediction": {"type": "object"},
                        "issues": {"minItems": 1}, "query": {"type": "null"}}},
    ]
    if allow_retrieval:
        variants.append({"properties": {"action": {"const": "retrieve"},
                         "prediction": {"type": "null"}, "issues": {"minItems": 1},
                         "query": text}})
    return {"$schema": "https://json-schema.org/draft/2020-12/schema",
            "type": "object", "additionalProperties": False,
            "required": list(properties), "properties": properties, "oneOf": variants}


def self_check(
    item: ClaimInput, paper: Paper, evidence: RetrievalResult, draft: Prediction, *,
    client: LLMClient, trace: Trace, call_id: str, allow_retrieval: bool,
) -> SelfCheckResult:
    started = perf_counter()
    phase = "validation"
    details: dict[str, Any] = {"call_id": call_id, "allow_retrieval": allow_retrieval}
    try:
        if type(allow_retrieval) is not bool or not isinstance(call_id, str) or not call_id.strip():
            raise InputError("allow_retrieval must be bool and call_id must be nonempty")
        allowed = validate_evidence(evidence, item, paper)
        validate_prediction(draft, item, paper, allowed_bids=allowed)
        details.update({"draft": deepcopy(draft), "evidence": deepcopy(evidence),
                        "validated_bids": sorted(allowed)})
        trace("validation", attempt=1, status="ok",
              duration_ms=(perf_counter() - started) * 1000,
              details={"call_id": call_id, "checked": ["input", "paper", "candidates", "draft"],
                       "validated_bids": sorted(allowed)})
        phase = "self_check"
        try:
            prompt = PROMPT_PATH.read_text(encoding="utf-8")
        except (OSError, UnicodeError) as exc:
            raise InputError(f"Cannot read self-check prompt: {exc}") from exc
        details["prompt_sha256"] = hashlib.sha256(prompt.encode()).hexdigest()
        payload = {"instance_id": item["instance_id"], "paper_id": item["paper_id"],
                   "claim": deepcopy(item["claim"]), "candidates": deepcopy(evidence["candidates"]),
                   "draft": deepcopy(draft), "allow_retrieval": allow_retrieval}
        schema = result_schema(allow_retrieval=allow_retrieval)
        # Keep our own schema for validation even if an adapter mutates its arguments.
        result = complete_contextual_json(
            client,
            [{"role": "system", "content": prompt},
             {"role": "user", "content": json.dumps(payload, ensure_ascii=False, allow_nan=False)}],
            schema=deepcopy(schema), instance_id=item["instance_id"], bids=sorted(allowed),
            call_id=call_id, trace=trace, self_check=True,
        )
        check_schema(result, schema, error_type=ModelOutputError, label="self_check")
        if result["action"] != "retrieve":
            try:
                validate_prediction(result["prediction"], item, paper, allowed_bids=allowed)
            except ValidationError as exc:
                raise ModelOutputError(f"Invalid self-check prediction: {exc}") from exc
            if result["action"] == "accept" and result["prediction"] != draft:
                raise ModelOutputError("accept must preserve the draft exactly")
            if result["action"] == "revise" and result["prediction"] == draft:
                raise ModelOutputError("revise must change the draft")
        details["result"] = deepcopy(result)
        details["changed_fields"] = (
            [key for key in draft if draft[key] != result["prediction"][key]]
            if result["prediction"] is not None else []
        )
        trace("self_check", attempt=1, status="ok",
              duration_ms=(perf_counter() - started) * 1000, details=deepcopy(details))
        return cast(SelfCheckResult, deepcopy(result))
    except (PipelineError, TimeoutError) as exc:
        details["error"] = {"type": type(exc).__name__, "message": str(exc)}
        trace(phase, attempt=1, status="error",
              duration_ms=(perf_counter() - started) * 1000, details=deepcopy(details))
        if isinstance(exc, TimeoutError):
            raise ModelError("Self-check model request timed out") from exc
        raise
