"""N2 done-when: the synthetic CIQUAL release imported twice through the CLI, a personal copy
(docs/architecture/2026-12-16-n2-ciqual-import.md)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine

from upkeep import cli
from upkeep.domain import metrics
from upkeep.storage import schema

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
HTMX = {"hx-request": "true"}
PAGE = {"accept": "text/html"}


def run(settings_file: Path, folder: str) -> int:
    return cli.main(["food", "import-ciqual", str(FIXTURES / folder), "--config", str(settings_file)])


def expected(folder: str) -> dict[str, object]:
    return json.loads((FIXTURES / folder / "expected.json").read_text(encoding="utf-8"))


def rows(engine: Engine) -> list[tuple[object, ...]]:
    with engine.connect() as connection:
        found = connection.execute(sa.select(schema.food).order_by(schema.food.c.ciqual_code))
        return [tuple(v for k, v in row._mapping.items() if k != "id") for row in found]


def test_import_twice_is_idempotent(
    settings_file: Path, migrated_engine: Engine, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run(settings_file, "ciqual-release") == 0
    out = capsys.readouterr().out
    assert out.startswith("backup ") and "9 foods read; 9 created, 0 updated, 0 unchanged" in out
    first = rows(migrated_engine)
    assert run(settings_file, "ciqual-release") == 0
    assert "0 created, 0 updated, 9 unchanged" in capsys.readouterr().out
    assert rows(migrated_engine) == first
    wanted = expected("ciqual-release")["foods"]
    with migrated_engine.connect() as connection:
        found = {r.ciqual_code: r for r in connection.execute(sa.select(schema.food))}
    assert set(found) == set(wanted)
    for code, row in found.items():
        assert (row.source, row.state, row.confidence) == ("ciqual", None, None)
        assert row.name == wanted[code]["name"]
        assert {key: getattr(row, key) for key in metrics.NUTRIENTS} == wanted[code]["nutrients"]


def test_next_release_updates_adds_and_keeps(
    settings_file: Path, migrated_engine: Engine, capsys: pytest.CaptureFixture[str]
) -> None:
    run(settings_file, "ciqual-release")
    capsys.readouterr()
    assert run(settings_file, "ciqual-release-next") == 0
    report = expected("ciqual-release-next")["report"]
    assert (
        f"{report['read']} foods read; {report['created']} created, {report['updated']} updated, "
        f"{report['unchanged']} unchanged; {report['absent']} kept absent" in capsys.readouterr().out
    )
    with migrated_engine.connect() as connection:
        assert connection.execute(sa.select(sa.func.count()).select_from(schema.food)).scalar() == 10
        stored = connection.execute(
            sa.select(schema.app_setting.c.value).where(schema.app_setting.c.key == "ciqual.release_date")
        ).scalar()
    assert stored == "2026-06-01"


def test_a_refused_path_writes_nothing(
    settings_file: Path, migrated_engine: Engine, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(["food", "import-ciqual", str(tmp_path / "x.7z"), "--config", str(settings_file)]) == 1
    assert "extract the 7z archive" in capsys.readouterr().err
    assert rows(migrated_engine) == []


def test_the_copy_leaves_the_original_unchanged(
    settings_file: Path, migrated_engine: Engine, client: TestClient
) -> None:
    run(settings_file, "ciqual-release")
    with migrated_engine.connect() as connection:
        original = connection.execute(sa.select(schema.food).where(schema.food.c.ciqual_code == "1000")).one()
    page = client.get(f"/aliments/{original.id}", headers=PAGE).text
    assert f"/aliments/{original.id}/copie" in page, page
    assert "Etalab 2.0" in page and "03/11/2025" in page
    client.post(f"/aliments/{original.id}/portions", json={"label": "un bol", "grams": "200"}, headers=HTMX)
    form = client.get(f"/aliments/{original.id}/copie", headers=PAGE)
    assert form.status_code == 200 and 'value="8,9"' in form.text
    body = {"name": "Lentilles maison", "state": "cooked", "confidence": "", "energy": "116", "protein": "9"}
    refused = client.post(f"/aliments/{original.id}/copie", json={**body, "energy": ""}, headers=HTMX)
    assert refused.status_code == 200 and "hx-redirect" not in refused.headers
    done = client.post(f"/aliments/{original.id}/copie", json=body, headers=HTMX)
    assert done.status_code == 204
    copy_id = int(done.headers["hx-redirect"].rsplit("/", 1)[1])
    with migrated_engine.connect() as connection:
        copy = connection.execute(sa.select(schema.food).where(schema.food.c.id == copy_id)).one()
        after = connection.execute(sa.select(schema.food).where(schema.food.c.id == original.id)).one()
        portions = (
            connection.execute(
                sa.select(schema.food_portion.c.label).where(schema.food_portion.c.food_id == copy_id)
            )
            .scalars()
            .all()
        )
    assert (copy.source, copy.copied_from_id, copy.ciqual_code, copy.protein) == (
        "manual",
        original.id,
        None,
        9000,
    )
    assert list(after) == list(original) and portions == ["un bol"]
    assert "Lentilles synthétiques, cuites" in client.get(f"/aliments/{copy_id}", headers=PAGE).text
    run(settings_file, "ciqual-release-next")
    with migrated_engine.connect() as connection:
        assert (
            connection.execute(sa.select(schema.food.c.protein).where(schema.food.c.id == copy_id)).scalar()
            == 9000
        )
    for other in (copy_id, 99999):
        assert client.get(f"/aliments/{other}/copie", headers=PAGE).status_code == 404
