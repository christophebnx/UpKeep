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
        ("body.weight", 0, "must_be_positive"),
        ("body.weight", 1, None),
        ("body.weight", units.MAX_VALUE, None),
        ("body.weight", units.MAX_VALUE + 1, "too_large"),
        ("body.body_fat", 1000, None),
        ("body.body_fat", 1001, "percent_too_large"),
        ("body.waist", -5, "must_be_positive"),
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
