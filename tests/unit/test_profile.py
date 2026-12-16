"""Profile rules (D-102)."""

from __future__ import annotations

from datetime import date

import pytest

from upkeep.domain.catalog import CatalogError
from upkeep.domain.profile import (
    DEFAULT_SEDENTARY_FACTOR,
    Profile,
    from_settings,
    profile_draft,
    to_settings,
)

TODAY = "2026-12-16"


def refused(*raw: str | None) -> list[tuple[str, str]]:
    with pytest.raises(CatalogError) as error:
        profile_draft(*raw, TODAY)
    return [(problem.field, problem.code) for problem in error.value.problems]


def test_everything_empty_is_valid() -> None:
    assert profile_draft(None, "", " ", None, TODAY) == Profile()
    assert Profile().factor == DEFAULT_SEDENTARY_FACTOR == 120


def test_valid_profile_in_display_units() -> None:
    profile = profile_draft("175,5", "1979-03-12", "male", "1,35", TODAY)
    assert profile == Profile(1755, date(1979, 3, 12), "male", 135)
    assert profile.factor == 135


@pytest.mark.parametrize(
    ("raw", "problem"),
    [
        (("99", None, None, None), ("height", "height_range")),
        (("251", None, None, None), ("height", "height_range")),
        (("abc", None, None, None), ("height", "not_a_number")),
        (("175,55", None, None, None), ("height", "too_many_decimals")),
        ((None, "12/03/1979", None, None), ("birth_date", "bad_date")),
        ((None, "2027-01-01", None, None), ("birth_date", "date_in_future")),
        ((None, "2020-01-01", None, None), ("birth_date", "age_range")),
        ((None, "1900-01-01", None, None), ("birth_date", "age_range")),
        ((None, None, "other", None), ("sex", "invalid_choice")),
        ((None, None, None, "0,99"), ("sedentary_factor", "sedentary_range")),
        ((None, None, None, "1,51"), ("sedentary_factor", "sedentary_range")),
        ((None, None, None, "1,255"), ("sedentary_factor", "too_many_decimals")),
    ],
)
def test_each_refusal(raw: tuple[str | None, ...], problem: tuple[str, str]) -> None:
    assert refused(*raw) == [problem]


def test_age_bounds_are_inclusive_on_the_birthday() -> None:
    assert profile_draft(None, "2016-12-16", None, None, TODAY).birth_date == date(2016, 12, 16)
    assert refused(None, "2016-12-17", None, None) == [("birth_date", "age_range")]
    assert profile_draft(None, "1905-12-17", None, None, TODAY).birth_date == date(1905, 12, 17)
    assert refused(None, "1905-12-16", None, None) == [("birth_date", "age_range")]


def test_several_problems_at_once() -> None:
    assert refused("1", "x", "z", "9") == [
        ("height", "height_range"),
        ("birth_date", "bad_date"),
        ("sex", "invalid_choice"),
        ("sedentary_factor", "sedentary_range"),
    ]


def test_settings_round_trip() -> None:
    profile = Profile(1755, date(1979, 3, 12), "female", 105)
    stored = to_settings(profile)
    assert stored == {
        "profile.height_mm": "1755",
        "profile.birth_date": "1979-03-12",
        "profile.sex": "female",
        "profile.sedentary_factor": "105",
    }
    assert from_settings({k: v for k, v in stored.items() if v is not None}) == profile
    assert set(to_settings(Profile()).values()) == {None}


def test_unparseable_stored_text_reads_as_not_given() -> None:
    stored = {
        "profile.height_mm": "tall",
        "profile.birth_date": "yesterday",
        "profile.sex": "x",
        "profile.sedentary_factor": "9999",
    }
    assert from_settings(stored) == Profile()
    assert from_settings({}) == Profile()


def test_age_on_the_birthday_and_the_day_before() -> None:
    from datetime import date

    from upkeep.domain.profile import age_on

    birth = date(1979, 6, 1)
    assert age_on(birth, date(2026, 6, 1)) == 47
    assert age_on(birth, date(2026, 5, 31)) == 46
