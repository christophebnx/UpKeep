"""Session report operations (V1, D-210 to D-217): capture, parse through the AI port (the shared
life cycle of `services/ai_inputs`), draft and commit. A call to the AI never runs inside a
database transaction. The resolution of a parse is recomputed on every read from the stored report
(invariant 9); the user's picks live in the page until `commit`, which is one transaction writing
the sets through the L4 path (`services/sessions.record_set_in`).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, tzinfo
from functools import partial

import sqlalchemy as sa
from sqlalchemy.engine import Engine

from upkeep.domain import report_resolution as resolution
from upkeep.domain import session_report as rules
from upkeep.domain import sessions as session_rules
from upkeep.domain.ai_answer import HIGH, alias_to_offer, captured_text
from upkeep.domain.catalog import CatalogError, Problem, raise_if
from upkeep.domain.errors import NotFoundError
from upkeep.domain.report_resolution import (
    CommitBody,
    Dropped,
    ExerciseFacts,
    ExerciseMatch,
)
from upkeep.domain.search import Prepared, prepare
from upkeep.domain.session_report import SessionReport
from upkeep.domain.timestamps import to_text
from upkeep.services import ai_inputs
from upkeep.services import exercises as exercise_services
from upkeep.services import sessions as session_services
from upkeep.services.llm import AudioClip, LlmError, LlmPort, SttPort
from upkeep.services.sessions import FieldInfo, SessionInfo
from upkeep.storage import db
from upkeep.storage import exercises as exercise_queries
from upkeep.storage import raw_inputs as queries
from upkeep.storage import sessions as session_queries
from upkeep.storage.errors import SessionOpenError

SUBJECT = "session"
RECENT_LIMIT = 20
SNIPPET_CHARS = ai_inputs.SNIPPET_CHARS
PAST, TODAY, OTHER_OPEN = "past", "today", "other_open"


@dataclass(frozen=True)
class ReportForm:
    """The capture form as typed."""

    text: str | None
    local_date: str | None


@dataclass(frozen=True)
class AudioReportForm:
    """The audio upload form as received: the file's media type and bytes, and the day."""

    media_type: str | None
    data: bytes | None
    local_date: str | None


@dataclass(frozen=True)
class ReportSummary:
    """One line of the recent list."""

    id: int
    created_at: str
    local_date: str
    snippet: str
    status: str
    exercise_count: int | None
    set_count: int | None
    kind: str = "text"


@dataclass(frozen=True)
class ReportChoice:
    """What the page currently holds for a key: a picked exercise (exercise key), a set's type,
    texts by field name, included flag and stepper tap (set key). Nothing is stored before commit."""

    exercise_id: int | None = None
    type: str | None = None
    texts: Mapping[str, str | None] = field(default_factory=dict)
    included: bool | None = None
    step: str | None = None


@dataclass(frozen=True)
class Reason:
    """Why a row or a set needs a look: a key of `session_text.reason.*` and its parameters."""

    code: str
    params: Mapping[str, object] = field(default_factory=dict)


@dataclass(frozen=True)
class ExerciseRef:
    """An exercise as a row shows it."""

    id: int
    name: str


@dataclass(frozen=True)
class ReportSet:
    """A set of the draft: what was said, what the form holds, how sure."""

    key: str
    said: rules.ReportedSets
    first_of_line: bool
    type: str
    types: tuple[str, ...]
    texts: Mapping[str, str | None]
    fields: tuple[FieldInfo, ...]
    state: str
    reasons: tuple[Reason, ...]
    included: bool


@dataclass(frozen=True)
class ReportRow:
    """An exercise of the draft with its sets."""

    key: str
    said_name: str
    exercise: ExerciseRef | None
    alternatives: tuple[ExerciseRef, ...]
    confidence: str | None
    state: str
    reasons: tuple[Reason, ...]
    alias: str | None
    sets: tuple[ReportSet, ...]


@dataclass(frozen=True)
class ReportTarget:
    """Where the sets would go: the open session, the day and place of a new one."""

    open: SessionInfo | None
    default: str
    local_date: str
    location: str
    new_note: str


@dataclass(frozen=True)
class ReportDraft:
    """A raw input and, once parsed, its rows and target."""

    id: int
    text: str
    local_date: str
    status: str
    error_code: str | None
    rows: tuple[ReportRow, ...]
    target: ReportTarget | None
    included: int
    exercises_included: int
    can_commit: bool
    session_id: int | None = None
    session_live: bool = False
    session_date: str | None = None
    kind: str = "text"


