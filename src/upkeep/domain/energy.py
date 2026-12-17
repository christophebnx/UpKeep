"""Energy rules (E1, D-170 to D-175): what an exercise burns, what a session burns net of rest,
the basal metabolism, and the day's expenditure, target and balance.

Pure and exact: every computation uses `fractions.Fraction`; a number is rounded half up to whole
kcal once, at output (per session, per day, for the basal), and rounding never feeds back.
Nothing here is stored but the per-exercise method and MET and a session's measured kcal
(invariant 9): basal, gross, net, target and balance are computed on every read.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from fractions import Fraction

from upkeep.domain import body, units
from upkeep.domain.catalog import Problem, choice_input, raise_if, unit_input
from upkeep.domain.indicators import half_up
from upkeep.domain.profile import Profile, age_on
from upkeep.domain.provenance import Provenance, provenance_draft
from upkeep.domain.timestamps import from_text
from upkeep.domain.vocabulary import ENERGY_METHODS, SESSION_ENERGY_SOURCES

KCAL_PER_KG_KM = 1
CATEGORY_DEFAULT_MET_TENTHS: Mapping[str, int] = {
    "strength": 35,
    "bodyweight": 38,
    "kettlebell": 60,
    "cardio": 70,
    "intervals": 80,
}
"""The MET x 10 of an exercise with no MET of its own, per category (D-171)."""
MET_RANGE_TENTHS = (10, 200)
MEASURED_KCAL_RANGE = (1, 5000)
MAX_SESSION_S = 3 * 3600
FALLBACK_SET_S = 180
SECONDS_PER_DAY = 86_400
MET_SCALE = 1

KATCH_MCARDLE = "katch_mcardle"
MIFFLIN_ST_JEOR = "mifflin_st_jeor"
PER_KM, MET, NONE = ENERGY_METHODS
ESTIMATED = "estimated"
MEASURED = "measured"

MISSING_WEIGHT = "weight"
MISSING_DISTANCE = "distance"
MISSING_BASAL = "basal"
MISSING_HEIGHT = "height"
MISSING_BIRTH_DATE = "birth_date"
MISSING_SEX = "sex"


def round_kcal(value: Fraction) -> int:
    """`value` rounded half up to a whole number of kcal."""
    return half_up(value)


# --- exercise setting (form rule) -----------------------------------------------------------------


@dataclass(frozen=True)
class EnergySetting:
    """How an exercise burns energy as stored: a method key (None: the category default) and a MET
    x 10 (None: the category MET; read only by `met`)."""

    method: str | None = None
    met_tenths: int | None = None


DEFAULT = EnergySetting()


def met_text(tenths: int) -> str:
    """A MET x 10 as plain decimal text, « 8,0 »: the one MET formatter."""
    return units.decimal_text(tenths, MET_SCALE, keep_zeros=True)


def _met(problems: list[Problem], raw: str | None) -> int | None:
    value = unit_input(problems, "met", units.DECIMAL, raw, required=False, scale=MET_SCALE)
    low, high = MET_RANGE_TENTHS
    if value is not None and not low <= value <= high:
        problems.append(Problem("met", "met_range", {"min": met_text(low), "max": met_text(high)}))
        return None
    return value


def energy_setting_draft(
    problems: list[Problem], raw_method: str | None, raw_met: str | None
) -> EnergySetting:
    """The energy fields of the exercise form: a method key (`invalid_choice`; empty = the category
    default) and a MET as « 8,0 » (unit codes, `met_range`). Problems are appended to the caller's
    list so the form reports everything at once."""
    method = choice_input(problems, "energy_method", raw_method, ENERGY_METHODS, required=False)
    return EnergySetting(method, _met(problems, raw_met))


def effective(setting: EnergySetting, category: str) -> tuple[str, int | None]:
    """The method in use and its MET x 10: `per_km` and `none` have no MET; no method means `met`
    at the exercise's MET, else the category's."""
    method = setting.method or MET
    if method != MET:
        return method, None
    return MET, setting.met_tenths or CATEGORY_DEFAULT_MET_TENTHS[category]


# --- basal metabolism (D-173) ---------------------------------------------------------------------


@dataclass(frozen=True)
class BodyState:
    """The weight and body fat as of a day, with the local date each was read on."""

    weight_g: int | None = None
    weight_on: str | None = None
    body_fat_tenths: int | None = None
    body_fat_on: str | None = None


@dataclass(frozen=True)
class Basal:
    """A basal metabolism: the formula key, its exact kcal per day, the lean mass used (Katch-
    McArdle) and the inputs the panel shows."""

    formula: str
    kcal_exact: Fraction
    lean_g: int | None
    inputs: Mapping[str, int | str]

    @property
    def kcal(self) -> int:
        """The basal in whole kcal, rounded half up."""
        return round_kcal(self.kcal_exact)


def katch_mcardle(lean_g: int) -> Fraction:
    """370 + 21,6 x lean mass in kg."""
    return 370 + Fraction(216, 10) * Fraction(lean_g, 1000)


def mifflin_st_jeor(weight_g: int, height_mm: int, age: int, sex: str) -> Fraction:
    """10 x kg + 6,25 x cm - 5 x age, + 5 for a man and - 161 for a woman."""
    offset = 5 if sex == "male" else -161
    return 10 * Fraction(weight_g, 1000) + Fraction(625, 100) * Fraction(height_mm, 10) - 5 * age + offset


def _known(**inputs: int | str | None) -> dict[str, int | str]:
    return {key: value for key, value in inputs.items() if value is not None}


def basal(state: BodyState, profile: Profile, day: date) -> Basal | None:
    """Katch-McArdle when weight and body fat are known (lean mass by `body.lean_mass_g`), else
    Mifflin-St Jeor from the profile at its age on `day`, else None."""
    weight = state.weight_g
    if weight is None:
        return None
    if state.body_fat_tenths is not None:
        lean = body.lean_mass_g(weight, state.body_fat_tenths)
        inputs = _known(
            weight_g=weight,
            weight_on=state.weight_on,
            body_fat_tenths=state.body_fat_tenths,
            body_fat_on=state.body_fat_on,
            lean_g=lean,
        )
        return Basal(KATCH_MCARDLE, katch_mcardle(lean), lean, inputs)
    if profile.height_mm is None or profile.birth_date is None or profile.sex is None:
        return None
    age = age_on(profile.birth_date, day)
    inputs = _known(weight_g=weight, height_mm=profile.height_mm, age=age, sex=profile.sex)
    return Basal(MIFFLIN_ST_JEOR, mifflin_st_jeor(weight, profile.height_mm, age, profile.sex), None, inputs)


def missing_for_basal(state: BodyState, profile: Profile) -> tuple[str, ...]:
    """What stops a basal: `weight` first, then, when body fat does not allow Katch-McArdle,
    `height`, `birth_date` and `sex` (empty when a basal exists)."""
    missing: list[str] = []
    if state.weight_g is None:
        missing.append(MISSING_WEIGHT)
    if state.weight_g is None or state.body_fat_tenths is None:
        missing += [
            key
            for key, value in (
                (MISSING_HEIGHT, profile.height_mm),
                (MISSING_BIRTH_DATE, profile.birth_date),
                (MISSING_SEX, profile.sex),
            )
            if value is None
        ]
    return tuple(missing)


def resting_per_s(basal_: Basal, factor_hundredths: int) -> Fraction:
    """The sedentary rate in kcal per second: basal x factor / 100 / 86 400."""
    return basal_.kcal_exact * factor_hundredths / 100 / SECONDS_PER_DAY


# --- exercise kcal (D-171, D-172, D-174) ----------------------------------------------------------


@dataclass(frozen=True)
class ExerciseFacts:
    """The live sets of one exercise within one session (all set types), summed."""

    exercise_id: int
    name: str
    category: str
    setting: EnergySetting
    set_count: int
    duration_s: int
    distance_m: int


@dataclass(frozen=True)
class SessionFacts:
    """A session as the energy rules read it: its stored times and override, and its exercises."""

    id: int
    local_date: str
    started_at: str
    ended_at: str | None
    last_set_at: str | None
    measured_kcal: int | None
    source: str | None
    exercises: tuple[ExerciseFacts, ...]
    title: str | None = None
    """The template's name (display only; None: a free session)."""


