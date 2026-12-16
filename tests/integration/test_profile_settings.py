"""The profile through the service and the settings page (D-102, docs/ui-spec.md "C1 — Settings:
Profil"); the formula routes keep working after the move to `routes/settings`."""

from __future__ import annotations

import re
from datetime import date

from fastapi.testclient import TestClient
from request_status import triggers_without_slot
from sqlalchemy.engine import Engine
from test_web_pages import assert_secure_page

from upkeep.domain.profile import Profile
from upkeep.services import profile as profile_service
from upkeep.storage import app_settings
from upkeep.web.app import CATALOG
from upkeep.web.locale import load_catalog

TEXT = load_catalog(CATALOG).text
PAGE = {"accept": "text/html"}
HTMX = {"hx-request": "true"}
USER = 1
FULL = {"height": "175,5", "birth_date": "1979-03-12", "sex": "male", "sedentary_factor": "1,35"}


def test_service_saves_clears_and_isolates_users(migrated_engine: Engine) -> None:
    assert profile_service.profile(migrated_engine, USER) == Profile()
    form = profile_service.ProfileForm("175,5", "1979-03-12", "female", "1,35")
    saved = profile_service.save_profile(migrated_engine, USER, form, "2026-12-16")
    assert saved == Profile(1755, date(1979, 3, 12), "female", 135)
    assert profile_service.profile(migrated_engine, USER) == saved
    assert profile_service.profile(migrated_engine, 2) == Profile()
    partial = profile_service.ProfileForm("180", "", "", "")
    profile_service.save_profile(migrated_engine, USER, partial, "2026-12-16")
    assert profile_service.profile(migrated_engine, USER) == Profile(1800)
    with migrated_engine.begin() as connection:
        assert app_settings.get(connection, USER, "profile.sex") is None


def test_settings_page_shows_profile_formula_and_data(client: TestClient) -> None:
    response = client.get("/reglages", headers=PAGE)
    assert_secure_page(response, 200)
    html = response.text
    assert (
        html.index('id="profil-titre"') < html.index('id="formule-titre"') < html.index('id="donnees-titre"')
    )
    assert 'id="profil-sexe-aucun" name="sex" value="" checked' in html
    assert 'type="date"' in html and 'max="2026-11-03"' in html
    assert triggers_without_slot(html) == []


def test_profile_patch_saves_and_page_shows_values(client: TestClient, migrated_engine: Engine) -> None:
    saved = client.patch("/reglages/profil", json=FULL, headers=HTMX)
    assert saved.status_code == 200
    assert TEXT("profile.saved") in saved.text
    assert re.search(r'id="annonce" hx-swap-oob="innerHTML">' + re.escape(TEXT("profile.saved")), saved.text)
    assert profile_service.profile(migrated_engine, USER) == Profile(1755, date(1979, 3, 12), "male", 135)
    html = client.get("/reglages", headers=PAGE).text
    assert 'value="175,5"' in html and 'value="1979-03-12"' in html and 'value="1,35"' in html
    assert 'id="profil-sexe-male" name="sex" value="male" checked' in html


def test_profile_patch_clears_a_field(client: TestClient, migrated_engine: Engine) -> None:
    client.patch("/reglages/profil", json=FULL, headers=HTMX)
    client.patch("/reglages/profil", json={**FULL, "height": "", "sex": ""}, headers=HTMX)
    assert profile_service.profile(migrated_engine, USER) == Profile(None, date(1979, 3, 12), None, 135)
    with migrated_engine.begin() as connection:
        assert app_settings.get(connection, USER, "profile.height_mm") is None


def test_profile_patch_refused_keeps_stored_values(client: TestClient, migrated_engine: Engine) -> None:
    client.patch("/reglages/profil", json=FULL, headers=HTMX)
    refused = client.patch(
        "/reglages/profil", json={**FULL, "height": "50", "sedentary_factor": "3"}, headers=HTMX
    )
    assert refused.status_code == 200
    assert TEXT("catalog.error.height_range") in refused.text
    assert TEXT("catalog.error.sedentary_range") in refused.text
    assert 'value="50"' in refused.text and "autofocus" in refused.text
    assert profile_service.profile(migrated_engine, USER).height_mm == 1755


def test_formula_patch_still_works(client: TestClient) -> None:
    saved = client.patch("/reglages", json={"rm_formula": "brzycki"}, headers=HTMX)
    assert saved.status_code == 200 and 'id="formule-brzycki" checked' in saved.text


def test_profile_patch_refuses_a_form_encoded_body(client: TestClient, migrated_engine: Engine) -> None:
    response = client.patch("/reglages/profil", data=FULL, headers=HTMX)
    assert response.status_code == 415
    assert profile_service.profile(migrated_engine, USER) == Profile()
