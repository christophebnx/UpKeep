"""N9 routes: `/plats` (create, edit, archive, restore, name collisions) and the day's set routes
(panel, count form, log, quick « save as set »), through the TestClient."""

from __future__ import annotations

from datetime import UTC, datetime

import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine

from upkeep.services import macro_sets
from upkeep.services.macro_sets import MacroSetForm
from upkeep.storage import schema

PAGE = {"accept": "text/html"}
HTMX = {"hx-request": "true"}
NOW = datetime(2026, 11, 3, 18, 4, 5, tzinfo=UTC)
DAY = "2026-11-03"
PIZZA = {"energy": "1100", "protein": "45", "carbohydrate": "120,5", "fat": "50"}


def _pizza(engine: Engine) -> int:
    return macro_sets.create(engine, 1, MacroSetForm("Pizza 4 fromages", PIZZA), NOW)


def test_the_set_pages_walkthrough(client: TestClient, migrated_engine: Engine) -> None:
    empty = client.get("/plats", headers=PAGE)
    assert empty.status_code == 200 and "Aucun plat enregistré." in empty.text
    assert client.get("/plats/nouveau", headers=PAGE).status_code == 200
    refused = client.post("/plats", json={"name": "", "energy": "0"}, headers=HTMX)
    assert refused.status_code == 200 and "plat-energie-erreur" in refused.text
    created = client.post("/plats", json={"name": "Kebab", **PIZZA}, headers=HTMX)
    assert created.status_code == 204
    path = created.headers["HX-Redirect"]
    page = client.get(path, headers=PAGE)
    assert page.status_code == 200 and "Kebab" in page.text and "1\N{NARROW NO-BREAK SPACE}100" in page.text
    saved = client.patch(path, json={"name": "Kebab XL", **PIZZA}, headers=HTMX)
    assert saved.status_code == 200 and "Kebab XL" in saved.text
    taken = client.post("/plats", json={"name": "kebab xl", **PIZZA}, headers=HTMX)
    assert "Vous avez déjà un plat de ce nom." in taken.text
    archived = client.post(f"{path}/archive", json={}, headers=HTMX)
    assert archived.status_code == 200 and "plat-restaurer" in archived.text
    assert "Kebab XL" not in client.get("/plats", headers=PAGE).text
    assert "Kebab XL" in client.get("/plats?archives=1", headers=PAGE).text
    assert "plat-archiver" in client.request("DELETE", f"{path}/archive", json={}, headers=HTMX).text
    assert client.get("/plats/999", headers=PAGE).status_code == 404


def _entries(engine: Engine) -> list[sa.Row]:
    with engine.connect() as connection:
        return list(connection.execute(sa.select(schema.quick_entry).order_by(schema.quick_entry.c.id)))


def test_a_set_is_offered_counted_and_logged(client: TestClient, migrated_engine: Engine) -> None:
    set_id = _pizza(migrated_engine)
    panel = client.get(f"/nutrition/{DAY}/recherche?repas=lunch&q=", headers=HTMX)
    assert panel.status_code == 200 and "Pizza 4 fromages" in panel.text and "Plats enregistrés" in panel.text
    form = client.get(f"/nutrition/{DAY}/plat?repas=lunch&plat={set_id}&count=1&pas=count:up", headers=HTMX)
    assert form.status_code == 200 and 'value="1,5"' in form.text and "Soit" in form.text
    assert not _entries(migrated_engine)
    assert (
        client.get(
            f"/nutrition/{DAY}/plat?repas=lunch&plat={set_id}", headers=PAGE, follow_redirects=False
        ).status_code
        == 303
    )
    one = client.post(
        f"/nutrition/{DAY}/plats", json={"meal": "lunch", "macro_set_id": set_id, "count": "1"}, headers=HTMX
    )
    assert one.status_code == 200 and "Plat ajouté : Pizza 4 fromages" in one.text
    two = client.post(
        f"/nutrition/{DAY}/plats",
        json={"meal": "lunch", "macro_set_id": str(set_id), "count": "2"},
        headers=HTMX,
    )
    assert "2 \N{MULTIPLICATION SIGN} Pizza 4 fromages" in two.text
    rows = _entries(migrated_engine)
    assert [(r.energy, r.macro_set_count) for r in rows] == [(1100, 100), (2200, 200)]
    refused = client.post(
        f"/nutrition/{DAY}/plats", json={"meal": "lunch", "macro_set_id": set_id, "count": "0"}, headers=HTMX
    )
    assert refused.status_code == 200 and "plat-lunch-nombre-erreur" in refused.text
    assert len(_entries(migrated_engine)) == 2