def wall_seconds(session: SessionFacts) -> int:
    """From the start to the end of a closed session, else to its last set (no clock read); 0
    without an end; capped at `MAX_SESSION_S`."""
    end = session.ended_at or session.last_set_at
    if end is None:
        return 0
    seconds = int((from_text(end) - from_text(session.started_at)).total_seconds())
    return min(max(0, seconds), MAX_SESSION_S)


def _shares(pool: int, counts: Sequence[int]) -> list[int]:
    """`pool` split in proportion to `counts`, summing exactly to `pool` (cumulative rounding)."""
    total = sum(counts)
    shares: list[int] = []
    done = cumulative = 0
    for count in counts:
        cumulative += count
        upto = pool * cumulative // total
        shares.append(upto - done)
        done = upto
    return shares


def durations(session: SessionFacts) -> dict[int, int]:
    """The seconds of each exercise (D-172): a timed one uses its set durations; the untimed share
    the wall time left, by live set count; with nothing left, 180 s per set."""
    timed = {e.exercise_id: e.duration_s for e in session.exercises if e.duration_s > 0}
    untimed = [e for e in session.exercises if e.duration_s <= 0]
    pool = max(0, wall_seconds(session) - sum(timed.values()))
    if not untimed:
        return timed
    if pool == 0:
        timed.update({e.exercise_id: e.set_count * FALLBACK_SET_S for e in untimed})
        return timed
    shares = _shares(pool, [e.set_count for e in untimed]) if any(e.set_count for e in untimed) else None
    for index, exercise in enumerate(untimed):
        timed[exercise.exercise_id] = 0 if shares is None else shares[index]
    return timed


