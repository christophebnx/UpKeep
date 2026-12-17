"""Settings page (docs/ui-spec.md "L5 — Settings", "C1 — Settings: Profil"; D-069, D-102): the
profile form and the 1RM formula, above the export links. Thin: request → `services.profile` /
`services.progress` → page or fragment. Refused input re-renders the form `200` (D-050)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel, ConfigDict, Field

from upkeep.domain import units
from upkeep.domain.ai_connection import ConnectionRaw
from upkeep.domain.catalog import CatalogError
from upkeep.domain.indicators import DEFAULT_FORMULA, RM_FORMULAS
from upkeep.domain.profile import FACTOR_SCALE, SEXES, Profile
from upkeep.domain.timestamps import from_text
from upkeep.services import ai_connection as connection_service
from upkeep.services import profile as profile_service
from upkeep.services import progress
from upkeep.services.ai_connection import ConnectionView
from upkeep.services.aiport import ProbeCheck, ProbeReport
from upkeep.services.profile import ProfileForm
from upkeep.web.ai import gateway, llm_timeout_s
from upkeep.web.auth import device_user
from upkeep.web.display import Display
from upkeep.web.forms import NO_ERRORS, FormErrors, checked, form_errors
from upkeep.web.rendering import render
from upkeep.web.routes.history import local_today

router = APIRouter()

TEXT_MAX = 200
FORMULA_ID = "reglages-formule"
PROFILE_ID = "reglages-profil"
PROFILE_FORM_IDS = {
    "height": "profil-taille",
    "birth_date": "profil-naissance",
    "sex": "profil-sexe-female",
    "sedentary_factor": "profil-facteur",
}


class FormulaBody(BaseModel):
    """The formula radio of the settings page."""

    rm_formula: str | None = Field(default=None, max_length=TEXT_MAX)


class ProfileBody(BaseModel):
    """The profile form: height in cm, ISO birth date, sex key (empty: not given), factor."""

    height: str | None = Field(default=None, max_length=TEXT_MAX)
    birth_date: str | None = Field(default=None, max_length=TEXT_MAX)
    sex: str | None = Field(default=None, max_length=TEXT_MAX)
    sedentary_factor: str | None = Field(default=None, max_length=TEXT_MAX)


def _engine(request: Request) -> Any:
    return request.app.state.engine


def _show(request: Request) -> Display:
    return Display(request.app.state.catalog)


def _text(request: Request, key: str, **params: object) -> str:
    return str(request.app.state.catalog.text(key, **params))


def _formula_context(chosen: str, **extra: Any) -> dict[str, Any]:
    context: dict[str, Any] = {
        "formulas": RM_FORMULAS,
        "default_formula": DEFAULT_FORMULA,
        "chosen": chosen,
        "formula_errors": NO_ERRORS,
        "saved": None,
        "announce": None,
        "focus": None,
    }
    context.update(extra)
    return context


def _profile_texts(profile: Profile) -> dict[str, str]:
    """A stored profile as the form's texts (display units); a factor only when stored."""
    factor = profile.sedentary_factor
    return {
        "height": "" if profile.height_mm is None else units.input_text(units.LENGTH, profile.height_mm),
        "birth_date": "" if profile.birth_date is None else profile.birth_date.isoformat(),
        "sex": profile.sex or "",
        "sedentary_factor": ""
        if factor is None
        else units.input_text(units.DECIMAL, factor, scale=FACTOR_SCALE),
    }


def _profile_context(request: Request, texts: dict[str, str], **extra: Any) -> dict[str, Any]:
    context: dict[str, Any] = {
        "profile_texts": texts,
        "sexes": SEXES,
        "today": local_today(request),
        "profile_errors": NO_ERRORS,
        "profile_saved": None,
        "profile_announce": None,
    }
    context.update(extra)
    return context


@router.get("/reglages", response_class=HTMLResponse)
def settings_page(request: Request) -> HTMLResponse:
    """The settings page: the profile, the 1RM formula, the export links."""
    user = device_user(request)
    chosen = progress.formula(_engine(request), user)
    texts = _profile_texts(profile_service.profile(_engine(request), user))
    context = {
        **_formula_context(chosen),
        **_profile_context(request, texts),
        "title_key": "settings.title",
        "section": "settings",
        "aiport_source": connection_service.view(_engine(request), gateway(request), user).source,
    }
    return render(request, "settings.html", context)


