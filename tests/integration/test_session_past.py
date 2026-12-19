"""Sessions logged after the fact (L7, D-280 to D-286): services and routes."""

from __future__ import annotations

from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine
from support.catalog import build_catalog

from upkeep.domain.catalog import CatalogError
from upkeep.services import energy, exercises, goal_progress, goals, history, progress, sessions, templates
from upkeep.services.goals import GoalForm
from upkeep.services.sessions import SessionView, SummaryView
from upkeep.services.templates import TemplateForm
from upkeep.storage import schema as s
from upkeep.web.app import CATALOG
from upkeep.web.locale import load_catalog

TEXT = load_catalog(CATALOG).text
USER = 1
TZ = ZoneInfo("Europe/Brussels")
NOW = datetime(2026, 11, 3, 18, 4, 5, tzinfo=UTC)
HTMX = {"hx-request": "true"}
PAST = {"hx-request": "true", "X-Upkeep-Past": "1"}


@pytest.fixture
def engine(migrated_engine: Engine) -> Engine:
    build_catalog(migrated_engine)
    return migrated_engine


def first_template(engine: Engine) -> int:
    return templates.list_templates(engine, USER)[0].id


def make(engine: Engine, template: int | None = None, end: str = "19:15") -> int:
    return sessions.start_past(engine, USER, template, "gym", "2026-11-02", "18:00", end, NOW, TZ)


def row_and_session(engine: Engine, session_id: int) -> sa.Row:
    with engine.connect() as connection:
        return connection.execute(sa.select(s.session).where(s.session.c.id == session_id)).one()


def test_logged_yesterday_counts_in_history_and_sets_carry_the_start(engine: Engine) -> None:
    session_id = make(engine, first_template(engine))
    stored = row_and_session(engine, session_id)
    assert (stored.status, stored.local_date) == ("closed", "2026-11-02")
    assert stored.started_at != stored.ended_at
    view = sessions.show(engine, USER, session_id, past=True)
    assert isinstance(view, SessionView) and view.current is not None and view.current.row_id is not None
    done = sessions.confirm_set(
        engine, USER, session_id, view.current.row_id, "work", {"reps": "8", "weight": "60"}, NOW, past=True
    )
    assert done.set.facts is not None
    with engine.connect() as connection:
        completed = connection.execute(sa.select(s.set_entry.c.completed_at)).scalar_one()
    assert completed == stored.started_at
    page = history.history_page(engine, USER, None)
    assert page.count == 1
    assert isinstance(sessions.show(engine, USER, session_id), SummaryView)
    day = energy.day_energy(engine, USER, datetime(2026, 11, 2).date())
    assert day is not None


def test_refusal_reports_every_problem_and_writes_nothing(engine: Engine) -> None:
    with pytest.raises(CatalogError) as caught:
        sessions.start_past(engine, USER, None, "gym", "2026-11-04", "x", "", NOW, TZ)
    assert {(p.field, p.code) for p in caught.value.problems} == {
        ("date", "date_in_future"),
        ("start", "bad_time"),
    }
    with engine.connect() as connection:
        assert connection.execute(sa.select(sa.func.count()).select_from(s.session)).scalar_one() == 0


def test_past_while_live_open(engine: Engine) -> None:
    live = sessions.start(engine, USER, None, "gym", NOW, TZ)
    past_id = make(engine)
    assert sessions.start(engine, USER, None, "gym", NOW, TZ) == live
    assert sessions.start_page(engine, USER).open is not None
    assert row_and_session(engine, live).status == "open"
    assert row_and_session(engine, past_id).status == "closed"


def test_write_without_marker_still_refused(engine: Engine) -> None:
    session_id = make(engine, first_template(engine))
    view = sessions.show(engine, USER, session_id, past=True)
    assert isinstance(view, SessionView) and view.current is not None
    with pytest.raises(Exception, match="session_closed"):
        sessions.confirm_set(engine, USER, session_id, view.current.row_id or 0, "work", {"reps": "1"}, NOW)


def test_closing_keeps_the_typed_times(engine: Engine) -> None:
    session_id = make(engine)
    before = row_and_session(engine, session_id)
    sessions.close(engine, USER, session_id, NOW)
    after = row_and_session(engine, session_id)
    assert (before.started_at, before.ended_at) == (after.started_at, after.ended_at)