@dataclass(frozen=True)
class ExerciseEnergy:
    """What one exercise burned in a session: the method, its MET, the seconds and metres used, the
    exact gross kcal (None when unknown) and why it is unknown (`weight` or `distance`)."""

    exercise_id: int
    name: str
    method: str
    met_tenths: int | None
    duration_s: int
    distance_m: int
    gross_exact: Fraction | None
    missing: str | None
    weight_g: int | None = None


def _gross(
    method: str, met_tenths: int | None, weight_g: int, seconds: int, distance_m: int
) -> Fraction | None:
    kilos = Fraction(weight_g, 1000)
    if method == PER_KM:
        return KCAL_PER_KG_KM * kilos * Fraction(distance_m, 1000) if distance_m else None
    assert met_tenths is not None
    return Fraction(met_tenths, 10) * kilos * Fraction(seconds, 3600)


def exercise_gross(facts: ExerciseFacts, seconds: int, weight_g: int | None) -> ExerciseEnergy:
    """The gross kcal of one exercise (D-171): `per_km` = kg x km x 1, `met` = MET x kg x h, `none`
    = 0. Unknown without a weight (`weight`) or, for `per_km`, without a distance (`distance`)."""
    method, met_tenths = effective(facts.setting, facts.category)

    def result(gross: Fraction | None, missing: str | None) -> ExerciseEnergy:
        return ExerciseEnergy(
            facts.exercise_id,
            facts.name,
            method,
            met_tenths,
            seconds,
            facts.distance_m,
            gross,
            missing,
            weight_g,
        )

    if method == NONE:
        return result(Fraction(0), None)
    if weight_g is None:
        return result(None, MISSING_WEIGHT)
    gross = _gross(method, met_tenths, weight_g, seconds, facts.distance_m)
    return result(gross, MISSING_DISTANCE if gross is None else None)


@dataclass(frozen=True)
class SessionEnergy:
    """What a session burned: its origin (`estimated` / `measured`), whole-kcal gross, net of rest
    and the exact net, the seconds, the resting share, the measured source, each exercise's
    estimate and what is missing (`weight`, `basal`, `distance`)."""

    session_id: int
    local_date: str
    origin: str
    gross: int | None
    net: int | None
    net_exact: Fraction | None
    duration_s: int
    resting: int | None
    source: str | None
    exercises: tuple[ExerciseEnergy, ...]
    missing: tuple[str, ...]
    title: str | None = None

    @property
    def estimate(self) -> int:
        """The estimated gross kcal of the known exercises (what a measured value replaces)."""
        known = (e.gross_exact for e in self.exercises if e.gross_exact is not None)
        return round_kcal(sum(known, Fraction(0)))


def _session_missing(
    exercises: Sequence[ExerciseEnergy], weight_g: int | None, basal_: Basal | None, measured: bool
) -> tuple[str, ...]:
    keys = [e.missing for e in exercises if e.missing]
    if basal_ is None and (measured or weight_g is not None):
        keys.append(MISSING_BASAL)
    return tuple(dict.fromkeys(keys))


