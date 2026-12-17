"""The aiport connection rules (A2a, D-201, D-202): precedence and the form rules shared with the file."""

from __future__ import annotations

import pytest

from upkeep.domain.ai_connection import (
    AiConnection,
    ConnectionRaw,
    StoredConnection,
    connection_draft,
    effective,
    key_tail,
    normalize_base_url,
    origin,
    resulting,
    source_of,
    usable_key,
)
from upkeep.domain.catalog import CatalogError

FILE = AiConnection("http://file.test:8080", "slow", 90, "file-key-12345", "dictation", "fr", 200)


def stored(**changes: object) -> StoredConnection:
    values: dict[str, object] = {
        "enabled": True,
        "base_url": "http://db.test:8080",
        "model": "fast",
        "timeout_seconds": 60,
        "stt_profile": None,
        "stt_language": "fr",
        "stt_timeout_seconds": 180,
        "api_key": "db-key-1234567",
    }
    return StoredConnection(**{**values, **changes})  # type: ignore[arg-type]


def raw(**changes: object) -> ConnectionRaw:
    values: dict[str, object] = {
        "enabled": True,
        "base_url": "http://file.test:8080",
        "model": "fast",
        "timeout_seconds": "60",
        "stt_profile": "",
        "stt_language": "fr",
        "stt_timeout_seconds": "180",
        "api_key": "",
    }
    return ConnectionRaw(**{**values, **changes})  # type: ignore[arg-type]


def problems(**changes: object) -> dict[str, str]:
    with pytest.raises(CatalogError) as caught:
        connection_draft(raw(**changes), current=FILE)
    return {problem.field: problem.code for problem in caught.value.problems}


def test_neither_source_gives_no_connection() -> None:
    assert effective(None, None) is None and source_of(None, None) == "none"


def test_only_the_file_is_used_as_in_2_0() -> None:
    assert effective(FILE, None) == FILE and source_of(FILE, None) == "file"


def test_a_stored_row_replaces_the_file_as_a_whole() -> None:
    found = effective(FILE, stored())
    assert found is not None
    assert (found.base_url, found.model, found.api_key, found.stt_profile) == (
        "http://db.test:8080",
        "fast",
        "db-key-1234567",
        None,
    )
    assert source_of(FILE, stored()) == "database"


def test_a_stored_row_without_a_key_uses_the_file_key() -> None:
    found = effective(FILE, stored(api_key=None, base_url="http://file.test:8080/".rstrip("/")))
    assert found is not None and found.api_key == "file-key-12345" and found.model == "fast"


def test_the_file_key_is_never_used_for_another_server() -> None:
    assert effective(FILE, stored(api_key=None)) is None  # the row names db.test, the key is file.test's
    for other in ("http://file.test:9090", "https://file.test:8080", "http://elsewhere.test:8080"):
        assert effective(FILE, stored(api_key=None, base_url=other)) is None
        assert usable_key(None, FILE, other) == ("none", None)
    assert usable_key(None, FILE, "http://FILE.test:8080") == ("file", "file-key-12345")
    assert usable_key("own", FILE, "http://elsewhere.test") == ("database", "own")


def test_resulting_never_gives_the_file_key_to_another_server() -> None:
    other = connection_draft(raw(base_url="http://other.test", api_key="typed"), current=FILE)
    assert resulting(other, FILE, None).api_key == "typed"  # type: ignore[union-attr]
    cleared = connection_draft(raw(base_url="http://other.test", api_key="", remove_key=True), current=None)
    assert resulting(cleared, FILE, stored(base_url="http://other.test")) is None
    unkeyed = connection_draft(raw(base_url="http://other.test"), current=None)
    assert resulting(unkeyed, FILE, None) is None


def test_no_key_anywhere_means_no_connection() -> None:
    assert effective(None, stored(api_key=None)) is None


def test_a_disabled_row_turns_ai_off_even_with_a_file() -> None:
    assert effective(FILE, stored(enabled=False)) is None


