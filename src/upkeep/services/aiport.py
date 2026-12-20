"""The one HTTP adapter of the AI port (A1, D-162): `POST {base_url}/api/runs` on the user's aiport
gateway. The only importer of httpx in `src/`. Never retries (only an invalid answer is retried,
by `services/meal_text`), never logs the key or the text.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from typing import Any, Literal

import httpx
from pydantic import BaseModel, ConfigDict, ValidationError

from upkeep.services.llm import AudioClip, LlmAnswer, LlmError, LlmMessage, Transcript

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
_STT_STATUS_CODES = {
    **_STATUS_CODES,
    413: "audio_too_large",
    415: "audio_unsupported",
    422: "audio_unsupported",
}
STT_CONTRACT = "1"


class _RunResult(BaseModel):
    """The fields of aiport's `RunResult` that Upkeep reads (a tolerant reader)."""

    model_config = ConfigDict(extra="ignore")

    output: str
    model: str
    id: str | None = None
    finish_reason: str | None = None


class _SttAnswer(BaseModel):
    """The fields of aiport's `SttTranscription` that Upkeep reads (a tolerant reader)."""

    model_config = ConfigDict(extra="ignore")

    contract_version: Literal[1]
    text: str
    profile: str
    engine: str
    id: str | None = None
    language: str | None = None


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
        stt_profile: str | None = None,
        stt_language: str | None = None,
        stt_timeout_seconds: int,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.model = model
        self.stt_profile = stt_profile
        self._stt_url = f"{base_url.rstrip('/')}/api/stt/transcriptions"
        self._stt_language = stt_language
        self._stt_timeout = httpx.Timeout(
            stt_timeout_seconds, connect=min(CONNECT_TIMEOUT_S, stt_timeout_seconds)
        )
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
        response = self._post(self._url, self._timeout, json=body, headers=headers)
        if response.status_code == 200:
            return self._answer(response)
        raise self._status_failure(response, _STATUS_CODES)

    def transcribe(self, clip: AudioClip) -> Transcript:
        """Send `clip` to aiport's speech-to-text and read the transcript; never retried (D-253)."""
        if self.stt_profile is None:
            raise LlmError("ai_config")
        data = {"profile": self.stt_profile}
        if self._stt_language:
            data["language"] = self._stt_language
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Accept": "application/json",
            "X-AIport-STT-Contract": STT_CONTRACT,
        }
        response = self._post(
            self._stt_url,
            self._stt_timeout,
            files={"file": ("audio", clip.data, clip.media_type)},
            data=data,
            headers=headers,
        )
        if response.status_code != 200:
            raise self._status_failure(response, _STT_STATUS_CODES)
        if response.headers.get("X-AIport-STT-Contract") != STT_CONTRACT:
            raise self._failure("ai_config", 200, "stt_contract_mismatch")
        try:
            result = _SttAnswer.model_validate_json(response.content)
        except ValidationError:
            raise self._failure("ai_failed", 200, None) from None
        return Transcript(result.text, result.profile, result.engine, result.language, result.id)

    def _post(self, url: str, timeout: httpx.Timeout, **request_kwargs: Any) -> httpx.Response:
        """The one POST with the one transport-error mapping."""
        try:
            with httpx.Client(timeout=timeout, transport=self._transport) as client:
                return client.post(url, **request_kwargs)
        except httpx.TimeoutException:
            raise self._failure("ai_timeout", None, None) from None
        except httpx.TransportError:
            raise self._failure("ai_unreachable", None, None) from None
        except httpx.HTTPError:
            raise self._failure("ai_failed", None, None) from None

    def _status_failure(self, response: httpx.Response, codes: dict[int, str]) -> LlmError:
        return self._failure(
            codes.get(response.status_code, "ai_failed"),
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
