"""The HTTP adapters of the AI ports (A1, A2a, A2b, D-162, D-204, D-211): `AiportClient`
(`POST {base_url}/api/runs`), `AiportSttClient` (`POST {base_url}/api/stt/transcriptions`) and
`AiportProbe` (the connection test). The only importer of httpx in `src/`.
One private `_Gateway` holds what every call shares (URL join, Bearer header, timeouts, the status
table, the one log line). Never retries (only an invalid answer is retried, by `services/raw_inputs`),
never logs the key, the text or the audio.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from upkeep.services.llm import LlmAnswer, LlmError, LlmMessage
from upkeep.services.speech import Transcript

logger = logging.getLogger(__name__)

CONNECT_TIMEOUT_S = 10
STT_CONTRACT_HEADER = "X-AIport-STT-Contract"
STT_CONTRACT_VERSION = "1"
PROBE_PROMPT = "Reply with OK."
CHECK_MODELS = "models"
CHECK_RUN = "run"
CHECK_STT = "stt"
ALIAS_NOT_GRANTED = "alias_not_granted"
PROFILE_NOT_GRANTED = "profile_not_granted"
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
# The transcription call reads a few statuses differently (D-211): a file too large, in a format
# aiport does not read, or unreadable (a validation error on the `file` part). 422 also covers the
# `profile` and `language` fields (validated on the settings page): a rarer cause of the same code.
_STT_STATUS_CODES = {
    **_STATUS_CODES,
    413: "ai_audio_too_large",
    415: "ai_audio_unsupported",
    422: "ai_audio_unreadable",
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


class _Alias(BaseModel):
    model_config = ConfigDict(extra="ignore")

    alias: str


class _Catalog(BaseModel):
    model_config = ConfigDict(extra="ignore")

    models: list[_Alias]


class _Profile(BaseModel):
    model_config = ConfigDict(extra="ignore")

    profile: str


class _Limits(BaseModel):
    model_config = ConfigDict(extra="ignore")

    max_file_bytes: int | None = None
    media_types: list[str] = Field(default_factory=list)


class _Profiles(BaseModel):
    model_config = ConfigDict(extra="ignore")

    profiles: list[_Profile]
    limits: _Limits = Field(default_factory=_Limits)


@dataclass(frozen=True)
class Upload:
    """A multipart upload: the `file` part and the plain form fields."""

    data: bytes
    media_type: str
    fields: Mapping[str, str]


class _Transcription(BaseModel):
    """The fields of aiport's `SttTranscription` that Upkeep reads (a tolerant reader)."""

    model_config = ConfigDict(extra="ignore")

    id: str | None = None
    profile: str | None = None
    engine: str
    language: str | None = None
    text: str


class _Gateway:
    """What the calls to one aiport share: URL, credentials, timeouts, the status table."""

    def __init__(
        self,
        base_url: str,
        timeout_seconds: int,
        api_key: str,
        transport: httpx.BaseTransport | None,
    ) -> None:
        self._base = base_url.rstrip("/")
        self._timeout = httpx.Timeout(timeout_seconds, connect=min(CONNECT_TIMEOUT_S, timeout_seconds))
        self._api_key = api_key
        self._transport = transport

    def url(self, path: str) -> str:
        """`path` joined to the base URL."""
        return f"{self._base}{path}"

    def call(
        self,
        method: str,
        path: str,
        body: Mapping[str, object] | None = None,
        *,
        upload: Upload | None = None,
        statuses: Mapping[int, str] = _STATUS_CODES,
    ) -> httpx.Response:
        """One request (JSON `body`, or a multipart `upload`); the `200` response, or an `LlmError`
        for every failure."""
        headers = {"Authorization": f"Bearer {self._api_key}", "Accept": "application/json"}
        try:
            with httpx.Client(timeout=self._timeout, transport=self._transport) as client:
                if upload is None:
                    response = client.request(method, self.url(path), json=body, headers=headers)
                else:
                    response = client.request(
                        method,
                        self.url(path),
                        headers=headers,
                        files={"file": ("audio", upload.data, upload.media_type)},
                        data=dict(upload.fields),
                    )
        except httpx.TimeoutException:
            raise self.failure("ai_timeout", None, None) from None
        except httpx.TransportError:
            raise self.failure("ai_unreachable", None, None) from None
        except httpx.HTTPError:
            raise self.failure("ai_failed", None, None) from None
        if response.status_code == 200:
            return response
        raise self.failure(
            statuses.get(response.status_code, "ai_failed"),
            response.status_code,
            self._upstream_code(response),
        )

    @staticmethod
    def _upstream_code(response: httpx.Response) -> str | None:
        try:
            return _ErrorBody.model_validate_json(response.content).code
        except ValidationError:
            return None

    @staticmethod
    def failure(code: str, status: int | None, upstream: str | None) -> LlmError:
        """The `LlmError` of a failed call, with the one log line (code and statuses only)."""
        logger.warning("aiport call failed: code=%s status=%s upstream=%s", code, status, upstream)
        return LlmError(code, upstream)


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
        self.gateway = _Gateway(base_url, timeout_seconds, api_key, transport)

    def __repr__(self) -> str:
        return f"AiportClient(url={self.gateway.url('/api/runs')!r}, model={self.model!r})"

    def run(self, messages: Sequence[LlmMessage]) -> LlmAnswer:
        """Send `messages` and read the answer; every failure is an `LlmError`."""
        body = {
            "model": self.model,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
            "stream": False,
        }
        response = self.gateway.call("POST", "/api/runs", body)
        try:
            result = _RunResult.model_validate_json(response.content)
        except ValidationError:
            raise self.gateway.failure("ai_failed", 200, None) from None
        return LlmAnswer(result.output, result.model, result.id, result.finish_reason == "length")


