"""Synchronous client for an OpenAI-compatible chat completions endpoint."""

from http.client import HTTPConnection, HTTPException, HTTPSConnection
import json
import math
import os
from ssl import SSLContext
from time import perf_counter, sleep
from typing import Any
from urllib.parse import urlsplit

from jsonschema import Draft202012Validator

from src.contracts import ContextLimitError, InputError, ModelError, ModelOutputError, Trace


class _TemporaryError(ModelError):
    """The same request can be retried after a transport or service failure."""


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key")
        result[key] = value
    return result


def _parse_object(text: str | bytes) -> dict[str, Any]:
    try:
        obj = json.loads(text, object_pairs_hook=_unique_object)
        if not isinstance(obj, dict):
            raise ModelOutputError("Expected a JSON object")
        json.dumps(obj, allow_nan=False)
    except (ValueError, UnicodeError) as exc:
        raise ModelOutputError("Invalid JSON object") from exc
    return obj


class ChatCompletionsClient:
    """Set LLM_BASE_URL (including the API prefix), LLM_MODEL and optionally LLM_API_KEY."""

    def __init__(
        self, *, base_url: str | None = None, model: str | None = None,
        temperature: float | None = 0.0, seed: int | None = None,
        max_tokens: int = 1024, timeout: float = 60.0, max_retries: int = 1,
        ssl_context: SSLContext | None = None,
    ):
        self.endpoint = urlsplit(base_url or os.getenv("LLM_BASE_URL", ""))
        self.model = model or os.getenv("LLM_MODEL")
        if (self.endpoint.scheme not in {"https", "http"} or not self.endpoint.hostname
                or self.endpoint.username is not None or self.endpoint.query or self.endpoint.fragment):
            raise InputError("Expected an HTTP(S) LLM_BASE_URL without credentials or query")
        if not self.model:
            raise InputError("Set LLM_MODEL or pass model")
        if max_retries < 0 or max_tokens < 1 or timeout <= 0 or not math.isfinite(timeout):
            raise InputError("Invalid token limit, timeout or retry count")
        self.timeout = timeout
        self.max_retries = max_retries
        self._ssl_context = ssl_context
        self.parameters = {"max_tokens": max_tokens}
        if temperature is not None:
            self.parameters["temperature"] = temperature
        if seed is not None:
            self.parameters["seed"] = seed

    def _bearer_token(self) -> str | None:
        return os.getenv("LLM_API_KEY")

    def _request_options(self, schema: dict[str, Any]) -> dict[str, Any]:
        """Return provider-specific request parameters for this response schema."""
        return {}

    def _post(self, body: bytes) -> dict[str, Any]:
        headers = {"Content-Type": "application/json"}
        if key := self._bearer_token():
            headers["Authorization"] = f"Bearer {key}"
        connection_type = HTTPSConnection if self.endpoint.scheme == "https" else HTTPConnection
        options = {"context": self._ssl_context} if self._ssl_context is not None else {}
        conn = connection_type(self.endpoint.hostname, self.endpoint.port, timeout=self.timeout, **options)
        try:
            path = self.endpoint.path.rstrip("/") + "/chat/completions"
            conn.request("POST", path, body=body, headers=headers)
            response = conn.getresponse()
            status, data = response.status, response.read()
        except (OSError, HTTPException) as exc:
            raise _TemporaryError(f"Transport failure ({type(exc).__name__})") from exc
        finally:
            conn.close()

        if status in {400, 413, 422}:
            error_text = data.lower()
            if status == 413 or any(marker in error_text for marker in (
                b"context_length_exceeded", b"maximum context length", b"context window",
                b"context length", b"too many input tokens",
            )):
                raise ContextLimitError(f"Request exceeds context limit (HTTP {status})")
        if status in {408, 429, 500, 502, 503, 504}:
            raise _TemporaryError(f"Temporary service failure (HTTP {status})")
        if not 200 <= status < 300:
            raise ModelError(f"Model request failed (HTTP {status})")
        return _parse_object(data)

    def complete_json(
        self, messages: list[dict[str, str]], *, schema: dict[str, Any],
        call_id: str, trace: Trace, prompt_schema: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        # Include the schema in the prompt so endpoints without constrained decoding work too.
        instruction = "Return one JSON object matching this schema: " + json.dumps(
            schema if prompt_schema is None else prompt_schema,
        )
        actual = [dict(message) for message in messages]
        if actual and actual[0]["role"] == "system":
            actual[0]["content"] += "\n" + instruction
        else:
            actual.insert(0, {"role": "system", "content": instruction})
        parameters = {**self.parameters, **self._request_options(schema)}
        body = json.dumps({"model": self.model, "messages": actual, **parameters}).encode()
        validator = Draft202012Validator(schema)
        for attempt in range(1, self.max_retries + 2):
            start = perf_counter()
            details = {
                "call_id": call_id, "messages": actual, "model": self.model,
                "parameters": {**parameters, "base_url": self.endpoint.geturl(),
                               "timeout": self.timeout, "max_retries": self.max_retries,
                               "requested_model": self.model},
                "attempts": attempt, "raw_text": None, "parsed": None, "usage": None, "cost": None,
            }
            try:
                reply = self._post(body)
                details["model"] = reply.get("model") or self.model
                usage = reply.get("usage")
                details["usage"] = usage
                details["cost"] = usage.get("cost") if isinstance(usage, dict) else None
                choices = reply.get("choices")
                if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
                    raise ModelOutputError("Missing chat completion choice")
                choice = choices[0]
                message = choice.get("message")
                if not isinstance(message, dict):
                    raise ModelOutputError("Missing assistant message")
                content = message.get("content")
                details["raw_text"] = content if isinstance(content, str) else message.get("refusal")
                if message.get("refusal") or choice.get("finish_reason") != "stop":
                    raise ModelOutputError("Refused, incomplete or unsupported completion")
                if not isinstance(content, str):
                    raise ModelOutputError("Expected text in assistant message")
                result = _parse_object(content)
                details["parsed"] = result
                if not validator.is_valid(result):
                    raise ModelOutputError("Model output does not match the requested schema")
            except ModelError as exc:
                retry = isinstance(exc, _TemporaryError) and attempt <= self.max_retries
                details["error"] = {"type": type(exc).__name__, "message": str(exc)}
                trace("llm", attempt=attempt, status="retry" if retry else "error",
                      duration_ms=(perf_counter() - start) * 1000, details=details)
                if not retry:
                    raise
                sleep(min(attempt, 5))
            else:
                trace("llm", attempt=attempt, status="ok",
                      duration_ms=(perf_counter() - start) * 1000, details=details)
                return result
