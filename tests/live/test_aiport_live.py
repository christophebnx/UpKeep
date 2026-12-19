"""A real aiport gateway (A1, D-162). Never run by default (`-m 'not live'`); reads the variables
of the user's shell only (`UPKEEP_LIVE_AIPORT_URL`, `UPKEEP_LIVE_AIPORT_MODEL`,
`UPKEEP_LIVE_AIPORT_KEY`, optional `UPKEEP_LIVE_AIPORT_STT_PROFILE` and
`UPKEEP_LIVE_AIPORT_STT_AUDIO`), never a settings or secrets file.
Run: `uv run pytest -q -m live tests/live`."""

from __future__ import annotations

import io
import os
import wave
from pathlib import Path

import pytest

from upkeep.domain import meal_text as rules
from upkeep.domain import session_report
from upkeep.services import ai_inputs
from upkeep.services.aiport import AiportClient
from upkeep.services.llm import LlmMessage

pytestmark = [pytest.mark.live, pytest.mark.external_network("the user's aiport")]


def _env(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        pytest.skip(f"{name} is not set")
    return value


def _client() -> AiportClient:
    return AiportClient(
        _env("UPKEEP_LIVE_AIPORT_URL"), _env("UPKEEP_LIVE_AIPORT_MODEL"), 60, _env("UPKEEP_LIVE_AIPORT_KEY")
    )


def test_a_real_aiport_extracts_a_french_meal() -> None:
    client = _client()
    text = "une assiette de pâtes bolognaise et un yaourt"
    messages = [LlmMessage(role, content) for role, content in rules.extraction_messages(text)]
    answer = client.run(messages)
    try:
        extraction = rules.read_extraction(answer.output)
    except rules.AnswerError as error:  # one retry is allowed, as in services/meal_text
        retry = [LlmMessage(r, c) for r, c in rules.retry_messages(text, answer.output, error.problem)]
        extraction = rules.read_extraction(client.run(retry).output)
    assert extraction.items


def test_a_real_aiport_reads_a_dictated_session_report() -> None:
    text = "développé couché 3 séries de 8 à 80 kg, puis tractions 3 fois 10"
    parsed = ai_inputs.ask(_client(), session_report.report_messages(text), session_report.read_report)
    assert len(parsed.value.exercises) == 2
    assert [exercise.set_count for exercise in parsed.value.exercises] == [3, 3]


def test_a_real_aiport_lists_the_granted_models() -> None:
    aliases = _client().models()
    assert aliases and _env("UPKEEP_LIVE_AIPORT_MODEL") in aliases


def test_a_real_aiport_lists_the_stt_profiles_and_limits() -> None:
    found = _client().stt_profiles()
    assert found.max_file_bytes > 0 and found.max_audio_seconds > 0 and found.media_types
    profile = os.environ.get("UPKEEP_LIVE_AIPORT_STT_PROFILE")
    if profile:
        assert profile in found.profiles


def _silent_wav() -> bytes:
    """One second of 16 kHz mono silence, generated here (no binary fixture)."""
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(16000)
        out.writeframes(b"\0\0" * 16000)
    return buffer.getvalue()


def test_a_real_aiport_transcribes_a_memo() -> None:
    profile = _env("UPKEEP_LIVE_AIPORT_STT_PROFILE")
    client = _client()
    limits = client.stt_profiles()
    audio_path = os.environ.get("UPKEEP_LIVE_AIPORT_STT_AUDIO")
    if audio_path:
        audio, media_type = Path(audio_path).read_bytes(), "audio/mp4"
    else:
        audio, media_type = _silent_wav(), "audio/wav"
    result = client.transcribe(audio, media_type, profile, None, limits.timeout_seconds)
    assert isinstance(result.text, str)
    if audio_path:
        assert result.text.strip()
