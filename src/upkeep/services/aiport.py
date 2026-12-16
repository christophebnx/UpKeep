"""The one HTTP adapter of the AI port (A1, D-162): `POST {base_url}/api/runs` on the user's aiport
gateway. The only importer of httpx in `src/`. Never retries (only an invalid answer is retried,
by `services/meal_text`), never logs the key or the text.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence

import httpx
from pydantic import BaseModel, ConfigDict, ValidationError

from upkeep.services.llm import LlmAnswer, LlmError, LlmMessage

logger = logging.getLogger(__name__)

CONNECT_TIMEOUT_S = 10
_STATUS_CODES = {
    401: "ai_auth",
    403: "ai_config",
    404: "ai_config",
    422: "ai_config",
    429: "ai_busy",
    502: "ai_unavailable",
    503: "ai_unavailable",
    400: "ai_refused",
    504: "ai_timeout",
}


class _RunResult(BaseModel):
    """The fields of aiport's `RunResult` that Upkeep reads (a tolerant reader)."""

    model_config = ConfigDict(extra="ignore")

    output: str
    model: str
    id: str | None = None
    finish_reason: str | None = None


class _ErrorBody(BaseModel):
    model_config = ConfigDict(extra="ignore")

    code: str


class AiportClient:
    """Calls `POST /api/runs` of an aiport gateway; satisfies `services.llm.LlmPort`."""

    def __init__(
        self,
        base_url: str,
        model: str,
        timeout_seconds: int,
        api_key: str,
        *,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.model = model
        self._url = f"{base_url.rstrip('/')}/api/runs"
        self._timeout = httpx.Timeout(timeout_seconds, connect=min(CONNECT_TIMEOUT_S, timeout_seconds))
        self._api_key = api_key
        self._transport = transport

    def __repr__(self) -> str:
        return f"AiportClient(url={self._url!r}, model={self.model!r})"

    def run(self, messages: Sequence[LlmMessage]) -> LlmAnswer:
        """Send `messages` and read the answer; every failure is an `LlmError`."""
        body = {
            "model": self.model,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
            "stream": False,
        }
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        try:
            with httpx.Client(timeout=self._timeout, transport=self._transport) as client:
                response = client.post(self._url, json=body, headers=headers)
        except httpx.TimeoutException:
            raise self._failure("ai_timeout", None, None) from None
        except httpx.TransportError:
            raise self._failure("ai_unreachable", None, None) from None
        except httpx.HTTPError:
            raise self._failure("ai_failed", None, None) from None
        if response.status_code == 200:
            return self._answer(response)
        raise self._failure(
            _STATUS_CODES.get(response.status_code, "ai_failed"),
            response.status_code,
            self._upstream_code(response),
        )

    def _answer(self, response: httpx.Response) -> LlmAnswer:
        try:
            result = _RunResult.model_validate_json(response.content)
        except ValidationError:
            raise self._failure("ai_failed", 200, None) from None
        return LlmAnswer(result.output, result.model, result.id, result.finish_reason == "length")

    @staticmethod
    def _upstream_code(response: httpx.Response) -> str | None:
        try:
            return _ErrorBody.model_validate_json(response.content).code
        except ValidationError:
            return None

    @staticmethod
    def _failure(code: str, status: int | None, upstream: str | None) -> LlmError:
        logger.warning("aiport call failed: code=%s status=%s upstream=%s", code, status, upstream)
        return LlmError(code, upstream)
