"""Offline replacements for the model client and event sink."""

from copy import deepcopy
from datetime import datetime, timezone
import json
from time import perf_counter
from typing import Any

from jsonschema import Draft202012Validator
from jsonschema.exceptions import ValidationError as SchemaValidationError

from src.contracts import ModelError, ModelOutputError, Trace


class MemoryTrace:
    def __init__(self, run_id: str = "test-run", instance_id: str = "SYNTH_C01"):
        self.run_id = run_id
        self.instance_id = instance_id
        self.events: list[dict[str, Any]] = []

    def __call__(
        self, stage: str, *, attempt: int, status: str,
        duration_ms: float, details: dict[str, Any],
    ) -> None:
        self.events.append({
            "run_id": self.run_id,
            "instance_id": self.instance_id,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "stage": stage,
            "attempt": attempt,
            "status": status,
            "duration_ms": duration_ms,
            "details": deepcopy(details),
        })


class FakeLLMClient:
    """Return scripted objects, raw JSON strings or raise scripted ModelError.

    Each invocation consumes one response, including invalid responses. No retry
    or network access is performed. Calls are recorded even when the queue is empty.
    """

    def __init__(self, responses: list[dict[str, Any] | str | ModelError]):
        self._responses = deepcopy(responses)
        self._position = 0
        self.calls: list[dict[str, Any]] = []

    @property
    def call_count(self) -> int:
        return len(self.calls)

    def complete_json(
        self, messages: list[dict[str, str]], *, schema: dict[str, Any],
        call_id: str, trace: Trace,
    ) -> dict[str, Any]:
        Draft202012Validator.check_schema(schema)
        start = perf_counter()
        self.calls.append(deepcopy({
            "messages": messages, "schema": schema, "call_id": call_id,
        }))
        details: dict[str, Any] = {
            "call_id": call_id, "messages": deepcopy(messages),
            "model": "fake", "parameters": {}, "raw_text": None,
            "parsed": None, "attempts": 1, "usage": None, "cost": None,
        }
        try:
            if self._position >= len(self._responses):
                raise ModelError("FakeLLMClient response queue is exhausted")
            response = self._responses[self._position]
            self._position += 1
            if isinstance(response, ModelError):
                raise response
            if isinstance(response, str):
                details["raw_text"] = response
                data = json.loads(response)
                # json.loads accepts NaN by default. Enforce JSON-compatible values.
                json.dumps(data, allow_nan=False)
            else:
                data = deepcopy(response)
                details["raw_text"] = json.dumps(data, ensure_ascii=False, allow_nan=False)
            if not isinstance(data, dict):
                raise ModelOutputError("Expected a JSON object")
            Draft202012Validator(schema).validate(data)
            details["parsed"] = deepcopy(data)
        except (ValueError, TypeError, SchemaValidationError, ModelError) as exc:
            error = exc if isinstance(exc, ModelError) else ModelOutputError(str(exc))
            details["error"] = {"type": type(error).__name__, "message": str(error)}
            trace("llm", attempt=1, status="error",
                  duration_ms=(perf_counter() - start) * 1000, details=details)
            if error is exc:
                raise
            raise error from exc
        trace("llm", attempt=1, status="ok",
              duration_ms=(perf_counter() - start) * 1000, details=details)
        return deepcopy(data)
