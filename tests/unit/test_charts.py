"""The shared chart JSON builder (B1, D-113)."""

from __future__ import annotations

from upkeep.domain.indicators import POINTS, Point, Series
from upkeep.web import charts
from upkeep.web.app import CATALOG
from upkeep.web.display import Display
from upkeep.web.locale import Catalog, load_catalog


def _show() -> tuple[Display, Catalog]:
    catalog = load_catalog(CATALOG)
    return Display(catalog), catalog


def test_empty_series_gives_the_empty_shape() -> None:
    show, catalog = _show()
    data = charts.chart_json(show, catalog, (), axis_key="", unit_key=None, label_of=lambda item: item.key)
    assert data["series"] == [] and data["labels"] == [] and data["scale"] == ""


def test_body_series_pair() -> None:
    show, catalog = _show()
    readings = Series(
        "body.weight.reading", "weight", (Point("2026-12-01", 99_400), Point("2026-12-03", 99_000)), POINTS
    )
    line = Series("body.weight.trend", "weight", (Point("2026-12-01", 99_400), Point("2026-12-03", 99_360)))
    data = charts.chart_json(
        show,
        catalog,
        (readings, line),
        axis_key="progress.axis.weight",
        unit_key="unit.kg",
        label_of=lambda s: s.key,
    )
    assert data["labels"] == ["01/12", "03/12"]
    assert data["scale"] == "decimal"
    assert [item["kind"] for item in data["series"]] == ["points", "line"]
    assert data["series"][0]["values"] == [99.4, 99.0]
    assert data["series"][1]["texts"] == ["99,4", "99,36"]


def test_percent_and_length_axes_are_decimal() -> None:
    show, catalog = _show()
    fat = Series("f", "percent", (Point("2026-12-01", 310),), POINTS)
    data = charts.chart_json(
        show, catalog, (fat,), axis_key="progress.axis.weight", unit_key=None, label_of=lambda s: s.key
    )
    assert data["scale"] == "decimal" and data["series"][0]["values"] == [31.0]


def test_chart_json_carries_the_separators_in_both_shapes() -> None:
    show, catalog = _show()
    empty = charts.chart_json(show, catalog, (), axis_key="", unit_key=None, label_of=lambda item: item.key)
    assert (empty["group"], empty["decimal"]) == ("\u202f", ",")
    series = Series("k", "weight", (Point("2026-12-01", 1_234_500), Point("2026-12-03", 1_000_000)))
    full = charts.chart_json(
        show,
        catalog,
        (series,),
        axis_key="progress.axis.weight",
        unit_key="unit.kg",
        label_of=lambda s: s.key,
    )
    assert (full["group"], full["decimal"]) == ("\u202f", ",")
    assert "1\u202f234,5" in full["series"][0]["texts"][0]
    assert full["series"][0]["values"] == [1234.5, 1000.0]


def test_dates_and_gaps_are_additive() -> None:
    show, catalog = _show()
    series = (Series("a", "weight", (Point("2026-12-01", -100), Point("2026-12-03", -200))),)

    def build(**extra: object) -> dict:
        return charts.chart_json(
            show, catalog, series, axis_key="progress.axis.weight", unit_key="unit.kg",
            label_of=lambda s: s.key, **extra,
        )  # fmt: skip

    plain = build()
    assert plain["labels"] == ["01/12", "03/12"] and "gaps" not in plain["series"][0]
    wide = build(dates=["2026-12-01", "2026-12-02", "2026-12-03"], gaps={"a"})
    assert wide["labels"] == ["01/12", "02/12", "03/12"]
    assert wide["series"][0]["values"][1] is None and wide["series"][0]["gaps"] is True
    assert "gaps" not in build(dates=["2026-12-01"], gaps={"other"})["series"][0]
