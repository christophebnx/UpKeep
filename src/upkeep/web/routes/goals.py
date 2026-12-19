"""Goal pages (docs/ui-spec.md "C1 — Objectifs list", "C1 — Choose the metric", "C1 — Goal form";
D-103): the Objectifs list, the metric chooser, the goal form (create and edit), the status and
the soft delete. Thin: request → `services.goals` → page or fragment. Refused input re-renders
the form `200` (D-050); unknown, deleted or foreign goals are 404."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response
from pydantic import BaseModel, Field

from upkeep.domain import body, metrics, units
from upkeep.domain.catalog import CatalogError
from upkeep.domain.forecast import Reliability
from upkeep.domain.goal_progress import GoalProgress
from upkeep.domain.indicators import LINE, Point, Series
from upkeep.services import goal_progress, goals
from upkeep.services.goal_progress import GoalBalance
from upkeep.services.goals import GoalDetail, GoalForm, GoalFormView, GoalView
from upkeep.web import requests
from upkeep.web.auth import device_user
from upkeep.web.charts import chart_json
from upkeep.web.display import Display
from upkeep.web.forms import NO_ERRORS, FormErrors, RowId, form_errors, select_id
from upkeep.web.rendering import render

router = APIRouter()

GOALS = "/objectifs"
TEXT_MAX = 200
FORM_ID = "objectif-formulaire"
FORM_IDS = {
    "comparator": "objectif-sens-at_most",
    "target": "objectif-cible",
    "exercise": "objectif-exercice",
    "min_distance": "objectif-distance-min",
    "deadline": "objectif-echeance",
    "name": "objectif-nom",
}


class GoalBody(BaseModel):
    """The goal form as typed: the metric key (create only), comparator, target, exercise id,
    minimum distance, ISO deadline, name."""

    metric_key: str | None = Field(default=None, max_length=TEXT_MAX)
    comparator: str | None = Field(default=None, max_length=TEXT_MAX)
    target: str | None = Field(default=None, max_length=TEXT_MAX)
    exercise_id: str | None = Field(default=None, max_length=TEXT_MAX)
    min_distance: str | None = Field(default=None, max_length=TEXT_MAX)
    deadline: str | None = Field(default=None, max_length=TEXT_MAX)
    name: str | None = Field(default=None, max_length=TEXT_MAX)

    def form(self) -> GoalForm:
        """The service form (the exercise id read from its select text)."""
        return GoalForm(
            self.comparator,
            self.target,
            select_id(self.exercise_id),
            self.min_distance,
            self.deadline,
            self.name,
        )

    def texts(self) -> dict[str, str]:
        """The typed values to show again after a refusal."""
        return {
            "comparator": self.comparator or "",
            "target": self.target or "",
            "exercise_id": self.exercise_id or "",
            "min_distance": self.min_distance or "",
            "deadline": self.deadline or "",
            "name": self.name or "",
        }


class StatusBody(BaseModel):
    """The status buttons: the wanted status key."""

    status: str | None = Field(default=None, max_length=TEXT_MAX)


def _texts(goal: GoalView | None, view: GoalFormView) -> dict[str, str]:
    """The form's initial texts: the metric's default comparator, or the stored goal in input units."""
    if goal is None:
        return {
            "comparator": view.metric.comparators[0],
            "target": "",
            "exercise_id": "",
            "min_distance": "",
            "deadline": "",
            "name": "",
        }
    return {
        "comparator": goal.comparator,
        "target": units.input_text(view.metric.kind, goal.target_value),
        "exercise_id": "" if goal.exercise_id is None else str(goal.exercise_id),
        "min_distance": ""
        if goal.min_distance_m is None
        else units.input_text(units.DISTANCE, goal.min_distance_m),
        "deadline": goal.deadline or "",
        "name": goal.name or "",
    }


def _form_context(
    request: Request, view: GoalFormView, goal: GoalView | None, texts: dict[str, str], **extra: Any
) -> dict[str, Any]:
    today = requests.local_today(request)
    context: dict[str, Any] = {
        "form": view,
        "goal": goal,
        "texts": texts,
        "errors": NO_ERRORS,
        "saved": None,
        "announce": None,
        "progress_refresh": False,
        "today": today,
        "min_date": today if goal is None or not goal.deadline or goal.deadline >= today else "",
    }
    context.update(extra)
    return context


def _errors(request: Request, error: CatalogError) -> FormErrors:
    return form_errors(request.app.state.catalog, error, FORM_IDS, FORM_ID)


def _chooser(request: Request) -> HTMLResponse:
    families = [
        (family, () if family == metrics.NUTRITION else metrics.of_family(family))
        for family in metrics.FAMILIES
    ]
    context = {"form": None, "families": families, "title_key": "goal.new_title"}
    return render(request, "goal_new.html", context)


# --- pages


@router.get(GOALS, response_class=HTMLResponse)
def goals_page(request: Request, supprime: str | None = None) -> HTMLResponse:
    """The Objectifs list (`?supprime=1`: the delete notice)."""
    today = requests.today(request)
    overview = goal_progress.goals_overview(requests.engine(request), device_user(request), today)
    active = [goal for group in overview.groups for goal in group.active]
    context = {
        "groups": overview.groups,
        "progress": overview.progress,
        "reliability": overview.reliability,
        "adherence": overview.adherence,
        "plan_today": overview.plan,
        "show_reliability": overview.plan is not None or any(g.metric_key == body.WEIGHT for g in active),
        "any_goal": overview.plan is not None or any(not group.is_empty for group in overview.groups),
        "deleted": supprime == "1",
        "title_key": "goals.title",
    }
    return render(request, "goals.html", context)


@router.get(f"{GOALS}/nouveau", response_class=HTMLResponse)
def new_goal(request: Request, metrique: str | None = None) -> HTMLResponse:
    """The metric chooser, or the creation form of `?metrique=` (an unknown key, or a nutrition
    metric whose targets live in the plan: the chooser, D-151)."""
    if (
        metrique is None
        or metrique not in metrics.BY_KEY
        or metrics.get(metrique).family == metrics.NUTRITION
    ):
        return _chooser(request)
    view = goals.new_form(requests.engine(request), device_user(request), metrique)
    context = _form_context(request, view, None, _texts(None, view))
    context.update({"title_key": "goal.new_title"})
    return render(request, "goal_new.html", context)


@router.post(GOALS, response_class=HTMLResponse)
def create_goal(request: Request, body: GoalBody) -> Response:
    """Create a goal → `HX-Redirect` to the list; refused → the form `200` with messages."""
    user, key = device_user(request), body.metric_key or ""
    try:
        goals.create(
            requests.engine(request),
            user,
            key,
            body.form(),
            requests.local_today(request),
            requests.now(request),
        )
    except CatalogError as error:
        errors = _errors(request, error)
        if "metric_key" in {problem.field for problem in error.problems}:
            return Response(status_code=422)
        view = goals.new_form(requests.engine(request), user, key)
        context = _form_context(
            request, view, None, body.texts(), errors=errors, announce=errors.first_message
        )
        return render(request, "goal_form.html", context)
    return Response(status_code=204, headers={"HX-Redirect": GOALS})


def _page(request: Request, goal_id: int) -> tuple[GoalDetail, GoalProgress, Reliability]:
    """The goal, its form's choices and its progress, read in one snapshot."""
    today = requests.today(request)
    return goal_progress.goal_page(requests.engine(request), device_user(request), goal_id, today)