@dataclass(frozen=True)
class ReportCommitResult:
    """Where the committed sets went."""

    session_id: int


class SetRefusedError(CatalogError):
    """A committed set was refused; `key` is its set key."""

    def __init__(self, key: str, problems: Sequence[Problem]) -> None:
        super().__init__(list(problems))
        self.key = key


@dataclass(frozen=True)
class _Reference:
    """What one read gave: matches, final exercise ids, facts and refs."""

    found: tuple[ExerciseMatch, ...]
    facts: dict[int, ExerciseFacts]
    infos: dict[int, tuple[FieldInfo, ...]]
    refs: dict[int, ExerciseRef]
    open_session: SessionInfo | None
    last_location: str | None


# --- capture and parse


def submit(engine: Engine, llm: LlmPort, user_id: int, form: ReportForm, now: datetime, today: date) -> int:
    """Validate the form, store the text as `pending`, parse it; returns the id whatever the outcome
    (an AI failure is a stored state). A refused form raises `CatalogError`, nothing stored."""
    draft = rules.capture_draft(form.text, form.local_date, today.isoformat())
    raw_id = ai_inputs.store(
        engine, user_id, SUBJECT, draft.text, draft.local_date, None, rules.PROMPT_VERSION, now
    )
    ai_inputs.parse_stored(engine, llm, raw_id, rules.report_messages(draft.text), rules.read_report, now)
    return raw_id


def submit_audio(
    engine: Engine,
    stt: SttPort,
    llm: LlmPort,
    user_id: int,
    form: AudioReportForm,
    now: datetime,
    today: date,
) -> int:
    """Validate the upload, transcribe it (outside any transaction; the audio is never kept, D-252),
    store the transcript as `pending` and parse it. A refusal (`CatalogError`, `AiInputError`) stores
    nothing; an AI failure after the transcript is a stored state. Returns the raw input id."""
    data = form.data or b""
    capture = rules.capture_audio(form.media_type, len(data), form.local_date, today.isoformat())
    try:
        transcript = stt.transcribe(AudioClip(data, capture.media_type))
    except LlmError as error:
        raise ai_inputs.AiInputError(error.code, error.upstream_code) from None
    problems: list[Problem] = []
    text = captured_text(
        problems,
        transcript.text,
        rules.REPORT_TEXT_MAX,
        "transcript_too_long",
        field="audio",
        required="transcript_empty",
    )
    raise_if(problems)
    assert text is not None
    raw_id = ai_inputs.store(
        engine,
        user_id,
        SUBJECT,
        text,
        capture.local_date,
        None,
        rules.PROMPT_VERSION,
        now,
        kind="audio_transcript",
        stt_profile=transcript.profile,
        stt_id=transcript.stt_id,
    )
    ai_inputs.parse_stored(engine, llm, raw_id, rules.report_messages(text), rules.read_report, now)
    return raw_id


def capture_from(engine: Engine, user_id: int, raw_id: int) -> ReportForm:
    """The capture form prefilled from a live report (« Corriger le texte », D-257)."""
    with db.read_transaction(engine) as connection:
        row = ai_inputs.live(connection, user_id, raw_id, SUBJECT)
    return ReportForm(row.text, row.local_date)


def reprocess(engine: Engine, llm: LlmPort, user_id: int, raw_id: int, now: datetime) -> None:
    """Parse the text again (not once committed); the previous parse is replaced."""
    ai_inputs.reprocess(
        engine,
        llm,
        user_id,
        raw_id,
        subject=SUBJECT,
        prompt_version=rules.PROMPT_VERSION,
        messages_of=rules.report_messages,
        read=rules.read_report,
        now=now,
    )


def discard(engine: Engine, user_id: int, raw_id: int, now: datetime) -> None:
    """Soft delete a raw input (a committed one too: the sets stay)."""
    ai_inputs.discard(engine, user_id, raw_id, SUBJECT, now)


def recent(engine: Engine, user_id: int, limit: int = RECENT_LIMIT) -> list[ReportSummary]:
    """The latest live reports, newest first."""
    summaries = []
    for r in ai_inputs.recent_rows(engine, user_id, SUBJECT, limit):
        report = None if r.parse_json is None else SessionReport.model_validate_json(r.parse_json)
        counts = (
            (None, None)
            if report is None
            else (len(report.exercises), sum(e.set_count for e in report.exercises))
        )
        summaries.append(
            ReportSummary(r.id, r.created_at, r.local_date, r.text[:SNIPPET_CHARS], r.status, *counts, r.kind)
        )
    return summaries