# --- routes


def test_form_page_and_post_flow(client: TestClient, engine: Engine) -> None:
    page = client.get("/seance-passee", headers={"accept": "text/html"})
    assert page.status_code == 200 and 'value="2026-11-02"' in page.text
    ok = client.post(
        "/seance-passee",
        json={"template_id": "", "location": "gym", "date": "2026-11-02", "start": "18:00", "end": "19:15"},
        headers=HTMX,
    )
    assert ok.status_code == 204
    target = ok.headers["HX-Redirect"]
    assert "?saisie=1#seance-plan" in target
    session_id = int(target.split("/")[2].split("?")[0])
    shown = client.get(f"/seances/{session_id}?saisie=1", headers={"accept": "text/html"})
    assert "X-Upkeep-Past" in shown.text and TEXT("session.past_tag") in shown.text
    assert TEXT("session.close_past") in shown.text
    summary = client.get(f"/seances/{session_id}", headers={"accept": "text/html"})
    assert TEXT("session.add_sets") in summary.text


def test_refusal_renders_messages_and_writes_nothing(client: TestClient, engine: Engine) -> None:
    refused = client.post(
        "/seance-passee",
        json={"template_id": "", "location": "gym", "date": "2026-11-09", "start": "18:00", "end": ""},
        headers=HTMX,
    )
    assert refused.status_code == 200 and TEXT("catalog.error.date_in_future") in refused.text
    refused = client.post(
        "/seance-passee",
        json={"template_id": "", "location": "gym", "date": "2026-11-02", "start": "18:00", "end": "17:00"},
        headers=HTMX,
    )
    assert TEXT("catalog.error.past_end_before_start") in refused.text
    with engine.connect() as connection:
        assert connection.execute(sa.select(sa.func.count()).select_from(s.session)).scalar_one() == 0


def test_form_encoded_post_is_refused(client: TestClient) -> None:
    response = client.post("/seance-passee", data={"date": "2026-11-02"}, headers=HTMX)
    assert response.status_code == 415


def test_header_selects_past_mode_for_writes(client: TestClient, engine: Engine) -> None:
    session_id = make(engine, first_template(engine))
    view = sessions.show(engine, USER, session_id, past=True)
    assert isinstance(view, SessionView) and view.current is not None
    row = view.current.row_id
    body = {"session_exercise_id": str(row), "type": "work", "reps": "5", "weight": "40"}
    refused = client.post(f"/seances/{session_id}/series", json=body, headers=HTMX)
    assert refused.status_code == 204 and refused.headers["HX-Redirect"].endswith("?terminee=1")
    saved = client.post(f"/seances/{session_id}/series", json=body, headers=PAST)
    assert saved.status_code == 200 and "HX-Redirect" not in saved.headers


# --- Done-when criteria (roadmap L7), one explicit test each

PRESS = "Développé couché (barre)"


def press_template(engine: Engine) -> tuple[int, int]:
    """A one-slot template on the bench press: (template id, exercise id)."""
    press = next(e.id for e in exercises.list_exercises(engine, USER) if e.draft.name == PRESS)
    template = templates.create(engine, USER, TemplateForm(name="Pecs", location="gym"))
    templates.add_slot(engine, USER, template, kind="exercise", exercise_id=press)
    return template, press


def log(
    engine: Engine, session_id: int, weight: str, *, past: bool, now: datetime = NOW
) -> sessions.Confirmed:
    view = sessions.show(engine, USER, session_id, past=past)
    assert isinstance(view, SessionView) and view.current is not None and view.current.row_id is not None
    return sessions.confirm_set(
        engine, USER, session_id, view.current.row_id, "work", {"reps": "5", "weight": weight}, now, past=past
    )


