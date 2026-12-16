"""Settings page (docs/ui-spec.md "L5 — Settings", "C1 — Settings: Profil"; D-069, D-102): the
profile form and the 1RM formula, above the export links. Thin: request → `services.profile` /
`services.progress` → page or fragment. Refused input re-renders the form `200` (D-050)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field

from upkeep.domain import units
from upkeep.domain.catalog import CatalogError
from upkeep.domain.indicators import DEFAULT_FORMULA, RM_FORMULAS
from upkeep.domain.profile import FACTOR_SCALE, SEXES, Profile
from upkeep.services import profile as profile_service
from upkeep.services import progress
from upkeep.services.profile import ProfileForm
from upkeep.web.auth import device_user
from upkeep.web.display import Display
from upkeep.web.forms import NO_ERRORS, form_errors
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
    context = {**_formula_context(chosen), **_profile_context(request, texts), "title_key": "settings.title"}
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
