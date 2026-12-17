"""CIQUAL import (N2, D-130 to D-133): read and check a release without touching the database,
then upsert it in one transaction."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from sqlalchemy.engine import Engine

from upkeep.domain import ciqual as rules
from upkeep.domain.timestamps import to_text
from upkeep.storage import app_settings
from upkeep.storage import ciqual as files
from upkeep.storage import foods as queries


@dataclass(frozen=True)
class CiqualRelease:
    """A release read and checked: its folder, its date (None when unknown) and its foods."""

    folder: Path
    release_date: str | None
    foods: tuple[rules.CiqualFood, ...]


@dataclass(frozen=True)
class ImportReport:
    """What an import did."""

    read: int
    created: int
    updated: int
    unchanged: int
    absent: int


def read_release(path: Path) -> CiqualRelease:
    """Read and check the release at `path` (folder or one of its files); no database access, so a
    bad file fails before any snapshot or write."""
    located = files.locate(path)
    alims = files.read_alims(located.alim)
    values = files.read_values(located.compo, frozenset(rules.CONSTITUENTS.values()))
    found = rules.foods_of(alims, values)
    return CiqualRelease(located.alim.parent, rules.release_date(located.alim.name), tuple(found))


def import_release(engine: Engine, user_id: int, release: CiqualRelease, now: datetime) -> ImportReport:
    """Upsert the release by CIQUAL code in one transaction (D-132); a failure rolls back all."""
    with engine.begin() as connection:
        plan = rules.plan(release.foods, queries.ciqual_foods(connection, user_id))
        queries.insert_ciqual(connection, user_id, plan.create, to_text(now))
        queries.update_ciqual(connection, plan.update)
        if release.release_date is not None:
            app_settings.put(connection, user_id, rules.RELEASE_SETTING, release.release_date)
    return ImportReport(len(release.foods), len(plan.create), len(plan.update), plan.unchanged, plan.absent)
