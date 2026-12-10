"""Shared prediction request for the baseline and initial verdict."""

from copy import deepcopy
import json
from pathlib import Path
from typing import Any, cast

from src.contracts import Block, ClaimInput, LLMClient, Prediction, Trace, ValidationError
from src.llm_client import ChatCompletionsClient


ROOT = Path(__file__).resolve().parents[1]


def complete_contextual_json(
    client: LLMClient, messages: list[dict[str, str]], *, schema: dict[str, Any],
    instance_id: str, bids: list[str], call_id: str, trace: Trace, self_check: bool = False,
) -> dict[str, Any]:
    """Constrain the response schema of opted-in clients while preserving the prompt."""
    if (not isinstance(client, ChatCompletionsClient)
            or getattr(client, "constrain_evidence_ids", False) is not True):
        return client.complete_json(messages, schema=schema, call_id=call_id, trace=trace)
    result = deepcopy(schema)
    prediction = result["properties"]["prediction"]["oneOf"][0] if self_check else result
    properties = prediction["properties"]
    properties["instance_id"]["enum"] = [instance_id]
    evidence = properties["predicted_eids"]
    if bids:
        evidence["items"]["enum"] = list(dict.fromkeys(bids))
    else:
        evidence["maxItems"] = 0
    return client.complete_json(
        messages, schema=result, prompt_schema=schema, call_id=call_id, trace=trace,
    )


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
    prediction = complete_contextual_json(
        client, messages, schema=schema, instance_id=item["instance_id"],
        bids=[block["bid"] for block in blocks], call_id=call_id, trace=trace,
    )
    if prediction["instance_id"] != item["instance_id"]:
        raise ValidationError("Prediction refers to another claim")
    if set(prediction["predicted_eids"]).difference(block["bid"] for block in blocks):
        raise ValidationError("Prediction cites a block outside the supplied context")
    return cast(Prediction, prediction)
