"""`services/voice_memo` (S1) on a real database and the runtime: checks before the call, the limits
cache, and nothing stored whatever the outcome."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
import sqlalchemy as sa
from sqlalchemy.engine import Engine
from support.fake_stt import FakeAiport

from upkeep.domain.aiport_settings import AiportConfig
from upkeep.services import voice_memo
from upkeep.services.aiport_settings import AiportForm, AiportRuntime
from upkeep.services.llm import LlmError
from upkeep.services.stt import AiportPort, SttProfiles
from upkeep.services.voice_memo import TranscriptionError, VoiceMemo
from upkeep.storage import schema

NOW = datetime(2026, 12, 19, 10, 0, tzinfo=UTC)
USER = 1
FORM = AiportForm("http://aiport.test", "fast", "", "stt-fr", "fr", "replace", "sk-test")
MEMO = VoiceMemo(b"audio-bytes", "audio/x-m4a", "memo.m4a")


@pytest.fixture
def adapter() -> FakeAiport:
    return FakeAiport()


@pytest.fixture
def runtime(migrated_engine: Engine, adapter: FakeAiport) -> AiportRuntime:
    def factory(config: AiportConfig) -> AiportPort:
        return adapter

    runtime = AiportRuntime(migrated_engine, None, factory)
    runtime.save(USER, FORM, NOW)
    return runtime


def counts(engine: Engine) -> dict[str, int]:
    with engine.connect() as connection:
        return {
            table.name: connection.execute(sa.select(sa.func.count()).select_from(table)).scalar_one()
            for table in schema.metadata.sorted_tables
        }


def refusal(runtime: AiportRuntime, memo: VoiceMemo = MEMO) -> TranscriptionError:
    with pytest.raises(TranscriptionError) as raised:
        voice_memo.transcribe(runtime, USER, memo)
    return raised.value


def test_without_a_profile_nothing_is_configured(migrated_engine: Engine, adapter: FakeAiport) -> None:
    runtime = AiportRuntime(migrated_engine, None, lambda config: adapter)
    assert refusal(runtime).code == "stt_not_configured"
    assert adapter.transcriptions == [] and voice_memo.limits(runtime, USER) is None


def test_success_passes_profile_language_type_and_aiport_timeout(
    runtime: AiportRuntime, adapter: FakeAiport, migrated_engine: Engine
) -> None:
    before = counts(migrated_engine)
    found = voice_memo.transcribe(runtime, USER, MEMO)
    assert found.text == "bonjour le monde"
    assert adapter.transcriptions == [(len(MEMO.data), "audio/mp4", "stt-fr", "fr", 300)]
    assert counts(migrated_engine) == before


def test_the_limits_are_fetched_once_then_again_after_a_save(
    runtime: AiportRuntime, adapter: FakeAiport
) -> None:
    voice_memo.transcribe(runtime, USER, MEMO)
    voice_memo.transcribe(runtime, USER, MEMO)
    assert adapter.limits_calls == 1
    runtime.save(USER, AiportForm("http://aiport.test", "fast", "", "stt-fr", "en", "keep", ""), NOW)
    voice_memo.transcribe(runtime, USER, MEMO)
    assert adapter.limits_calls == 2


def test_a_limit_related_failure_drops_the_cache(runtime: AiportRuntime, adapter: FakeAiport) -> None:
    adapter.transcript = LlmError("stt_unsupported")
    assert refusal(runtime).code == "stt_unsupported"
    adapter.transcript = "ok"
    voice_memo.transcribe(runtime, USER, MEMO)
    assert adapter.limits_calls == 2


def test_a_transport_failure_keeps_the_cache(runtime: AiportRuntime, adapter: FakeAiport) -> None:
    adapter.transcript = LlmError("ai_timeout")
    assert refusal(runtime).code == "ai_timeout"
    adapter.transcript = "ok"
    voice_memo.transcribe(runtime, USER, MEMO)
    assert adapter.limits_calls == 1


def test_a_failed_limits_read_is_not_cached(
    migrated_engine: Engine,
) -> None:
    class Flaky(FakeAiport):
        def stt_profiles(self) -> SttProfiles:
            self.limits_calls += 1
            if self.limits_calls == 1:
                raise LlmError("ai_unreachable")
            return self.limits

    flaky = Flaky()
    runtime = AiportRuntime(migrated_engine, None, lambda config: flaky)
    runtime.save(USER, FORM, NOW)
    assert refusal(runtime).code == "ai_unreachable"
    assert voice_memo.transcribe(runtime, USER, MEMO).text
    assert flaky.limits_calls == 2


@pytest.mark.parametrize(
    ("memo", "code"),
    [
        (VoiceMemo(b"", "audio/mp4", None), "stt_no_file"),
        (VoiceMemo(b"x" * 25 * 1024 * 1024 + b"x", "audio/mp4", None), "stt_too_large"),
        (VoiceMemo(b"x", "audio/aac", "a.aac"), "stt_unsupported"),
        (VoiceMemo(b"x", "image/png", "a.png"), "stt_unsupported"),
    ],
)
def test_each_pre_check_refuses_without_calling_aiport(
    runtime: AiportRuntime, adapter: FakeAiport, migrated_engine: Engine, memo: VoiceMemo, code: str
) -> None:
    before = counts(migrated_engine)
    assert refusal(runtime, memo).code == code
    assert adapter.transcriptions == [] and counts(migrated_engine) == before


def test_the_aiport_limit_below_the_fixed_cap_wins(runtime: AiportRuntime, adapter: FakeAiport) -> None:
    adapter.limits = SttProfiles(4, 1, 1, ("audio/mp4",), ("stt-fr",))
    error = refusal(runtime, VoiceMemo(b"12345", "audio/mp4", None))
    assert (error.code, error.max_bytes) == ("stt_too_large", 4)
    assert voice_memo.transcribe(runtime, USER, VoiceMemo(b"1234", "audio/mp4", None)).text


def test_a_profile_missing_from_the_granted_list_is_refused(
    runtime: AiportRuntime, adapter: FakeAiport
) -> None:
    adapter.limits = SttProfiles(100, 1, 1, ("audio/mp4",), ("other",))
    assert refusal(runtime).code == "stt_profile" and adapter.transcriptions == []


@pytest.mark.parametrize(
    "code",
    [
        "ai_auth",
        "ai_busy",
        "ai_unavailable",
        "ai_timeout",
        "ai_unreachable",
        "ai_failed",
        "stt_too_large",
        "stt_unsupported",
        "stt_profile",
        "stt_rejected",
    ],
)
def test_every_adapter_code_is_passed_on_and_stores_nothing(
    runtime: AiportRuntime, adapter: FakeAiport, migrated_engine: Engine, code: str
) -> None:
    adapter.transcript = LlmError(code)
    before = counts(migrated_engine)
    assert refusal(runtime).code == code
    assert counts(migrated_engine) == before


@pytest.mark.parametrize("text", ["", "   ", "\n"])
def test_silence_is_a_readable_refusal(runtime: AiportRuntime, adapter: FakeAiport, text: str) -> None:
    adapter.transcript = text
    assert refusal(runtime).code == "stt_empty"


def test_the_memo_repr_shows_the_size_only() -> None:
    assert repr(MEMO) == f"VoiceMemo(size={len(MEMO.data)})"
