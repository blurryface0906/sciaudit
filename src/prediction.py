"""Shared prediction request for the baseline and initial verdict."""

import json
from pathlib import Path
from typing import Any, cast

from src.contracts import Block, ClaimInput, LLMClient, Prediction, Trace, ValidationError


ROOT = Path(__file__).resolve().parents[1]


def request_prediction(
    item: ClaimInput, context: dict[str, Any], blocks: list[Block], prompt_name: str,
    *, client: LLMClient, trace: Trace, call_id: str,
) -> Prediction:
    prompt = (ROOT / "config/prompts" / prompt_name).read_text(encoding="utf-8").strip()
    schema = json.loads((ROOT / "schemas/prediction.schema.json").read_text(encoding="utf-8"))
    payload = {"instance_id": item["instance_id"], "claim": item["claim"], **context}
    messages = [
        {"role": "system", "content": prompt},
        {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
    ]
    prediction = client.complete_json(messages, schema=schema, call_id=call_id, trace=trace)
    if prediction["instance_id"] != item["instance_id"]:
        raise ValidationError("Prediction refers to another claim")
    if set(prediction["predicted_eids"]).difference(block["bid"] for block in blocks):
        raise ValidationError("Prediction cites a block outside the supplied context")
    return cast(Prediction, prediction)
