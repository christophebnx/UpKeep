"""N6 (D-316): portion counts in the JSON and CSV exports, the unchanged format version, and an
export written before the columns existed (2.2.0, revision 0011) that still reads and loads."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy.engine import Engine
from support.export_loader import load, read_csv_zip
from support.populated import NOW, populate

from upkeep.domain import export as rules
from upkeep.services import export
from upkeep.storage import db, migrate
from upkeep.storage import export as contents

VERSION = "2.3.0"


@pytest.fixture
def populated(migrated_engine: Engine) -> Engine:
    populate(migrated_engine)
    return migrated_engine


def _tables(engine: Engine, kind: str) -> tuple[dict[str, Any], dict[str, list[dict[str, Any]]]]:
    data = export.export(engine, kind, NOW, VERSION).data
    if kind == "json":
        meta, tables = rules.read_json(data)
        return {"format_version": meta.format_version, "schema_revision": meta.schema_revision}, tables
    return read_csv_zip(data)


@pytest.mark.parametrize("kind", ["json", "csv"])
def test_counts_are_exported(populated: Engine, kind: str) -> None:
    header, tables = _tables(populated, kind)
    assert header["format_version"] == 2 and header["schema_revision"] == "0012"
    entries = tables["food_entry"]
    counts = sorted(row["portion_count"] for row in entries if row["portion_count"] is not None)
    assert counts == [100, 150]  # the chip entry and « 1,5 x un bol »
    counted = next(row for row in entries if row["portion_count"] == 150)
    assert counted["grams"] == 300 and counted["portion_id"] is not None
    assert any(row["portion_count"] is None and row["portion_id"] is None for row in entries)
    items = [row for row in tables["recipe_item"] if row["portion_count"] is not None]
    assert [(row["grams"], row["portion_count"]) for row in items] == [(100, 200)]
    assert items[0]["portion_id"] is not None
    assert all(row["portion_id"] is None for row in tables["recipe_item"] if row["portion_count"] is None)


def test_the_csv_files_have_the_trailing_columns_and_empty_cells_for_null(populated: Engine) -> None:
    import io
    import zipfile

    archive = zipfile.ZipFile(io.BytesIO(export.export(populated, "csv", NOW, VERSION).data))
    entry_lines = archive.read("food_entry.csv").decode("utf-8-sig").splitlines()
    assert entry_lines[0].split(rules.CSV_DELIMITER)[-1] == "portion_count"
    assert any(line.split(rules.CSV_DELIMITER)[-1] == "150" for line in entry_lines[1:])
    assert any(line.endswith(rules.CSV_DELIMITER) for line in entry_lines[1:])  # NULL: an empty last cell
    item_header = (
        archive.read("recipe_item.csv").decode("utf-8-sig").splitlines()[0].split(rules.CSV_DELIMITER)
    )
    assert item_header[-2:] == ["portion_id", "portion_count"]


def test_counts_survive_the_json_round_trip(populated: Engine, tmp_path: Path) -> None:
    tables = rules.read_json(export.export(populated, "json", NOW, VERSION).data)[1]
    fresh = db.create_engine(tmp_path / "fresh.sqlite")
    try:
        migrate.upgrade_to_head(fresh)
        with fresh.begin() as connection:
            load(connection, tables)
        with fresh.begin() as connection:
            again = contents.dump(connection)
        assert [r["portion_count"] for r in again["food_entry"]] == [
            r["portion_count"] for r in tables["food_entry"]
        ]
        assert again["recipe_item"] == tables["recipe_item"]
    finally:
        fresh.dispose()


def test_an_export_without_the_new_columns_still_reads_and_loads(populated: Engine, tmp_path: Path) -> None:
    """A 2.2.0 export (revision 0011, no `portion_count`, no `portion_id` on items): format version 2."""
    document = json.loads(export.export(populated, "json", NOW, VERSION).data)
    document["schema_revision"] = "0011"
    for row in document["tables"]["food_entry"]:
        del row["portion_count"]
    for row in document["tables"]["recipe_item"]:
        del row["portion_id"], row["portion_count"]
    old = json.dumps(document).encode()
    meta, tables = rules.read_json(old)
    assert meta.format_version == 2 and meta.schema_revision == "0011"
    assert "portion_count" not in tables["food_entry"][0]
    # V1 ships no importer: a loader of an old file applies the migration's backfill (count 100)
    for row in tables["food_entry"]:
        row["portion_count"] = 100 if row["portion_id"] is not None else None
    fresh = db.create_engine(tmp_path / "old.sqlite")
    try:
        migrate.upgrade_to_head(fresh)
        with fresh.begin() as connection:
            load(connection, tables)
            rows = contents.dump(connection)
        assert len(rows["food_entry"]) == len(tables["food_entry"])
        assert all(row["portion_count"] in (None, 100) for row in rows["food_entry"])
    finally:
        fresh.dispose()