def test_criterion_1_yesterday_counts_in_history_records_progress_energy_and_goals(
    engine: Engine, client: TestClient
) -> None:
    template, press = press_template(engine)
    earlier = sessions.start_past(engine, USER, template, "gym", "2026-10-20", "18:00", "19:00", NOW, TZ)
    assert not log(engine, earlier, "50", past=True).set.record  # the first set of an exercise
    yesterday = make(engine, template)  # 2026-11-02 18:00-19:15 Brussels
    done = log(engine, yesterday, "60", past=True)
    assert done.set.record  # dominates the earlier session's set, at its date
    stored = row_and_session(engine, yesterday)
    assert (stored.local_date, stored.status) == ("2026-11-02", "closed")
    assert (stored.started_at, stored.ended_at) == ("2026-11-02T17:00:00Z", "2026-11-02T18:15:00Z")

    page = history.history_page(engine, USER, None)
    dates = [item.local_date for group in page.months for item in group.items]
    assert dates == ["2026-11-02", "2026-10-20"] and page.months[0].items[0].sets == 1
    summary = client.get(f"/seances/{yesterday}", headers={"accept": "text/html"})
    assert (
        "1\xa0h\xa015" in summary.text
        and TEXT("date.numeric", day="02", month="11", year="2026") in summary.text
    )
    listed = client.get("/historique", headers={"accept": "text/html"})
    assert f"/seances/{yesterday}" in listed.text

    with engine.connect() as connection:
        completed = connection.execute(
            sa.select(s.set_entry.c.completed_at).where(
                s.set_entry.c.session_exercise_id.in_(
                    sa.select(s.session_exercise.c.id).where(s.session_exercise.c.session_id == yesterday)
                )
            )
        ).scalar_one()
    assert completed == stored.started_at

    view = progress.exercise_progress(engine, USER, press)
    assert view.table.rows[0].local_date == "2026-11-02"
    assert any(value is not None for value in view.table.rows[0].values)
    assert not view.bests.empty and view.last is not None and view.last.session.id == yesterday

    day = energy.day_energy(engine, USER, date(2026, 11, 2))
    assert [item.session_id for item in day.sessions] == [yesterday]
    assert day.sessions[0].duration_s == 75 * 60
    assert energy.day_energy(engine, USER, date(2026, 11, 3)).sessions == ()

    goal = goals.create(
        engine, USER, "performance.e1rm", GoalForm(target="100", exercise_id=press), "2026-11-03", NOW
    )
    _, found, _ = goal_progress.goal_progress(engine, USER, goal, date(2026, 11, 3))
    assert (found.current, found.as_of) == (70000, "2026-11-02")  # Epley, 60 kg x 5, at its date


@pytest.mark.parametrize(
    ("raw_date", "start", "end", "field", "code"),
    [
        ("2026-11-04", "18:00", "", "date", "date_in_future"),
        ("2026-11-03", "19:30", "", "start", "start_in_future"),  # now is 19:04 in Brussels
        ("2026-11-03", "18:00", "19:30", "end", "end_in_future"),
        ("2026-11-02", "18:00", "17:00", "end", "past_end_before_start"),
        ("2026-11-02", "18:00", "18:00", "end", "past_end_before_start"),
        ("2026-11-02", "24:00", "", "start", "bad_time"),
        ("2026-11-02", "", "", "start", "required"),
        ("not-a-date", "18:00", "", "date", "bad_date"),
    ],
)
def test_criterion_2_refusals_store_nothing(
    engine: Engine, raw_date: str, start: str, end: str, field: str, code: str
) -> None:
    with pytest.raises(CatalogError) as caught:
        sessions.start_past(engine, USER, first_template(engine), "gym", raw_date, start, end, NOW, TZ)
    assert (field, code) in {(p.field, p.code) for p in caught.value.problems}
    with engine.connect() as connection:
        for table in (s.session, s.session_exercise):
            assert connection.execute(sa.select(sa.func.count()).select_from(table)).scalar_one() == 0


def test_criterion_2_boundary_start_equal_to_now_is_accepted(engine: Engine) -> None:
    session_id = sessions.start_past(engine, USER, None, "gym", "2026-11-03", "19:04", "", NOW, TZ)
    stored = row_and_session(engine, session_id)
    assert stored.started_at == stored.ended_at


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ({"date": "2026-11-04", "start": "18:00", "end": ""}, "catalog.error.date_in_future"),
        ({"date": "2026-11-03", "start": "19:30", "end": ""}, "catalog.error.start_in_future"),
        ({"date": "2026-11-03", "start": "18:00", "end": "19:30"}, "catalog.error.end_in_future"),
        ({"date": "2026-11-02", "start": "18:00", "end": "17:59"}, "catalog.error.past_end_before_start"),
        ({"date": "2026-11-02", "start": "6pm", "end": ""}, "catalog.error.bad_time"),
    ],
)
def test_criterion_2_routes_answer_a_readable_message(
    client: TestClient, engine: Engine, body: dict[str, str], message: str
) -> None:
    refused = client.post("/seance-passee", json={"template_id": "", "location": "gym", **body}, headers=HTMX)
    assert refused.status_code == 200 and "HX-Redirect" not in refused.headers
    assert TEXT(message) in refused.text and 'aria-invalid="true"' in refused.text
    with engine.connect() as connection:
        assert connection.execute(sa.select(sa.func.count()).select_from(s.session)).scalar_one() == 0


