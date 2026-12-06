"""Bounded retrieval -> verification -> self-check orchestration.

The verifier follows the existing Gosha-owned contract. Its default implementation
is resolved at call time; tests can inject a synthetic verifier without an API.
"""

from copy import deepcopy
from pathlib import Path
from time import perf_counter

from src import verification
from src.claim_analysis import analyze_claim
from src.contracts import (
    ClaimInput, InputError, LLMClient, ModelError, Paper, PipelineError, Prediction,
    RetrievalResult, Trace, ValidationError, Verifier,
)
from src.paper_loader import load_paper
from src.retrieval import retrieve
from src.self_check import self_check
from src.validation import (
    check_schema, get_schema, validate_evidence, validate_input, validate_prediction,
)


def merge_evidence(
    first: RetrievalResult, second: RetrievalResult, *,
    item: ClaimInput, paper: Paper, top_k: int,
) -> RetrievalResult:
    """Keep first occurrence, score and order, then append new second-search hits."""
    if type(top_k) is not int or top_k < 1:
        raise InputError("top_k must be a positive integer")
    for batch in (first, second):
        validate_evidence(batch, item, paper)
        if len(batch["candidates"]) > top_k:
            raise ValidationError("Retrieval returned more than top_k candidates")
    combined: RetrievalResult = {
        "instance_id": item["instance_id"], "paper_id": paper["paper_id"],
        "query": second["query"], "candidates": [],
    }
    seen = set()
    for candidate in first["candidates"] + second["candidates"]:
        bid = candidate["block"]["bid"]
        if bid not in seen:
            seen.add(bid)
            copied = deepcopy(candidate)
            copied["rank"] = len(combined["candidates"]) + 1
            combined["candidates"].append(copied)
    validate_evidence(combined, item, paper)
    return combined


def run_agent(
    item: ClaimInput, *, repo_root: Path, client: LLMClient, trace: Trace,
    call_id: str, top_k: int = 8, max_additional_retrievals: int = 1,
    verifier: Verifier | None = None,
) -> Prediction:
    """Return only the final Prediction; intermediate objects go to trace.

    Accepts neither human annotations nor gold evidence. No files are written and
    no transport retries are added here. The caller owns the run and output files.
    """
    started = perf_counter()
    phase, attempt = "validation", 1
    verify = verification.verify_claim if verifier is None else verifier

    def emit(stage, details, duration_ms=0.0, status="ok", event_attempt=None):
        trace(stage, attempt=attempt if event_attempt is None else event_attempt, status=status, duration_ms=duration_ms,
              details=deepcopy({"call_id": call_id, **details}))

    def search(query, search_number):
        tick = perf_counter()
        result = retrieve(paper, item, query=query, top_k=top_k)
        validate_evidence(result, item, paper)
        if len(result["candidates"]) > top_k:
            raise ValidationError("Retrieval returned more than top_k candidates")
        emit("retrieval", {"evidence": result}, (perf_counter() - tick) * 1000, event_attempt=search_number)
        return result

    try:
        if not isinstance(call_id, str) or not call_id.strip():
            raise InputError("call_id must be a nonempty string")
        if type(top_k) is not int or top_k < 1:
            raise InputError("top_k must be a positive integer")
        if type(max_additional_retrievals) is not int or max_additional_retrievals not in (0, 1):
            raise InputError("max_additional_retrievals must be 0 or 1")
        check_schema(item, get_schema("claim_input"), error_type=InputError, label="input")
        item = deepcopy(item)
        paper = load_paper(item["article_path"], repo_root=repo_root)
        validate_input(item, paper, repo_root=repo_root)
        emit("validation", {"checked": ["input", "paper"], "paper_id": paper["paper_id"]})
        phase = "claim_analysis"
        tick = perf_counter()
        analysis = analyze_claim(item)
        emit(phase, {"analysis": analysis}, (perf_counter() - tick) * 1000)
        phase = "retrieval"
        evidence = search(analysis["query"], 1)

        for attempt in range(1, max_additional_retrievals + 2):
            phase = "verification"
            allowed = validate_evidence(evidence, item, paper)
            tick = perf_counter()
            try:
                draft = verify(deepcopy(item), deepcopy(evidence), client=client,
                               trace=trace, call_id=f"{call_id}:verify:{attempt}")
            except NotImplementedError as exc:
                raise PipelineError("verification.verify_claim is not implemented yet") from exc
            validate_prediction(draft, item, paper, allowed_bids=allowed)
            emit(phase, {"draft": draft, "evidence": evidence}, (perf_counter() - tick) * 1000)
            phase = "self_check"
            checked = self_check(
                item, paper, evidence, draft, client=client, trace=trace,
                call_id=f"{call_id}:self_check:{attempt}",
                allow_retrieval=attempt <= max_additional_retrievals,
            )
            if checked["action"] != "retrieve":
                phase = "validation"
                final = checked["prediction"]
                validate_prediction(final, item, paper, allowed_bids=allowed)
                emit(phase, {"checked": ["final_prediction"], "validated_bids": sorted(allowed)})
                emit("final", {"prediction": final}, (perf_counter() - started) * 1000)
                return deepcopy(final)
            if attempt > max_additional_retrievals:
                raise ValidationError("Additional retrieval budget exceeded")
            phase = "retrieval"
            # Raw results of both searches remain distinct trace events.
            additional = search(checked["query"], attempt + 1)
            evidence = merge_evidence(evidence, additional, item=item, paper=paper, top_k=top_k)
            emit("evidence_merge", {"evidence": evidence})
    except (PipelineError, TimeoutError) as exc:
        emit("agent", {"failed_stage": phase, "error": {"type": type(exc).__name__, "message": str(exc)}},
             (perf_counter() - started) * 1000, status="error")
        if isinstance(exc, TimeoutError):
            raise ModelError(f"Agent {phase} timed out") from exc
        raise
    raise PipelineError("Agent finished without a prediction")
