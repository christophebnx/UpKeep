"""Resolution of a dictated session into a draft (A2b, D-209), pure and recomputed on every read from
the stored `SessionDictation` and the current catalog (invariant 9): the exercise of each item, the
values the exercise really records (anything else is dropped with a visible reason, never silently),
plausibility flags (the value is kept), the state of each row, the session's date and times with
their defaults (D-210). Inputs hold display texts (`domain/sessions.raw_texts`) that `set_draft` reads
back unchanged at commit. The page's current picks arrive as `RowChoice`s; nothing is stored.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta

from upkeep.domain import units
from upkeep.domain.catalog import (
    BOOL,
    ENUM,
    TEXT,
    TEXT_DEFAULT_MAX,
    FieldKind,
    Problem,
    choice_input,
    core_kind,
    date_input,
    raise_if,
    text_input,
    unit_input,
)
from upkeep.domain.session_dictation import (
    ANSWER_FIELDS,
    CatalogExercise,
    CatalogVariable,
    DictatedSet,
    DictatedValue,
    SessionDictation,
)
from upkeep.domain.sessions import (
    WORK,
    FieldValue,
    default_location,
    raw_texts,
    set_types,
)
from upkeep.domain.vocabulary import SESSION_LOCATIONS

OK, CHECK, UNRESOLVED = "ok", "check", "unresolved"
DEFAULT_START = time(12, 0)
STRENGTH_LOAD_CATEGORIES = ("strength", "kettlebell")
MANY_SETS = 30
PLAUSIBLE: dict[str, tuple[int, int]] = {
    "reps": (1, 200),
    "weight_g": (500, 500_000),
    "duration_s": (5, 6 * 3600),
    "distance_m": (10, 200_000),
}
"""Plausible bounds of a set's core values (inclusive); outside is a flag, the value is kept."""
KG_G = 1000


@dataclass(frozen=True)
class Reason:
    """Why a row or a set needs a look: a stable `code` (key `session_dictation.reason.<code>`) and
    the message parameters."""

    code: str
    params: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class SetChoice:
    """What the page holds for a set: its checkbox, type and input texts (None = not sent)."""

    include: bool | None = None
    type: str | None = None
    texts: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class RowChoice:
    """What the page holds for a row: the picked exercise, its checkbox, its settings and sets."""

    exercise_id: int | None = None
    include: bool | None = None
    settings: Mapping[str, str] = field(default_factory=dict)
    sets: Mapping[int, SetChoice] = field(default_factory=dict)


@dataclass(frozen=True)
class ResolvedSet:
    """A set of a draft row: its key `i.j`, type, input texts, flags and checkbox."""

    key: str
    number: int
    type: str
    texts: Mapping[str, str]
    reasons: tuple[Reason, ...]
    include: bool

    @property
    def flagged(self) -> bool:
        """True when the set carries a flag (its details open by default)."""
        return bool(self.reasons)


@dataclass(frozen=True)
class DictatedCore:
    """The core values of a dictated set of an unresolved row (read-only text, canonical)."""

    reps: int | None
    weight_g: int | None
    duration_s: int | None
    distance_m: int | None


@dataclass(frozen=True)
class ResolvedRow:
    """An item of the dictation as a draft row."""

    key: str
    said: str
    exercise: CatalogExercise | None
    state: str
    reasons: tuple[Reason, ...]
    settings: Mapping[str, str]
    sets: tuple[ResolvedSet, ...]
    dictated: tuple[DictatedCore, ...]
    notes: str | None
    include: bool

    @property
    def kept_sets(self) -> tuple[ResolvedSet, ...]:
        """The sets that would be committed (row and set checked)."""
        return tuple(s for s in self.sets if s.include) if self.include and self.exercise else ()

    @property
    def committed(self) -> bool:
        """Whether the row writes anything: matched, checked, with a kept set."""
        return bool(self.kept_sets)


@dataclass(frozen=True)
class ResolvedSession:
    """The session fields of the draft as the form shows them, and which defaults were used
    (`date`, `date_ignored`, `start`, `duration`, `location`)."""

    local_date: str
    start_time: str
    duration_min: str
    location: str
    notes: str
    defaults: tuple[str, ...]


@dataclass(frozen=True)
class ResolvedDraft:
    """The whole draft."""

    session: ResolvedSession
    rows: tuple[ResolvedRow, ...]

    @property
    def exercise_count(self) -> int:
        """Rows that would be committed."""
        return sum(1 for row in self.rows if row.committed)

    @property
    def set_count(self) -> int:
        """Sets that would be committed."""
        return sum(len(row.kept_sets) for row in self.rows)


