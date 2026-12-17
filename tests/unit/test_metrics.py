"""The metric catalogue (D-101)."""

from __future__ import annotations

from itertools import combinations

import pytest

from upkeep.domain import metrics, units
from upkeep.domain.vocabulary import COMPARATORS, CORE_QUANTITIES, PROVENANCE_METHODS
from upkeep.web.app import CATALOG
from upkeep.web.locale import load_catalog

KINDS = {units.WEIGHT, units.PERCENT, units.LENGTH, units.DISTANCE, units.PACE, units.ENERGY, units.NUTRIENT}


@pytest.mark.parametrize("metric", metrics.METRICS, ids=lambda metric: metric.key)
def test_every_metric_is_well_formed(metric: metrics.MetricDefinition) -> None:
    assert metrics.get(metric.key) is metric
    assert metric.key.startswith(f"{metric.family}.")
    assert metric.family in metrics.FAMILIES
    assert metric.kind in KINDS
    assert metric.comparators and set(metric.comparators) <= set(COMPARATORS)
    assert set(metric.methods) <= set(PROVENANCE_METHODS)
    assert set(metric.needs) <= set(CORE_QUANTITIES)
    assert f"metric.{metric.key}" in load_catalog(CATALOG)


def test_catalogue_shape() -> None:
    assert len(metrics.METRICS) == len(metrics.BY_KEY) == 19
    assert [len(metrics.of_family(family)) for family in metrics.FAMILIES] == [8, 3, 8]
    assert {m.key for m in metrics.of_family(metrics.NUTRITION)} == {
        f"nutrition.{nutrient}" for nutrient in metrics.NUTRIENTS
    }
    assert metrics.get("performance.best_pace").needs_min_distance
    assert metrics.get("nutrition.protein").comparators[0] == metrics.AT_LEAST
    assert metrics.get("body.weight").comparators[0] == metrics.AT_MOST


def test_unknown_key() -> None:
    with pytest.raises(metrics.MetricError) as error:
        metrics.get("body.height")
    assert error.value.code == "unknown_metric"


def _subsets() -> list[frozenset[str]]:
    return [frozenset(c) for n in range(5) for c in combinations(CORE_QUANTITIES, n)]


@pytest.mark.parametrize("quantities", _subsets(), ids=lambda q: "+".join(sorted(q)) or "none")
def test_performance_metrics_allow_by_fields(quantities: frozenset[str]) -> None:
    assert metrics.allows(metrics.get("performance.e1rm"), quantities) == ({"reps", "weight"} <= quantities)
    assert metrics.allows(metrics.get("performance.best_distance"), quantities) == ("distance" in quantities)
    pace = metrics.allows(metrics.get("performance.best_pace"), quantities)
    assert pace == ({"distance", "duration"} <= quantities)
    assert metrics.allows(metrics.get("body.weight"), quantities)


@pytest.mark.parametrize(
    ("key", "value", "code"),
    [
        ("performance.e1rm", 0, "must_be_positive"),
        ("performance.e1rm", 1, None),
        ("performance.e1rm", units.MAX_VALUE, None),
        ("performance.e1rm", units.MAX_VALUE + 1, "too_large"),
        ("performance.best_distance", -5, "must_be_positive"),
    ],
)
def test_check_value_bounds(key: str, value: int, code: str | None) -> None:
    metric = metrics.get(key)
    if code is None:
        metrics.check_value(metric, value)
        return
    with pytest.raises(metrics.MetricError) as error:
        metrics.check_value(metric, value)
    assert error.value.code == code


def test_percent_without_range_is_capped_at_100() -> None:
    unbounded = metrics.MetricDefinition("body.other", metrics.BODY, units.PERCENT, metrics.BOTH)
    metrics.check_value(unbounded, 1000)
    with pytest.raises(metrics.MetricError) as error:
        metrics.check_value(unbounded, 1001)
    assert error.value.code == "percent_too_large"


@pytest.mark.parametrize(
    ("key", "low", "high", "texts"),
    [
        ("body.weight", 20_000, 400_000, ("20", "400")),
        ("body.body_fat", 20, 750, ("2", "75")),
        *(
            (f"body.{name}", 200, 2500, ("20", "250"))
            for name in ("waist", "hips", "chest", "neck", "arm", "thigh")
        ),
    ],
)
def test_body_metrics_have_a_plausible_range(key: str, low: int, high: int, texts: tuple[str, str]) -> None:
    metric = metrics.get(key)
    assert metric.value_range == (low, high)
    for value in (low, high):
        metrics.check_value(metric, value)
    for value in (low - 1, high + 1, 0, -1, units.MAX_VALUE + 1):
        with pytest.raises(metrics.MetricError) as error:
            metrics.check_value(metric, value)
        assert error.value.code == f"out_of_range_{metric.kind}"
        assert error.value.params == {"min": texts[0], "max": texts[1]}


def test_only_body_and_nutrition_metrics_have_a_range() -> None:
    assert {metric.key for metric in metrics.METRICS if metric.value_range} == {
        metric.key for family in (metrics.BODY, metrics.NUTRITION) for metric in metrics.of_family(family)
    }


@pytest.mark.parametrize(
    ("key", "bounds"),
    [("nutrition.energy", (500, 10_000)), ("nutrition.salt", (100, 1_000_000))],
)
def test_nutrition_targets_have_a_plausible_range(key: str, bounds: tuple[int, int]) -> None:
    metric = metrics.get(key)
    assert metric.value_range == bounds
    for value in bounds:
        metrics.check_value(metric, value)
    for value in (bounds[0] - 1, bounds[1] + 1):
        with pytest.raises(metrics.MetricError) as error:
            metrics.check_value(metric, value)
        assert error.value.code == f"out_of_range_{metric.kind}"


@pytest.mark.parametrize("kind", [units.WEIGHT, units.PERCENT, units.LENGTH])
def test_out_of_range_messages_exist(kind: str) -> None:
    text = load_catalog(CATALOG).text(f"catalog.error.out_of_range_{kind}", min="1", max="2")
    assert "1" in text and "2" in text
