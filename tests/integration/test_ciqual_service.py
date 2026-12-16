"""`services/ciqual.import_release` on a migrated database (N2, D-132): the upsert by code, what it
never touches, the stored release date and the rollback."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest
import sqlalchemy as sa
from sqlalchemy.engine import Engine
from support.ciqual_files import FULL, release

from upkeep.domain.ciqual import CiqualError
from upkeep.services import ciqual, foods
from upkeep.services.foods import FoodForm
from upkeep.storage import foods as queries
from upkeep.storage import schema

USER = 1
NOW = datetime(2026, 12, 16, 9, 0, tzinfo=UTC)
FORM = FoodForm("Pain", "as_sold", None, {"energy": "265"})


def run(engine: Engine, folder: Path) -> ciqual.ImportReport:
    return ciqual.import_release(engine, USER, ciqual.read_release(folder), NOW)


def food_rows(engine: Engine) -> list[sa.Row]:
    with engine.connect() as connection:
        return list(connection.execute(sa.select(schema.food).order_by(schema.food.c.id)))


def by_code(engine: Engine, code: str) -> sa.Row:
    return next(row for row in food_rows(engine) if row.ciqual_code == code)


def setting(engine: Engine) -> str | None:
    with engine.connect() as connection:
        return connection.execute(
            sa.select(schema.app_setting.c.value).where(schema.app_setting.c.key == "ciqual.release_date")
        ).scalar()


def test_first_import_creates_and_stores_the_release_date(migrated_engine: Engine, tmp_path: Path) -> None:
    report = run(migrated_engine, release(tmp_path / "r"))
    assert report == ciqual.ImportReport(2, 2, 0, 0, 0)
    assert setting(migrated_engine) == "2025-11-03"
    row = by_code(migrated_engine, "1")
    assert (row.name, row.source, row.energy, row.protein) == ("Pain", "ciqual", 2, 1500)


def test_an_undated_release_keeps_the_stored_date(migrated_engine: Engine, tmp_path: Path) -> None:
    run(migrated_engine, release(tmp_path / "a"))
    run(migrated_engine, release(tmp_path / "b", stamp="latest"))
    assert setting(migrated_engine) == "2025-11-03"


def test_a_newer_release_updates_name_and_values_only(migrated_engine: Engine, tmp_path: Path) -> None:
    run(migrated_engine, release(tmp_path / "a"))
    before = by_code(migrated_engine, "1")
    changed = {"1": ("Pain complet", {**FULL, "328": "300"}), "2": ("Riz", FULL), "3": ("Lait", FULL)}
    report = run(migrated_engine, release(tmp_path / "b", changed, "2026_06_01"))
    assert (report.created, report.updated, report.unchanged, report.absent) == (1, 1, 1, 0)
    after = by_code(migrated_engine, "1")
    assert (after.name, after.energy) == ("Pain complet", 300)
    assert (after.id, after.source, after.state, after.confidence, after.created_at) == (
        before.id,
        "ciqual",
        None,
        None,
        before.created_at,
    )
    assert setting(migrated_engine) == "2026-06-01"


def test_absent_foods_are_kept_and_counted(migrated_engine: Engine, tmp_path: Path) -> None:
    run(migrated_engine, release(tmp_path / "a"))
    before = food_rows(migrated_engine)
    report = run(migrated_engine, release(tmp_path / "b", {"1": ("Pain", FULL)}, "2026_06_01"))
    assert (report.created, report.updated, report.unchanged, report.absent) == (0, 0, 1, 1)
    assert food_rows(migrated_engine) == before


def test_personal_foods_and_copies_are_never_touched(migrated_engine: Engine, tmp_path: Path) -> None:
    folder = release(tmp_path / "a")
    run(migrated_engine, folder)
    original = by_code(migrated_engine, "1").id
    personal = foods.create(migrated_engine, USER, FORM, NOW)  # same name as the CIQUAL food
    copy = foods.create_copy(
        migrated_engine, USER, original, FoodForm("Mon pain", "cooked", None, {"energy": "9"}), NOW
    )
    mine = [r for r in food_rows(migrated_engine) if r.id in (personal, copy)]
    changed = {"1": ("Pain", {**FULL, "328": "300"}), "2": ("Riz", FULL)}
    run(migrated_engine, release(tmp_path / "b", changed, "2026_06_01"))
    assert [r for r in food_rows(migrated_engine) if r.id in (personal, copy)] == mine


def test_an_archived_food_is_updated_and_stays_archived(migrated_engine: Engine, tmp_path: Path) -> None:
    run(migrated_engine, release(tmp_path / "a"))
    archived = by_code(migrated_engine, "1").id
    foods.set_archived(migrated_engine, USER, archived, NOW)
    stamp = next(r for r in food_rows(migrated_engine) if r.id == archived).archived_at
    run(migrated_engine, release(tmp_path / "b", {"1": ("Pain", {**FULL, "328": "300"}), "2": ("Riz", FULL)}))
    after = by_code(migrated_engine, "1")
    assert (after.energy, after.archived_at) == (300, stamp) and stamp is not None


def test_aliases_and_portions_are_kept(migrated_engine: Engine, tmp_path: Path) -> None:
    run(migrated_engine, release(tmp_path / "a"))
    food_id = by_code(migrated_engine, "1").id
    foods.add_alias(migrated_engine, USER, food_id, "tartine")
    foods.add_portion(migrated_engine, USER, food_id, "une tranche", "30")
    run(migrated_engine, release(tmp_path / "b", {"1": ("Pain blanc", FULL), "2": ("Riz", FULL)}))
    detail = foods.get_detail(migrated_engine, USER, food_id)
    assert [a.alias for a in detail.aliases] == ["tartine"]
    assert [(p.label, p.grams) for p in detail.portions] == [("une tranche", 30)]
    assert detail.food.name == "Pain blanc"


def test_a_value_turned_unknown_replaces_the_old_one(migrated_engine: Engine, tmp_path: Path) -> None:
    run(migrated_engine, release(tmp_path / "a"))
    run(
        migrated_engine,
        release(tmp_path / "b", {"1": ("Pain", {**FULL, "25000": "traces"}), "2": ("Riz", FULL)}),
    )
    assert by_code(migrated_engine, "1").protein is None


def test_a_failure_in_the_middle_of_the_write_rolls_back_everything(
    migrated_engine: Engine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run(migrated_engine, release(tmp_path / "a"))
    before = food_rows(migrated_engine)

    def boom(*_: object) -> None:
        raise RuntimeError("disk full")

    monkeypatch.setattr(queries, "update_ciqual", boom)
    newer = {"1": ("Pain complet", FULL), "2": ("Riz", FULL), "3": ("Lait", FULL)}
    with pytest.raises(RuntimeError, match="disk full"):
        run(migrated_engine, release(tmp_path / "b", newer, "2026_06_01"))
    assert food_rows(migrated_engine) == before
    assert setting(migrated_engine) == "2025-11-03"


def test_a_bad_file_fails_before_any_write(migrated_engine: Engine, tmp_path: Path) -> None:
    with pytest.raises(CiqualError, match="unreadable value"):
        run(migrated_engine, release(tmp_path / "a", {"1": ("Pain", {**FULL, "328": "beaucoup"})}))
    assert food_rows(migrated_engine) == [] and setting(migrated_engine) is None
