"""Body routes through the app (TestClient, paired device): every page, fragment and refusal."""

from __future__ import annotations

import httpx
import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine
from test_web_pages import assert_secure_page

from upkeep.storage import schema
from upkeep.web.app import CATALOG
from upkeep.web.locale import load_catalog

TEXT = load_catalog(CATALOG).text
PAGE = {"accept": "text/html"}
HTMX = {"hx-request": "true"}
TODAY = "2026-11-03"
NBSP = chr(0xA0)


def rows(engine: Engine) -> list[sa.Row]:
    with engine.connect() as connection:
        return list(
            connection.execute(sa.select(schema.body_measurement).order_by(schema.body_measurement.c.id))
        )


def post(client: TestClient, **fields: object) -> httpx.Response:
    return client.post("/corps/mesures", json={"measured_on": TODAY, **fields}, headers=HTMX)


def test_every_page_renders(client: TestClient, migrated_engine: Engine) -> None:
    for path in (
        "/corps",
        "/corps/mesures",
        "/corps/mesures/nouvelle",
        "/corps/mesures/nouvelle?metrique=body.waist",
    ):
        assert_secure_page(client.get(path, headers=PAGE), 200)
    assert TEXT("body.empty_title") in client.get("/corps", headers=PAGE).text
    response = post(client, metric_key="body.weight", value="99,4")
    assert response.status_code == 204 and response.headers["HX-Redirect"] == "/corps?enregistree=body.weight"
    row_id = rows(migrated_engine)[0].id
    page = client.get("/corps?enregistree=body.weight", headers=PAGE)
    assert_secure_page(page, 200)
    assert TEXT("body.saved_notice", metric="Poids", value=f"99,4{NBSP}kg") in page.text
    assert 'value="99,4"' in page.text
    assert_secure_page(client.get("/corps/mesures", headers=PAGE), 200)
    assert_secure_page(client.get(f"/corps/mesures/{row_id}", headers=PAGE), 200)
    assert client.get("/corps?enregistree=performance.e1rm", headers=PAGE).status_code == 200


def test_quick_log_refusal_returns_the_quick_form(client: TestClient, migrated_engine: Engine) -> None:
    response = post(client, metric_key="body.weight", value="abc")
    assert response.status_code == 200 and 'id="corps-saisie"' in response.text
    assert 'id="corps-poids-erreur"' in response.text
    assert rows(migrated_engine) == []


def test_implausible_weight_is_refused_with_the_range(client: TestClient, migrated_engine: Engine) -> None:
    response = post(client, metric_key="body.weight", value="999999")
    assert response.status_code == 200 and 'id="corps-poids-erreur"' in response.text
    assert "entre 20 et 400\N{NO-BREAK SPACE}kg" in response.text
    assert rows(migrated_engine) == []


def test_full_form_refusal_and_redirect(client: TestClient, migrated_engine: Engine) -> None:
    refused = post(client, metric_key="body.body_fat", value="31", method="tape", retour="/corps/mesures")
    assert refused.status_code == 200 and 'id="mesure-methode-inconnue-erreur"' in refused.text
    assert '<details id="mesure-precisions" open>' in refused.text
    assert rows(migrated_engine) == []
    saved = post(client, metric_key="body.body_fat", value="31", retour="/corps/mesures")
    assert saved.status_code == 204 and saved.headers["HX-Redirect"] == "/corps/mesures"
    assert rows(migrated_engine)[0].method is None
    other = post(client, metric_key="body.waist", value="95", retour="//evil.example")
    assert other.headers["HX-Redirect"] == "/corps?enregistree=body.waist"


def test_unknown_metric_and_ids(client: TestClient) -> None:
    assert post(client, metric_key="performance.e1rm", value="1").status_code == 422
    assert post(client, value="1").status_code == 422
    for path in ("/corps/mesures/999", "/corps/mesures/999/suppression"):
        assert client.get(path, headers=PAGE).status_code == 404
    assert client.request("DELETE", "/corps/mesures/999", json={}, headers=HTMX).status_code == 404
    assert client.patch("/corps/mesures/999", json={"value": "1"}, headers=HTMX).status_code == 404
    assert client.get("/corps/mesures/nouvelle?metrique=performance.e1rm", headers=PAGE).status_code == 200
    assert (
        TEXT("measurement.choose_metric")
        in client.get("/corps/mesures/nouvelle?metrique=x", headers=PAGE).text
    )


