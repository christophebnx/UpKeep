"""The AI port (A1, D-162; its error serves every aiport call, A2b, D-211): the messages sent, the
answer read, the error codes, and the protocol an adapter implements. No I/O here;
`services/aiport` is the one adapter, tests pass a fake.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

LLM_ERROR_CODES: tuple[str, ...] = (
    "ai_unreachable",
    "ai_timeout",
    "ai_auth",
    "ai_config",
    "ai_busy",
    "ai_unavailable",
    "ai_refused",
    "ai_failed",
    "ai_contract",
    "ai_audio_too_large",
    "ai_audio_unsupported",
    "ai_audio_unreadable",
)


@dataclass(frozen=True)
class LlmMessage:
    """One message: role `system`, `user` or `assistant`."""

    role: str
    content: str


@dataclass(frozen=True)
class LlmAnswer:
    """What the AI answered: its text, the model alias used, the run id, and whether it was cut."""

    output: str
    model: str
    run_id: str | None
    truncated: bool


class LlmError(Exception):
    """A call failed; `code` is one of `LLM_ERROR_CODES`, `upstream_code` the gateway's own code.
    Never carries the key or the text sent."""

    def __init__(self, code: str, upstream_code: str | None = None) -> None:
        super().__init__(code)
        self.code = code
        self.upstream_code = upstream_code


class LlmPort(Protocol):
    """What the application needs from an AI gateway."""

    model: str

    def run(self, messages: Sequence[LlmMessage]) -> LlmAnswer:
        """Send `messages`, return the answer, or raise `LlmError`."""
        ...