def _balance(request: Request, goal_id: int) -> GoalBalance | None:
    """The logged energy balance of a body goal (N8), None for another metric."""
    return goal_progress.goal_balance(
        requests.engine(request), device_user(request), goal_id, requests.today(request), requests.tz(request)
    )


def _by_day(change: body.Change | None) -> dict[str, int]:
    """A measured change by ISO date, the baseline (zero) included."""
    if change is None:
        return {}
    return {point.local_date: point.value for point in change.series}


def _balance_context(found: GoalBalance | None) -> dict[str, Any]:
    """The context of `goal_balance.html`; the chart is drawn from two days and one counted day."""
    return {
        "balance": found,
        "balance_chart": found is not None and len(found.rows) >= 2 and found.balance.counted > 0,
        "balance_weight": _by_day(found.weight if found else None),
        "balance_fat": _by_day(found.fat if found else None),
    }


@router.get(GOALS + "/{goal_id}", response_class=HTMLResponse)
def goal_page(request: Request, goal_id: RowId) -> HTMLResponse:
    """The edit page of a goal: form, status, delete."""
    detail, found, reliability = _page(request, goal_id)
    context = _form_context(request, detail.form, detail.goal, _texts(detail.goal, detail.form))
    context.update({"title_key": "goal.edit_title", **_status_context(detail.goal)})
    context.update({"progress": found, "reliability": reliability})
    context.update(_balance_context(_balance(request, goal_id)))
    return render(request, "goal.html", context)


