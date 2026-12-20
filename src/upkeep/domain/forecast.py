"""The weight forecast (G1, D-181, D-182), pure and exact (`Fraction`): the 7 700 kcal/kg rule,
the reliability of the recent days, the daily rate and the ETA as a range. Days are rounded up
once, at output. Nothing is read or stored (invariant 9)."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from fractions import Fraction

from upkeep.domain import energy
from upkeep.domain.goal_progress import gap
from upkeep.domain.indicators import half_up
from upkeep.domain.metrics import AT_MOST

KCAL_PER_KG = 7700
WINDOW_DAYS = 14
MIN_COMPLETE_DAYS = 7
BAND_PERCENT = 25
MAX_ETA_DAYS = 730

RECENT = "recent"
PLAN = "plan"

REACHED = "reached"
NO_VALUE = "no_value"
NO_RATE = "no_rate"
WRONG_WAY = "wrong_way"
TOO_FAR = "too_far"
RANGE = "range"


def window(today: date) -> tuple[date, date]:
    """The reliability window: the last `WINDOW_DAYS` days, today included."""
    return today - timedelta(days=WINDOW_DAYS - 1), today


@dataclass(frozen=True)
class Reliability:
    """Complete days in the window, the window length and the minimum for a recent average."""

    complete: int
    window: int
    minimum: int

    @property
    def sufficient(self) -> bool:
        """True when enough days are complete."""
        return self.complete >= self.minimum


def reliability(complete_days: Iterable[date], today: date) -> Reliability:
    """Count the complete days inside `window(today)` (today counts once marked complete)."""
    first, last = window(today)
    count = len({day for day in complete_days if first <= day <= last})
    return Reliability(count, WINDOW_DAYS, MIN_COMPLETE_DAYS)


@dataclass(frozen=True)
class Rate:
    """The daily energy balance (negative: a deficit), where it comes from (`RECENT` or `PLAN`),
    the days it averages (0 for the plan) and whether it is reliable."""

    kcal_per_day: Fraction
    source: str
    days: int
    reliable: bool

    @property
    def rounded_kcal_per_day(self) -> int:
        """The daily balance rounded half up to whole kcal (output only)."""
        return half_up(self.kcal_per_day)


def rate(recent: Sequence[int], planned: int | None, reliability_: Reliability) -> Rate | None:
    """The recent mean balance with enough complete days, else the planned balance (unreliable
    unless the days suffice), else None."""
    if reliability_.sufficient and len(recent) >= MIN_COMPLETE_DAYS:
        return Rate(Fraction(sum(recent), len(recent)), RECENT, len(recent), True)
    if planned is not None:
        return Rate(Fraction(planned), PLAN, 0, reliability_.sufficient)
    return None


@dataclass(frozen=True)
class Eta:
    """The forecast of a weight goal: its state, what remains (grams), the energy needed, the
    rate used, the range in days and dates, and the balance a deadline would need."""

    state: str
    remaining_g: int
    kcal_needed: int
    rate: Rate | None
    days_min: int | None
    days_max: int | None
    earliest: date | None
    latest: date | None
    deadline_kcal_per_day: int | None

    @property
    def weeks_min(self) -> int | None:
        """`days_min` in weeks, rounded up (None without a range)."""
        return None if self.days_min is None else _ceil(Fraction(self.days_min, 7))

    @property
    def weeks_max(self) -> int | None:
        """`days_max` in weeks, rounded up (None without a range)."""
        return None if self.days_max is None else _ceil(Fraction(self.days_max, 7))


def _ceil(value: Fraction) -> int:
    return -((-value.numerator) // value.denominator)


def _state(eta: Eta, state: str) -> Eta:
    return Eta(state, eta.remaining_g, eta.kcal_needed, eta.rate, None, None, None, None, None)


def _deadline_balance(
    kcal: Fraction, comparator: str, today: date, deadline: date | None, latest: date
) -> int | None:
    if deadline is None or deadline <= today or latest <= deadline:
        return None
    needed = half_up(kcal / (deadline - today).days)
    return -needed if comparator == AT_MOST else needed


def eta(
    current_g: int | None,
    target_g: int,
    comparator: str,
    rate_: Rate | None,
    today: date,
    deadline: date | None,
) -> Eta:
    """The ETA range: `remaining x 7 700 / 1 000` kcal over the rate ± 25 %, days rounded up.
    States: no value, reached, no rate, wrong way (zero or opposite balance), too far (latest
    date beyond `MAX_ETA_DAYS`), else a range."""
    if current_g is None:
        return Eta(NO_VALUE, 0, 0, rate_, None, None, None, None, None)
    remaining = gap(comparator, current_g, target_g).amount
    kcal = Fraction(remaining * KCAL_PER_KG, 1000)
    base = Eta(RANGE, remaining, half_up(kcal), rate_, None, None, None, None, None)
    if remaining == 0:
        return _state(base, REACHED)
    if rate_ is None:
        return _state(base, NO_RATE)
    daily = rate_.kcal_per_day
    right_way = daily < 0 if comparator == AT_MOST else daily > 0
    if not right_way:
        return _state(base, WRONG_WAY)
    magnitude = abs(daily)
    low = _ceil(kcal / (magnitude * Fraction(100 + BAND_PERCENT, 100)))
    high = _ceil(kcal / (magnitude * Fraction(100 - BAND_PERCENT, 100)))
    if high > MAX_ETA_DAYS:
        return _state(base, TOO_FAR)
    latest = today + timedelta(days=high)
    return Eta(
        RANGE,
        remaining,
        base.kcal_needed,
        rate_,
        low,
        high,
        today + timedelta(days=low),
        latest,
        _deadline_balance(kcal, comparator, today, deadline, latest),
    )


# --- the logged energy balance (N8, D-342, D-343)

COUNTED = "counted"
INCOMPLETE = "incomplete"
NO_INTAKE = "no_intake"
NO_EXPENDITURE = "no_expenditure"


@dataclass(frozen=True)
class BalanceDay:
    """One day for the logged balance: whether it is marked complete, the energy eaten (None when
    the day's energy is partial) and the expenditure (None without a basal)."""

    local_date: date
    complete: bool
    eaten_kcal: int | None
    expenditure: int | None


def day_reason(day: BalanceDay) -> str:
    """Why the day counts (`COUNTED`) or not: `INCOMPLETE` (not marked complete), `NO_INTAKE`
    (complete but its energy is partial) or `NO_EXPENDITURE`. The one counted-day rule."""
    if not day.complete:
        return INCOMPLETE
    if day.eaten_kcal is None:
        return NO_INTAKE
    if day.expenditure is None:
        return NO_EXPENDITURE
    return COUNTED


def day_balance(day: BalanceDay) -> int | None:
    """The day's balance (eaten minus expenditure, negative a deficit) when it counts, else None."""
    if day_reason(day) != COUNTED:
        return None
    assert day.eaten_kcal is not None
    return energy.balance(day.eaten_kcal, day.expenditure)


def estimated_fat_g(kcal: int) -> int:
    """The fat change in grams a balance of `kcal` implies (signed), half up, at `KCAL_PER_KG`."""
    return half_up(Fraction(kcal * 1000, KCAL_PER_KG))


@dataclass(frozen=True)
class BalancePoint:
    """A counted day: its balance, the cumulative balance up to it and the fat change it implies."""

    local_date: date
    day_kcal: int
    cumulative_kcal: int
    estimated_g: int


@dataclass(frozen=True)
class CumulativeBalance:
    """The counted days in order, the uncounted days per reason, the total and its estimated fat."""

    points: tuple[BalancePoint, ...]
    uncounted: Mapping[str, int]
    total_kcal: int
    estimated_g: int

    @property
    def counted(self) -> int:
        """The number of counted days."""
        return len(self.points)

    @property
    def uncounted_total(self) -> int:
        """The number of days left out."""
        return sum(self.uncounted.values())


def cumulative_balance(days: Sequence[BalanceDay]) -> CumulativeBalance:
    """The cumulative balance of `days` (ascending): exact whole-kcal sums, grams from each
    cumulative total (never a sum of rounded grams); uncounted days counted per reason."""
    points: list[BalancePoint] = []
    uncounted: dict[str, int] = {}
    total = 0
    for day in days:
        balance = day_balance(day)
        if balance is None:
            reason = day_reason(day)
            uncounted[reason] = uncounted.get(reason, 0) + 1
            continue
        total += balance
        points.append(BalancePoint(day.local_date, balance, total, estimated_fat_g(total)))
    return CumulativeBalance(tuple(points), uncounted, total, estimated_fat_g(total))
