"""The closed catalogue of what a goal or a measurement can target (D-101): body values,
performance metrics and daily nutrition amounts, each with its unit kind and allowed comparators.

Other modules store and pass the stable key (`<family>.<name>`), never a copy of the definition.
Keys are never renamed or removed. Labels are `metric.<key>` in the string catalog.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from dataclasses import dataclass

from upkeep.domain import units
from upkeep.domain.errors import DomainError
from upkeep.domain.vocabulary import CORE_QUANTITIES

BODY = "body"
PERFORMANCE = "performance"
NUTRITION = "nutrition"
FAMILIES: tuple[str, ...] = (BODY, PERFORMANCE, NUTRITION)

E1RM = "performance.e1rm"
BEST_DISTANCE = "performance.best_distance"
BEST_PACE = "performance.best_pace"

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
    (`unknown_metric`, `must_be_positive`, `percent_too_large`, `too_large`, and
    `out_of_range_<kind>` with `params` `min` and `max` as display number texts)."""

    def __init__(self, code: str, params: Mapping[str, str] | None = None) -> None:
        super().__init__(code)
        self.code = code
        self.params: Mapping[str, str] = params or {}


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
    value_range: tuple[int, int] | None = None
    """Plausible canonical bounds, both included (body metrics, D-114); None: positive only."""

    @property
    def needed_quantities(self) -> tuple[str, ...]:
        """`needs` in the canonical order of `vocabulary.CORE_QUANTITIES` (display and messages)."""
        return tuple(quantity for quantity in CORE_QUANTITIES if quantity in self.needs)


WEIGHT_RANGE_G = (20_000, 400_000)
BODY_FAT_RANGE_TENTHS = (20, 750)
GIRTH_RANGE_MM = (200, 2_500)
"""Plausible body values (D-114, user decision): 20 to 400 kg, 2 to 75 %, 20 to 250 cm for every girth."""


def _body(name: str, kind: str, methods: tuple[str, ...], value_range: tuple[int, int]) -> MetricDefinition:
    return MetricDefinition(f"{BODY}.{name}", BODY, kind, BOTH, methods=methods, value_range=value_range)


ENERGY_RANGE_KCAL = (500, 10_000)
NUTRIENT_RANGE_MG = (100, 1_000_000)
"""Plausible daily nutrition targets (D-152): 500 to 10 000 kcal, 0.1 to 1 000 g for the others."""


def _nutrition(nutrient: str, comparators: tuple[str, ...] = BOTH) -> MetricDefinition:
    energy = nutrient == "energy"
    kind = units.ENERGY if energy else units.NUTRIENT
    value_range = ENERGY_RANGE_KCAL if energy else NUTRIENT_RANGE_MG
    return MetricDefinition(f"{NUTRITION}.{nutrient}", NUTRITION, kind, comparators, value_range=value_range)


METRICS: tuple[MetricDefinition, ...] = (
    _body("weight", units.WEIGHT, ("scale",), WEIGHT_RANGE_G),
    _body("body_fat", units.PERCENT, ("impedance", "caliper", "dexa"), BODY_FAT_RANGE_TENTHS),
    *(
        _body(name, units.LENGTH, ("tape",), GIRTH_RANGE_MM)
        for name in ("waist", "hips", "chest", "neck", "arm", "thigh")
    ),
    MetricDefinition(E1RM, PERFORMANCE, units.WEIGHT, (AT_LEAST,), needs=frozenset({"reps", "weight"})),
    MetricDefinition(BEST_DISTANCE, PERFORMANCE, units.DISTANCE, (AT_LEAST,), needs=frozenset({"distance"})),
    MetricDefinition(
        BEST_PACE,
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
    """A canonical value within the metric's `value_range` (`out_of_range_<kind>`, the bounds as
    display numbers in `params`), else positive, at most 100 % for a percent, within `MAX_VALUE`."""
    if metric.value_range is not None:
        low, high = metric.value_range
        if not low <= value <= high:
            bounds = {
                "min": units.format(metric.kind, low).number_text,
                "max": units.format(metric.kind, high).number_text,
            }
            raise MetricError(f"out_of_range_{metric.kind}", bounds)
        return
    if value <= 0:
        raise MetricError("must_be_positive")
    if metric.kind == units.PERCENT and value > MAX_PERCENT_TENTHS:
        raise MetricError("percent_too_large")
    if value > units.MAX_VALUE:
        raise MetricError("too_large")
