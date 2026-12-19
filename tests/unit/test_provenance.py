"""Provenance value, draft, columns, row mapping and display (D-100)."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
import sqlalchemy as sa

from upkeep.domain import vocabulary
from upkeep.domain.catalog import Problem
from upkeep.domain.provenance import UNKNOWN, Provenance, provenance_draft
from upkeep.storage import provenance as mapping
from upkeep.storage.schema import provenance_columns
from upkeep.web.app import CATALOG
from upkeep.web.display import Display
from upkeep.web.locale import load_catalog

NBSP = "\u00a0"
SOURCES = ("manual", "device")
METHODS = ("scale", "tape")
CONFIDENCES = vocabulary.PROVENANCE_CONFIDENCES


def draft(source: str | None, method: str | None, confidence: str | None) -> tuple[Provenance, list[Problem]]:
    problems: list[Problem] = []
    value = provenance_draft(
        problems, source, method, confidence, sources=SOURCES, methods=METHODS, confidences=CONFIDENCES
    )
    return value, problems


def test_empty_draft_is_unknown() -> None:
    assert draft(None, "", "  ") == (UNKNOWN, [])
    assert UNKNOWN.is_unknown


def test_each_part_alone() -> None:
    assert draft("manual", None, None)[0] == Provenance("manual", None, None)
    assert draft(None, "tape", None)[0] == Provenance(None, "tape", None)
    assert draft(None, None, "high")[0] == Provenance(None, None, "high")
    assert not draft("manual", None, None)[0].is_unknown


def test_key_outside_the_subset_is_refused_on_its_field() -> None:
    value, problems = draft("ciqual", "dexa", "certain")
    assert value == UNKNOWN
    assert [(p.field, p.code) for p in problems] == [
        ("source", "invalid_choice"),
        ("method", "invalid_choice"),
        ("confidence", "invalid_choice"),
    ]


Scratch = Callable[..., tuple[sa.Engine, sa.Table]]


@pytest.fixture
def scratch(tmp_path: Path) -> Iterator[Scratch]:
    """A table of the requested provenance columns in a scratch database, disposed after the test."""
    engines: list[sa.Engine] = []

    def make(**subsets: tuple[str, ...]) -> tuple[sa.Engine, sa.Table]:
        metadata = sa.MetaData(
            naming_convention={"ck": "ck_%(table_name)s_%(constraint_name)s", "pk": "pk_%(table_name)s"}
        )
        table = sa.Table(
            "fact", metadata, sa.Column("id", sa.Integer, primary_key=True), *provenance_columns(**subsets)
        )
        engine = sa.create_engine(f"sqlite:///{tmp_path / 'scratch.db'}")
        engines.append(engine)
        metadata.create_all(engine)
        return engine, table

    yield make
    for engine in engines:
        engine.dispose()


def test_columns_are_only_the_requested_parts(scratch: Scratch) -> None:
    _, table = scratch(sources=SOURCES, confidences=CONFIDENCES)
    assert [column.name for column in table.c] == ["id", "source", "confidence"]
    assert {c.name for c in table.constraints if isinstance(c, sa.CheckConstraint)} == {
        "ck_fact_source",
        "ck_fact_confidence",
    }


def test_database_accepts_null_and_refuses_other_keys(scratch: Scratch) -> None:
    engine, table = scratch(sources=SOURCES, methods=METHODS)
    with engine.begin() as connection:
        connection.execute(sa.insert(table).values(source=None, method=None))
        connection.execute(sa.insert(table).values(source="manual", method="tape"))
    for values in ({"source": "ciqual"}, {"method": "dexa"}):
        with pytest.raises(sa.exc.IntegrityError), engine.begin() as connection:
            connection.execute(sa.insert(table).values(**values))


def test_row_mapping_round_trip(scratch: Scratch) -> None:
    engine, table = scratch(sources=SOURCES, confidences=CONFIDENCES)
    given = Provenance("device", None, "low")
    assert mapping.values(given, table) == {"source": "device", "confidence": "low"}
    with engine.begin() as connection:
        connection.execute(sa.insert(table).values(**mapping.values(given, table)))
        row = connection.execute(sa.select(table)).one()
    assert mapping.of(row) == given
    assert mapping.of({"id": 1}) == UNKNOWN


def test_display_text() -> None:
    show = Display(load_catalog(CATALOG))
    assert show.provenance(UNKNOWN) == "origine inconnue"
    assert (
        show.provenance(Provenance("manual", "tape", "high"))
        == "Saisi à la main · Mètre ruban · Confiance élevée"
    )
    assert show.provenance(Provenance(None, "dexa", None)) == "DEXA"
    assert show.metric_value("body.weight", 85000) == f"85{NBSP}kg"
    assert show.metric_value("body.body_fat", 205).startswith("20,5")
    assert show.metric_value("performance.best_pace", 360).startswith("6:00")
    assert "95,5" in show.metric_value("body.waist", 955)


def test_every_provenance_key_has_a_label() -> None:
    catalog = load_catalog(CATALOG)
    for part, keys in (
        ("source", vocabulary.PROVENANCE_SOURCES),
        ("method", vocabulary.PROVENANCE_METHODS),
        ("confidence", vocabulary.PROVENANCE_CONFIDENCES),
    ):
        for key in keys:
            assert f"provenance.{part}.{key}" in catalog