@router.patch("/reglages", response_class=HTMLResponse)
def save_formula(request: Request, body: FormulaBody) -> HTMLResponse:
    """Save the formula (sent on change) → the formula form with its saved state."""
    user = device_user(request)
    try:
        chosen = progress.set_formula(_engine(request), user, body.rm_formula)
    except CatalogError as error:
        errors = form_errors(request.app.state.catalog, error, {}, FORMULA_ID)
        current = progress.formula(_engine(request), user)
        context = _formula_context(current, formula_errors=errors, announce=errors.first_message)
        return render(request, "settings_formula.html", context)
    saved = _text(request, "settings.formula_saved", formula=_show(request).formula(chosen))
    context = _formula_context(chosen, saved=saved, announce=saved, focus=f"formule-{chosen}")
    return render(request, "settings_formula.html", context)


@router.patch("/reglages/profil", response_class=HTMLResponse)
def save_profile(request: Request, body: ProfileBody) -> HTMLResponse:
    """Save the profile (« Enregistrer ») → the profile form: saved, or refused with messages
    under the fields (`200`, D-050); an emptied field is cleared."""
    form = ProfileForm(body.height, body.birth_date, body.sex, body.sedentary_factor)
    try:
        saved = profile_service.save_profile(
            _engine(request), device_user(request), form, local_today(request)
        )
    except CatalogError as error:
        errors = form_errors(request.app.state.catalog, error, PROFILE_FORM_IDS, PROFILE_ID)
        texts = {name: getattr(form, name) or "" for name in PROFILE_FORM_IDS}
        context = _profile_context(
            request, texts, profile_errors=errors, profile_announce=errors.first_message
        )
        return render(request, "settings_profile.html", context)
    message = _text(request, "profile.saved")
    context = _profile_context(
        request, _profile_texts(saved), profile_saved=message, profile_announce=message
    )
    return render(request, "settings_profile.html", context)


# --- the aiport connection (A2a, D-201 to D-204)

AIPORT_ID = "aiport-adresse"
BODY_KEY_MAX = 1000  # transport bound; the domain's KEY_MAX (512) is the rule
AIPORT_FORM_IDS = {
    "base_url": "aiport-adresse",
    "model": "aiport-modele",
    "timeout_seconds": "aiport-delai",
    "stt_profile": "aiport-profil",
    "stt_language": "aiport-langue",
    "stt_timeout_seconds": "aiport-delai-stt",
    "api_key": "aiport-cle",
}
AIPORT_FIELD_LABELS = {
    "base_url": "aiport.base_url_label",
    "model": "aiport.model_label",
    "timeout_seconds": "aiport.timeout_label",
    "stt_profile": "aiport.stt_profile_label",
    "stt_language": "aiport.stt_language_label",
    "stt_timeout_seconds": "aiport.stt_timeout_label",
    "api_key": "aiport.key_label",
}
NOT_GRANTED = ("alias_not_granted", "profile_not_granted")
CHECK_GLYPHS = {True: "✔", False: "✖", None: "–"}  # noqa: RUF001 (display glyphs, not text)
TEST_CALLS = 3
TEST_MARGIN_S = 10


class ConnectionBody(BaseModel):
    """The connection form as json-enc sends it: an unchecked box is absent."""

    model_config = ConfigDict(extra="forbid")

    enabled: str | list[str] | None = None
    base_url: str | None = Field(default=None, max_length=TEXT_MAX * 4)
    model: str | None = Field(default=None, max_length=TEXT_MAX)
    timeout_seconds: str | None = Field(default=None, max_length=TEXT_MAX)
    stt_profile: str | None = Field(default=None, max_length=TEXT_MAX)
    stt_language: str | None = Field(default=None, max_length=TEXT_MAX)
    stt_timeout_seconds: str | None = Field(default=None, max_length=TEXT_MAX)
    api_key: str | None = Field(default=None, max_length=BODY_KEY_MAX)
    remove_key: str | list[str] | None = None

    def raw(self) -> ConnectionRaw:
        """The domain's raw form."""
        return ConnectionRaw(
            checked(self.enabled),
            self.base_url,
            self.model,
            self.timeout_seconds,
            self.stt_profile,
            self.stt_language,
            self.stt_timeout_seconds,
            self.api_key,
            checked(self.remove_key),
        )


def _redirect(url: str) -> Response:
    return Response(status_code=204, headers={"HX-Redirect": url})


def _key_date(request: Request, state: ConnectionView) -> str:
    if not state.key_set_at:
        return ""
    local = from_text(state.key_set_at).astimezone(request.app.state.settings.calendar.tz)
    return _show(request).local_date(local.date().isoformat())


