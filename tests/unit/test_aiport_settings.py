"""`domain/aiport_settings` (A2): the field rules, the effective merge and the check outcomes."""

from __future__ import annotations

import pytest

from upkeep.domain import aiport_settings as rules
from upkeep.domain.aiport_settings import AiportConfig, AiportStored, aiport_draft, effective
from upkeep.domain.catalog import CatalogError
from upkeep.services.llm import LLM_ERROR_CODES


def draft(
    url: str = "",
    model: str = "",
    timeout: str = "",
    profile: str = "",
    language: str = "",
    action: str = "",
    key: str = "",
) -> rules.AiportDraft:
    return aiport_draft(url, model, timeout, profile, language, action, key)


def problems(**fields: str) -> dict[str, str]:
    with pytest.raises(CatalogError) as caught:
        draft(**fields)
    return {p.field: p.code for p in caught.value.problems}


def test_an_empty_form_is_valid_and_clears_everything() -> None:
    found = draft()
    assert found.columns() == {
        "base_url": None,
        "model": None,
        "timeout_seconds": None,
        "stt_profile": None,
        "stt_language": None,
    }
    assert found.key_action == "keep" and found.api_key is None


def test_a_full_form_is_normalised() -> None:
    found = draft("http://nas:8080/", "fast", "90", "stt-fr", "FR", "replace", "  sk-1  ")
    assert found.columns() == {
        "base_url": "http://nas:8080",
        "model": "fast",
        "timeout_seconds": 90,
        "stt_profile": "stt-fr",
        "stt_language": "fr",
        "api_key": "sk-1",
    }
    assert "sk-1" not in repr(found)


def test_every_problem_is_reported_at_once() -> None:
    assert problems(
        url="ftp://x", model="Bad Alias", timeout="4", profile="-x", language="fra1", action="replace"
    ) == {
        "base_url": "bad_url",
        "model": "bad_alias",
        "timeout_seconds": "timeout_range",
        "stt_profile": "bad_alias",
        "stt_language": "bad_language",
        "api_key": "key_required",
    }


@pytest.mark.parametrize(
    "value", ["ftp://x", "nas", "http://", "http://u:p@h", "http://h/?q=1", "http://h/#f", "http://h:x"]
)
def test_bad_urls(value: str) -> None:
    assert problems(url=value) == {"base_url": "bad_url"}


def test_url_rules_keep_scheme_port_and_path() -> None:
    assert rules.base_url("https://nas.local:8443/prefix/") == "https://nas.local:8443/prefix"
    assert rules.base_url("http://h") == "http://h"
    assert rules.base_url("file:///x") is None


@pytest.mark.parametrize("value", ["fast", "a", "a.b_c-1", "0x", "a" * 64])
def test_good_aliases(value: str) -> None:
    assert draft(model=value, profile=value).model == value


@pytest.mark.parametrize("value", ["Fast", "-a", "a b", "a" * 65, "é"])
def test_bad_aliases(value: str) -> None:
    assert problems(model=value)["model"] in {"bad_alias", "too_long"}


@pytest.mark.parametrize("value", ["fr", "en", "yue", "FR"])
def test_good_languages(value: str) -> None:
    assert draft(language=value).stt_language == value.lower()


@pytest.mark.parametrize("value", ["f", "fran", "f1", "fr-FR", "français"])
def test_bad_languages(value: str) -> None:
    assert "stt_language" in problems(language=value)


@pytest.mark.parametrize(("value", "good"), [("4", False), ("5", True), ("300", True), ("301", False)])
def test_timeout_range_boundaries(value: str, good: bool) -> None:
    if good:
        assert draft(timeout=value).timeout_seconds == int(value)
    else:
        assert problems(timeout=value) == {"timeout_seconds": "timeout_range"}


def test_a_non_numeric_timeout_is_refused() -> None:
    assert "timeout_seconds" in problems(timeout="abc")


def test_key_actions() -> None:
    assert draft(action="keep", key="ignored").columns().keys().isdisjoint({"api_key"})
    assert draft(action="clear", key="ignored").columns()["api_key"] is None
    assert draft(action="replace", key="k").columns()["api_key"] == "k"
    assert draft(key="typed").key_action == "replace"  # no action given, a key typed
    assert draft().key_action == "keep"
    assert problems(action="rotate") == {"key_action": "invalid_choice"}
    assert problems(action="replace", key="   ") == {"api_key": "key_required"}
    assert problems(action="replace", key="a b") == {"api_key": "bad_key"}
    assert problems(action="replace", key="a\x00b") == {"api_key": "bad_key"}
    assert problems(action="replace", key="k" * (rules.KEY_MAX + 1)) == {"api_key": "bad_key"}
    assert draft(action="replace", key="k" * rules.KEY_MAX).api_key


def test_effective_merges_field_by_field_and_the_database_wins() -> None:
    defaults = AiportConfig("http://file", "file-model", "file-key", 30, "p-file", "en")
    stored = AiportStored(base_url="http://db", timeout_seconds=100)
    merged = effective(defaults, stored, None)
    assert (merged.base_url, merged.model, merged.api_key) == ("http://db", "file-model", "file-key")
    assert (merged.timeout_seconds, merged.stt_profile, merged.stt_language) == (100, "p-file", "en")
    assert effective(defaults, stored, "db-key").api_key == "db-key"


def test_effective_without_either_side() -> None:
    assert effective(None, None, None) == AiportConfig()
    assert effective(None, None, None).timeout_seconds == rules.DEFAULT_TIMEOUT
    only_db = effective(None, AiportStored("http://db", "m", 10, "p", "fr", True), "k")
    assert only_db.llm_ready and only_db.stt_ready


def test_readiness_needs_every_piece_and_the_key_is_not_in_the_repr() -> None:
    assert not AiportConfig("http://h", "m").llm_ready
    assert not AiportConfig("http://h", None, "k").llm_ready
    assert not AiportConfig(None, "m", "k").llm_ready
    assert AiportConfig("http://h", "m", "k").llm_ready
    assert not AiportConfig("http://h", "m", "k").stt_ready
    assert AiportConfig("http://h", None, "k", stt_profile="p").stt_ready
    assert "secret" not in repr(AiportConfig("http://h", "m", "secret"))


@pytest.mark.parametrize(
    ("code", "outcome"),
    [
        (None, "ok"),
        ("ai_auth", "wrong_key"),
        ("ai_config", "unknown_alias"),
        ("ai_unreachable", "unreachable"),
        ("ai_timeout", "timeout"),
        ("ai_busy", "busy"),
        ("ai_unavailable", "busy"),
        ("ai_failed", "failed"),
        ("ai_refused", "failed"),
    ],
)
def test_check_outcome(code: str | None, outcome: str) -> None:
    assert rules.check_outcome(code) == outcome


def test_every_llm_error_code_has_an_outcome() -> None:
    for code in LLM_ERROR_CODES:
        assert rules.check_outcome(code) != "ok"


def test_profile_outcome() -> None:
    assert rules.profile_outcome("a", ("a", "b")) == "ok"
    assert rules.profile_outcome("c", ("a", "b")) == "unknown_profile"
    assert rules.profile_outcome("a", ()) == "unknown_profile"
