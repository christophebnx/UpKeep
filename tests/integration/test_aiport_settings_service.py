"""`AiportRuntime` (A2) on a real database with a fake adapter factory: save, effective settings,
cache invalidation, readiness and every outcome of the connection check."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
import sqlalchemy as sa
from sqlalchemy.engine import Engine

from upkeep.domain.aiport_settings import AiportConfig
from upkeep.domain.catalog import CatalogError
from upkeep.services.aiport_settings import AiportForm, AiportRuntime
from upkeep.services.llm import LlmAnswer, LlmError
from upkeep.services.stt import AiportPort, SttProfiles
from upkeep.storage import schema

NOW = datetime(2026, 12, 19, 10, 0, tzinfo=UTC)
USER = 1
KEY = "sk-service-sentinel"
FULL = AiportForm("http://aiport.test", "fast", "", "stt-fr", "", "replace", KEY)


class Fake:
    def __init__(self, config: AiportConfig) -> None:
        self.config = config
        self.model = config.model or ""
        self.aliases: tuple[str, ...] = ("fast",)
        self.profiles: tuple[str, ...] = ("stt-fr",)
        self.models_error: str | None = None
        self.stt_error: str | None = None
        self.calls: list[str] = []

    def run(self, messages: object) -> LlmAnswer:
        raise LlmError("ai_failed")

    def models(self) -> tuple[str, ...]:
        self.calls.append("models")
        if self.models_error:
            raise LlmError(self.models_error)
        return self.aliases

    def stt_profiles(self) -> SttProfiles:
        self.calls.append("stt")
        if self.stt_error:
            raise LlmError(self.stt_error)
        return SttProfiles(1, 1, 1, ("audio/mpeg",), self.profiles)


@pytest.fixture
def built() -> list[Fake]:
    return []


@pytest.fixture
def runtime(migrated_engine: Engine, built: list[Fake]) -> AiportRuntime:
    def factory(config: AiportConfig) -> AiportPort:
        fake = Fake(config)
        built.append(fake)
        return fake

    return AiportRuntime(migrated_engine, None, factory)


def test_nothing_is_ready_without_settings(runtime: AiportRuntime) -> None:
    assert runtime.llm(USER) is None and runtime.stt(USER) is None
    page = runtime.page(USER)
    assert not page.llm_ready and not page.stt_ready and page.key_state == "none"


def test_a_save_makes_the_adapters_ready_and_never_exposes_the_key(runtime: AiportRuntime) -> None:
    page = runtime.save(USER, FULL, NOW)
    assert page.llm_ready and page.stt_ready and page.key_state == "stored"
    assert KEY not in repr(page)
    assert runtime.llm(USER) is not None
    stt = runtime.stt(USER)
    assert stt is not None and (stt.profile, stt.language, stt.llm_timeout_seconds) == ("stt-fr", None, 60)
    assert runtime.config(USER).api_key == KEY and KEY not in repr(runtime.config(USER))


def test_the_client_is_cached_until_the_settings_change(runtime: AiportRuntime, built: list[Fake]) -> None:
    runtime.save(USER, FULL, NOW)
    first = runtime.llm(USER)
    assert runtime.llm(USER) is first and len(built) == 1
    runtime.save(USER, AiportForm("http://aiport.test", "fast", "", "stt-fr", "", "keep", ""), NOW)
    assert runtime.llm(USER) is first  # same effective config: no rebuild
    runtime.save(USER, AiportForm("http://aiport.test", "smart", "", "stt-fr", "", "keep", ""), NOW)
    assert runtime.llm(USER) is not first and len(built) == 2
    assert built[-1].config.model == "smart" and built[-1].config.api_key == KEY  # keep kept the key


def test_clear_removes_the_key_and_the_adapters(runtime: AiportRuntime) -> None:
    runtime.save(USER, FULL, NOW)
    runtime.save(USER, AiportForm("http://aiport.test", "fast", "", "", "", "clear", ""), NOW)
    assert runtime.llm(USER) is None and runtime.stt(USER) is None


def test_a_refused_save_writes_nothing_and_keeps_the_cache(
    runtime: AiportRuntime, migrated_engine: Engine
) -> None:
    runtime.save(USER, FULL, NOW)
    before = runtime.config(USER)
    with pytest.raises(CatalogError) as caught:
        runtime.save(USER, AiportForm("nope", "Bad", "1", "", "xx1", "replace", ""), NOW)
    assert {p.field for p in caught.value.problems} == {
        "base_url",
        "model",
        "timeout_seconds",
        "stt_language",
        "api_key",
    }
    assert runtime.config(USER) == before
    with migrated_engine.connect() as connection:
        assert connection.execute(sa.select(sa.func.count()).select_from(schema.aiport_setting)).scalar() == 1


def test_the_file_defaults_apply_and_the_database_wins_field_by_field(
    migrated_engine: Engine, built: list[Fake]
) -> None:
    defaults = AiportConfig("http://file", "file-model", "file-key", 30)
    runtime = AiportRuntime(migrated_engine, defaults, lambda config: built.append(Fake(config)) or built[-1])
    assert runtime.llm(USER) is not None and runtime.page(USER).key_state == "env"
    runtime.save(USER, AiportForm("", "mine", "", "", "", "keep", ""), NOW)
    config = runtime.config(USER)
    assert (config.base_url, config.model, config.api_key, config.timeout_seconds) == (
        "http://file",
        "mine",
        "file-key",
        30,
    )
    page = runtime.page(USER)
    assert page.defaults is not None and page.defaults.api_key is None and page.default_has_key


def test_users_are_independent(runtime: AiportRuntime) -> None:
    runtime.save(USER, FULL, NOW)
    assert runtime.llm(2) is None


def test_the_key_is_stored_in_the_database_only_for_replace_or_clear(
    runtime: AiportRuntime, migrated_engine: Engine
) -> None:
    runtime.save(USER, FULL, NOW)
    runtime.save(USER, AiportForm("http://aiport.test", "fast", "", "", "", "keep", "ignored"), NOW)
    with migrated_engine.connect() as connection:
        assert connection.execute(sa.select(schema.aiport_setting.c.api_key)).scalar() == KEY


# --- check ---


def test_check_incomplete_makes_no_call(runtime: AiportRuntime, built: list[Fake]) -> None:
    report = runtime.check(USER)
    assert (report.llm, report.stt) == ("incomplete", "not_run") and built == []
    runtime.save(USER, AiportForm("http://aiport.test", "fast", "", "", "", "keep", ""), NOW)  # no key
    assert runtime.check(USER).llm == "incomplete"


def test_check_a_voice_only_setup_checks_its_profile(runtime: AiportRuntime, built: list[Fake]) -> None:
    voice_only = AiportForm("http://aiport.test", "", "", "stt-fr", "", "replace", KEY)  # no alias
    runtime.save(USER, voice_only, NOW)
    report = runtime.check(USER)
    assert (report.llm, report.stt) == ("incomplete", "ok") and built[0].calls == ["stt"]
    built[0].profiles = ("stt-en",)
    runtime.forget_stt_limits(USER)
    assert runtime.check(USER).stt == "unknown_profile"


def test_check_success_and_no_profile(runtime: AiportRuntime, built: list[Fake]) -> None:
    runtime.save(USER, AiportForm("http://aiport.test", "fast", "", "", "", "replace", KEY), NOW)
    report = runtime.check(USER)
    assert (report.llm, report.stt) == ("ok", "no_profile") and built[0].calls == ["models"]
    runtime.save(USER, FULL, NOW)
    assert runtime.check(USER).stt == "ok"


@pytest.mark.parametrize(
    ("error", "outcome"),
    [
        ("ai_auth", "wrong_key"),
        ("ai_unreachable", "unreachable"),
        ("ai_timeout", "timeout"),
        ("ai_failed", "failed"),
    ],
)
def test_check_llm_failures(runtime: AiportRuntime, built: list[Fake], error: str, outcome: str) -> None:
    runtime.save(USER, FULL, NOW)
    runtime.llm(USER)
    built[0].models_error = error
    report = runtime.check(USER)
    assert report.llm == outcome
    # unreachable skips the second call and reuses its outcome; the others still test the profile
    assert report.stt == ("unreachable" if outcome == "unreachable" else "ok")
    assert ("stt" in built[0].calls) is (outcome != "unreachable")


def test_check_unknown_alias_and_unknown_profile(runtime: AiportRuntime, built: list[Fake]) -> None:
    runtime.save(USER, FULL, NOW)
    runtime.llm(USER)
    built[0].aliases, built[0].profiles = ("other",), ("other",)
    report = runtime.check(USER)
    assert (report.llm, report.stt) == ("unknown_alias", "unknown_profile")


@pytest.mark.parametrize(
    ("error", "outcome"),
    [
        ("ai_auth", "wrong_key"),
        ("ai_config", "unknown_profile"),
        ("ai_timeout", "timeout"),
        ("ai_unreachable", "unreachable"),
    ],
)
def test_check_stt_errors(runtime: AiportRuntime, built: list[Fake], error: str, outcome: str) -> None:
    runtime.save(USER, FULL, NOW)
    runtime.llm(USER)
    built[0].stt_error = error
    assert runtime.check(USER).stt == outcome


def test_check_writes_nothing(runtime: AiportRuntime, migrated_engine: Engine) -> None:
    runtime.save(USER, FULL, NOW)
    with migrated_engine.connect() as connection:
        before = connection.execute(sa.select(schema.aiport_setting)).all()
    runtime.check(USER)
    with migrated_engine.connect() as connection:
        assert connection.execute(sa.select(schema.aiport_setting)).all() == before


def test_a_fixed_runtime_answers_its_adapter_and_has_no_page_storage() -> None:
    fake = Fake(AiportConfig())
    fixed = AiportRuntime.fixed(fake)
    assert fixed.llm(USER) is fake and fixed.llm(2) is fake
    with pytest.raises(RuntimeError):
        fixed.save(USER, FULL, NOW)
    assert AiportRuntime.fixed(None).llm(USER) is None


def test_a_read_started_before_a_save_never_re_caches_stale_settings(runtime: AiportRuntime) -> None:
    runtime.save(USER, FULL, NOW)
    runtime._configs.clear()
    real_read = runtime._read

    def read_then_save(user_id: int):  # type: ignore[no-untyped-def]
        stale = real_read(user_id)
        runtime._read = real_read  # type: ignore[method-assign]
        runtime.save(USER, AiportForm("http://aiport.test", "smart", "", "stt-fr", "", "keep", ""), NOW)
        return stale

    runtime._read = read_then_save  # type: ignore[method-assign]
    assert runtime.config(USER).model == "fast"  # the racing reader sees what it read...
    assert runtime.config(USER).model == "smart"  # ...but did not store it over the save


def test_the_form_repr_never_holds_the_key() -> None:
    assert KEY not in repr(FULL)
