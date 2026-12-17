"""Session from an audio dictation (A2b, D-208 to D-211): transcribe, ask the AI for the session,
draft, commit and discard. A call to aiport never runs inside a database transaction. The audio is
only ever in memory (never stored): a transcription that fails, is empty or too long stores nothing;
once the transcript exists it is stored with the outcome and can be analysed again (the AI only).
The draft is recomputed on every read from the stored answer and the current catalog
(`domain/session_resolution`, invariant 9); the user's picks live in the page until `commit`, which
writes one closed session in one transaction.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, tzinfo
from functools import cache
from importlib import resources

import sqlalchemy as sa
from sqlalchemy.engine import Engine

from upkeep.domain import session_dictation as dictation_rules
from upkeep.domain import session_resolution as resolution
from upkeep.domain import sessions as session_rules
from upkeep.domain.audio import AudioUpload
from upkeep.domain.catalog import CatalogError, Problem
from upkeep.domain.llm_answers import Message
from upkeep.domain.session_dictation import CatalogExercise, CatalogVariable, SessionDictation
from upkeep.domain.sessions import SetFacts
from upkeep.domain.timestamps import from_text, to_text
from upkeep.services import exercises as exercise_services
from upkeep.services import raw_inputs
from upkeep.services import sessions as session_services
from upkeep.services.ai_connection import AiClients
from upkeep.services.llm import LlmError
from upkeep.services.raw_inputs import RawInputError
from upkeep.storage import db
from upkeep.storage import exercises as exercise_queries
from upkeep.storage import raw_inputs as queries
from upkeep.storage import sessions as session_queries

SUBJECT = "session"
RECENT_LIMIT = 20
SNIPPET_CHARS = 80
SessionDictationError = RawInputError
"""The error of a dictation operation (`code`: `ai.error.*` or `catalog.error.*` key)."""


@cache
def prompt_text() -> str:
    """The text of the prompt `session-v1` (package data, read once)."""
    return (resources.files("upkeep").joinpath("prompts", f"{dictation_rules.PROMPT_VERSION}.txt")).read_text(
        encoding="utf-8"
    )


class SessionDraftRefusedError(CatalogError):
    """A commit refused: `refusals` maps a row key (`i`) or set key (`i.j`) to its problems, `""` to
    the problems of the whole commit. Nothing was written."""

    def __init__(self, refusals: Mapping[str, Sequence[Problem]]) -> None:
        super().__init__([problem for problems in refusals.values() for problem in problems])
        self.refusals = {key: tuple(problems) for key, problems in refusals.items()}


# --- the catalog


def _catalog_variable(info: session_services.FieldInfo, scope: str) -> CatalogVariable:
    kind = info.field.kind
    return CatalogVariable(
        info.code or "",
        info.label or "",
        kind.kind,
        kind.scale,
        scope,
        info.unit,
        info.enum_values,
        info.field,
    )


@dataclass(frozen=True)
class ExerciseFields:
    """The page's view of an exercise's fields: set measures (core and set-scope variables) and
    equipment settings, as the L4 input macros read them."""

    measures: tuple[session_services.FieldInfo, ...]
    settings: tuple[session_services.FieldInfo, ...]


@dataclass(frozen=True)
class _Catalog:
    exercises: list[CatalogExercise]
    fields: dict[int, ExerciseFields]


def _catalog(connection: sa.Connection, user_id: int) -> _Catalog:
    """The live exercises with aliases and fields: what the AI chooses from and the draft resolves
    against."""
    aliases = {
        c.id: c.aliases
        for c in exercise_queries.search_candidates(connection, user_id, include_archived=False)
    }
    found: list[CatalogExercise] = []
    fields: dict[int, ExerciseFields] = {}
    for row in exercise_queries.list_all(connection, user_id, include_archived=False):
        measures, settings = session_services.exercise_fields(connection, row.id)
        core = tuple(info.field for info in measures if info.core_quantity is not None)
        variables = tuple(
            _catalog_variable(info, dictation_rules.SET_SCOPE)
            for info in measures
            if info.core_quantity is None
        ) + tuple(_catalog_variable(info, dictation_rules.SETTING_SCOPE) for info in settings)
        found.append(
            CatalogExercise(row.id, row.name, aliases.get(row.id, ()), row.category, core, variables)
        )
        fields[row.id] = ExerciseFields(tuple(measures), tuple(settings))
    return _Catalog(found, fields)


def _messages(catalog: list[CatalogExercise], transcript: str, recorded_local: datetime) -> list[Message]:
    return dictation_rules.extraction_messages(prompt_text(), catalog, transcript, recorded_local)


# --- upload and analysis


def submit(
    engine: Engine, clients: AiClients, user_id: int, upload: AudioUpload, now: datetime, tz: tzinfo
) -> int:
    """Transcribe the audio, store the transcript as `pending`, analyse it; returns the id whatever the
    AI's outcome. A transcription failure, an empty or too long transcript raises `RawInputError`
    and stores nothing (the audio is gone: upload again)."""
    if clients.stt is None:
        raise RawInputError("ai_config")
    try:
        transcript = clients.stt.transcribe(upload.data, upload.media_type, None)
    except LlmError as error:
        raise RawInputError(error.code, error.upstream_code) from None
    text = transcript.text.strip()
    if not text:
        raise RawInputError("empty_transcript")
    if len(text) > dictation_rules.TRANSCRIPT_MAX:
        raise RawInputError("transcript_too_long")
    recorded = now.astimezone(tz)
    with engine.begin() as connection:
        catalog = _catalog(connection, user_id).exercises
        raw_id = queries.insert_voice_session(
            connection,
            user_id,
            transcript=text,
            local_date=recorded.date().isoformat(),
            stt_profile=transcript.profile,
            stt_engine=transcript.engine,
            stt_id=transcript.transcription_id,
            language=transcript.language,
            prompt_version=dictation_rules.PROMPT_VERSION,
            created_at=to_text(now),
        )
    raw_inputs.parse(
        engine, clients.llm, raw_id, _messages(catalog, text, recorded), dictation_rules.read_dictation, now
    )
    return raw_id


def reprocess(
    engine: Engine, clients: AiClients, user_id: int, raw_id: int, now: datetime, tz: tzinfo
) -> None:
    """Analyse the stored transcript again with the current catalog (the AI only, never the speech
    service); the previous answer is replaced."""

    def messages_of(connection: sa.Connection, row: sa.Row) -> list[Message]:
        recorded = from_text(row.created_at).astimezone(tz)
        return _messages(_catalog(connection, user_id).exercises, row.text, recorded)

    raw_inputs.reprocess(
        engine,
        clients.llm,
        user_id,
        raw_id,
        SUBJECT,
        messages_of,
        dictation_rules.read_dictation,
        dictation_rules.PROMPT_VERSION,
        now,
    )


def discard(engine: Engine, user_id: int, raw_id: int, now: datetime) -> None:
    """Soft delete a dictation (a committed one too: the session stays)."""
    raw_inputs.discard(engine, user_id, raw_id, SUBJECT, now)


# --- lists and draft


@dataclass(frozen=True)
class DictationSummary:
    """One line of the recent list: recording time (UTC text), snippet, status, items found."""

    id: int
    created_at: str
    snippet: str
    status: str
    item_count: int | None


def _count(row: sa.Row) -> int | None:
    if row.parse_json is None:
        return None
    parsed = SessionDictation.model_validate_json(row.parse_json)
    return len(parsed.exercises) + len(parsed.unmatched)


def recent(engine: Engine, user_id: int, limit: int = RECENT_LIMIT) -> list[DictationSummary]:
    """The latest live dictations, newest first."""
    with db.read_transaction(engine) as connection:
        rows = queries.recent(connection, user_id, SUBJECT, limit)
    return [DictationSummary(r.id, r.created_at, r.text[:SNIPPET_CHARS], r.status, _count(r)) for r in rows]


@dataclass(frozen=True)
class CommittedSummary:
    """What a committed dictation created."""

    session_id: int
    local_date: str | None
    exercise_count: int
    set_count: int


@dataclass(frozen=True)
class SessionDraftView:
    """A dictation and, once parsed, its draft."""

    id: int
    text: str
    status: str
    error_code: str | None
    recorded_local: datetime
    draft: resolution.ResolvedDraft | None
    committed: CommittedSummary | None = None
    fields: Mapping[int, ExerciseFields] = field(default_factory=dict)

    @property
    def can_commit(self) -> bool:
        """A parsed dictation with at least one item can be committed."""
        return self.draft is not None and bool(self.draft.rows)


def _committed(connection: sa.Connection, user_id: int, row: sa.Row) -> CommittedSummary:
    found = session_queries.get_session(connection, user_id, row.committed_session_id)
    rows = session_queries.session_exercises(connection, row.committed_session_id)
    sets = session_queries.sets_of(connection, [r.id for r in rows])
    counted = {s.session_exercise_id for s in sets}
    return CommittedSummary(
        row.committed_session_id,
        None if found is None else found.local_date,
        sum(1 for r in rows if r.id in counted),
        len(sets),
    )


def draft(
    engine: Engine,
    user_id: int,
    raw_id: int,
    tz: tzinfo,
    choices: Mapping[str, resolution.RowChoice] | None = None,
) -> SessionDraftView:
    """The dictation page's data in one read snapshot: the row, and when parsed the draft resolved
    against the current catalog (`choices` are the page's current picks)."""
    with db.read_transaction(engine) as connection:
        row = raw_inputs.live(connection, user_id, raw_id, SUBJECT)
        recorded = from_text(row.created_at).astimezone(tz)
        if row.status == "committed":
            summary = _committed(connection, user_id, row)
            return SessionDraftView(row.id, row.text, row.status, None, recorded, None, summary)
        if row.status != "parsed":
            return SessionDraftView(row.id, row.text, row.status, row.error_code, recorded, None)
        catalog = _catalog(connection, user_id)
        latest = session_queries.latest_session(connection, user_id)
    parsed = SessionDictation.model_validate_json(row.parse_json)
    last_location = None if latest is None else latest.location
    resolved = resolution.resolve(parsed, catalog.exercises, recorded, last_location, choices)
    return SessionDraftView(row.id, row.text, row.status, None, recorded, resolved, None, catalog.fields)


def search(engine: Engine, user_id: int, raw_id: int, query: str) -> list[exercise_services.ExerciseSummary]:
    """Exercises matching `query` for a row's picker (the dictation must exist)."""
    with db.read_transaction(engine) as connection:
        raw_inputs.live(connection, user_id, raw_id, SUBJECT)
    return exercise_services.search_exercises(engine, user_id, query)


# --- commit


@dataclass(frozen=True)
class SetForm:
    """A set of the commit form: its checkbox, type and input texts."""

    include: bool
    type: str | None
    texts: Mapping[str, str | None]


@dataclass(frozen=True)
class RowForm:
    """A row of the commit form: the exercise the page holds for it, its checkbox, settings, sets."""

    key: str
    exercise_id: int | None
    include: bool
    settings: Mapping[str, str | None]
    sets: tuple[SetForm, ...]
    notes: str | None


@dataclass(frozen=True)
class SessionCommitForm:
    """The commit form as typed."""

    local_date: str | None
    start_time: str | None
    duration_min: str | None
    location: str | None
    notes: str | None
    rows: tuple[RowForm, ...] = field(default_factory=tuple)


@dataclass
class _Refusals:
    found: dict[str, list[Problem]] = field(default_factory=dict)

    def add(self, key: str, problems: Sequence[Problem]) -> None:
        self.found.setdefault(key, []).extend(problems)

    def raise_if(self) -> None:
        if self.found:
            raise SessionDraftRefusedError(self.found)


def _recorded_row(
    connection: sa.Connection, user_id: int, form: RowForm, refusals: _Refusals
) -> session_services.RecordedExercise | None:
    """One included row validated, None when it writes nothing (no set kept) or is refused."""
    kept = [(index, item) for index, item in enumerate(form.sets) if item.include]
    if form.exercise_id is None:
        refusals.add(form.key, [Problem("exercise", "unresolved_row")])
        return None
    found = exercise_queries.get(connection, user_id, form.exercise_id)
    if found is None or found.archived_at is not None:
        refusals.add(form.key, [Problem("exercise", "exercise_unavailable")])
        return None
    if not kept:
        return None
    measures, settings = session_services.exercise_fields(connection, form.exercise_id)
    fields = [info.field for info in measures]
    sets: list[SetFacts] = []
    for index, item in kept:
        try:
            sets.append(session_rules.set_draft(found.category, fields, item.type, item.texts))
        except CatalogError as error:
            refusals.add(f"{form.key}.{index}", error.problems)
    setting_values: Mapping[int, session_rules.FieldValue | None] = {}
    try:
        setting_values = session_rules.setting_draft([info.field for info in settings], form.settings)
    except CatalogError as error:
        refusals.add(form.key, error.problems)
    return session_services.RecordedExercise(
        form.exercise_id, tuple(measures), setting_values, tuple(sets), form.notes
    )


def commit(
    engine: Engine,
    user_id: int,
    raw_id: int,
    body: SessionCommitForm,
    now: datetime,
    tz: tzinfo,
) -> int:
    """Write the checked rows and sets as one closed session, in one transaction; returns its id.
    A set is committed only if its row and the set are both checked; a row with no kept set is
    skipped. Refusals write nothing: `CatalogError` for the session fields, `SessionDraftRefusedError`
    for rows and sets, `RawInputError` for a dictation that is committed or not parsed."""
    with engine.begin() as connection:
        row = raw_inputs.live(connection, user_id, raw_id, SUBJECT)
        if row.status == "committed":
            raise RawInputError(raw_inputs.COMMITTED)
        if row.status != "parsed":
            raise RawInputError("raw_input_not_parsed")
        today = now.astimezone(tz).date().isoformat()
        fields = resolution.session_fields_draft(
            body.local_date, body.start_time, body.duration_min, body.location, body.notes, today
        )
        refusals = _Refusals()
        rows = [
            recorded
            for form in body.rows
            if form.include
            for recorded in [_recorded_row(connection, user_id, form, refusals)]
            if recorded is not None
        ]
        if not rows and not refusals.found:
            refusals.add("", [Problem("set", "nothing_to_commit")])
        refusals.raise_if()
        recorded_session = session_services.RecordedSession(
            fields.local_date,
            fields.start.replace(tzinfo=tz),
            fields.end.replace(tzinfo=tz),
            fields.location,
            fields.notes,
            tuple(rows),
        )
        session_id = session_services.record_closed_session_in(connection, user_id, recorded_session, tz)
        queries.mark_committed_session(connection, raw_id, session_id, to_text(now))
    return session_id


def dictation_of(engine: Engine, user_id: int, session_id: int) -> int | None:
    """The id of the live dictation a session came from, None when it did not (the « Dictée » tag)."""
    with db.read_transaction(engine) as connection:
        found = queries.by_session(connection, user_id, session_id)
    return None if found is None else int(found.id)
