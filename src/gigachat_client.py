"""GigaChat OAuth authorization for the shared chat completions client."""

from http.client import HTTPException, HTTPSConnection
import os
import re
import ssl
from time import time
from typing import Any
from uuid import uuid4

from src.contracts import InputError, ModelError, ModelOutputError
from src.llm_client import ChatCompletionsClient, _parse_object


class GigaChatClient(ChatCompletionsClient):
    """Cache a personal-scope access token for this synchronous client."""

    def __init__(
        self, *, base_url: str | None = None, model: str | None = None,
        constrain_evidence_ids: bool = False, **settings: Any,
    ):
        if type(constrain_evidence_ids) is not bool:
            raise InputError("constrain_evidence_ids must be a boolean")
        self.constrain_evidence_ids = constrain_evidence_ids
        credentials = os.getenv("GIGACHAT_CREDENTIALS", "").strip()
        if not credentials:
            raise InputError("Set GIGACHAT_CREDENTIALS to the GigaChat Authorization Key")
        if not re.fullmatch(r"[A-Za-z0-9+/]+={0,2}", credentials):
            raise InputError("GIGACHAT_CREDENTIALS must contain the ready-made Authorization Key")

        context = ssl.create_default_context()
        if ca_bundle := os.getenv("GIGACHAT_CA_BUNDLE"):
            try:
                context.load_verify_locations(cafile=ca_bundle)
            except (OSError, ValueError):
                raise InputError("Cannot load GIGACHAT_CA_BUNDLE as a PEM CA bundle") from None
        super().__init__(
            base_url=base_url or "https://api.giga.chat/v1",
            model=model or "GigaChat-2-Max", ssl_context=context, **settings,
        )
        if (self.endpoint.scheme != "https"
                or self.endpoint.netloc.lower() not in {"api.giga.chat", "api.giga.chat:443"}
                or self.endpoint.path not in {"/v1", "/v1/"}):
            raise InputError("GigaChat requires the official HTTPS base_url https://api.giga.chat/v1")
        self._credentials = credentials
        self._access_token: str | None = None
        self._expires_at_ms = 0

    def _request_options(self, schema: dict[str, Any]) -> dict[str, Any]:
        return {"response_format": {"type": "json_schema", "schema": schema, "strict": True}}

    def _bearer_token(self) -> str:
        if self._access_token is not None and time() * 1000 + 30_000 < self._expires_at_ms:
            return self._access_token

        conn = HTTPSConnection(
            "ngw.devices.sberbank.ru", 9443, timeout=self.timeout, context=self._ssl_context,
        )
        try:
            conn.request(
                "POST", "/api/v2/oauth", body=b"scope=GIGACHAT_API_PERS",
                headers={
                    "Authorization": f"Basic {self._credentials}",
                    "Content-Type": "application/x-www-form-urlencoded",
                    "RqUID": str(uuid4()),
                },
            )
            response = conn.getresponse()
            if response.status != 200:
                raise ModelError(f"GigaChat OAuth failed (HTTP {response.status})")
            data = response.read()
        except (OSError, HTTPException) as exc:
            raise ModelError(f"GigaChat OAuth transport failure ({type(exc).__name__})") from None
        finally:
            conn.close()

        try:
            reply = _parse_object(data)
        except ModelOutputError:
            raise ModelOutputError("Invalid GigaChat OAuth JSON response") from None
        token, expires_at = reply.get("access_token"), reply.get("expires_at")
        if (not isinstance(token, str) or not re.fullmatch(r"[A-Za-z0-9._~+/-]+=*", token)
                or type(expires_at) is not int or expires_at <= int(time() * 1000)):
            raise ModelOutputError("Invalid GigaChat OAuth access_token or expires_at")
        self._access_token, self._expires_at_ms = token, expires_at
        return token