def test_the_key_never_appears_in_a_repr() -> None:
    assert "file-key" not in repr(FILE) and "db-key" not in repr(stored())


def test_audio_needs_a_profile() -> None:
    assert FILE.audio_enabled and not AiConnection("http://x", "m", 60, "k").audio_enabled


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("http://nas.local:8080/", "http://nas.local:8080"),
        (" https://nas.local ", "https://nas.local"),
        ("ftp://nas.local", None),
        ("http://user:pw@nas.local", None),
        ("http://nas.local/?q=1", None),
        ("http://nas.local/#x", None),
        ("http://", None),
        ("http://nas.local:99999", None),
    ],
)
def test_the_url_rule(value: str, expected: str | None) -> None:
    assert normalize_base_url(value) == expected


def test_an_origin_fills_the_default_port() -> None:
    assert origin("http://A.test") == origin("http://a.test:80") != origin("https://a.test")


@pytest.mark.parametrize(
    ("changes", "field", "code"),
    [
        ({"base_url": "ftp://x"}, "base_url", "bad_base_url"),
        ({"base_url": ""}, "base_url", "required"),
        ({"model": "Fast Model"}, "model", "bad_alias"),
        ({"model": ""}, "model", "required"),
        ({"timeout_seconds": "4"}, "timeout_seconds", "out_of_range_seconds"),
        ({"timeout_seconds": "301"}, "timeout_seconds", "out_of_range_seconds"),
        ({"timeout_seconds": "abc"}, "timeout_seconds", "not_a_number"),
        ({"stt_profile": "Bad Profile"}, "stt_profile", "bad_alias"),
        ({"stt_language": "FRA"}, "stt_language", "bad_language"),
        ({"stt_timeout_seconds": "9"}, "stt_timeout_seconds", "out_of_range_seconds"),
        ({"stt_timeout_seconds": "901"}, "stt_timeout_seconds", "out_of_range_seconds"),
        ({"api_key": "k" * 513}, "api_key", "too_long"),
    ],
)
def test_each_form_rule_is_refused(changes: dict[str, str], field: str, code: str) -> None:
    assert problems(**changes)[field] == code


def test_a_valid_form_is_normalised() -> None:
    draft = connection_draft(
        raw(base_url="http://file.test:8080/", stt_profile=" dictation ", stt_language=""), current=FILE
    )
    assert draft.base_url == "http://file.test:8080" and draft.stt_profile == "dictation"
    assert draft.stt_language == "fr" and draft.new_key is None


@pytest.mark.parametrize("url", ["http://other.test:8080", "https://file.test:8080", "http://file.test:9"])
def test_a_new_server_needs_the_key_typed_again(url: str) -> None:
    assert problems(base_url=url)["api_key"] == "key_required_for_new_host"
    assert connection_draft(raw(base_url=url, api_key="new-key"), current=FILE).new_key == "new-key"


def test_a_new_server_without_any_current_key_needs_nothing() -> None:
    assert connection_draft(raw(base_url="http://other.test"), current=None).base_url == "http://other.test"


def test_resulting_prefers_the_typed_key_then_the_stored_then_the_file() -> None:
    draft = connection_draft(raw(), current=FILE)
    assert resulting(draft, FILE, stored()) is not None
    assert resulting(draft, FILE, stored()).api_key == "db-key-1234567"  # type: ignore[union-attr]
    assert resulting(draft, FILE, None).api_key == "file-key-12345"  # type: ignore[union-attr]
    typed = connection_draft(raw(api_key="typed"), current=FILE)
    assert resulting(typed, FILE, stored()).api_key == "typed"  # type: ignore[union-attr]
    cleared = connection_draft(raw(remove_key=True), current=FILE)
    assert cleared.clear_key and resulting(cleared, None, stored()) is None


def test_the_tail_is_shown_only_for_a_long_key() -> None:
    assert key_tail("abcdefgh1a2b") == "1a2b" and key_tail("short") == "" and key_tail(None) == ""