def capture_day(engine: Engine, user_id: int, requested: str | None, today: date) -> str:
    """The day the capture form preselects: the requested one, else the open session's, else today."""
    if requested:
        return requested
    with db.read_transaction(engine) as connection:
        open_session = session_services.open_session_in(connection, user_id)
    return open_session.local_date if open_session is not None else today.isoformat()


def _live(connection: sa.Connection, user_id: int, raw_id: int) -> sa.Row:
    return ai_inputs.live(connection, user_id, raw_id, SUBJECT)


# --- reading the reference


def _facts_of(
    connection: sa.Connection, user_id: int, exercise_id: int, aliases: Mapping[int, tuple[str, ...]]
) -> tuple[ExerciseFacts, tuple[FieldInfo, ...]] | None:
    row = exercise_queries.get(connection, user_id, exercise_id)
    if row is None or row.archived_at is not None:
        return None
    measures, _ = session_services.exercise_fields(connection, exercise_id)
    facts = ExerciseFacts(
        row.name, row.category, aliases.get(exercise_id, ()), tuple(m.field for m in measures)
    )
    return facts, measures


def _recent_ids(connection: sa.Connection, user_id: int, open_session: SessionInfo | None) -> list[int]:
    plan = (
        [r.exercise_id for r in session_queries.session_exercises(connection, open_session.id)]
        if open_session is not None
        else []
    )
    return list(dict.fromkeys([*plan, *session_queries.recent_exercise_ids(connection, user_id)]))


def _reference(
    connection: sa.Connection, user_id: int, report: SessionReport, picks: Mapping[str, int | None]
) -> _Reference:
    open_session = session_services.open_session_in(connection, user_id)
    found_candidates = exercise_queries.search_candidates(connection, user_id, include_archived=False)
    prepared: list[Prepared] = prepare(found_candidates)
    recent_ids = _recent_ids(connection, user_id, open_session)
    found = resolution.matches(report, prepared, recent_ids)
    aliases = {c.id: c.aliases for c in found_candidates}
    final = [picks.get(m.key) or (m.match.id if m.match else None) for m in found]
    facts: dict[int, ExerciseFacts] = {}
    infos: dict[int, tuple[FieldInfo, ...]] = {}
    for exercise_id in dict.fromkeys(i for i in final if i is not None):
        loaded = _facts_of(connection, user_id, exercise_id, aliases)
        if loaded is not None:
            facts[exercise_id], infos[exercise_id] = loaded
    refs: dict[int, ExerciseRef] = {}
    for exercise_id in [*resolution.matched_ids(found), *final]:
        row = exercise_queries.get(connection, user_id, exercise_id) if exercise_id else None
        if row is not None and row.archived_at is None:
            refs[exercise_id] = ExerciseRef(exercise_id, row.name)
    latest = session_queries.latest_session(connection, user_id)
    return _Reference(
        found, facts, infos, refs, open_session, latest.location if latest is not None else None
    )


# --- the draft


def _exercise_reasons(confidence: str | None) -> tuple[Reason, ...]:
    if confidence is None:
        return (Reason("no_exercise"),)
    return {"medium": (Reason("exercise_medium"),), "low": (Reason("exercise_low"),)}.get(confidence, ())


def _set_reasons(
    dropped: Sequence[Dropped], texts: Mapping[str, str | None], name: str
) -> tuple[Reason, ...]:
    reasons = [
        Reason("not_recorded", {"quantity": d.quantity, "value": d.value, "exercise": name}) for d in dropped
    ]
    if not any(texts.values()):
        reasons.append(Reason("no_value"))
    return tuple(reasons)


def _set_view(
    key: str,
    line: rules.ReportedSets,
    first: bool,
    facts: ExerciseFacts | None,
    infos: tuple[FieldInfo, ...],
    confidence: str | None,
    choice: ReportChoice,
) -> ReportSet:
    measures = facts.measures if facts else ()
    base = resolution.set_texts(line, measures)
    texts: Mapping[str, str | None] = dict(choice.texts) if choice.texts else dict(base.texts)
    if choice.step is not None:
        texts = session_rules.step_values(measures, texts, choice.step)
    state = resolution.set_state(confidence, texts, base.dropped)
    included = (choice.included is not False) and facts is not None
    return ReportSet(
        key,
        line,
        first,
        choice.type or base.type,
        session_rules.set_types(facts.category) if facts else (session_rules.WARMUP, session_rules.WORK),
        texts,
        infos,
        state,
        _set_reasons(base.dropped, texts, facts.name if facts else "") if facts else (),
        included,
    )