def test_an_archived_or_unknown_set_cannot_be_logged(client: TestClient, migrated_engine: Engine) -> None:
    set_id = _pizza(migrated_engine)
    macro_sets.set_archived(migrated_engine, 1, set_id, NOW)
    body = {"meal": "lunch", "macro_set_id": set_id, "count": "1"}
    stale = client.post(f"/nutrition/{DAY}/plats", json=body, headers=HTMX)
    assert stale.status_code == 200 and "Ce plat est archivé" in stale.text
    assert (
        client.post(f"/nutrition/{DAY}/plats", json={**body, "macro_set_id": 999}, headers=HTMX).status_code
        == 404
    )
    assert not _entries(migrated_engine)


def test_a_quick_entry_is_saved_as_a_set_in_one_step(client: TestClient, migrated_engine: Engine) -> None:
    body = {"meal": "lunch", "label": "Resto midi", "energy": "850", "save_set": "on"}
    assert client.post(f"/nutrition/{DAY}/rapides", json=body, headers=HTMX).status_code == 200
    rows = _entries(migrated_engine)
    assert len(rows) == 1 and rows[0].macro_set_id is not None and rows[0].macro_set_count == 100
    taken = client.post(f"/nutrition/{DAY}/rapides", json=body, headers=HTMX)
    assert "Vous avez déjà un plat de ce nom." in taken.text and len(_entries(migrated_engine)) == 1
    unnamed = client.post(f"/nutrition/{DAY}/rapides", json={**body, "label": ""}, headers=HTMX)
    assert "Donnez un libellé pour enregistrer le plat." in unnamed.text
    assert len(_entries(migrated_engine)) == 1


def _row(engine: Engine, set_id: int) -> sa.Row:
    with engine.connect() as connection:
        return connection.execute(sa.select(schema.macro_set).where(schema.macro_set.c.id == set_id)).one()


def test_create_stores_the_set_and_redirects(client: TestClient, migrated_engine: Engine) -> None:
    created = client.post("/plats", json={"name": "Pizza", **PIZZA}, headers=HTMX)
    set_id = int(created.headers["HX-Redirect"].rsplit("/", 1)[1])
    row = _row(migrated_engine, set_id)
    assert (row.name, row.energy, row.protein, row.carbohydrate, row.fat) == (
        "Pizza",
        1100,
        45_000,
        120_500,
        50_000,
    )
    listing = client.get("/plats", headers=PAGE).text
    assert "Pizza" in listing and "1\N{NARROW NO-BREAK SPACE}100" in listing


def test_edit_changes_values_and_refuses_collisions(client: TestClient, migrated_engine: Engine) -> None:
    first = _pizza(migrated_engine)
    other = macro_sets.create(migrated_engine, 1, MacroSetForm("Kebab", {"energy": "800"}), NOW)
    saved = client.patch(f"/plats/{first}", json={"name": "Pizza", **PIZZA, "protein": "50"}, headers=HTMX)
    assert saved.status_code == 200 and "Plat enregistré." in saved.text
    assert _row(migrated_engine, first).protein == 50_000
    clash = client.patch(f"/plats/{other}", json={"name": " PIZZA ", "energy": "800"}, headers=HTMX)
    assert clash.status_code == 200 and "Vous avez déjà un plat de ce nom." in clash.text
    assert _row(migrated_engine, other).name == "Kebab"
    bad = client.patch(f"/plats/{other}", json={"name": "", "energy": "0"}, headers=HTMX)
    assert bad.status_code == 200 and "plat-nom-erreur" in bad.text and "plat-energie-erreur" in bad.text
    assert client.patch("/plats/999", json={"name": "X", "energy": "1"}, headers=HTMX).status_code == 404


