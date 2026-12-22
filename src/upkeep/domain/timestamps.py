"""Database timestamp text: UTC `YYYY-MM-DDTHH:MM:SSZ`, the one format of every timestamp column.

Pure: callers pass aware datetimes in; seconds precision (microseconds are dropped).
"""

from __future__ import annotations

import re
from datetime import UTC, date, datetime

from upkeep.domain.errors import DomainError

TEXT_FORMAT = "%Y-%m-%dT%H:%M:%SZ"
_ISO_DAY = re.compile(r"\d{4}-\d{2}-\d{2}", re.ASCII)
_ISO_MONTH = re.compile(r"\d{4}-\d{2}", re.ASCII)


class TimestampError(DomainError):
    """A datetime without a time zone, or a text that is not a database timestamp."""


def to_text(moment: datetime) -> str:
    """`moment` (aware) as UTC database text; a naive datetime is refused."""
    if moment.tzinfo is None or moment.utcoffset() is None:
        raise TimestampError("timestamp must be timezone-aware")
    return moment.astimezone(UTC).strftime(TEXT_FORMAT)


def from_text(text: str) -> datetime:
    """The aware UTC datetime of a database timestamp text."""
    try:
        return datetime.strptime(text, TEXT_FORMAT).replace(tzinfo=UTC)
    except ValueError:
        raise TimestampError(f"not a database timestamp: {text!r}") from None


def parse_day(text: str) -> date | None:
    """The date of local `YYYY-MM-DD` text (ASCII digits, no other ISO form), else None."""
    if not _ISO_DAY.fullmatch(text):
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def month_text(day: date) -> str:
    """The local `YYYY-MM` text of the month of `day` (zero-padded year); inverse of `parse_month`."""
    return f"{day.year:04d}-{day.month:02d}"


def parse_month(text: str) -> date | None:
    """The first day of local `YYYY-MM` text (ASCII digits, month 01 to 12, year from 0001), else None."""
    if not _ISO_MONTH.fullmatch(text):
        return None
    try:
        return date.fromisoformat(f"{text}-01")
    except ValueError:
        return None
