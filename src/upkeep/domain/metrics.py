"""The closed catalogue of what a goal or a measurement can target (D-101): body values,
performance metrics and daily nutrition amounts, each with its unit kind and allowed comparators.

Other modules store and pass the stable key (`<family>.<name>`), never a copy of the definition.
Keys are never renamed or removed. Labels are `metric.<key>` in the string catalog.
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass

from upkeep.domain import units
from upkeep.domain.errors import DomainError
from upkeep.domain.vocabulary import CORE_QUANTITIES

BODY = "body"
PERFORMANCE = "performance"
NUTRITION = "nutrition"
FAMILIES: tuple[str, ...] = (BODY, PERFORMANCE, NUTRITION)

AT_MOST = "at_most"
AT_LEAST = "at_least"
BOTH = (AT_MOST, AT_LEAST)
MAX_PERCENT_TENTHS = 1000

NUTRIENTS: tuple[str, ...] = (
    "energy",
    "protein",
    "carbohydrate",
    "sugars",
    "fat",
    "saturated_fat",
    "fibre",
    "salt",
)
"""Nutrient keys (brief section 4.4); a nutrition metric key is `nutrition.<nutrient>`."""


class MetricError(DomainError):
    """An unknown metric key or a value outside its metric's bounds; `code` is stable
    (`unknown_metric`, `must_be_positive`, `percent_too_large`, `too_large`)."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class MetricDefinition:
    """One target of a goal or a measurement: its key, family, unit kind and comparators."""

    key: str
    family: str
    kind: str
    comparators: tuple[str, ...]
    needs: frozenset[str] = frozenset()
    needs_min_distance: bool = False
    methods: tuple[str, ...] = ()

    @property
    def needed_quantities(self) -> tuple[str, ...]:
        """`needs` in the canonical order of `vocabulary.CORE_QUANTITIES` (display and messages)."""
        return tuple(quantity for quantity in CORE_QUANTITIES if quantity in self.needs)


def _body(name: str, kind: str, method: str) -> MetricDefinition:
    return MetricDefinition(f"{BODY}.{name}", BODY, kind, BOTH, methods=(method,))


def _nutrition(nutrient: str, comparators: tuple[str, ...] = BOTH) -> MetricDefinition:
    kind = units.ENERGY if nutrient == "energy" else units.NUTRIENT
    return MetricDefinition(f"{NUTRITION}.{nutrient}", NUTRITION, kind, comparators)


METRICS: tuple[MetricDefinition, ...] = (
    _body("weight", units.WEIGHT, "scale"),
    MetricDefinition("body.body_fat", BODY, units.PERCENT, BOTH, methods=("impedance", "caliper", "dexa")),
    *(_body(name, units.LENGTH, "tape") for name in ("waist", "hips", "chest", "neck", "arm", "thigh")),
    MetricDefinition(
        "performance.e1rm", PERFORMANCE, units.WEIGHT, (AT_LEAST,), needs=frozenset({"reps", "weight"})
    ),
    MetricDefinition(
        "performance.best_distance", PERFORMANCE, units.DISTANCE, (AT_LEAST,), needs=frozenset({"distance"})
    ),
    MetricDefinition(
        "performance.best_pace",
        PERFORMANCE,
        units.PACE,
        (AT_MOST,),
        needs=frozenset({"distance", "duration"}),
        needs_min_distance=True,
    ),
    _nutrition("energy"),
    _nutrition("protein", (AT_LEAST, AT_MOST)),
    _nutrition("carbohydrate"),
    _nutrition("sugars"),
    _nutrition("fat"),
    _nutrition("saturated_fat"),
    _nutrition("fibre", (AT_LEAST, AT_MOST)),
    _nutrition("salt"),
)
"""Every metric, in display order."""

BY_KEY: dict[str, MetricDefinition] = {metric.key: metric for metric in METRICS}


def get(key: str) -> MetricDefinition:
    """The definition of `key`; an unknown key raises `MetricError("unknown_metric")`."""
    try:
        return BY_KEY[key]
    except KeyError:
        raise MetricError("unknown_metric") from None


def of_family(family: str) -> tuple[MetricDefinition, ...]:
    """The metrics of one family, in display order."""
    return tuple(metric for metric in METRICS if metric.family == family)


def allows(metric: MetricDefinition, core_quantities: Collection[str]) -> bool:
    """True when an exercise recording `core_quantities` can feed `metric`."""
    return metric.needs <= set(core_quantities)


def check_value(metric: MetricDefinition, value: int) -> None:
    """A canonical value must be positive, at most 100 % for a percent, within `units.MAX_VALUE`."""
    if value <= 0:
        raise MetricError("must_be_positive")
    if metric.kind == units.PERCENT and value > MAX_PERCENT_TENTHS:
        raise MetricError("percent_too_large")
    if value > units.MAX_VALUE:
        raise MetricError("too_large")