def test_an_archived_set_cannot_be_edited_and_the_page_says_so(
    client: TestClient, migrated_engine: Engine
) -> None:
    set_id = _pizza(migrated_engine)
    client.post(f"/plats/{set_id}/archive", json={}, headers=HTMX)
    page = client.get(f"/plats/{set_id}", headers=PAGE).text
    assert "Plat archivé : restaurez-le pour le modifier." in page and "plat-formulaire" not in page
    refused = client.patch(f"/plats/{set_id}", json={"name": "Z", "energy": "5"}, headers=HTMX)
    assert refused.status_code == 200 and "Ce plat est archivé" in refused.text
    assert _row(migrated_engine, set_id).name == "Pizza 4 fromages"


def test_archive_hides_it_from_the_panel_and_restore_brings_it_back(
    client: TestClient, migrated_engine: Engine
) -> None:
    set_id = _pizza(migrated_engine)
    panel = f"/nutrition/{DAY}/recherche?repas=lunch&q="
    assert "Pizza 4 fromages" in client.get(panel, headers=HTMX).text
    client.post(f"/plats/{set_id}/archive", json={}, headers=HTMX)
    assert "Pizza 4 fromages" not in client.get(panel, headers=HTMX).text
    assert "Pizza 4 fromages" in client.get("/plats?archives=1", headers=PAGE).text
    assert "Pizza 4 fromages" not in client.get("/plats", headers=PAGE).text
    client.request("DELETE", f"/plats/{set_id}/archive", json={}, headers=HTMX)
    assert "Pizza 4 fromages" in client.get(panel, headers=HTMX).text
    row = _row(migrated_engine, set_id)
    assert row.archived_at is None  # the row was never deleted


def test_restore_is_refused_while_a_live_set_has_the_name(
    client: TestClient, migrated_engine: Engine
) -> None:
    old = _pizza(migrated_engine)
    client.post(f"/plats/{old}/archive", json={}, headers=HTMX)
    created = client.post("/plats", json={"name": "Pizza 4 fromages", **PIZZA}, headers=HTMX)
    assert created.status_code == 204  # an archived name does not block
    refused = client.request("DELETE", f"/plats/{old}/archive", json={}, headers=HTMX)
    assert refused.status_code == 200 and "Vous avez déjà un plat de ce nom." in refused.text
    assert _row(migrated_engine, old).archived_at is not None


def test_archive_of_unknown_set_is_404_and_bad_ids_are_rejected(client: TestClient) -> None:
    assert client.post("/plats/999/archive", json={}, headers=HTMX).status_code == 404
    assert client.request("DELETE", "/plats/999/archive", json={}, headers=HTMX).status_code == 404
    assert client.get("/plats/abc", headers=PAGE).status_code in (404, 422)
    assert client.get("/plats/0", headers=PAGE).status_code == 404


def test_the_menu_links_the_page_and_the_form_refuses_non_json(client: TestClient) -> None:
    assert 'href="/plats"' in client.get("/nutrition", headers=PAGE).text
    form = client.post("/plats", data={"name": "X", "energy": "5"}, headers=HTMX)
    assert form.status_code in (400, 415, 422)


def test_set_rows_come_first_with_the_tag_and_no_match_needs_both_empty(
    client: TestClient, migrated_engine: Engine
) -> None:
    _pizza(migrated_engine)
    found = client.get(f"/nutrition/{DAY}/recherche?repas=lunch&q=pizz", headers=HTMX).text
    assert "Plats enregistrés" in found and ">Plat<" in found
    assert "Aucun résultat" not in found and "food_log.no_match" not in found
    nothing = client.get(f"/nutrition/{DAY}/recherche?repas=lunch&q=zzzz", headers=HTMX).text
    assert "Plats enregistrés" not in nothing and "Pizza 4 fromages" not in nothing


def test_the_chip_logs_one_in_a_single_post_and_counts_are_exact(
    client: TestClient, migrated_engine: Engine
) -> None:
    set_id = _pizza(migrated_engine)
    for count in ("1", "0,5", "2"):
        done = client.post(
            f"/nutrition/{DAY}/plats",
            json={"meal": "lunch", "macro_set_id": set_id, "count": count},
            headers=HTMX,
        )
        assert done.status_code == 200
    assert [(r.energy, r.protein, r.macro_set_count) for r in _entries(migrated_engine)] == [
        (1100, 45_000, 100),
        (550, 22_500, 50),
        (2200, 90_000, 200),
    ]


