"""The user profile (D-102): height, birth date, sex and activity factor, every field optional.
They feed the energy estimate of E1 (Mifflin-St Jeor); age and basal formulas are E1's.

Stored as `app_setting` text (`to_settings` / `from_settings`); typed in display units
(`profile_draft`): height in cm, a local date, « 1,20 ». Refusals are `catalog.CatalogError`
problems on the fields `height`, `birth_date`, `sex`, `sedentary_factor` (D-050).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date

from upkeep.domain import units
from upkeep.domain.catalog import Problem, raise_if
from upkeep.domain.text import is_digits
from upkeep.domain.timestamps import parse_day

SEXES: tuple[str, ...] = ("female", "male")
"""Mifflin-St Jeor needs one of the two (E1)."""
HEIGHT_RANGE_MM = (1000, 2500)
SEDENTARY_RANGE = (100, 150)
"""Activity factor in hundredths, 1,00 to 1,50."""
DEFAULT_SEDENTARY_FACTOR = 120
AGE_RANGE = (10, 120)
FACTOR_SCALE = 2

HEIGHT_KEY = "profile.height_mm"
BIRTH_DATE_KEY = "profile.birth_date"
SEX_KEY = "profile.sex"
FACTOR_KEY = "profile.sedentary_factor"
SETTING_KEYS = (HEIGHT_KEY, BIRTH_DATE_KEY, SEX_KEY, FACTOR_KEY)


@dataclass(frozen=True)
class Profile:
    """What the user gave: height in millimetres, birth date, sex key, activity factor in
    hundredths; each None when not given."""

    height_mm: int | None = None
    birth_date: date | None = None
    sex: str | None = None
    sedentary_factor: int | None = None

    @property
    def factor(self) -> int:
        """The activity factor in use: the given one, else `DEFAULT_SEDENTARY_FACTOR`."""
        return DEFAULT_SEDENTARY_FACTOR if self.sedentary_factor is None else self.sedentary_factor


def _height(problems: list[Problem], raw: str | None) -> int | None:
    text = (raw or "").strip()
    if not text:
        return None
    try:
        value = units.parse(units.LENGTH, text)
    except units.UnitError as error:
        problems.append(Problem("height", error.code))
        return None
    if not HEIGHT_RANGE_MM[0] <= value <= HEIGHT_RANGE_MM[1]:
        problems.append(Problem("height", "height_range"))
        return None
    return value


def _age(birth: date, today: date) -> int:
    return today.year - birth.year - ((today.month, today.day) < (birth.month, birth.day))


def _birth_date(problems: list[Problem], raw: str | None, today: str) -> date | None:
    text = (raw or "").strip()
    if not text:
        return None
    day = parse_day(text)
    if day is None:
        problems.append(Problem("birth_date", "bad_date"))
        return None
    now = date.fromisoformat(today)
    if day > now:
        problems.append(Problem("birth_date", "date_in_future"))
        return None
    if not AGE_RANGE[0] <= _age(day, now) <= AGE_RANGE[1]:
        problems.append(Problem("birth_date", "age_range"))
        return None
    return day


def _sex(problems: list[Problem], raw: str | None) -> str | None:
    text = (raw or "").strip()
    if not text:
        return None
    if text not in SEXES:
        problems.append(Problem("sex", "invalid_choice"))
        return None
    return text


def _factor(problems: list[Problem], raw: str | None) -> int | None:
    text = (raw or "").strip()
    if not text:
        return None
    try:
        value = units.parse(units.DECIMAL, text, scale=FACTOR_SCALE)
    except units.UnitError as error:
        problems.append(Problem("sedentary_factor", error.code))
        return None
    if not SEDENTARY_RANGE[0] <= value <= SEDENTARY_RANGE[1]:
        problems.append(Problem("sedentary_factor", "sedentary_range"))
        return None
    return value


def profile_draft(
    raw_height: str | None,
    raw_birth_date: str | None,
    raw_sex: str | None,
    raw_factor: str | None,
    today: str,
) -> Profile:
    """The profile typed in the form: height in cm (unit codes, `height_range`), an ISO birth
    date (`bad_date`, `date_in_future`, `age_range`: 10 to 120 years at `today`), a sex key
    (`invalid_choice`), the factor as « 1,20 » (unit codes, `sedentary_range`). Every field is
    optional (empty → None); every problem at once (`CatalogError`)."""
    problems: list[Problem] = []
    profile = Profile(
        _height(problems, raw_height),
        _birth_date(problems, raw_birth_date, today),
        _sex(problems, raw_sex),
        _factor(problems, raw_factor),
    )
    raise_if(problems)
    return profile


def to_settings(profile: Profile) -> dict[str, str | None]:
    """The `app_setting` text of each key; None means « not given » (the key is deleted)."""
    return {
        HEIGHT_KEY: None if profile.height_mm is None else str(profile.height_mm),
        BIRTH_DATE_KEY: None if profile.birth_date is None else profile.birth_date.isoformat(),
        SEX_KEY: profile.sex,
        FACTOR_KEY: None if profile.sedentary_factor is None else str(profile.sedentary_factor),
    }


def _stored_int(text: str | None, low: int, high: int) -> int | None:
    if text is None or not is_digits(text) or not low <= int(text) <= high:
        return None
    return int(text)


def from_settings(values: Mapping[str, str]) -> Profile:
    """The profile of stored text; an absent or unparseable value reads as not given."""
    birth = values.get(BIRTH_DATE_KEY)
    sex = values.get(SEX_KEY)
    return Profile(
        _stored_int(values.get(HEIGHT_KEY), *HEIGHT_RANGE_MM),
        None if birth is None else parse_day(birth),
        sex if sex in SEXES else None,
        _stored_int(values.get(FACTOR_KEY), *SEDENTARY_RANGE),
    )
