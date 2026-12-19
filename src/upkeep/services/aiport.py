"""The one HTTP adapter of the AI port (A1, A2, D-162): `POST {base_url}/api/runs`, `GET /api/models`
and `GET /api/stt/profiles` on the user's aiport gateway. The only importer of httpx in `src/`.
Never retries (only an invalid answer is retried, by `services/meal_text`), never logs the key or
the text.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence

import httpx
from pydantic import BaseModel, ConfigDict, ValidationError

from upkeep.domain.aiport_settings import AiportConfig
from upkeep.services.llm import LlmAnswer, LlmError, LlmMessage
from upkeep.services.stt import SttProfiles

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


class _Model(BaseModel):
    model_config = ConfigDict(extra="ignore")

    alias: str


class _Models(BaseModel):
    model_config = ConfigDict(extra="ignore")

    models: list[_Model]


class _Limits(BaseModel):
    model_config = ConfigDict(extra="ignore")

    max_file_bytes: int
    max_audio_seconds: int
    timeout_seconds: int
    media_types: list[str]


class _Profile(BaseModel):
    model_config = ConfigDict(extra="ignore")

    profile: str


class _SttProfiles(BaseModel):
    model_config = ConfigDict(extra="ignore")

    limits: _Limits
    profiles: list[_Profile]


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
        root = base_url.rstrip("/")
        self._url = f"{root}/api/runs"
        self._models_url = f"{root}/api/models"
        self._stt_profiles_url = f"{root}/api/stt/profiles"
        self._timeout = httpx.Timeout(timeout_seconds, connect=min(CONNECT_TIMEOUT_S, timeout_seconds))
        self._api_key = api_key
        self._transport = transport

    @classmethod
    def from_config(cls, config: AiportConfig) -> AiportClient:
        """The client of an effective configuration that is `llm_ready` or `stt_ready`."""
        if not (config.base_url and config.api_key):
            raise ValueError("an aiport client needs a URL and a key")
        return cls(config.base_url, config.model or "", config.timeout_seconds, config.api_key)

    def __repr__(self) -> str:
        return f"AiportClient(url={self._url!r}, model={self.model!r})"

    def run(self, messages: Sequence[LlmMessage]) -> LlmAnswer:
        """Send `messages` and read the answer; every failure is an `LlmError`."""
        body = {
            "model": self.model,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
            "stream": False,
        }
        return self._answer(self._call("POST", self._url, body))

    def models(self) -> tuple[str, ...]:
        """The model aliases granted to the key (`GET /api/models`, no paid run)."""
        response = self._call("GET", self._models_url, None)
        try:
            found = _Models.model_validate_json(response.content)
        except ValidationError:
            raise self._failure("ai_failed", 200, None) from None
        return tuple(model.alias for model in found.models)

    def stt_profiles(self) -> SttProfiles:
        """The transcription profiles granted to the key and the limits (`GET /api/stt/profiles`)."""
        response = self._call("GET", self._stt_profiles_url, None)
        try:
            found = _SttProfiles.model_validate_json(response.content)
        except ValidationError:
            raise self._failure("ai_failed", 200, None) from None
        limits = found.limits
        return SttProfiles(
            limits.max_file_bytes,
            limits.max_audio_seconds,
            limits.timeout_seconds,
            tuple(limits.media_types),
            tuple(item.profile for item in found.profiles),
        )

    def _call(self, method: str, url: str, body: dict[str, object] | None) -> httpx.Response:
        """One request with the bearer key; a `200` response, else an `LlmError`."""
        headers = {"Authorization": f"Bearer {self._api_key}", "Accept": "application/json"}
        if body is not None:
            headers["Content-Type"] = "application/json"
        try:
            with httpx.Client(timeout=self._timeout, transport=self._transport) as client:
                response = client.request(method, url, json=body, headers=headers)
        except httpx.TimeoutException:
            raise self._failure("ai_timeout", None, None) from None
        except httpx.TransportError:
            raise self._failure("ai_unreachable", None, None) from None
        except httpx.HTTPError:
            raise self._failure("ai_failed", None, None) from None
        if response.status_code == 200:
            return response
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
