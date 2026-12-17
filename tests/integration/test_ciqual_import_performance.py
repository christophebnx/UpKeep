"""CIQUAL import at the real size (N2, D-136): a generated release of 3 500 foods with 74
constituents each (the real layout: BOM, CRLF, padded values, decimal comma, `-`, `traces`, `< x`),
read and imported on an empty database in under 60 s, then imported again (all unchanged). The
files are written in `tmp_path` at test time and never committed. To time it alone:
`uv run pytest -q tests/integration/test_ciqual_import_performance.py`."""

from __future__ import annotations

import time
from datetime import UTC, datetime
from pathlib import Path

import pytest
import sqlalchemy as sa
from sqlalchemy.engine import Engine

from upkeep.domain.ciqual import CONSTITUENTS
from upkeep.services import ciqual
from upkeep.storage import schema

pytestmark = pytest.mark.timing

USER = 1
NOW = datetime(2026, 12, 16, 9, 0, tzinfo=UTC)
FOODS = 3500
CONSTITUENT_COUNT = 74
LIMIT_S = 60.0
MAPPED = tuple(CONSTITUENTS.values())
OTHERS = tuple(str(100 + index) for index in range(CONSTITUENT_COUNT - len(MAPPED)))
BOM = "﻿"


def _value(food: int, position: int) -> str:
    """A padded published text: mostly a decimal comma number, some `-`, `traces`, `< x`."""
    kind = (food + position) % 23
    if kind == 0:
        return " - "
    if kind == 1:
        return " traces "
    if kind == 2:
        return " &lt; 0,5 "
    return f" {(food * 7 + position * 3) % 90},{(food + position) % 1000:03d}{food % 10} "


def _write(folder: Path) -> None:
    alims = [f'{BOM}<?xml version="1.0" encoding="utf-8" ?>', "<TABLE>"]
    compo = [f'{BOM}<?xml version="1.0" encoding="utf-8" ?>', "<TABLE>"]
    for food in range(1, FOODS + 1):
        alims.append(
            f"   <ALIM>\n      <alim_code> {food + 1000} </alim_code>\n"
            f"      <alim_nom_fr> Aliment généré {food}, cuit </alim_nom_fr>\n   </ALIM>"
        )
        for position, constituent in enumerate(MAPPED + OTHERS):
            compo.append(
                f"   <COMPO>\n      <alim_code> {food + 1000} </alim_code>\n"
                f"      <const_code> {constituent} </const_code>\n"
                f"      <teneur> {_value(food, position)} </teneur>\n"
                '      <min missing=" " />\n      <max missing=" " />\n'
                "      <code_confiance> B </code_confiance>\n      <source_code> 1 </source_code>\n"
                "   </COMPO>"
            )
    alims.append("</TABLE>")
    compo.append("</TABLE>")
    (folder / "alim_2025_11_03.xml").write_bytes("\r\n".join(alims).encode())
    (folder / "compo_2025_11_03.xml").write_bytes("\r\n".join(compo).encode())


def _import(engine: Engine, folder: Path) -> tuple[ciqual.ImportReport, float]:
    started = time.perf_counter()
    release = ciqual.read_release(folder)
    report = ciqual.import_release(engine, USER, release, NOW)
    return report, time.perf_counter() - started


@pytest.mark.real_fsync(reason="the target is measured with the production synchronous mode")
def test_full_size_release_imports_in_under_60_seconds(migrated_engine: Engine, tmp_path: Path) -> None:
    folder = tmp_path / "release"
    folder.mkdir()
    _write(folder)
    first, first_s = _import(migrated_engine, folder)
    second, second_s = _import(migrated_engine, folder)
    print(f"\nCIQUAL import of {FOODS} foods: first {first_s:.2f} s, second {second_s:.2f} s")
    assert (first.read, first.created, first.updated, first.unchanged) == (FOODS, FOODS, 0, 0)
    assert (second.created, second.updated, second.unchanged, second.absent) == (0, 0, FOODS, 0)
    assert first_s < LIMIT_S and second_s < LIMIT_S
    with migrated_engine.connect() as connection:
        stored = connection.execute(sa.select(sa.func.count()).select_from(schema.food)).scalar()
        unknown = connection.execute(
            sa.select(sa.func.count()).select_from(schema.food).where(schema.food.c.energy.is_(None))
        ).scalar()
    assert stored == FOODS and 0 < (unknown or 0) < FOODS
