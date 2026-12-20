"""A real aiport gateway (A1, D-162). Never run by default (`-m 'not live'`); reads the variables
of the user's shell only (`UPKEEP_LIVE_AIPORT_URL`, `UPKEEP_LIVE_AIPORT_MODEL`,
`UPKEEP_LIVE_AIPORT_KEY`; the transcription test also `UPKEEP_LIVE_AIPORT_STT_PROFILE`), never a
settings or secrets file. Run: `uv run pytest -q -m live tests/live`."""

from __future__ import annotations

import io
import math
import os
import struct
import wave

import pytest

from upkeep.domain import meal_text as rules
from upkeep.domain import session_report
from upkeep.services import ai_inputs
from upkeep.services.aiport import AiportClient
from upkeep.services.llm import AudioClip, LlmMessage

pytestmark = [pytest.mark.live, pytest.mark.external_network(reason="the user's aiport")]


def _env(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        pytest.skip(f"{name} is not set")
    return value


def _client() -> AiportClient:
    return AiportClient(
        _env("UPKEEP_LIVE_AIPORT_URL"),
        _env("UPKEEP_LIVE_AIPORT_MODEL"),
        60,
        _env("UPKEEP_LIVE_AIPORT_KEY"),
        stt_timeout_seconds=300,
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


def _tone_wav() -> bytes:
    """One second of a 440 Hz tone, 16 kHz mono: valid audio with (probably) no speech."""
    out = io.BytesIO()
    with wave.open(out, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(16_000)
        wav.writeframes(
            b"".join(
                struct.pack("<h", int(8000 * math.sin(2 * math.pi * 440 * n / 16_000))) for n in range(16_000)
            )
        )
    return out.getvalue()


def test_a_real_aiport_transcribes_an_audio_file() -> None:
    client = AiportClient(
        _env("UPKEEP_LIVE_AIPORT_URL"),
        _env("UPKEEP_LIVE_AIPORT_MODEL"),
        60,
        _env("UPKEEP_LIVE_AIPORT_KEY"),
        stt_profile=_env("UPKEEP_LIVE_AIPORT_STT_PROFILE"),
        stt_timeout_seconds=300,
    )
    transcript = client.transcribe(AudioClip(_tone_wav(), "audio/wav"))
    assert isinstance(transcript.text, str) and transcript.profile