# --- session times


@dataclass(frozen=True)
class SessionTimes:
    """The local start and end of a dictated session and the defaults used."""

    start: datetime
    end: datetime
    defaults: tuple[str, ...]


def session_times(dictation: SessionDictation, recorded_local: datetime) -> SessionTimes:
    """Date said (not after the recording day), else the recording day; start said, else the recording
    time minus the said duration (today), else the recording time (today), else 12:00 (another day);
    end = start + duration, else the start (D-210). Naive local datetimes."""
    recorded = recorded_local.replace(tzinfo=None)
    defaults: list[str] = []
    day = dictation.said_date
    if day is None:
        defaults.append("date")
        day = recorded.date()
    elif day > recorded.date():
        defaults.append("date_ignored")
        day = recorded.date()
    seconds = dictation.duration_s
    said_start = dictation.said_time
    if said_start is not None:
        start = datetime.combine(day, said_start)
    else:
        defaults.append("start")
        start = _default_start(day, recorded, seconds)
    if seconds is None:
        defaults.append("duration")
    return SessionTimes(start, start + timedelta(seconds=seconds or 0), tuple(defaults))


def _default_start(day: date, recorded: datetime, seconds: int | None) -> datetime:
    if day != recorded.date():
        return datetime.combine(day, DEFAULT_START)
    start = recorded - timedelta(seconds=seconds or 0)
    return start if start.date() == day else datetime.combine(day, time(0, 0))


