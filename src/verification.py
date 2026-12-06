"""Determine the initial verdict using only the retrieved blocks."""

from src.contracts import ClaimInput, InputError, LLMClient, Prediction, RetrievalResult, Trace
from src.prediction import request_prediction


def verify_claim(
    item: ClaimInput, evidence: RetrievalResult, *, client: LLMClient, trace: Trace, call_id: str,
) -> Prediction:
    if (item["instance_id"], item["paper_id"]) != (evidence["instance_id"], evidence["paper_id"]):
        raise InputError("Retrieved evidence belongs to a different claim or paper")
    blocks = [candidate["block"] for candidate in evidence["candidates"]]
    return request_prediction(
        item, {"blocks": blocks}, blocks, "verification.txt",
        client=client, trace=trace, call_id=call_id,
    )