def _row_view(item: ExerciseMatch, ref: _Reference, choices: Mapping[str, ReportChoice]) -> ReportRow:
    picked = choices.get(item.key, ReportChoice()).exercise_id
    auto_id = item.match.id if item.match else None
    exercise_id = picked if picked in ref.facts else auto_id
    facts = ref.facts.get(exercise_id) if exercise_id is not None else None
    confidence = None
    if facts is not None and exercise_id is not None:
        confidence = item.match.confidence if item.match and item.match.id == exercise_id else HIGH
    infos = ref.infos.get(exercise_id, ()) if exercise_id is not None else ()
    lines = resolution.expanded(item.reported)
    starts = _line_starts(item.reported)
    sets = tuple(
        _set_view(
            f"{item.key}.{n}",
            line,
            n in starts,
            facts,
            infos,
            confidence,
            choices.get(f"{item.key}.{n}", ReportChoice()),
        )
        for n, line in enumerate(lines)
    )
    alternatives = tuple(
        ref.refs[i] for i in (item.match.alternatives if item.match else ()) if i in ref.refs
    )
    alias = None
    if facts is not None:
        alias = alias_to_offer(
            item.reported.name,
            auto_id=auto_id,
            final_id=exercise_id,
            owner_name=facts.name,
            owner_aliases=facts.aliases,
        )
    reasons = _exercise_reasons(confidence)
    return ReportRow(
        item.key,
        item.reported.name,
        ref.refs.get(exercise_id) if exercise_id is not None and facts is not None else None,
        alternatives,
        confidence,
        resolution.row_state([s.state for s in sets], facts is not None),
        reasons,
        alias,
        sets,
    )


def _line_starts(exercise: rules.ReportedExercise) -> set[int]:
    starts: set[int] = set()
    position = 0
    for line in exercise.sets:
        starts.add(position)
        position += line.count
    return starts


def _new_note(local_date: str, today: date, open_session: SessionInfo | None) -> str:
    if date.fromisoformat(local_date) < today:
        return PAST
    return OTHER_OPEN if open_session is not None else TODAY


def draft(
    engine: Engine,
    user_id: int,
    raw_id: int,
    today: date,
    choices: Mapping[str, ReportChoice] | None = None,
) -> ReportDraft:
    """The raw input and, when parsed, its resolved rows and target (one read snapshot); `choices`
    are the page's current picks."""
    picks = choices or {}
    with db.read_transaction(engine) as connection:
        row = _live(connection, user_id, raw_id)
        if row.parse_json is None:
            return ReportDraft(
                row.id,
                row.text,
                row.local_date,
                row.status,
                row.error_code,
                (),
                None,
                0,
                0,
                False,
                kind=row.kind,
            )
        report = SessionReport.model_validate_json(row.parse_json)
        ref = _reference(connection, user_id, report, {k: c.exercise_id for k, c in picks.items()})
        linked = _linked_session(connection, user_id, row)
    rows = tuple(_row_view(item, ref, picks) for item in ref.found)
    kept = [s for r in rows for s in r.sets if s.included]
    open_session = ref.open_session
    matches_day = open_session is not None and open_session.local_date == row.local_date
    target = ReportTarget(
        open_session,
        resolution.OPEN if matches_day else resolution.NEW,
        row.local_date,
        session_rules.default_location(ref.last_location),
        _new_note(row.local_date, today, open_session),
    )
    session_id, live, session_date = linked
    return ReportDraft(
        row.id,
        row.text,
        row.local_date,
        row.status,
        row.error_code,
        rows,
        target,
        len(kept),
        len({s.key.partition(".")[0] for s in kept}),
        bool(kept) and row.status == "parsed",
        session_id,
        live,
        session_date,
        row.kind,
    )


def _linked_session(
    connection: sa.Connection, user_id: int, row: sa.Row
) -> tuple[int | None, bool, str | None]:
    if row.status != "committed" or row.session_id is None:
        return None, False, None
    found = session_queries.get_session(connection, user_id, row.session_id)
    return row.session_id, found is not None, row.local_date


def search(engine: Engine, user_id: int, raw_id: int, query: str) -> list[exercise_services.ExerciseSummary]:
    """Exercises for a row's search box (names and aliases, archived left out)."""
    with db.read_transaction(engine) as connection:
        _live(connection, user_id, raw_id)
    return exercise_services.search_exercises(engine, user_id, query)