def _minutes(seconds: int | None) -> str:
    return "" if seconds is None else str((seconds + 30) // 60)


def resolve_session(
    dictation: SessionDictation, recorded_local: datetime, last_location: str | None
) -> ResolvedSession:
    """The session fields of the draft."""
    times = session_times(dictation, recorded_local)
    defaults = list(times.defaults)
    location = dictation.location
    if location is None:
        defaults.append("location")
        location = default_location(last_location)
    return ResolvedSession(
        times.start.date().isoformat(),
        times.start.strftime("%H:%M"),
        _minutes(dictation.duration_s),
        location,
        dictation.notes or "",
        tuple(defaults),
    )


@dataclass(frozen=True)
class SessionFields:
    """The validated session fields of the commit form: naive local start and end."""

    local_date: str
    start: datetime
    end: datetime
    location: str
    notes: str | None


DURATION_MAX_MIN = 720
NOTES_MAX = 2000
_START_FORMAT = "%H:%M"


def session_fields_draft(
    raw_date: str | None,
    raw_start: str | None,
    raw_duration_min: str | None,
    raw_location: str | None,
    raw_notes: str | None,
    today: str,
) -> SessionFields:
    """Validate the commit form's session fields: a date not after `today` (`bad_date`,
    `date_in_future`), a start `HH:MM` (`bad_time`), a duration in whole minutes 0 to 720
    (`duration_range`, empty = 0), a location, notes up to 2 000 characters."""
    problems: list[Problem] = []
    local_date = date_input(problems, "local_date", raw_date, today)
    start = _start_time(problems, raw_start)
    minutes = unit_input(problems, "duration_min", units.INT, raw_duration_min, required=False)
    if minutes is not None and not 0 <= minutes <= DURATION_MAX_MIN:
        problems.append(Problem("duration_min", "duration_range", {"max": DURATION_MAX_MIN}))
    location = choice_input(problems, "location", raw_location, SESSION_LOCATIONS)
    notes = text_input(problems, "notes", raw_notes, NOTES_MAX, required=False)
    raise_if(problems)
    assert local_date is not None and start is not None and location is not None
    begin = datetime.combine(date.fromisoformat(local_date), start)
    return SessionFields(local_date, begin, begin + timedelta(minutes=minutes or 0), location, notes)


def _start_time(problems: list[Problem], raw: str | None) -> time | None:
    text = (raw or "").strip()
    if not text:
        problems.append(Problem("start_time", "required"))
        return None
    try:
        return datetime.strptime(text, _START_FORMAT).time()
    except ValueError:
        problems.append(Problem("start_time", "bad_time"))
        return None


# --- values


def _shown(kind: FieldKind | None, value: object, unit: str | None = None) -> dict[str, str]:
    """The message parameters of a value: the canonical `value` and, when it is a number of a numeric
    kind, its `kind`, `scale` and free `unit`, so the page can write it in display units."""
    params = {"value": str(value)}
    if kind is not None and kind.numeric and isinstance(value, int) and not isinstance(value, bool):
        params["kind"] = kind.kind
        if kind.scale is not None:
            params["scale"] = str(kind.scale)
        if unit:
            params["unit"] = unit
    return params


def _dropped(key: str, value: object, variable: CatalogVariable | None = None, quantity: str = "") -> Reason:
    """A value that fits nowhere: the answer's `key`, and what names it for the user (a core
    `quantity`, a variable's `label`) with its value."""
    params = {"key": key}
    if quantity:
        params["quantity"] = quantity
        params.update(_shown(core_kind(quantity), value))
    elif variable is not None:
        params["label"] = variable.label
        params.update(_shown(variable.field.kind, value, variable.unit))
    else:
        params.update(_shown(None, value))
    return Reason("dropped_value", params)


def _canonical(variable: CatalogVariable, value: DictatedValue) -> FieldValue | None:
    """The stored form of a dictated value, None when its type does not fit the variable's kind."""
    kind, raw = variable.field.kind, value.value
    if kind.numeric:
        return raw if isinstance(raw, int) and not isinstance(raw, bool) else None
    if kind.kind == BOOL:
        return int(raw) if isinstance(raw, bool) else None
    if kind.kind == ENUM:
        return raw if isinstance(raw, str) and raw in kind.enum_keys else None
    if kind.kind == TEXT:
        return raw if isinstance(raw, str) and len(raw) <= TEXT_DEFAULT_MAX else None
    return None


@dataclass
class _Values:
    """Values collected for one row, by form field name, with what was dropped."""

    sets: list[dict[str, FieldValue]] = field(default_factory=list)
    set_reasons: list[list[Reason]] = field(default_factory=list)
    set_types: list[str | None] = field(default_factory=list)
    settings: dict[str, FieldValue] = field(default_factory=dict)
    reasons: list[Reason] = field(default_factory=list)


def _place(
    exercise: CatalogExercise, item: DictatedValue, values: _Values, target: dict[str, FieldValue], scope: str
) -> list[Reason]:
    """Put one dictated value where its variable belongs; a value that fits nowhere is dropped."""
    variable = exercise.variable(item.key)
    if variable is None:
        return [_dropped(item.key, item.value)]
    stored = _canonical(variable, item)
    if stored is None:
        return [_dropped(item.key, item.value, variable)]
    if variable.scope == scope:
        target[variable.field.name] = stored
    elif variable.scope == "setting":
        values.settings[variable.field.name] = stored
    else:
        return [_dropped(item.key, item.value, variable)]
    return []


def _core(exercise: CatalogExercise, dictated: DictatedSet, found: dict[str, FieldValue]) -> list[Reason]:
    recorded = {f.core_quantity for f in exercise.core}
    reasons: list[Reason] = []
    for quantity, name in ANSWER_FIELDS.items():
        value = getattr(dictated, name)
        if value is None:
            continue
        if quantity in recorded:
            found[quantity] = value
        else:
            reasons.append(_dropped(name, value, quantity=quantity))
    return reasons


def _plausibility(exercise: CatalogExercise, found: Mapping[str, FieldValue]) -> list[Reason]:
    reasons: list[Reason] = []
    for quantity, name in ANSWER_FIELDS.items():
        value = found.get(quantity)
        if not isinstance(value, int):
            continue
        low, high = PLAUSIBLE[name]
        if name == "weight_g" and 0 < value < KG_G and exercise.category in STRENGTH_LOAD_CATEGORIES:
            reasons.append(Reason("unit_suspect"))
        elif not low <= value <= high:
            reasons.append(Reason(f"{name.split('_')[0]}_implausible"))
    for item in exercise.variables:
        value = found.get(item.field.name)
        if item.field.kind.numeric and isinstance(value, int) and value > units.MAX_VALUE:
            params = {"key": item.key, "label": item.label, **_shown(item.field.kind, value, item.unit)}
            reasons.append(Reason("value_implausible", params))
    return reasons


def _collect(
    exercise: CatalogExercise, sets: Sequence[DictatedSet], settings: Sequence[DictatedValue]
) -> _Values:
    values = _Values()
    for item in settings:
        values.reasons.extend(_place(exercise, item, values, values.settings, "setting"))
    for dictated in sets:
        found: dict[str, FieldValue] = {}
        reasons = _core(exercise, dictated, found)
        for measure in dictated.measures:
            reasons.extend(_place(exercise, measure, values, found, "set"))
        reasons.extend(_plausibility(exercise, found))
        values.sets.append(found)
        values.set_reasons.append(reasons)
        values.set_types.append(dictated.type)
    return values


# --- rows


def _set_type(exercise: CatalogExercise, raw: str | None, reasons: list[Reason]) -> str:
    if raw is None:
        return WORK
    if raw not in set_types(exercise.category):
        reasons.append(Reason("type_changed"))
        return WORK
    return raw


def _resolved_sets(
    key: str, exercise: CatalogExercise, values: _Values, choice: RowChoice
) -> tuple[ResolvedSet, ...]:
    fields = exercise.set_fields
    resolved: list[ResolvedSet] = []
    for index, found in enumerate(values.sets):
        reasons = list(values.set_reasons[index])
        kind = _set_type(exercise, values.set_types[index], reasons)
        texts = raw_texts(fields, found)
        if not texts:
            reasons.append(Reason("empty_set"))
        picked = choice.sets.get(index)
        include = bool(texts)
        if picked is not None:
            include = picked.include if picked.include is not None else False
            kind = picked.type if picked.type in set_types(exercise.category) else kind
            texts = {f.name: picked.texts[f.name] for f in fields if picked.texts.get(f.name)}
        resolved.append(ResolvedSet(f"{key}.{index}", index + 1, kind, texts, tuple(reasons), include))
    return tuple(resolved)


def _dictated_core(sets: Sequence[DictatedSet]) -> tuple[DictatedCore, ...]:
    return tuple(DictatedCore(s.reps, s.weight_g, s.duration_s, s.distance_m) for s in sets)


@dataclass(frozen=True)
class _Item:
    """An item of the dictation in report order."""

    order: int
    said: str
    exercise_key: str | None
    sets: Sequence[DictatedSet]
    settings: Sequence[DictatedValue]
    notes: str | None


def _items(dictation: SessionDictation) -> list[_Item]:
    items = [_Item(e.order, e.said, e.exercise, e.sets, e.settings, e.notes) for e in dictation.exercises] + [
        _Item(u.order, u.said, None, u.sets, (), None) for u in dictation.unmatched
    ]
    return sorted(items, key=lambda item: item.order)  # stable: exercises before unmatched on a tie


def _row(key: str, item: _Item, catalog: Mapping[int, CatalogExercise], choice: RowChoice) -> ResolvedRow:
    reasons: list[Reason] = []
    exercise = _chosen(item, catalog, choice, reasons)
    include = True if choice.include is None else choice.include
    if exercise is None:
        return ResolvedRow(
            key,
            item.said,
            None,
            UNRESOLVED,
            tuple(reasons),
            {},
            (),
            _dictated_core(item.sets),
            item.notes,
            include,
        )
    values = _collect(exercise, item.sets, item.settings)
    reasons.extend(values.reasons)
    sets = _resolved_sets(key, exercise, values, choice)
    if not values.sets:
        reasons.append(Reason("no_sets"))
    if len(sets) > MANY_SETS:
        reasons.append(Reason("many_sets"))
    settings = raw_texts(exercise.setting_fields, values.settings)
    if choice.settings:
        settings = {name: text for name, text in choice.settings.items() if text}
    flagged = bool(reasons) or any(s.flagged for s in sets)
    state = CHECK if flagged else OK
    return ResolvedRow(
        key, item.said, exercise, state, tuple(reasons), settings, sets, (), item.notes, include
    )


def _chosen(
    item: _Item, catalog: Mapping[int, CatalogExercise], choice: RowChoice, reasons: list[Reason]
) -> CatalogExercise | None:
    if choice.exercise_id is not None and choice.exercise_id in catalog:
        reasons.append(Reason("picked"))
        return catalog[choice.exercise_id]
    if item.exercise_key is None:
        reasons.append(Reason("no_exercise"))
        return None
    found = next((e for e in catalog.values() if e.key == item.exercise_key), None)
    if found is None:
        reasons.append(Reason("unknown_exercise"))
    return found


def resolve(
    dictation: SessionDictation,
    catalog: Sequence[CatalogExercise],
    recorded_local: datetime,
    last_location: str | None,
    choices: Mapping[str, RowChoice] | None = None,
) -> ResolvedDraft:
    """The draft of `dictation` against the live `catalog`; `choices` are the page's current picks
    by row key."""
    by_id = {e.id: e for e in catalog}
    picks = choices or {}
    rows = tuple(
        _row(str(index), item, by_id, picks.get(str(index), RowChoice()))
        for index, item in enumerate(_items(dictation))
    )
    return ResolvedDraft(resolve_session(dictation, recorded_local, last_location), rows)