def _aiport_form_context(
    request: Request, values: ConnectionRaw | None = None, **extra: Any
) -> dict[str, Any]:
    state = connection_service.view(_engine(request), gateway(request), device_user(request))
    context: dict[str, Any] = {
        "state": state,
        "values": state.values if values is None else values,
        "key_date": _key_date(request, state),
        "errors": NO_ERRORS,
        "saved": None,
        "announce": None,
        "oob_nav": False,
        "section": "aiport",
    }
    context.update(extra)
    return context


@router.get("/reglages/aiport", response_class=HTMLResponse)
def aiport_page(request: Request, retabli: str | None = None) -> HTMLResponse:
    """The connection page: origin, form, test, return to the settings file."""
    context = _aiport_form_context(request, title_key="aiport.title", retabli=retabli == "1")
    context["test_timeout_ms"] = (TEST_CALLS * llm_timeout_s(request) + TEST_MARGIN_S) * 1000
    return render(request, "settings_aiport.html", context)


@router.patch("/reglages/aiport", response_class=HTMLResponse)
def save_aiport(request: Request, body: ConnectionBody) -> HTMLResponse:
    """Save the connection (« Enregistrer ») → the form: saved with the navigation out of band, or
    refused with messages under the fields (`200`, D-050)."""
    raw = body.raw()
    user = device_user(request)
    try:
        connection_service.save(_engine(request), gateway(request), user, raw, request.app.state.clock())
    except CatalogError as error:
        errors = form_errors(request.app.state.catalog, error, AIPORT_FORM_IDS, AIPORT_ID)
        announce = _text(request, "aiport.fix_fields")
        context = _aiport_form_context(request, raw, errors=errors, announce=announce)
        return render(request, "settings_aiport_form.html", context)
    context = _aiport_form_context(request, oob_nav=True)
    no_key = raw.enabled and context["state"].key_state == "none"
    message = _text(
        request, "aiport.saved_no_key" if no_key else "aiport.saved" if raw.enabled else "aiport.saved_off"
    )
    context.update(saved=message, announce=message)
    return render(request, "settings_aiport_form.html", context)


def _line(request: Request, check: ProbeCheck) -> dict[str, Any]:
    status = "ok" if check.ok else ("skipped" if check.ok is None else "failed")
    if check.ok:
        message = _text(request, f"aiport.test.{check.name}_ok", **check.detail)
    elif check.ok is None:
        message = _text(request, f"aiport.test.{check.name}_skipped")
    elif check.code in NOT_GRANTED:
        message = _text(request, f"aiport.test.{check.code}", **check.detail)
    else:
        message = _show(request).ai_error(check.code)
    return {
        "name": _text(request, f"aiport.test.{check.name}"),
        "glyph": CHECK_GLYPHS[check.ok],
        "status": _text(request, f"aiport.test.status_{status}"),
        "message": message,
        "ok": check.ok,
    }


def _report_context(request: Request, report: ProbeReport) -> dict[str, Any]:
    lines = [_line(request, check) for check in report.checks]
    ran = [check for check in report.checks if check.ok is not None]
    announce = _text(request, "aiport.test_done", ok=report.passed, total=len(ran))
    return {"lines": lines, "refused": None, "announce": announce}


@router.post("/reglages/aiport/test", response_class=HTMLResponse)
def test_aiport(request: Request, body: ConnectionBody) -> HTMLResponse:
    """Check the typed values against aiport (nothing is saved): three lines, or one refusal line."""
    try:
        report = connection_service.check_connection(
            _engine(request), gateway(request), device_user(request), body.raw()
        )
    except CatalogError as error:
        problem = error.problems[0]
        errors: FormErrors = form_errors(request.app.state.catalog, error, {}, "general")
        message = _text(
            request,
            "aiport.test_refused",
            field=_text(request, AIPORT_FIELD_LABELS.get(problem.field, "aiport.title")),
            message=errors.first_message or "",
        )
        return render(
            request, "settings_aiport_test.html", {"refused": message, "lines": [], "announce": None}
        )
    return render(request, "settings_aiport_test.html", _report_context(request, report))


@router.get("/reglages/aiport/reinitialisation", response_class=HTMLResponse)
def reset_aiport_confirm(request: Request, annuler: str | None = None) -> HTMLResponse:
    """The in-place confirmation of the return to the file (or the button again with `annuler=1`)."""
    return render(request, "settings_aiport_reset.html", {"confirming": annuler != "1"})


@router.delete("/reglages/aiport", response_class=HTMLResponse)
def reset_aiport(request: Request) -> Response:
    """Delete the stored connection → back to the settings file."""
    connection_service.reset(_engine(request), gateway(request), device_user(request))
    return _redirect("/reglages/aiport?retabli=1")
