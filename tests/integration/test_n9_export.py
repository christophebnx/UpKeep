"""N9 (D-355): the `macro_set` table and the two `quick_entry` link columns in the JSON and CSV
exports, the unchanged format version, the JSON round trip, and a 2.3.0 export (revision 0012)
that still reads."""

from __future__ import annotations

import io
import json
import zipfile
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

VERSION = "2.4.0"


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
def test_sets_and_links_are_exported(populated: Engine, kind: str) -> None:
    header, tables = _tables(populated, kind)
    assert header["format_version"] == 2 and header["schema_revision"] == "0013"
    sets = {row["name"]: row for row in tables["macro_set"]}
    assert set(sets) == {"Pizza 4 fromages", "Ancien plat"}  # the archived one included
    assert sets["Ancien plat"]["archived_at"] is not None and sets["Pizza 4 fromages"]["archived_at"] is None
    assert sets["Pizza 4 fromages"]["energy"] == 1100
    assert all(
        sets["Pizza 4 fromages"][key] is not None
        for key in ("protein", "carbohydrate", "sugars", "fat", "saturated_fat", "fibre", "salt")
    )
    assert sets["Ancien plat"]["protein"] is None
    linked = [row for row in tables["quick_entry"] if row["macro_set_id"] is not None]
    assert [(r["macro_set_id"], r["macro_set_count"]) for r in linked] == [
        (sets["Pizza 4 fromages"]["id"], 150)
    ]
    assert any(
        row["macro_set_id"] is None and row["macro_set_count"] is None for row in tables["quick_entry"]
    )


def test_the_csv_has_the_new_file_and_trailing_columns(populated: Engine) -> None:
    archive = zipfile.ZipFile(io.BytesIO(export.export(populated, "csv", NOW, VERSION).data))
    assert "macro_set.csv" in archive.namelist()
    lines = archive.read("quick_entry.csv").decode("utf-8-sig").splitlines()
    delimiter = rules.CSV_DELIMITER
    assert lines[0].split(delimiter)[-2:] == ["macro_set_id", "macro_set_count"]
    assert any(line.split(delimiter)[-1] == "150" for line in lines[1:])
    assert any(
        line.endswith(delimiter + delimiter) or line.endswith(delimiter) for line in lines[1:]
    )  # NULL cells empty
    header = archive.read("macro_set.csv").decode("utf-8-sig").splitlines()[0].split(delimiter)
    assert header[:3] == ["id", "user_id", "name"] and "archived_at" in header


def test_the_json_round_trip_keeps_sets_and_links(populated: Engine, tmp_path: Path) -> None:
    tables = rules.read_json(export.export(populated, "json", NOW, VERSION).data)[1]
    fresh = db.create_engine(tmp_path / "fresh.sqlite")
    try:
        migrate.upgrade_to_head(fresh)
        with fresh.begin() as connection:
            load(connection, tables)
        with fresh.begin() as connection:
            again = contents.dump(connection)
        assert again["macro_set"] == tables["macro_set"]
        assert again["quick_entry"] == tables["quick_entry"]
    finally:
        fresh.dispose()


def test_a_2_3_0_export_without_sets_still_reads_and_loads(populated: Engine, tmp_path: Path) -> None:
    document = json.loads(export.export(populated, "json", NOW, VERSION).data)
    document["schema_revision"] = "0012"
    del document["tables"]["macro_set"]
    for row in document["tables"]["quick_entry"]:
        del row["macro_set_id"], row["macro_set_count"]
    meta, tables = rules.read_json(json.dumps(document).encode())
    assert meta.format_version == 2 and meta.schema_revision == "0012"
    assert "macro_set" not in tables and "macro_set_id" not in tables["quick_entry"][0]
    fresh = db.create_engine(tmp_path / "old.sqlite")
    try:
        migrate.upgrade_to_head(fresh)
        with fresh.begin() as connection:
            load(connection, tables)
            rows = contents.dump(connection)
        assert len(rows["quick_entry"]) == len(tables["quick_entry"]) and rows["macro_set"] == []
    finally:
        fresh.dispose()