def session_energy(
    session: SessionFacts, weight_g: int | None, basal_: Basal | None, factor: int
) -> SessionEnergy:
    """The energy of one session (D-174). Estimated: gross = the known exercise estimates. Measured:
    the typed kcal replaces it (the per-exercise estimate stays listed). Net = max(0, gross -
    resting over the exercise seconds, or over the wall time when no set has a duration); without a
    basal an estimate has no net and a measured value counts in full."""
    seconds = durations(session)
    exercises = tuple(
        exercise_gross(facts, seconds.get(facts.exercise_id, 0), weight_g) for facts in session.exercises
    )
    measured = session.measured_kcal is not None
    total = sum(seconds.values()) or (wall_seconds(session) if measured else 0)
    resting = None if basal_ is None else resting_per_s(basal_, factor) * total
    known = [e.gross_exact for e in exercises if e.gross_exact is not None]
    gross: Fraction | None = Fraction(session.measured_kcal) if measured else None
    if gross is None and (weight_g is not None or not session.exercises):
        gross = sum(known, Fraction(0))
    net = None if gross is None else max(Fraction(0), gross - (resting or 0))
    if gross is not None and resting is None and not measured:
        net = None
    return SessionEnergy(
        session.id,
        session.local_date,
        MEASURED if measured else ESTIMATED,
        None if gross is None else round_kcal(gross),
        None if net is None else round_kcal(net),
        net,
        total,
        None if resting is None else round_kcal(resting),
        session.source if measured else None,
        exercises,
        _session_missing(exercises, weight_g, basal_, measured),
        session.title,
    )


# --- measured override ----------------------------------------------------------------------------


@dataclass(frozen=True)
class MeasuredDraft:
    """A session's measured kcal and its provenance; both empty clears the override."""

    kcal: int | None
    provenance: Provenance


def measured_draft(raw_kcal: str | None, raw_source: str | None) -> MeasuredDraft:
    """The override typed on the session page: an empty kcal clears both parts; otherwise whole kcal
    (unit codes, `out_of_range_energy`) and a source key (`invalid_choice`; empty = unknown)."""
    if not (raw_kcal or "").strip():
        return MeasuredDraft(None, Provenance())
    problems: list[Problem] = []
    kcal = unit_input(problems, "measured_kcal", units.ENERGY, raw_kcal, required=True)
    low, high = MEASURED_KCAL_RANGE
    if kcal is not None and not low <= kcal <= high:
        problems.append(Problem("measured_kcal", "out_of_range_energy", {"min": str(low), "max": str(high)}))
    provenance = provenance_draft(
        problems, raw_source, None, None, sources=SESSION_ENERGY_SOURCES, methods=(), confidences=()
    )
    raise_if(problems)
    return MeasuredDraft(kcal, provenance)


# --- day (D-175) ----------------------------------------------------------------------------------


@dataclass(frozen=True)
class DayEnergy:
    """A day's energy: the basal and factor, the sedentary kcal, each session, the exercise net, the
    expenditure (None without a basal), the plan base and the target = base + exercise net (None
    without a plan), and what is missing."""

    local_date: date
    basal: Basal | None
    factor: int
    sedentary: int | None
    sessions: tuple[SessionEnergy, ...]
    exercise_net: int
    expenditure: int | None
    plan_base: int | None
    target: int | None
    missing: tuple[str, ...]


def target_of(plan_base: int | None, exercise_net: int) -> int | None:
    """A day's energy target: the plan's base kcal plus the exercise net (D-175); None without a plan."""
    return None if plan_base is None else plan_base + exercise_net


def day_energy(
    local_date: date,
    state: BodyState,
    profile: Profile,
    sessions: Sequence[SessionFacts],
    plan_base: int | None,
) -> DayEnergy:
    """The one assembly of a day, used for one day and for a range."""
    basal_ = basal(state, profile, local_date)
    factor = profile.factor
    results = tuple(session_energy(s, state.weight_g, basal_, factor) for s in sessions)
    net = sum((r.net_exact for r in results if r.net_exact is not None), Fraction(0))
    sedentary = None if basal_ is None else basal_.kcal_exact * factor / 100
    exercise_net = round_kcal(net)
    missing = list(missing_for_basal(state, profile)) if basal_ is None else []
    missing += [key for r in results for key in r.missing if key != MISSING_BASAL or not missing]
    return DayEnergy(
        local_date,
        basal_,
        factor,
        None if sedentary is None else round_kcal(sedentary),
        results,
        exercise_net,
        None if sedentary is None else round_kcal(sedentary + net),
        plan_base,
        target_of(plan_base, exercise_net),
        tuple(dict.fromkeys(missing)),
    )


def balance(eaten_kcal: int, expenditure: int | None) -> int | None:
    """Eaten minus expenditure, whole kcal: negative is a deficit; None without an expenditure."""
    return None if expenditure is None else eaten_kcal - expenditure
