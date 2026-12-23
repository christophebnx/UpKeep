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
    assert (empty["group"], empty["decimal"], empty["minus"]) == ("\u202f", ",", "\u2212")
    series = Series("k", "weight", (Point("2026-12-01", 1_234_500), Point("2026-12-03", 1_000_000)))
    full = charts.chart_json(
        show,
        catalog,
        (series,),
        axis_key="progress.axis.weight",
        unit_key="unit.kg",
        label_of=lambda s: s.key,
    )
    assert (full["group"], full["decimal"], full["minus"]) == ("\u202f", ",", "\u2212")
    assert "1\u202f234,5" in full["series"][0]["texts"][0]
    assert full["series"][0]["values"] == [1234.5, 1000.0]


def test_category_json_keeps_null_open_and_the_axis_flags() -> None:
    _, catalog = _show()
    eaten = charts.CategorySeries("Mangé", "bars", "energy", [1800, None, 2100], open=[False, False, True])
    target = charts.CategorySeries("Cible", "target", "energy", [2500, 2500, None], texts=["a", "b", None])
    data = charts.category_json(
        catalog,
        labels=["lun.", "mar.", "mer."],
        titles=["lun. 14/12", "mar. 15/12", "mer. 16/12 · non terminée"],
        series=(eaten, target),
        axis_key="progress.axis.weight",
        unit_key="unit.kcal",
    )
    assert (data["index_axis"], data["zero"], data["scale"], data["step"]) == ("x", True, "count", None)
    assert data["labels"] == ["lun.", "mar.", "mer."] and data["titles"][2].endswith("non terminée")
    assert data["tooltip"] == "{label}\u00a0: {value}\u00a0kcal" and data["minus"] == "\u2212"
    first, second = data["series"]
    assert first["values"] == [1800.0, None, 2100.0] and first["open"] == [False, False, True]
    assert first["texts"] == ["1\u202f800", None, "2\u202f100"]
    assert second["texts"] == ["a", "b", None] and "open" not in second


def test_category_json_horizontal_percent_and_empty() -> None:
    _, catalog = _show()
    bars = charts.CategorySeries("Mangé", "bars", "percent", [720, 800], texts=["x", "y"])
    data = charts.category_json(
        catalog,
        labels=["a", "b"],
        titles=["a", "b"],
        series=(bars,),
        axis_key="progress.axis.weight",
        unit_key=None,
        horizontal=True,
    )
    assert (
        data["index_axis"] == "y"
        and data["scale"] == "decimal"
        and data["tooltip"] == "{label}\u00a0: {value}"
    )
    assert data["series"][0]["values"] == [72.0, 80.0]
    none = charts.category_json(
        catalog, labels=[], titles=[], series=(), axis_key="progress.axis.weight", unit_key=None
    )
    assert none["series"] == [] and none["scale"] == "count"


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


def test_given_axis_and_unit_texts_and_a_decimal_scale() -> None:
    show, catalog = _show()
    series = Series("var_1", "decimal", (Point("2026-12-01", 75),), scale=1)
    data = charts.chart_json(
        show,
        catalog,
        (series,),
        label_of=lambda item: "Hauteur",
        axis_text="Hauteur",
        unit_text="cran",
    )
    assert (data["axis"], data["unit"]) == ("Hauteur", "cran")
    assert data["scale"] == "decimal"
    assert data["series"][0]["values"] == [7.5] and data["series"][0]["texts"] == ["7,5"]


def test_category_json_writes_gaps_only_on_the_series_that_asks() -> None:
    _, catalog = _show()
    bars = charts.CategorySeries("Écart", "bars", "energy", [600, None, -300])
    line = charts.CategorySeries("Cumul", "line", "energy", [600, None, 300], gaps=True)
    data = charts.category_json(
        catalog,
        labels=["a", "b", "c"],
        titles=["a", "b", "c"],
        series=(bars, line),
        axis_key="macros.balance.axis",
        unit_key="unit.kcal",
    )
    first, second = data["series"]
    assert "gaps" not in first
    assert second["gaps"] is True and second["kind"] == "line"
    assert second["values"] == [600.0, None, 300.0] and first["values"][2] == -300.0
    assert data["zero"] is True
