"""One-pass verification against the full paper."""

from src.contracts import ClaimInput, InputError, LLMClient, Paper, Prediction, Trace
from src.prediction import request_prediction


def run_baseline(
    item: ClaimInput, paper: Paper, *, client: LLMClient, trace: Trace, call_id: str,
) -> Prediction:
    if item["paper_id"] != paper["paper_id"]:
        raise InputError("Claim refers to a different paper")
    return request_prediction(
        item, {"paper": paper}, paper["blocks"], "baseline.txt",
        client=client, trace=trace, call_id=call_id,
    )