class AiportSttClient:
    """Calls `POST /api/stt/transcriptions` (contract v1) of an aiport gateway; satisfies
    `services.speech.SpeechPort`. Never retries; the audio is only ever in memory."""

    def __init__(
        self,
        base_url: str,
        profile: str,
        language: str,
        timeout_seconds: int,
        api_key: str,
        *,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.profile = profile
        self.language = language
        self.gateway = _Gateway(base_url, timeout_seconds, api_key, transport)

    def __repr__(self) -> str:
        return (
            f"AiportSttClient(url={self.gateway.url('/api/stt/transcriptions')!r}, profile={self.profile!r})"
        )

    def transcribe(self, audio: bytes, media_type: str, language: str | None) -> Transcript:
        """Send `audio` and read the transcript; every failure is an `LlmError`."""
        fields = {"profile": self.profile, "language": language or self.language}
        response = self.gateway.call(
            "POST",
            "/api/stt/transcriptions",
            upload=Upload(audio, media_type, fields),
            statuses=_STT_STATUS_CODES,
        )
        if response.headers.get(STT_CONTRACT_HEADER) != STT_CONTRACT_VERSION:
            raise self.gateway.failure("ai_contract", 200, None)
        try:
            result = _Transcription.model_validate_json(response.content)
        except ValidationError:
            raise self.gateway.failure("ai_contract", 200, None) from None
        return Transcript(
            result.text, result.profile or self.profile, result.engine, result.language, result.id
        )


@dataclass(frozen=True)
class ProbeCheck:
    """One check of the connection test: `ok` None = not run; `code` is an `ai_*` code or
    `alias_not_granted` / `profile_not_granted`; `detail` carries the message parameters."""

    name: str
    ok: bool | None
    code: str | None = None
    detail: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class ProbeReport:
    """The checks in order: models, run, stt."""

    checks: tuple[ProbeCheck, ...]

    @property
    def passed(self) -> int:
        """How many checks succeeded."""
        return sum(1 for check in self.checks if check.ok)


class AiportProbe:
    """The « Tester la connexion » checks (D-204): the alias is granted, one tiny run answers,
    and (with a profile) the speech-to-text profile is granted. Writes nothing."""

    def __init__(
        self,
        base_url: str,
        model: str,
        timeout_seconds: int,
        api_key: str,
        stt_profile: str | None,
        *,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._model = model
        self._profile = stt_profile
        self._client = AiportClient(base_url, model, timeout_seconds, api_key, transport=transport)
        self._gateway = self._client.gateway

    def __repr__(self) -> str:
        return f"AiportProbe(model={self._model!r}, profile={self._profile!r})"

    def run(self) -> ProbeReport:
        """Every check, a failing one never hides the next."""
        return ProbeReport((self._models(), self._run(), self._stt()))

    def _models(self) -> ProbeCheck:
        try:
            granted = _Catalog.model_validate_json(self._gateway.call("GET", "/api/models").content)
        except LlmError as error:
            return ProbeCheck(CHECK_MODELS, False, error.code)
        except ValidationError:
            return ProbeCheck(CHECK_MODELS, False, "ai_failed")
        if self._model not in {entry.alias for entry in granted.models}:
            return ProbeCheck(CHECK_MODELS, False, ALIAS_NOT_GRANTED, {"model": self._model})
        return ProbeCheck(CHECK_MODELS, True, None, {"model": self._model})

    def _run(self) -> ProbeCheck:
        try:
            self._client.run([LlmMessage("user", PROBE_PROMPT)])
        except LlmError as error:
            return ProbeCheck(CHECK_RUN, False, error.code)
        return ProbeCheck(CHECK_RUN, True)

    def _stt(self) -> ProbeCheck:
        if self._profile is None:
            return ProbeCheck(CHECK_STT, None)
        try:
            response = self._gateway.call("GET", "/api/stt/profiles")
            if response.headers.get(STT_CONTRACT_HEADER) != STT_CONTRACT_VERSION:
                raise self._gateway.failure("ai_contract", 200, None)
            profiles = _Profiles.model_validate_json(response.content)
        except LlmError as error:
            return ProbeCheck(CHECK_STT, False, error.code)
        except ValidationError:
            return ProbeCheck(CHECK_STT, False, "ai_contract")
        if self._profile not in {entry.profile for entry in profiles.profiles}:
            return ProbeCheck(CHECK_STT, False, PROFILE_NOT_GRANTED, {"profile": self._profile})
        limits = profiles.limits
        detail = {
            "profile": self._profile,
            "size": str(round((limits.max_file_bytes or 0) / (1024 * 1024))),
            "types": ", ".join(limits.media_types),
        }
        return ProbeCheck(CHECK_STT, True, None, detail)