def test_criterion_3_past_session_leaves_the_live_one_untouched(engine: Engine, client: TestClient) -> None:
    template, _ = press_template(engine)
    live = sessions.start(engine, USER, template, "gym", NOW, TZ)
    log(engine, live, "40", past=False)
    before = row_and_session(engine, live)
    with engine.connect() as connection:
        sets_before = connection.execute(sa.select(s.set_entry.c.id, s.set_entry.c.completed_at)).all()

    past_id = make(engine, template)
    log(engine, past_id, "60", past=True)
    sessions.close(engine, USER, past_id, NOW)  # « Terminer la saisie »

    assert row_and_session(engine, live) == before
    assert before.ended_at is None and before.status == "open"
    with engine.connect() as connection:
        live_sets = connection.execute(
            sa.select(s.set_entry.c.id, s.set_entry.c.completed_at)
            .join(s.session_exercise, s.session_exercise.c.id == s.set_entry.c.session_exercise_id)
            .where(s.session_exercise.c.session_id == live)
        ).all()
    assert live_sets == sets_before
    opened = sessions.start_page(engine, USER).open
    assert opened is not None and opened.session.id == live
    assert sessions.start(engine, USER, None, "gym", NOW, TZ) == live
    home = client.get("/", headers={"accept": "text/html"})
    assert TEXT("home.resume") in home.text and f"/seances/{live}" in home.text
    kept = row_and_session(engine, past_id)
    assert (kept.started_at, kept.ended_at, kept.status) == (
        "2026-11-02T17:00:00Z",
        "2026-11-02T18:15:00Z",
        "closed",
    )


def test_criterion_3_routes_keep_d061_and_d067_without_the_header(client: TestClient, engine: Engine) -> None:
    template, _ = press_template(engine)
    past_id = make(engine, template)
    saved = log(engine, past_id, "60", past=True)
    view = sessions.show(engine, USER, past_id, past=True)
    assert isinstance(view, SessionView) and view.current is not None
    body = {"session_exercise_id": str(view.current.row_id), "type": "work", "reps": "5", "weight": "40"}
    # D-061: a write without the marker redirects to the summary and stores nothing
    refused = client.post(f"/seances/{past_id}/series", json=body, headers=HTMX)
    assert refused.status_code == 204 and refused.headers["HX-Redirect"].endswith("?terminee=1")
    with engine.connect() as connection:
        assert connection.execute(sa.select(sa.func.count()).select_from(s.set_entry)).scalar_one() == 1
    # D-067: a correction without the marker answers the closed detail; with it, the live block
    edit = {"type": "work", "reps": "6", "weight": "60"}
    detail = client.patch(f"/series/{saved.set.id}", json=edit, headers=HTMX)
    assert detail.status_code == 200 and "session-detail" in detail.text
    block = client.patch(f"/series/{saved.set.id}", json={**edit, "reps": "7"}, headers=PAST)
    assert block.status_code == 200 and "session-block" in block.text and "session-detail" not in block.text
    # closing in past mode keeps the typed times and lands on the summary
    closed = client.post(f"/seances/{past_id}/cloture", json={}, headers=PAST)
    assert closed.status_code == 204 and closed.headers["HX-Redirect"] == f"/seances/{past_id}"
    stored = row_and_session(engine, past_id)
    assert (stored.started_at, stored.ended_at) == ("2026-11-02T17:00:00Z", "2026-11-02T18:15:00Z")
    confirm = client.get(f"/seances/{past_id}/cloture", headers=PAST)
    assert TEXT("session.close_past_note") in confirm.text
