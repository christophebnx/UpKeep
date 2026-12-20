"""`services.macros.month_macros` (N10, D-375)."""

from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy.engine import Engine

from upkeep.services.macros import month_macros

USER = 1


def test_month_days_blanks_and_neighbours(migrated_engine: Engine) -> None:
    month = month_macros(migrated_engine, USER, date(2026, 12, 1))
    assert len(month.days) == 31 and all(day.eaten is None for day in month.days)
    assert month.weeks[0][:1] == (None,) and month.weeks[0][1] is not None
    assert month.previous_month == date(2026, 11, 1) and month.next_month == date(2027, 1, 1)
    assert month.totals["energy"].entry_days == 0


def test_calendar_ends_have_no_neighbour(migrated_engine: Engine) -> None:
    assert month_macros(migrated_engine, USER, date(1, 1, 1)).previous_month is None
    assert month_macros(migrated_engine, USER, date(9999, 12, 1)).next_month is None


def test_a_month_starts_on_the_first(migrated_engine: Engine) -> None:
    with pytest.raises(ValueError):
        month_macros(migrated_engine, USER, date(2026, 12, 2))