def test_set_routes_404_and_refusals(client: TestClient, migrated_engine: Engine) -> None:
    set_id = _pizza(migrated_engine)
    body = {"meal": "lunch", "macro_set_id": set_id, "count": "1"}
    assert client.post("/nutrition/zzz/plats", json=body, headers=HTMX).status_code == 404
    assert client.get(f"/nutrition/zzz/plat?repas=lunch&plat={set_id}", headers=HTMX).status_code == 404
    assert client.get(f"/nutrition/{DAY}/plat?repas=brunch&plat={set_id}", headers=HTMX).status_code == 404
    assert client.get(f"/nutrition/{DAY}/plat?repas=lunch&plat=999", headers=HTMX).status_code == 404
    assert client.post(
        f"/nutrition/{DAY}/plats", json={**body, "meal": "brunch"}, headers=HTMX
    ).status_code in (200, 404)
    future = client.post("/nutrition/2026-11-04/plats", json=body, headers=HTMX)
    assert future.status_code == 200 and not _entries(migrated_engine)
    big = client.post(f"/nutrition/{DAY}/plats", json={**body, "count": "5"}, headers=HTMX)
    assert big.status_code == 200 and "plat-lunch-nombre-erreur" in big.text
    for count in ("abc", "1,234", "60", ""):
        refused = client.post(f"/nutrition/{DAY}/plats", json={**body, "count": count}, headers=HTMX)
        assert refused.status_code == 200 and "plat-lunch-nombre-erreur" in refused.text
    assert not _entries(migrated_engine)


def test_the_count_form_get_writes_nothing_and_steps(client: TestClient, migrated_engine: Engine) -> None:
    set_id = _pizza(migrated_engine)
    base = f"/nutrition/{DAY}/plat?repas=lunch&plat={set_id}"
    down = client.get(base + "&count=1&pas=count:down", headers=HTMX)
    assert 'value="0,5"' in down.text and "Soit" in down.text
    assert not _entries(migrated_engine)


def test_editing_a_quick_entry_nutrient_clears_the_count_in_the_row(
    client: TestClient, migrated_engine: Engine
) -> None:
    set_id = _pizza(migrated_engine)
    client.post(
        f"/nutrition/{DAY}/plats", json={"meal": "lunch", "macro_set_id": set_id, "count": "2"}, headers=HTMX
    )
    (entry,) = _entries(migrated_engine)
    day = client.get(f"/nutrition/{DAY}", headers=PAGE).text
    assert "2 \N{MULTIPLICATION SIGN} Pizza 4 fromages" in day
    values = {"energy": "2200", "protein": "90", "carbohydrate": "241", "fat": "100"}
    keep = client.patch(
        f"/nutrition/rapides/{entry.id}",
        json={"meal": "dinner", "label": "Pizza 4 fromages", **values},
        headers=HTMX,
    )
    assert keep.status_code == 200
    assert _entries(migrated_engine)[0].macro_set_id == set_id
    client.patch(
        f"/nutrition/rapides/{entry.id}",
        json={"meal": "dinner", "label": "Pizza 4 fromages", **values, "fat": "90"},
        headers=HTMX,
    )
    row = _entries(migrated_engine)[0]
    assert (row.macro_set_id, row.macro_set_count, row.fat) == (None, None, 90_000)
    assert "2 \N{MULTIPLICATION SIGN} Pizza" not in client.get(f"/nutrition/{DAY}", headers=PAGE).text


def test_a_set_edit_never_changes_a_past_day(client: TestClient, migrated_engine: Engine) -> None:
    set_id = _pizza(migrated_engine)
    client.post(
        f"/nutrition/{DAY}/plats", json={"meal": "lunch", "macro_set_id": set_id, "count": "1"}, headers=HTMX
    )
    before = client.get(f"/nutrition/{DAY}", headers=PAGE).text
    client.patch(f"/plats/{set_id}", json={"name": "Zorglub", "energy": "10"}, headers=HTMX)
    client.post(f"/plats/{set_id}/archive", json={}, headers=HTMX)
    after = client.get(f"/nutrition/{DAY}", headers=PAGE).text
    assert "Pizza 4 fromages" in after and "Zorglub" not in after
    assert [r.energy for r in _entries(migrated_engine)] == [1100]
    assert before.count("1\N{NARROW NO-BREAK SPACE}100") == after.count("1\N{NARROW NO-BREAK SPACE}100")
