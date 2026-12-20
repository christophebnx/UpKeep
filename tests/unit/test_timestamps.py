from datetime import UTC, datetime, timedelta, timezone

import pytest

from upkeep.domain.errors import DomainError
from upkeep.domain.timestamps import TimestampError, from_text, to_text


def test_round_trip_in_utc() -> None:
    moment = datetime(2026, 11, 3, 18, 4, 5, tzinfo=UTC)
    assert to_text(moment) == "2026-11-03T18:04:05Z"
    assert from_text("2026-11-03T18:04:05Z") == moment


def test_other_zone_is_converted_and_microseconds_dropped() -> None:
    paris = timezone(timedelta(hours=1))
    assert to_text(datetime(2026, 11, 3, 19, 4, 5, 999999, tzinfo=paris)) == "2026-11-03T18:04:05Z"


def test_naive_datetime_is_refused() -> None:
    with pytest.raises(DomainError):
        to_text(datetime(2026, 11, 3, 18, 4, 5))


@pytest.mark.parametrize("text", ["2026-11-03 18:04:05", "2026-11-03T18:04:05+00:00", "", "x"])
def test_malformed_text_is_refused(text: str) -> None:
    with pytest.raises(TimestampError):
        from_text(text)


def test_parsed_value_is_aware_utc() -> None:
    assert from_text("2026-01-01T00:00:00Z").tzinfo is UTC


def test_parse_day_reads_only_iso_ascii_dates() -> None:
    from datetime import date

    from upkeep.domain.timestamps import parse_day

    assert parse_day("2026-12-16") == date(2026, 12, 16)
    for bad in ("", "2026-13-01", "2026-02-30", "16/12/2026", "2026-1-1", "٢٠٢٦-١٢-١٦", "20261216"):
        assert parse_day(bad) is None


def test_parse_month_reads_only_iso_ascii_months() -> None:
    from datetime import date

    from upkeep.domain.timestamps import parse_month

    assert parse_month("2026-12") == date(2026, 12, 1)
    assert parse_month("0001-01") == date(1, 1, 1)
    assert parse_month("9999-12") == date(9999, 12, 1)
    for bad in ("", "2026-13", "2026-00", "2026-1", "2026-12-01", "٢٠٢٦-١٢", "0000-01"):
        assert parse_month(bad) is None


def test_month_text_is_the_inverse_of_parse_month() -> None:
    from datetime import date

    from upkeep.domain.timestamps import month_text, parse_month

    assert month_text(date(2026, 12, 15)) == "2026-12"
    for first in (date(1, 1, 1), date(9, 3, 1), date(2026, 2, 1), date(9999, 12, 1)):
        assert parse_month(month_text(first)) == first
    assert month_text(date(1, 1, 1)) == "0001-01"
