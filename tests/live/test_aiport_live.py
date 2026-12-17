"""A real aiport gateway (A1, D-162). Never run by default (`-m 'not live'`); reads the variables
of the user's shell only (`UPKEEP_LIVE_AIPORT_URL`, `UPKEEP_LIVE_AIPORT_MODEL`,
`UPKEEP_LIVE_AIPORT_KEY`), never a settings or secrets file. Run: `uv run pytest -q -m live tests/live`."""

from __future__ import annotations

import os

import pytest

from upkeep.domain import meal_text as rules
from upkeep.services.aiport import AiportClient
from upkeep.services.llm import LlmMessage

pytestmark = [pytest.mark.live, pytest.mark.external_network("the user's aiport")]


def _env(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        pytest.skip(f"{name} is not set")
    return value


def test_a_real_aiport_extracts_a_french_meal() -> None:
    client = AiportClient(
        _env("UPKEEP_LIVE_AIPORT_URL"), _env("UPKEEP_LIVE_AIPORT_MODEL"), 60, _env("UPKEEP_LIVE_AIPORT_KEY")
    )
    text = "une assiette de pâtes bolognaise et un yaourt"
    messages = [LlmMessage(role, content) for role, content in rules.extraction_messages(text)]
    answer = client.run(messages)
    try:
        extraction = rules.read_extraction(answer.output)
    except rules.AnswerError as error:  # one retry is allowed, as in services/meal_text
        retry = [LlmMessage(r, c) for r, c in rules.retry_messages(text, answer.output, error.problem)]
        extraction = rules.read_extraction(client.run(retry).output)
    assert extraction.items


def test_a_real_aiport_transcribes_an_audio_file() -> None:
    """Needs `UPKEEP_LIVE_AIPORT_STT_PROFILE` and `UPKEEP_LIVE_AUDIO_FILE` (your shell only)."""
    from pathlib import Path

    from upkeep.services.aiport import AiportSttClient

    path = Path(_env("UPKEEP_LIVE_AUDIO_FILE"))
    client = AiportSttClient(
        _env("UPKEEP_LIVE_AIPORT_URL"),
        _env("UPKEEP_LIVE_AIPORT_STT_PROFILE"),
        "fr",
        180,
        _env("UPKEEP_LIVE_AIPORT_KEY"),
    )
    media = {".wav": "audio/wav", ".mp3": "audio/mpeg", ".m4a": "audio/mp4"}.get(
        path.suffix.lower(), "audio/mp4"
    )
    transcript = client.transcribe(path.read_bytes(), media, None)
    assert transcript.text.strip() and transcript.engine