def _series(found: GoalBalance) -> list[Series]:
    """The chart series (grams of change): the cumulative estimate, the measured weight and fat mass."""

    estimate = tuple(Point(p.local_date.isoformat(), p.estimated_g) for p in found.balance.points)
    series = [Series("estimate", units.WEIGHT, estimate, LINE)]
    for key, change in (("weight", found.weight), ("fat", found.fat)):
        if change is not None and change.points:
            series.append(Series(key, units.WEIGHT, change.series, LINE))
    return series


@router.get("/api/objectifs/{goal_id}/bilan")
def balance_chart(request: Request, goal_id: RowId) -> JSONResponse:
    """The JSON of the balance chart of a weight or body-fat goal (`no-store`, same origin only:
    D-047); any other goal is a 404."""
    found = _balance(request, goal_id)
    if found is None:
        raise HTTPException(status_code=404)
    catalog = request.app.state.catalog
    data = chart_json(
        Display(catalog),
        catalog,
        _series(found) if found.rows else [],
        axis_key="goal.balance.chart_axis",
        unit_key="unit.kg",
        label_of=lambda item: catalog.text(f"goal.balance.series.{item.key}"),
        step_of=lambda item: body.STEP_BY_KIND[units.WEIGHT],
        dates=[row.local_date.isoformat() for row in reversed(found.rows)],
        gaps={"estimate"},
    )
    return JSONResponse(data)


@router.patch(GOALS + "/{goal_id}", response_class=HTMLResponse)
def save_goal(request: Request, goal_id: RowId, body: GoalBody) -> HTMLResponse:
    """Save a goal → the form with its saved state, or refused with messages (`200`)."""
    user = device_user(request)
    try:
        goals.update(requests.engine(request), user, goal_id, body.form(), requests.local_today(request))
    except CatalogError as error:
        detail = goals.get_detail(requests.engine(request), user, goal_id)
        errors = _errors(request, error)
        context = _form_context(
            request, detail.form, detail.goal, body.texts(), errors=errors, announce=errors.first_message
        )
        return render(request, "goal_form.html", context)
    detail, found, reliability = _page(request, goal_id)
    message = requests.text(request, "status.saved")
    context = _form_context(
        request,
        detail.form,
        detail.goal,
        _texts(detail.goal, detail.form),
        saved=message,
        announce=message,
        progress=found,
        reliability=reliability,
        progress_refresh=True,
    )
    return render(request, "goal_form.html", context)


# --- status


def _status_context(goal: GoalView, **extra: Any) -> dict[str, Any]:
    context: dict[str, Any] = {
        "status_goal": goal,
        "status_saved": None,
        "status_announce": None,
        "progress_refresh": False,
        "balance": None,
    }
    context.update(extra)
    return context


@router.patch(GOALS + "/{goal_id}/statut", response_class=HTMLResponse)
def set_goal_status(request: Request, goal_id: RowId, body: StatusBody) -> HTMLResponse:
    """Change the status → the status section, with its saved text announced (reversible: no
    confirmation); an unknown status is refused `200` with the section unchanged."""
    user, engine = device_user(request), requests.engine(request)
    try:
        goal = goals.set_status(engine, user, goal_id, body.status, requests.now(request))
    except CatalogError as error:
        detail = goals.get_detail(engine, user, goal_id)
        message = _errors(request, error).first_message
        context = _status_context(detail.goal, status_announce=message)
        return render(request, "goal_status.html", context)
    show = Display(request.app.state.catalog)
    message = requests.text(request, "goal.status_saved", status=show.goal_status(goal.status))
    _, found, reliability = _page(request, goal_id)
    context = _status_context(
        goal,
        status_saved=message,
        status_announce=message,
        progress=found,
        reliability=reliability,
        progress_refresh=True,
        **_balance_context(_balance(request, goal_id)),
    )
    return render(request, "goal_status.html", context)


# --- delete


@router.get(GOALS + "/{goal_id}/suppression", response_class=HTMLResponse)
def delete_goal_confirm(request: Request, goal_id: RowId, annuler: str | None = None) -> HTMLResponse:
    """The in-place confirmation of a goal delete (`?annuler=1` puts the button back)."""
    goals.get_detail(requests.engine(request), device_user(request), goal_id)
    if annuler == "1":
        return render(request, "goal_delete.html", {"goal_id": goal_id, "focus": "objectif-supprimer"})
    return render(request, "goal_delete_confirm.html", {"goal_id": goal_id})


@router.delete(GOALS + "/{goal_id}", response_class=HTMLResponse)
def delete_goal(request: Request, goal_id: RowId) -> Response:
    """Soft delete a goal → the list with its notice."""
    goals.delete(requests.engine(request), device_user(request), goal_id, requests.now(request))
    return Response(status_code=204, headers={"HX-Redirect": f"{GOALS}?supprime=1"})