def test_stepper(client: TestClient) -> None:
    down = client.get("/corps/saisie?metrique=body.weight&value=99,4&pas=down", headers=HTMX)
    assert 'value="99,3"' in down.text
    up = client.get("/corps/saisie?metrique=body.weight&value=99,4&pas=up", headers=HTMX)
    assert 'value="99,5"' in up.text and "autofocus" in up.text
    navigation = client.get(
        "/corps/saisie?metrique=body.weight&value=99&pas=up", headers=PAGE, follow_redirects=False
    )
    assert navigation.status_code == 303 and navigation.headers["location"] == "/corps"
    assert client.get("/corps/saisie?metrique=body.waist&pas=up", headers=HTMX).status_code == 404


def test_edit_delete_and_list(client: TestClient, migrated_engine: Engine) -> None:
    post(client, metric_key="body.weight", value="99,4", note="matin")
    row_id = rows(migrated_engine)[0].id
    saved = client.patch(
        f"/corps/mesures/{row_id}",
        json={"value": "98,8", "measured_on": TODAY, "method": "scale"},
        headers=HTMX,
    )
    assert TEXT("status.saved") in saved.text and rows(migrated_engine)[0].value == 98_800
    refused = client.patch(f"/corps/mesures/{row_id}", json={"value": "", "measured_on": TODAY}, headers=HTMX)
    assert 'id="mesure-valeur-erreur"' in refused.text
    listing = client.get("/corps/mesures?metrique=body.weight", headers=PAGE)
    assert f"/corps/mesures/{row_id}" in listing.text and "novembre 2026" in listing.text
    assert (
        TEXT("body.measurements.empty_filtered")
        in client.get("/corps/mesures?metrique=body.waist", headers=PAGE).text
    )
    confirm = client.get(f"/corps/mesures/{row_id}/suppression", headers=HTMX)
    assert TEXT("measurement.delete_confirm_title") in confirm.text
    assert (
        'id="mesure-supprimer"'
        in client.get(f"/corps/mesures/{row_id}/suppression?annuler=1", headers=HTMX).text
    )
    deleted = client.request("DELETE", f"/corps/mesures/{row_id}", json={}, headers=HTMX)
    assert deleted.status_code == 204 and deleted.headers["HX-Redirect"] == "/corps/mesures?supprimee=1"
    assert (
        TEXT("body.measurements.deleted_notice")
        in client.get("/corps/mesures?supprimee=1", headers=PAGE).text
    )
    assert rows(migrated_engine)[0].deleted_at is not None


def test_list_next_page_fragment(client: TestClient, migrated_engine: Engine) -> None:
    from datetime import UTC, date, datetime, timedelta

    from upkeep.services import body as service

    for index in range(52):
        day = (date.fromisoformat(TODAY) - timedelta(days=index)).isoformat()
        service.create(
            migrated_engine,
            1,
            "body.weight",
            service.MeasurementForm("90", day),
            TODAY,
            datetime(2026, 11, 3, tzinfo=UTC),
        )
    first = client.get("/corps/mesures", headers=PAGE)
    assert TEXT("body.measurements.more") in first.text
    before = rows(migrated_engine)[2].id
    fragment = client.get(f"/corps/mesures?avant={before}", headers=HTMX)
    assert "<html" not in fragment.text and 'id="annonce"' in fragment.text


def test_chart_json(client: TestClient, unpaired_client: TestClient) -> None:
    for offset, value in ((2, "100"), (1, "99,5"), (0, "99")):
        day = f"2026-11-{3 - offset:02d}"
        assert post(client, metric_key="body.weight", value=value, measured_on=day).status_code == 204
    data = client.get("/api/corps/graphique?metrique=body.weight")
    assert data.status_code == 200 and data.headers["cache-control"] == "no-store"
    body = data.json()
    assert body["labels"] == ["01/11", "02/11", "03/11"] and body["unit"] == "kg"
    assert [item["kind"] for item in body["series"]] == ["points", "line"]
    assert None not in body["series"][1]["values"]
    assert client.get("/api/corps/graphique?metrique=body.waist").status_code == 404
    assert client.get("/api/corps/graphique").status_code == 404
    assert client.get("/api/corps/graphique?metrique=body.body_fat").json()["series"] == []
    foreign = client.get(
        "/api/corps/graphique?metrique=body.weight", headers={"origin": "http://evil.example"}
    )
    assert foreign.status_code == 403


def test_quick_form_prefill_after_two_saves_the_same_day_is_the_last_reading(client: TestClient) -> None:
    for value in ("99,4", "99,6"):
        assert post(client, metric_key="body.weight", value=value).status_code == 204
    page = client.get("/corps?enregistree=body.weight", headers=PAGE).text
    assert 'id="corps-poids"' in page and 'value="99,6"' in page and 'value="99,4"' not in page
    assert TEXT("body.quick.last", value=f"99,6{NBSP}kg", date="03/11") in page
    assert TEXT("body.saved_notice", metric="Poids", value=f"99,5{NBSP}kg") in page  # the day's mean
    assert TEXT("body.quick.today_again") in page