# --- commit


def _session_start(
    plan: resolution.ReportPlan, open_session: SessionInfo | None, now: datetime, tz: tzinfo
) -> tuple[datetime, bool]:
    """The start of a new session and whether it is created closed (D-216): a past day at 12:00
    local time, closed; today open, unless another session is open."""
    assert plan.local_date is not None
    day = date.fromisoformat(plan.local_date)
    local_today = date.fromisoformat(session_rules.local_start(now, tz)[0])
    if day < local_today:
        return session_rules.noon_on(day, tz), True
    return now, open_session is not None


def commit(
    engine: Engine,
    user_id: int,
    raw_id: int,
    body: CommitBody,
    now: datetime,
    today: date,
    tz: tzinfo,
) -> ReportCommitResult:
    """Add the included sets to the open session or a new session on the chosen day, in one
    transaction; the raw input becomes `committed`. A refused set raises `SetRefusedError`
    (its key and problems); a refusal of the plan or the target raises `CatalogError`."""
    with engine.begin() as connection:
        raw = _live(connection, user_id, raw_id)
        ai_inputs.check_committable(raw)
        report = SessionReport.model_validate_json(raw.parse_json)
        open_session = session_services.open_session_in(connection, user_id)
        plan = resolution.commit_plan(
            report, body, today.isoformat(), has_open_session=open_session is not None
        )
        picks = {p.key: p.exercise_id for p in plan.exercises}
        ref = _reference(connection, user_id, report, picks)
        session_row, completed_at = _target_session(connection, user_id, plan, open_session, now, tz)
        _write_sets(connection, user_id, session_row, plan, completed_at)
        _remember(connection, user_id, plan, ref)
        queries.mark_committed(connection, raw_id, session_row.local_date, None, to_text(now), session_row.id)
    return ReportCommitResult(session_row.id)


def _target_session(
    connection: sa.Connection,
    user_id: int,
    plan: resolution.ReportPlan,
    open_session: SessionInfo | None,
    now: datetime,
    tz: tzinfo,
) -> tuple[sa.Row, str]:
    if plan.target == resolution.OPEN:
        assert open_session is not None
        return session_services.session_row_in(connection, user_id, open_session.id), to_text(now)
    assert plan.location is not None
    started, closed = _session_start(plan, open_session, now, tz)
    local_date, zone = session_rules.local_start(started, tz)
    try:
        session_id = session_services.record_session_in(
            connection,
            user_id,
            local_date=local_date,
            location=plan.location,
            started_at=to_text(started),
            time_zone=zone,
            closed=closed,
        )
    except SessionOpenError:
        raise CatalogError([Problem("target", "no_open_session")]) from None
    return session_services.session_row_in(connection, user_id, session_id), to_text(started)


def _write_sets(
    connection: sa.Connection,
    user_id: int,
    session_row: sa.Row,
    plan: resolution.ReportPlan,
    completed_at: str,
) -> None:
    for pick in plan.exercises:
        assert pick.exercise_id is not None
        row_id = session_services.row_for_exercise_in(connection, user_id, session_row, pick.exercise_id)
        for item in pick.sets:
            try:
                session_services.record_set_in(
                    connection, user_id, session_row, row_id, item.type, item.texts, completed_at
                )
            except CatalogError as error:
                raise SetRefusedError(item.key, error.problems) from error


def _remember(connection: sa.Connection, user_id: int, plan: resolution.ReportPlan, ref: _Reference) -> None:
    """Save the aliases of the corrected exercises; one refused by its own rule is skipped."""
    matched = {m.key: m for m in ref.found}
    for pick in plan.exercises:
        if not pick.remember or pick.exercise_id is None:
            continue
        item = matched.get(pick.key)
        facts = ref.facts.get(pick.exercise_id)
        if item is None:
            raise NotFoundError(f"no row {pick.key}")
        if facts is None:  # archived since: its live row takes the sets, no alias is offered
            continue
        alias = alias_to_offer(
            item.reported.name,
            auto_id=item.match.id if item.match else None,
            final_id=pick.exercise_id,
            owner_name=facts.name,
            owner_aliases=facts.aliases,
        )
        if alias is not None:
            exercise_id = pick.exercise_id
            ai_inputs.skippable(
                connection, partial(exercise_services.add_alias_in, connection, user_id, exercise_id, alias)
            )
