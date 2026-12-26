"""Values as shown in pages (D-055): numbers from `domain.units` joined to their unit text, lists
of proposed values, unit labels. Registered as template globals by `rendering`."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from zoneinfo import ZoneInfo

from upkeep.domain import body, energy, evolution, food_log, foods, forecast, macro_sets, metrics, units
from upkeep.domain import goal_progress as progress_rules
from upkeep.domain import nutrition_plans as plans
from upkeep.domain.ai_answer import exact_decimal
from upkeep.domain.catalog import BOOL, ENUM, TEXT
from upkeep.domain.energy import Basal, ExerciseEnergy, SessionEnergy
from upkeep.domain.exclusions import Match
from upkeep.domain.foods import Amounts, Nutrients
from upkeep.domain.forecast import CumulativeBalance, Eta, Rate, Reliability
from upkeep.domain.goal_progress import GoalProgress, NutrientAdherence, NutritionDays
from upkeep.domain.indicators import DURATION_TOTAL, MANUAL, LoggedSet, RmRow, Series, Volume, monday
from upkeep.domain.macros import DayMacros, MaintenanceTotal, PeriodTotal, week_fits
from upkeep.domain.nutrition_plans import Judgement
from upkeep.domain.provenance import PARTS, Provenance
from upkeep.domain.report_resolution import QUANTITIES, grams_of
from upkeep.domain.session_report import ReportedSets
from upkeep.domain.sessions import FieldValue, SetFacts
from upkeep.domain.templates import Target
from upkeep.domain.timestamps import from_text, month_text
from upkeep.services.food_log import QuickEntryView
from upkeep.services.goal_progress import GoalBalance
from upkeep.services.goals import GoalView
from upkeep.services.nutrition_plans import PlanView
from upkeep.services.progress import Evolution
from upkeep.services.session_text import Reason
from upkeep.services.sessions import FieldInfo
from upkeep.web.locale import Catalog

VALUE_SEPARATOR = " · "
SERVINGS_SCALE = food_log.SERVINGS_SCALE
COUNT_SCALE = foods.COUNT_SCALE
COUNT_START = foods.COUNT_START
QUICK_MACROS = ("protein", "carbohydrate", "fat")  # shown on a quick entry's row
SERVINGS_PLURAL_FROM = 200  # hundredths: « 1,5 portion », « 2 portions »
TARGET_PART_SEPARATOR = " / "
# core quantity -> its word (the one map, read only by `Display.quantity`)
QUANTITY_KEYS = {
    "reps": "quantity.reps",
    "weight": "quantity.weight",
    "duration": "quantity.duration",
    "distance": "quantity.distance",
}
LOAD_CATEGORIES = ("strength", "kettlebell")
BOOL_KEYS = {1: "field.yes", 0: "field.no"}
WEEKDAY_KEYS = tuple(f"date.weekday.{day}" for day in range(1, 8))
"""Abbreviated weekday keys, ISO order (Monday first)."""
MONTH_KEYS = tuple(f"date.month.{month}" for month in range(1, 13))
"""Month name keys, January first."""
FORMULA_KEYS = {
    "epley": "rm.formula.epley",
    "brzycki": "rm.formula.brzycki",
    "lombardi": "rm.formula.lombardi",
    "oconner": "rm.formula.oconner",
    "wathan": "rm.formula.wathan",
}
"""1RM formula → its name (the one map; `domain.indicators.RM_FORMULAS` order)."""
FORMULA_TEXT_KEYS = {key: f"rm.formula_text.{key}" for key in FORMULA_KEYS}
SERIES_KEYS = {
    "e1rm": "progress.series.e1rm",
    "measured_1rm": "progress.series.measured_1rm",
    "load": "progress.series.load",
    "max_reps": "progress.series.max_reps",
    "max_duration": "progress.series.max_duration",
    "distance": "progress.series.distance",
    "duration": "progress.series.duration",
    "rounds": "progress.series.rounds",
}
"""Chart series key → its label (legend, tooltip)."""
SUM_SERIES = frozenset({"duration", evolution.TOTAL_DURATION})
"""Series whose points are a day's sum of durations, shown compact (« 30 min »)."""
# data-table column kind → the unit key its header carries (cells then hold the number only)
COLUMN_UNIT_KEYS = {
    units.WEIGHT: "unit.kg",
    units.DISTANCE: "unit.km",
    units.PACE: "progress.col.unit_pace",
    units.PERCENT: "unit.percent_symbol",
    units.LENGTH: "unit.cm",
}
COMPARATOR_KEYS = {"at_most": "comparator.at_most", "at_least": "comparator.at_least"}
COMPARATOR_SYMBOL_KEYS = {"at_most": "comparator.at_most_symbol", "at_least": "comparator.at_least_symbol"}
GOAL_STATUS_KEYS = {
    "active": "goals.status.active",
    "reached": "goals.status.reached",
    "abandoned": "goals.status.abandoned",
}
FAMILY_KEYS = {
    metrics.BODY: "goals.family.body",
    metrics.PERFORMANCE: "goals.family.performance",
    metrics.NUTRITION: "goals.family.nutrition",
}
TARGET_HINT_KEYS = {
    units.WEIGHT: "unit.hint.weight",
    units.DISTANCE: "unit.hint.distance",
    units.PERCENT: "unit.hint.percent",
    units.LENGTH: "unit.hint.length",
    units.ENERGY: "unit.hint.energy",
    units.NUTRIENT: "unit.hint.nutrient",
    units.PACE: "unit.hint.pace",
}
"""Metric kind → the hint under a target input."""
NEEDS_SEPARATOR = ", "
TYPED_UNIT_KEYS = {"weight": units.UNIT_KG, "distance": units.UNIT_KM, "duration": units.UNIT_DURATION}


# core evolution series → (label key, axis key, unit key or None), P1
EVOLUTION_KEYS: dict[str, tuple[str, str, str | None]] = {
    evolution.SETS: ("progress.evolution.series.sets", "progress.axis.sets", None),
    evolution.TOTAL_REPS: ("progress.evolution.series.total_reps", "progress.axis.reps", None),
    evolution.BEST_REPS: ("progress.evolution.series.best_reps", "progress.axis.reps", None),
    evolution.TOP_LOAD: ("progress.evolution.series.top_load", "progress.axis.weight", "unit.kg"),
    evolution.TOTAL_DURATION: ("progress.evolution.series.total_duration", "progress.axis.duration", None),
    evolution.TOTAL_DISTANCE: (
        "progress.evolution.series.total_distance",
        "progress.axis.distance",
        "unit.km",
    ),
}


def needs_text(catalog: Catalog, quantities: Sequence[str]) -> str:
    """Core quantity keys as words, « charge, répétitions »: what a metric needs of an exercise."""
    return NEEDS_SEPARATOR.join(catalog.text(QUANTITY_KEYS[quantity]).lower() for quantity in quantities)


class Display:
    """Display helpers bound to one string catalog."""

    CHIP_LIMIT = 12
    """Above this many values a choice is a select instead of chips (docs/ui-spec.md "L4")."""

    def __init__(self, catalog: Catalog) -> None:
        self._catalog = catalog

    def _join(self, number: str, unit: str | None) -> str:
        return self._catalog.text("unit.with_value", number=number, unit=unit) if unit else number

    def value(self, kind: str, value: int, scale: int | None = None, free_unit: str | None = None) -> str:
        """One canonical value in display units with its unit: « 2,5 kg », « 400 m », « 1:30 »."""
        shown = units.format(kind, value, scale=scale)
        unit = self._catalog.text(shown.unit_key) if shown.unit_key else free_unit
        return self._join(shown.number_text, unit)

    def values(
        self, kind: str, values: Sequence[int], scale: int | None = None, free_unit: str | None = None
    ) -> str:
        """Proposed values with the unit once at the end when they share it: « 16 · 20 · 24 kg »."""
        shown = [units.format(kind, value, scale=scale) for value in values]
        keys = {item.unit_key for item in shown}
        if len(keys) == 1:
            key = keys.pop()
            unit = self._catalog.text(key) if key else free_unit
            return self._join(VALUE_SEPARATOR.join(item.number_text for item in shown), unit)
        return VALUE_SEPARATOR.join(self.value(kind, value, scale, free_unit) for value in values)

    def input_text(self, kind: str, value: int | None, scale: int | None = None) -> str:
        """A canonical value as an input's text (parsed back by `domain.units.parse`); empty for None."""
        return "" if value is None else units.input_text(kind, value, scale=scale)

    def input_texts(self, kind: str, values: Sequence[int] | None, scale: int | None = None) -> str:
        """Proposed values as one input's text, separated by spaces: « 16 20 24 »."""
        return " ".join(units.input_text(kind, value, scale=scale) for value in values or ())

    def unit(self, kind: str, free_unit: str | None = None) -> str:
        """The unit shown in a label or a list: kg, km, m:ss, or the free unit (empty when none)."""
        key = TYPED_UNIT_KEYS.get(kind)
        return self._catalog.text(key) if key else (free_unit or "")

    def quantity(self, core_quantity: str) -> str:
        """The word of a core quantity: « Répétitions », « Charge »…"""
        return self._catalog.text(QUANTITY_KEYS[core_quantity])

    def duration_compact(self, seconds: int) -> str:
        """A duration in the compact form of targets: « 45 s », « 30 min », « 1 h 15 »."""
        compact = units.compact_duration(seconds)
        return self._catalog.text(compact.key, **compact.params) if compact.key else compact.params["text"]

    def number(self, value: int) -> str:
        """A whole number as shown (thousands grouped, D-200): for an int a template prints."""
        return units.format(units.INT, value).number_text

    def file_size(self, size: int) -> str:
        """A file size in whole mebibytes (floor, at least 1), « 25 Mo » (S1)."""
        return self._catalog.text("voice_memo.size", mebibytes=max(1, size // (1024 * 1024)))

    def target(self, target: Target) -> str:
        """The one text of an indicative target (D-059; examples in docs/ui-spec.md "L3 — Target
        text"): sets, then the parts in the order duration, distance, reps joined by « / », then the
        note; « Séries : 4 » for sets alone; empty when nothing is set."""
        parts: list[str] = []
        if target.duration_s is not None:
            parts.append(self.duration_compact(target.duration_s))
        if target.distance_m is not None:
            parts.append(self.value(units.DISTANCE, target.distance_m))
        if target.reps_min is not None and target.reps_max is not None:
            low, high = target.reps_min, target.reps_max
            parts.append(
                self.number(low)
                if low == high
                else self._catalog.text("target.reps_range", min=low, max=high)
            )
        text = TARGET_PART_SEPARATOR.join(parts)
        if target.sets is not None:
            key = "target.sets_times" if parts else "target.sets_only"
            text = self._catalog.text(key, sets=target.sets, parts=text)
        if target.note:
            text = (
                self._catalog.text("target.with_note", target=text, note=target.note) if text else target.note
            )
        return text

    # --- session logging (L4, docs/ui-spec.md "L4 — Session page")

    def yes_no(self, value: int) -> str:
        """« Oui » for 1, « Non » otherwise: the one reading of a `bool` value (`BOOL_KEYS`)."""
        return self._catalog.text(BOOL_KEYS.get(value, BOOL_KEYS[0]))

    def field_value(self, field: FieldInfo, value: FieldValue) -> str:
        """A set or setting value as read: number with unit, enum label, « Oui » / « Non », text."""
        kind = field.field.kind
        if kind.kind == BOOL:
            return self.yes_no(int(value))
        if kind.kind == ENUM:
            return field.enum_label(value)
        if kind.kind == TEXT or not isinstance(value, int):
            return str(value)
        return self.value(kind.kind, value, kind.scale, field.unit)

    def set_text(self, facts: SetFacts, fields: Sequence[FieldInfo]) -> str:
        """One set as a line: « 8 x 62,5 kg », « 12 rép. », « 30:00 · 5,2 km », measures appended
        (« · Résistance 8 »); values of fields no longer shown are left out."""
        reps, weight = facts.value("reps"), facts.value("weight")
        parts: list[str] = []
        if isinstance(reps, int) and isinstance(weight, int):
            shown = self.value(units.WEIGHT, weight)
            parts.append(self._catalog.text("session.set.reps_weight", reps=reps, weight=shown))
        elif isinstance(reps, int):
            parts.append(self._catalog.text("session.set.reps", reps=reps))
        elif isinstance(weight, int):
            parts.append(self.value(units.WEIGHT, weight))
        for quantity in (units.DURATION, units.DISTANCE):
            value = facts.value(quantity)
            if isinstance(value, int):
                parts.append(self.value(quantity, value))
        for field in fields:
            value = facts.value(field.name)
            if field.core_quantity is None and value is not None:
                text = self.field_value(field, value)
                parts.append(self._catalog.text("session.set.variable", label=field.label, value=text))
        return VALUE_SEPARATOR.join(parts)

    def local_time(self, utc_text: str, tz_name: str) -> str:
        """A stored UTC timestamp as a local time in the session's zone: « 18:42 » (D-065)."""
        return from_text(utc_text).astimezone(ZoneInfo(tz_name)).strftime("%H:%M")

    def local_date(self, local_date_text: str) -> str:
        """A session's local date `YYYY-MM-DD` as « 03/11/2026 »."""
        day = date.fromisoformat(local_date_text)
        return self._catalog.text(
            "date.numeric", day=f"{day.day:02d}", month=f"{day.month:02d}", year=str(day.year)
        )

    def short_date(self, local_date_text: str) -> str:
        """A local date `YYYY-MM-DD` as « 03/11 » (history weeks and items, chart labels; L5)."""
        day = date.fromisoformat(local_date_text)
        return self._catalog.text("date.short", day=f"{day.day:02d}", month=f"{day.month:02d}")

    def weekday(self, local_date_text: str) -> str:
        """The abbreviated weekday of a local date: « lun. » (ISO, Monday = 1)."""
        return self._catalog.text(WEEKDAY_KEYS[date.fromisoformat(local_date_text).isoweekday() - 1])

    def month(self, month_key: str) -> str:
        """A month `YYYY-MM` as « novembre 2026 » (lowercase; headings capitalise through CSS)."""
        year, month = month_key.split("-")
        name = self._catalog.text(MONTH_KEYS[int(month) - 1])
        return self._catalog.text("history.month_heading", month=name, year=year)

    def decimal1(self, tenths: int) -> str:
        """A number given in tenths with one decimal and a comma: 28 → « 2,8 »."""
        return units.format(units.DECIMAL, tenths, scale=1).number_text

    def elapsed(self, start_text: str, end_text: str) -> str:
        """The compact duration between two stored timestamps: « 1 h 09 »."""
        seconds = int((from_text(end_text) - from_text(start_text)).total_seconds())
        return self.duration_compact(max(seconds, 0))

    def volume(self, volume: Volume) -> str:
        """The volume of an exercise as its summary reads it (docs/ui-spec.md "L4 — Session
        summary"): load for strength and kettlebell, reps (+ load, durations) for bodyweight,
        distance and duration for cardio, rounds and duration for intervals. A zero part is left
        out: no counted set (warm-ups only) gives an empty text."""
        parts: list[str] = []
        if not volume.sets:
            return ""
        load = self._catalog.text("session.summary.volume", value=self.value(units.WEIGHT, volume.load_g))
        if volume.category in LOAD_CATEGORIES and volume.load_g:
            parts.append(load)
        elif volume.category == "bodyweight":
            if volume.reps:
                parts.append(self._catalog.text("session.summary.reps", count=volume.reps))
            if volume.load_g:
                parts.append(load)
        elif volume.category == "cardio" and volume.distance_m:
            distance = self.value(units.DISTANCE, volume.distance_m)
            parts.append(self._catalog.text("session.summary.distance", value=distance))
        elif volume.category == "intervals":
            parts.append(self._catalog.text("session.summary.rounds", count=volume.sets))
        if volume.duration_s and volume.category in ("bodyweight", "cardio", "intervals"):
            duration = self.duration_compact(volume.duration_s)
            parts.append(self._catalog.text("session.summary.duration", value=duration))
        return VALUE_SEPARATOR.join(parts)

    def choices(self, field: FieldInfo, current: str) -> list[tuple[str, str]]:
        """`(input value, text)` of a chip group: « Oui » / « Non », enum labels, or discrete
        values in display units; a current value off the list is added, an optional field gets
        an empty choice « — » first."""
        kind = field.field.kind
        if kind.kind == BOOL:
            items = [(str(key), self.yes_no(key)) for key in BOOL_KEYS]
        elif kind.kind == ENUM:
            items = [(value.key, value.label) for value in field.enum_values]
        else:
            texts = [
                units.input_text(kind.kind, v, scale=kind.scale)
                for v in field.field.params.discrete_values or ()
            ]
            items = [(text, text) for text in texts]
        if current and current not in {value for value, _ in items}:
            items.append((current, current))
        if not field.field.params.required:
            items.insert(0, ("", self._catalog.text("session.no_value")))
        return items

    # --- shared core (C1, docs/ui-spec.md "C1 — Strings")

    def metric_value(self, key: str, value: int) -> str:
        """A canonical value of the metric `key` as shown: « 85 kg », « 20,5 % », « 95,5 cm »,
        « 6:00 /km », « 2200 kcal » (the kind is the metric's, `domain.metrics`)."""
        kind = metrics.get(key).kind
        if kind in (units.PACE, units.PERCENT):
            return self.rate(kind, value)
        return self.value(kind, value)

    def provenance(self, provenance: Provenance) -> str:
        """« origine inconnue », or the labels of the known parts joined by « · »."""
        if provenance.is_unknown:
            return self._catalog.text("provenance.unknown")
        parts = zip(PARTS, (provenance.source, provenance.method, provenance.confidence), strict=True)
        labels = [self.provenance_label(name, key) for name, key in parts if key]
        return self._catalog.text("provenance.separator").join(labels)

    def provenance_label(self, part: str, key: str) -> str:
        """The label of one provenance key: « Balance », « Confiance élevée » (`part` is
        `domain.provenance.PARTS`)."""
        return self._catalog.text(f"provenance.{part}.{key}")

    # --- foods (N1, docs/ui-spec.md "N1 — Strings")

    def nutrient(self, key: str, value: int | None) -> str:
        """A nutrient per 100 g as shown (« 116 kcal », « 11,5 g »), or « inconnu » for None: the
        value goes through `metric_value` of `nutrition.<key>`, there is no second formatter."""
        if value is None:
            return self._catalog.text("nutrient.unknown")
        return self.metric_value(f"{metrics.NUTRITION}.{key}", value)

    def nutrient_label(self, key: str) -> str:
        """The per-100 g name of a nutrient: « Énergie », « dont sucres »."""
        return self._catalog.text(f"nutrient.{key}")

    def food_state(self, state: str | None) -> str:
        """« Cru », « Cuit », « Tel que vendu »; empty when not stated."""
        return self._catalog.text(f"food.state.{state}") if state else ""

    # --- recipes and the food log (N3, docs/ui-spec.md "N3 — Strings")

    def meal(self, key: str) -> str:
        """« Petit-déjeuner », « Déjeuner », « Collation », « Dîner »."""
        return self._catalog.text(f"meal.{key}")

    def add_heading(self, key: str) -> str:
        """« Ajouter au déjeuner », « Ajouter à la collation » (the article differs)."""
        return self._catalog.text(f"food_log.add_heading.{key}")

    def precision(self, key: str) -> str:
        """« Pesé » or « Estimé »."""
        return self._catalog.text(f"precision.{key}")

    def servings(self, hundredths: int) -> str:
        """A quantity of servings given in hundredths: « 1 portion », « 1,5 portion », « 2 portions »."""
        number = units.decimal_text(hundredths, SERVINGS_SCALE)  # « 1,5 », « 2 »: not padded
        plural = hundredths >= SERVINGS_PLURAL_FROM
        return self._catalog.text(
            "food_log.servings_other" if plural else "food_log.servings_one", number=number
        )

    def count(self, hundredths: int) -> str:
        """A portion count given in hundredths: « 1,5 », « 2 » (grouped, not padded)."""
        return units.grouped(units.decimal_text(hundredths, COUNT_SCALE))

    def entry_quantity(
        self,
        grams: int | None,
        servings: int | None,
        portion_label: str | None = None,
        count: int | None = None,
    ) -> str:
        """The quantity of an entry or ingredient: « 200 g », « 1,5 portion », « un bol · 200 g »
        (one portion) or the counted form of another count."""
        if grams is None:
            return self.servings(servings or 0)
        shown = self.value(units.GRAMS, grams)
        if portion_label is None:
            return shown
        if count is None or count == COUNT_START:
            return self._catalog.text("food_log.chip_text", portion=portion_label, grams=shown)
        return self._catalog.text(
            "food_log.counted_text", count=self.count(count), portion=portion_label, grams=shown
        )

    def day_title(self, day: date) -> str:
        """A local day as « Mardi 16 décembre 2026 »."""
        return self._catalog.text(
            "food_log.day_title",
            weekday=self._catalog.text(f"date.weekday_long.{day.isoweekday()}"),
            day=day.day,
            month=self._catalog.text(MONTH_KEYS[day.month - 1]),
            year=str(day.year),
        )

    def amount(self, key: str, amounts: Amounts) -> str:
        """A nutrient of a total as shown (« 1640 kcal », « 82 g »); « partiel » is the caller's
        mark (`key in amounts.incomplete`)."""
        return self.nutrient(key, amounts.values[key])

    def energy_of(self, amounts: Amounts) -> str:
        """The energy of an entry or a meal: « inconnu » when nothing known contributes."""
        if "energy" in amounts.incomplete and amounts.values["energy"] == 0:
            return self._catalog.text("nutrient.unknown")
        return self.amount("energy", amounts)

    def quick_label(self, label: str | None, count: int | None = None) -> str:
        """The name of a quick entry: its label, else « Saisie rapide »; "2 x Pizza" when it was
        logged from a saved set with a count other than 1 (N9, hundredths)."""
        name = label or self._catalog.text("food_log.quick_default_label")
        if count is None or count == macro_sets.COUNT_ONE:
            return name
        return self._catalog.text("food_log.quick_counted", count=self.count(count), label=name)

    def _quick_macros(self, nutrients: Nutrients, prefix: str) -> str:
        """The known macros of a quick entry (`prefix` picks the string family), none for an unknown one."""
        return "".join(
            self._catalog.text(f"{prefix}.{key}", value=self.nutrient(key, value))
            for key in QUICK_MACROS
            if (value := nutrients.of(key)) is not None
        )

    def set_macros(self, nutrients: Nutrients) -> str:
        """The known macros of a saved set (N9): « P 45 g · G 120 g · L 50 g », empty when none."""
        return self._quick_macros(nutrients, "food_log.quick_macro").removeprefix(" · ")

    def set_values(self, nutrients: Nutrients) -> str:
        """The energy then the known macros of one saved set or of a scaled total (N9):
        « 1 100 kcal · P 45 g · G 120 g · L 50 g »."""
        return self.nutrient("energy", nutrients.of("energy")) + self._quick_macros(
            nutrients, "food_log.quick_macro"
        )

    def quick_line(self, entry: QuickEntryView) -> str:
        """The muted line of a quick entry: « Estimé · P 40 g · G 90 g · L 30 g » (known macros only)."""
        return self._catalog.text(
            "food_log.quick_line",
            precision=self.precision(food_log.QUICK_PRECISION),
            macros=self._quick_macros(entry.nutrients, "food_log.quick_macro"),
        )

    def quick_aria(self, entry: QuickEntryView) -> str:
        """The accessible name of a quick entry's summary."""
        return self._catalog.text(
            "food_log.quick_aria",
            label=self.quick_label(entry.label, entry.count),
            energy=self.energy_of(entry.amounts),
            macros=self._quick_macros(entry.nutrients, "food_log.quick_aria_macro"),
        )

    # --- text meal parsing (A1, docs/ui-spec.md "A1 — Strings")

    def raw_input_status(self, status: str) -> str:
        """« En cours », « À valider », « Échec », « Ajouté »."""
        return self._catalog.text(f"meal_text.status.{status}")

    def draft_state(self, state: str) -> str:
        """« Reconnu », « À vérifier », « À compléter »."""
        return self._catalog.text(f"meal_text.state.{state}")

    def match_confidence(self, level: str) -> str:
        """« Confiance moyenne » / « Confiance faible » (the provenance labels)."""
        return self._catalog.text(f"provenance.confidence.{level}")

    def ai_error(self, code: str | None) -> str:
        """The sentence of a stored AI error code."""
        return self._catalog.text(f"ai_input.error.{code or 'ai_failed'}")

    def items_count(self, count: int) -> str:
        """« 1 élément », « 2 éléments »."""
        return self._catalog.text("meal_text.items_count." + ("one" if count < 2 else "other"), count=count)

    def said(self, name: str, quantity: float | None, unit: str | None) -> str:
        """What the user wrote, rebuilt from the parse: « Vous avez écrit : « pâtes, 1 assiette » »."""
        number = None if quantity is None else units.fraction_text(exact_decimal(quantity))
        text = ", ".join(part for part in (name, " ".join(p for p in (number, unit) if p)) if part)
        return self._catalog.text("meal_text.said", text=text)

    # --- session reports (V1, docs/ui-spec.md "V1 — Strings")

    def report_status(self, status: str) -> str:
        """« En cours », « À valider », « Échec », « Ajouté »."""
        return self._catalog.text(f"session_text.status.{status}")

    def report_state(self, state: str) -> str:
        """« Reconnu », « À vérifier », « À compléter »."""
        return self._catalog.text(f"session_text.state.{state}")

    def report_summary(self, exercises: int, sets: int) -> str:
        """« 2 exercices · 6 séries »."""
        text = self._catalog.text
        return self._join_parts(
            text("session_text.exercises_count." + ("one" if exercises < 2 else "other"), count=exercises),
            text("session_text.sets_count." + ("one" if sets < 2 else "other"), count=sets),
        )

    def report_commit(self, count: int) -> str:
        """« Ajouter 1 série » / « Ajouter 6 séries »."""
        return self._catalog.text("session_text.commit." + ("one" if count < 2 else "other"), count=count)

    def report_count(self, sets: int, exercises: int) -> str:
        """« 6 séries sur 2 exercices »."""
        text = self._catalog.text
        return text(
            "session_text.count",
            sets=text("session_text.sets_count." + ("one" if sets < 2 else "other"), count=sets),
            exercises=text(
                "session_text.exercises_count." + ("one" if exercises < 2 else "other"), count=exercises
            ),
        )

    def _join_parts(self, *parts: str) -> str:
        return VALUE_SEPARATOR.join(parts)

    def report_line(self, line: ReportedSets) -> str:
        """What was said of a line of sets: « 3 x 8 à 80 kg », « 1:30 · 5 km »."""
        if line.reps is not None:
            head = (
                self._catalog.text("session_text.said_times", count=line.count, reps=line.reps)
                if line.count > 1
                else self.number(line.reps)
            )
        else:
            head = self._catalog.text("session_text.said_count", count=line.count) if line.count > 1 else ""
        if line.weight_kg is not None:
            load = self.value("weight", grams_of(line.weight_kg))
            head = self._catalog.text("session_text.said_load", head=head, load=load) if head else load
        parts = [head] if head else []
        if line.duration_s is not None:
            parts.append(self.value("duration", line.duration_s))
        if line.distance_m is not None:
            parts.append(self.value("distance", line.distance_m))
        return VALUE_SEPARATOR.join(parts)

    def report_reason(self, reason: Reason) -> str:
        """The sentence of a reason of a row or a set."""
        params = dict(reason.params)
        if reason.code == "not_recorded":
            quantity = str(params["quantity"])
            value = params["value"]
            assert isinstance(value, int | float)
            field_key = dict(QUANTITIES)[quantity]
            shown = {
                "reps": lambda: f"{self.number(int(value))} {self.quantity('reps').lower()}",
                "weight_kg": lambda: self.value("weight", grams_of(float(value))),
                "duration_s": lambda: self.value("duration", int(value)),
                "distance_m": lambda: self.value("distance", int(value)),
            }[quantity]()
            return self._catalog.text(
                "session_text.reason.not_recorded",
                quantity=shown,
                exercise=params["exercise"],
                field=self._catalog.text(f"session_text.not_recorded_field.{field_key}"),
            )
        return self._catalog.text(f"session_text.reason.{reason.code}")

    # --- goals (C1, docs/ui-spec.md "C1 — Objectifs list")

    def metric_label(self, key: str) -> str:
        """The name of a metric: « Poids », « 1RM »."""
        return self._catalog.text(f"metric.{key}")

    def family(self, family: str) -> str:
        """The heading of a goal family: « Corps »."""
        return self._catalog.text(FAMILY_KEYS[family])

    def comparator(self, comparator: str, *, lower: bool = False) -> str:
        """« Au plus » / « Au moins » (lowercase inside a sentence)."""
        word = self._catalog.text(COMPARATOR_KEYS[comparator])
        return word.lower() if lower else word

    def goal_status(self, status: str) -> str:
        """« En cours », « Atteint », « Abandonné »."""
        return self._catalog.text(GOAL_STATUS_KEYS[status])

    def target_hint(self, kind: str) -> str:
        """The hint under a target input of a metric kind (`TARGET_HINT_KEYS`)."""
        return self._catalog.text(TARGET_HINT_KEYS[kind])

    def needs(self, quantities: Sequence[str]) -> str:
        """What a metric needs of an exercise as words: « charge, répétitions »."""
        return needs_text(self._catalog, quantities)

    def goal_target(self, goal: GoalView) -> str:
        """The target of a goal: « ≤ 85 kg », « ≥ 100 kg », « ≤ 6:00 /km sur ≥ 10 km »."""
        symbol = self._catalog.text(COMPARATOR_SYMBOL_KEYS[goal.comparator])
        value = self.metric_value(goal.metric_key, goal.target_value)
        if goal.min_distance_m is None:
            return self._catalog.text("goal.target_text", comparator=symbol, value=value)
        distance = self.value(units.DISTANCE, goal.min_distance_m)
        return self._catalog.text("goal.pace_target_text", comparator=symbol, pace=value, distance=distance)

    def goal_subject(self, goal: GoalView) -> str:
        """What a goal measures: « Poids », « 1RM · Développé couché »."""
        label = self.metric_label(goal.metric_key)
        if goal.exercise_name is None:
            return label
        return self._catalog.text("goal.subject", metric=label, exercise=goal.exercise_name)

    def goal_title(self, goal: GoalView) -> str:
        """The name of a goal, else what it measures."""
        return goal.name or self.goal_subject(goal)

    # --- tracking (L5, docs/ui-spec.md "L5 — Progress of an exercise", "L5 — Units of computed values")

    def rate(self, kind: str, value: int) -> str:
        """A computed value with its unit: pace « 5:20 /km », speed « 11,3 km/h », density
        « 12,5 rép./min » (`domain.units` kinds `pace`, `speed`, `density`)."""
        shown = units.format(kind, value)
        assert shown.unit_key is not None
        return self._catalog.text(shown.unit_key, value=shown.number_text)

    def cell(self, kind: str, value: int | None) -> str:
        """A value of the chart's data table or of a record by its kind: « — » when absent,
        a day's sum of durations compact, a pace, else `value`."""
        if value is None:
            return self._catalog.text("session.no_value")
        if kind == DURATION_TOTAL:
            return self.duration_compact(value)
        if kind in (units.PACE, units.SPEED, units.DENSITY):
            return self.rate(kind, value)
        if kind == units.INT:
            return self.number(value)
        return self.value(kind, value)

    def column_unit(self, kind: str) -> str | None:
        """The unit a data-table column header carries (« kg », « km », « min/km »), None when
        its cells keep their own (counts, m:ss, compact day sums)."""
        key = COLUMN_UNIT_KEYS.get(kind)
        return self._catalog.text(key) if key else None

    def column_cell(self, kind: str, value: int | None) -> str:
        """A data-table value under a header carrying its unit (`column_unit`): the number only,
        « 117,5 », « 0,4 », « 5:20 »; other kinds as `cell` writes them."""
        if value is None or kind not in COLUMN_UNIT_KEYS:
            return self.cell(kind, value)
        return units.column_number(kind, value)

    def series_value(self, series: Series, value: int) -> str:
        """A point of a chart series as the caption reads it."""
        return self.cell(DURATION_TOTAL if series.key in SUM_SERIES else series.unit_kind, value)

    def evolution_label(self, series: Series, data: Evolution) -> str:
        """The name of an evolution series: « Charge max », or the variable's label."""
        if series.variable_id is not None:
            return data.variables[series.variable_id].label or ""
        return self._catalog.text(EVOLUTION_KEYS[series.key][0])

    def evolution_value(self, series: Series, value: int, data: Evolution) -> str:
        """A point of an evolution series with its unit; a variable as the session page writes
        it (scale, free unit)."""
        if series.variable_id is not None:
            return self.field_value(data.variables[series.variable_id], value)
        return self.series_value(series, value)

    def evolution_axis(self, series: Series, data: Evolution) -> str:
        """The axis title of an evolution chart: a variable's label alone."""
        if series.variable_id is not None:
            return self.evolution_label(series, data)
        return self._catalog.text(EVOLUTION_KEYS[series.key][1])

    def evolution_unit(self, series: Series, data: Evolution) -> str | None:
        """The unit of an evolution chart's tooltip, None for a count or a duration (m:ss)."""
        if series.variable_id is None:
            key = EVOLUTION_KEYS[series.key][2]
            return self._catalog.text(key) if key else None
        if series.unit_kind == units.DURATION:
            return None
        return self.unit(series.unit_kind, data.variables[series.variable_id].unit) or None

    def formula(self, key: str) -> str:
        """The name of a 1RM formula: « Epley »."""
        return self._catalog.text(FORMULA_KEYS[key])

    def formula_text(self, key: str) -> str:
        """The expression of a 1RM formula: « charge x (1 + rép. / 30) »."""
        return self._catalog.text(FORMULA_TEXT_KEYS[key])

    def series_label(self, series: Series, formula: str) -> str:
        """The label of a chart series: « 1RM estimé (Epley) », « 16 kg », « Distance »."""
        key = SERIES_KEYS[series.key]
        if series.load_g is not None:
            return self._catalog.text(key, load=self.value(units.WEIGHT, series.load_g))
        return self._catalog.text(key, formula=self.formula(formula))

    def rm_origin(self, row: RmRow, formula: str) -> str:
        """Where an RM row's shown value comes from: « Mesuré · saisie du 01/10/2026 »,
        « Mesuré · test en séance du … » or « Estimé (Epley) · d'après 5 x 92,5 kg du … »."""
        if row.measured is not None:
            key = "rm.origin.manual" if row.measured.origin == MANUAL else "rm.origin.rm_test"
            return self._catalog.text(key, date=self.local_date(row.measured.local_date))
        assert row.estimate is not None
        source = row.estimate.source
        lifted = self._catalog.text(
            "session.set.reps_weight", reps=source.reps, weight=self.value(units.WEIGHT, source.weight_g or 0)
        )
        return self._catalog.text(
            "rm.origin.estimated",
            formula=self.formula(formula),
            set=lifted,
            date=self.local_date(source.local_date),
        )

    # --- body (B1, docs/ui-spec.md "B1 — « Corps »")

    def lean_formula(self) -> str:
        """The lean-mass formula as the catalog words it (brief section 8, how a value was obtained)."""
        return self._catalog.text("body.composition.formula")

    def mass(self, grams: float) -> str:
        """A derived mass (lean, fat, a change or a rate) without sign, to the display step: « 69,0 kg »."""
        return self.value(units.WEIGHT, self._mass_step(grams))

    def derived_metric_value(self, key: str, value: int) -> str:
        """A derived value (a trend) of the body metric `key`, to the display step of its kind."""
        step = body.STEP_BY_KIND[metrics.get(key).kind]
        return self.metric_value(key, body.rounded_to_step(value, step))

    def derived_cell(self, kind: str, value: int | None) -> str:
        """A derived value (a trend) in the chart data table, to the display step of its kind."""
        if value is None:
            return self.column_cell(kind, None)
        return self.column_cell(kind, body.rounded_to_step(value, body.STEP_BY_KIND[kind]))

    def coherence_tag(self, verdict: body.Coherence) -> str:
        """The verdict's tag: « Cohérent », « À vérifier » (a flag) or « À savoir » (information)."""
        if verdict.state == body.COHERENT:
            return self._catalog.text("body.coherence.tag.coherent")
        return self._catalog.text("body.coherence.tag.flag" if verdict.is_flag else "body.coherence.tag.info")

    def coherence_change(self, verdict: body.Coherence) -> str:
        """The change the goal pair asks: « 15 kg à perdre, dont 14 kg de graisse. » when weight
        and fat both fall, else the neutral variant with the three signed changes."""
        if verdict.weight_change_g < 0 and verdict.fat_change_g < 0:
            return self._catalog.text(
                "body.coherence.change_loss",
                weight=self.mass(verdict.weight_change_g),
                fat=self.mass(verdict.fat_change_g),
            )
        return self._catalog.text(
            "body.coherence.change_other",
            weight=self.signed_mass(verdict.weight_change_g),
            fat=self.signed_mass(verdict.fat_change_g),
            lean=self.signed_mass(verdict.lean_change_g),
        )

    def signed_mass(self, grams: int, *, unit: bool = True) -> str:
        """A derived mass change with its sign (« + » / U+2212) to the display step
        (« 1,8 kg » signed; `unit=False`: the number only, for a table column)."""
        text = self.mass(grams) if unit else units.format(units.WEIGHT, self._mass_step(grams)).number_text
        return self._signed(grams, text)

    @staticmethod
    def _signed(value: float, text: str) -> str:
        """`text` prefixed with « + » or U+2212 by the sign of `value` (none for zero)."""
        return ("+" if value > 0 else units.MINUS_SIGN if value < 0 else "") + text

    @staticmethod
    def _mass_step(grams: float) -> int:
        return body.rounded_to_step(abs(grams), body.STEP_BY_KIND[units.WEIGHT])

    def coherence_text(self, verdict: body.Coherence) -> str:
        """The reason of a verdict with its numbers (D-112), from the state's catalog text."""
        text = self._catalog.text
        plausible = self.mass(verdict.plausible_g_per_month)
        if verdict.state == body.LEAN_GAIN_TOO_FAST:
            assert verdict.deadline is not None and verdict.required_g_per_month is not None
            return text(
                "body.coherence.lean_gain_too_fast",
                gain=self.mass(verdict.lean_change_g),
                date=self.local_date(verdict.deadline),
                rate=self.mass(verdict.required_g_per_month),
                plausible=plausible,
            )
        if verdict.state == body.LEAN_GAIN_NEEDS_TIME:
            return text(
                "body.coherence.lean_gain_needs_time",
                gain=self.mass(verdict.lean_change_g),
                months=verdict.min_months,
                plausible=plausible,
            )
        if verdict.state == body.LEAN_LOSS_LARGE:
            assert verdict.now is not None and verdict.goal is not None
            return text(
                "body.coherence.lean_loss_large",
                loss=self.mass(verdict.lean_change_g),
                now=self.mass(verdict.now.lean_g),
                goal=self.mass(verdict.goal.lean_g),
            )
        return text(f"body.coherence.{verdict.state}")

    # --- nutrition plans and exclusions (N4, docs/ui-spec.md "N4 — Strings")

    def plan_label(self, key: str) -> str:
        """The name of a nutrient as a plan target: « Énergie », « Sucres »."""
        return self._catalog.text(f"plan.nutrient.{key}")

    def plan_target(self, key: str, value: int) -> str:
        """A plan target as shown: « 2200 kcal », « ≤ 50 g » (cap), « ≥ 30 g » (minimum); the role
        is `domain.nutrition_plans.ROLES`, the value goes through `nutrient` (one formatter)."""
        text = self.nutrient(key, value)
        role = plans.ROLES[key]
        if role == plans.CAP:
            return self._catalog.text("plan.target_cap", value=text)
        if role == plans.MINIMUM:
            return self._catalog.text("plan.target_minimum", value=text)
        return text

    def plan_role(self, key: str) -> str:
        """The hint of a plan target: « Cible », « Plafond… », « Minimum… » (its role)."""
        return self._catalog.text(f"plan.role.{plans.ROLES[key]}")

    def plan_period(self, start: date, end: date | None) -> str:
        """« du 01/01/2027 au 31/03/2027 », « depuis le 01/01/2027 » for an open end."""
        first = self.local_date(start.isoformat())
        if end is None:
            return self._catalog.text("plan.period_since", start=first)
        return self._catalog.text("plan.period_between", start=first, end=self.local_date(end.isoformat()))

    def plan_title(self, plan: PlanView) -> str:
        """The name of a plan, else its period."""
        return plan.name or self.plan_period(plan.start, plan.end)

    def plan_targets_text(self, plan: PlanView) -> str:
        """Every target of a plan on one line: « 2200 kcal · ≤ 50 g sucres · ≥ 30 g fibres »."""
        parts = [
            self.plan_target(key, value)
            if key == "energy"
            else f"{self.plan_target(key, value)} {self.plan_label(key).lower()}"
            for key, value in plan.targets.items()
            if value is not None
        ]
        return VALUE_SEPARATOR.join(parts)

    def plan_progress(self, judged: Judgement) -> str:
        """« 1640 / 2200 kcal », « 58 / ≤ 50 g »: the amount eaten (number only) and the target."""
        eaten = units.format(foods.nutrient_kind(judged.key), judged.eaten).number_text
        target = self.plan_target(judged.key, judged.target)
        return self._catalog.text("plan.progress", eaten=eaten, target=target)

    def judgement(self, judged: Judgement) -> str:
        """The state of a judged nutrient with its amount: « Restant : 560 kcal »."""
        amount = self.nutrient(judged.key, judged.amount)
        return self._catalog.text(f"judgement.{judged.state}", amount=amount)

    # --- macro charts (N7)

    def macro_day_label(self, local_date_text: str) -> str:
        """A day of the week table and tooltip: « lun. 14/12 »."""
        return self._catalog.text(
            "macros.chart.day_label",
            weekday=self.weekday(local_date_text),
            date=self.short_date(local_date_text),
        )

    def period_state(self, day: DayMacros) -> str:
        """The state key of a day: `empty` (no entry), `complete` or `open` (`macros.state.*`)."""
        if day.eaten is None:
            return "empty"
        return "complete" if day.complete else "open"

    def state_text(self, day: DayMacros) -> str:
        """The state of a day as words: « terminée », « non terminée », « sans saisie »."""
        return self._catalog.text(f"macros.state.{self.period_state(day)}")

    def month_mark(self, day: DayMacros) -> str:
        """The mark of a month cell: « ✓ » complete, « … » open, nothing without an entry."""
        state = self.period_state(day)
        return "" if state == "empty" else self._catalog.text(f"food_log.month_mark.{state}")

    def entry_days_text(self, count: int) -> str:
        """« Sur 2 jours avec saisie »: the divisor of an eaten-only daily average."""
        number = "one" if count == 1 else "other"
        return self._catalog.text(f"food_log.period.average_entry_days.{number}", count=count)

    def day_macros_line(self, amounts: Amounts) -> str:
        """The three macros eaten on a day: « P 120 g · G 200 g · L 60 g », « partiel » after an
        incomplete one (N10)."""
        pieces = []
        for key in QUICK_MACROS:
            text = self._quick_macros(
                Nutrients.from_mapping({key: amounts.values[key]}), "food_log.quick_macro"
            )
            if key in amounts.incomplete:
                text += " " + self._catalog.text("food_log.partial")
            pieces.append(text)
        return "".join(pieces).removeprefix(VALUE_SEPARATOR)

    def month_cell(self, day: DayMacros) -> str:
        """The accessible name of a month grid cell: « mar. 15/12 : 1 850 kcal, non terminée »."""
        label = self.macro_day_label(day.local_date.isoformat())
        if day.eaten is None:
            return self._catalog.text("food_log.month_cell_empty", date=label)
        return self._catalog.text(
            "food_log.month_cell",
            date=label,
            energy=self.nutrient("energy", day.eaten.values["energy"]),
            state=self.state_text(day),
        )

    def view_switch(self, current: str, anchor: date) -> list[tuple[str, str, str | None]]:
        """The « Jour · Semaine · Mois » switch of the day log (D-371): (key, label, href) with no
        href for the current view; the targets are those of `anchor`'s day, week and month."""
        week_start = monday(anchor)
        targets: dict[str, str | None] = {
            "day": f"/nutrition/{anchor.isoformat()}",
            "week": f"/nutrition/semaine/{week_start.isoformat()}" if week_fits(week_start) else None,
            "month": f"/nutrition/mois/{month_text(anchor)}",
        }
        return [
            (key, self._catalog.text(f"food_log.view.{key}"), None if key == current else href)
            for key, href in targets.items()
        ]

    def month_path_text(self, day: date) -> str:
        """The `YYYY-MM` text of a day's month, for month links (`domain.timestamps.month_text`)."""
        return month_text(day)

    def month_legend(self) -> str:
        """The legend of the month grid marks, built from the `food_log.month_mark.*` marks."""
        return self._catalog.text(
            "food_log.month_legend",
            complete=self._catalog.text("food_log.month_mark.complete"),
            open=self._catalog.text("food_log.month_mark.open"),
        )

    def macro_basis(self, total: PeriodTotal) -> str:
        """What a period (week or month) total counts: « Sur 4 jours avec saisie et cible · 1 journée
        non terminée »; empty when no day counted."""
        return self._basis("macros.week_basis", total.counted, total.open_days)

    def maintenance_basis(self, total: MaintenanceTotal) -> str:
        """The same line against maintenance: « Sur 5 jours avec saisie et maintenance » (N13)."""
        return self._basis("macros.maintenance.basis", total.counted, total.open_days)

    def _basis(self, key: str, counted: int, open_days: int) -> str:
        if not counted:
            return ""
        number = "one" if counted == 1 else "other"
        parts = [self._catalog.text(f"{key}.{number}", count=counted)]
        if open_days:
            number = "one" if open_days == 1 else "other"
            parts.append(self._catalog.text(f"macros.week_open_days.{number}", count=open_days))
        return " · ".join(parts)

    def progress_days(self, line: str, count: int) -> str:
        """A day count line of « Avancement de la semaine » (`basis` or `row_days`, N12)."""
        number = "one" if count < 2 else "other"
        return self._catalog.text(f"macros.progress.{line}.{number}", count=count)

    def macro_excluded(self, days: Sequence[date]) -> str:
        """The weekdays left out of a total: « sam., dim. »."""
        return ", ".join(self.weekday(day.isoformat()) for day in days)

    def exclusion_kind(self, key: str) -> str:
        """« Refusé », « À limiter »."""
        return self._catalog.text(f"exclusion_kind.{key}")

    def exclusion_tag(self, match: Match) -> str:
        """The tag of an excluded food: « Refusé », « À limiter »."""
        return self.exclusion_kind(match.kind)

    def exclusion_chip(self, match: Match) -> str:
        """The warning added to a chip's spoken label: « Aliment refusé. »."""
        return self._catalog.text(f"food_log.chip_excluded.{match.kind}")

    def exclusion_entry(self, match: Match) -> str:
        """The warning added to an entry's spoken label: « aliment refusé »."""
        return self._catalog.text(f"food_log.entry_excluded.{match.kind}")

    def exclusion_warning(self, match: Match) -> str:
        """The note of the quantity form: « Aliment refusé. Vous pouvez l'ajouter quand même. »."""
        return self._catalog.text(f"exclusion.warning.{match.kind}")

    def exclusion_added(self, match: Match) -> str:
        """The warning appended to the announcement of a logged food: « Attention : aliment refusé. »."""
        return self._catalog.text(f"food_log.added_excluded.{match.kind}")

    def exclusion_heading(self, kind: str) -> str:
        """The heading of an exclusion list: « Refusés », « À limiter »."""
        return self._catalog.text(f"exclusions.{kind}_heading")

    def exclusion_via(self, match: Match) -> str:
        """« contient : Lardons » when the food is hit through an ingredient, else empty."""
        return self._catalog.text("exclusion.tag_via", name=match.via) if match.via else ""

    # --- energy (E1, docs/architecture/2026-12-16-e1-energy.md "UI design")

    def kcal(self, value: int | None) -> str:
        """Whole kcal as « 1860 kcal »; « — » when unknown."""
        return "—" if value is None else self.value(units.ENERGY, value)

    def energy_formula(self, basal: Basal) -> str:
        """The basal and how it was obtained: formula, inputs and their dates (D-173)."""
        inputs = basal.inputs
        kcal = self.kcal(basal.kcal)
        if basal.formula == energy.KATCH_MCARDLE:
            return self._catalog.text(
                "energy_formula.katch_mcardle",
                kcal=kcal,
                lean=self.value(units.WEIGHT, int(inputs["lean_g"])),
                weight_date=self.short_date(str(inputs["weight_on"])),
                fat_date=self.short_date(str(inputs["body_fat_on"])),
            )
        return self._catalog.text(
            "energy_formula.mifflin_st_jeor",
            kcal=kcal,
            weight=self.value(units.WEIGHT, int(inputs["weight_g"])),
            height=units.format(units.LENGTH, int(inputs["height_mm"])).number_text,
            age=inputs["age"],
            sex=self._catalog.text(f"profile.sex.{inputs['sex']}"),
        )

    def sedentary_line(self, factor: int, kcal: int | None) -> str:
        """« x 1,20 (sédentaire) = 2232 kcal »."""
        return self._catalog.text(
            "energy.sedentary_line",
            factor=units.decimal_text(factor, 2, keep_zeros=True),
            kcal=self.kcal(kcal),
        )

    def energy_method(self, key: str, met_tenths: int | None, *, default: bool = False) -> str:
        """The detail line of an exercise's energy: « Énergie : MET 3,5 (catégorie) »."""
        met = "" if met_tenths is None else energy.met_text(met_tenths)
        return self._catalog.text(f"energy_method.detail.{'default' if default else key}", met=met)

    def energy_defaults(self) -> str:
        """The category default METs: « musculation 3,5 · poids du corps 3,8 · … »."""
        return VALUE_SEPARATOR.join(
            f"{self._catalog.text(f'exercise.category.{category}').lower()} {energy.met_text(tenths)}"
            for category, tenths in energy.CATEGORY_DEFAULT_MET_TENTHS.items()
        )

    def met_bounds(self) -> dict[str, str]:
        """The MET range as display texts, for the field hint."""
        low, high = energy.MET_RANGE_TENTHS
        return {
            "min": energy.met_text(low),
            "max": energy.met_text(high),
        }

    def exercise_energy_text(self, item: ExerciseEnergy) -> str:
        """How one exercise's gross kcal came out: « Course : 100 kg x 8 km x 1 kcal = 800 kcal »."""
        gross = self.kcal(None if item.gross_exact is None else energy.round_kcal(item.gross_exact))
        weight = "—" if item.weight_g is None else self.value(units.WEIGHT, item.weight_g)
        if item.method == energy.NONE:
            return self._catalog.text("energy_method.line.none", name=item.name)
        if item.method == energy.PER_KM:
            return self._catalog.text(
                "energy_method.line.per_km",
                name=item.name,
                weight=weight,
                distance=self.value(units.DISTANCE, item.distance_m),
                gross=gross,
            )
        return self._catalog.text(
            "energy_method.line.met",
            name=item.name,
            met=energy.met_text(item.met_tenths or 0),
            weight=weight,
            duration=self.duration_compact(item.duration_s),
            gross=gross,
        )

    def session_energy_origin(self, result: SessionEnergy) -> str:
        """« estimée », « mesurée · Appareil » or « mesurée · origine inconnue »."""
        if result.origin == energy.ESTIMATED:
            return self._catalog.text("energy.origin.estimated")
        if result.source is None:
            return self._catalog.text("energy.origin.measured")
        return self._catalog.text("energy.origin.measured_source", source=self.energy_source(result.source))

    def energy_source(self, key: str) -> str:
        """« Appareil », « Saisie manuelle »."""
        return self._catalog.text(f"energy.source.{key}")

    def session_energy_how(self, result: SessionEnergy, title: str) -> list[str]:
        """The sentences of « Comment c'est calculé » for one session: each exercise's formula, the
        measured replacement, and the resting share subtracted."""
        lines = [self.exercise_energy_text(item) for item in result.exercises if item.missing is None]
        rest = (
            None
            if result.resting is None or result.net is None
            else self._catalog.text(
                "energy.rest_deducted", resting=self.kcal(result.resting), net=self.kcal(result.net)
            )
        )
        if result.origin == energy.MEASURED:
            line = self._catalog.text(
                "energy.measured_line",
                kcal=self.kcal(result.gross),
                source=self.session_energy_origin(result),
                estimate=self.kcal(result.estimate),
            )
            if rest:
                line = self._catalog.text("energy.with_rest", line=line, rest=rest)
            return [self._catalog.text("energy.how_session", title=title, line=line)]
        if lines and rest:
            lines[-1] = self._catalog.text("energy.with_rest", line=lines[-1], rest=rest)
        return lines

    def session_row_text(self, result: SessionEnergy, title: str) -> str:
        """« Course (1 h) : 800 kcal brut, 707 kcal net »."""
        net = self.kcal(result.net) if result.net is not None else self._catalog.text("energy.net_unknown")
        return self._catalog.text(
            "energy.session_row",
            title=title,
            duration=self.duration_compact(result.duration_s),
            gross=self.kcal(result.gross),
            net=net,
        )

    def balance_text(self, balance: int | None) -> str:
        """« déficit de 1089 kcal », « excédent de … », « à l'équilibre »; « — » when unknown."""
        if balance is None:
            return "—"
        if balance == 0:
            return self._catalog.text("energy.balanced")
        key = "energy.deficit" if balance < 0 else "energy.surplus"
        return self._catalog.text(key, kcal=self.kcal(abs(balance)))

    def energy_profile_note(self, keys: Sequence[str]) -> str:
        """« Profil incomplet : taille, sexe. »"""
        fields = ", ".join(self._catalog.text(f"energy.profile_field.{key}") for key in keys)
        return self._catalog.text("energy.missing.profile", fields=fields)

    def energy_missing_distance(self, name: str) -> str:
        """« Course : distance manquante. »"""
        return self._catalog.text("energy.missing.distance", name=name)

    # --- goal progress and forecast (G1, docs/architecture/2026-12-16-g1-goal-progress.md "UI design")

    def goal_current(self, goal: GoalView, progress: GoalProgress) -> str:
        """The current value of a goal at the display step (a trend through its step, else as is)."""
        assert progress.current is not None
        if progress.basis == progress_rules.TREND:
            return self.derived_metric_value(goal.metric_key, progress.current)
        return self.metric_value(goal.metric_key, progress.current)

    def goal_gap_amount(self, goal: GoalView, progress: GoalProgress) -> str:
        """What remains to the target as an amount (« 15,0 kg »); empty when met or without value."""
        found = progress.gap
        if found is None or found.met:
            return ""
        if progress.basis == progress_rules.TREND:
            return self.derived_metric_value(goal.metric_key, found.amount)
        return self.metric_value(goal.metric_key, found.amount)

    def goal_gap(self, goal: GoalView, progress: GoalProgress) -> str:
        """« reste 15,0 kg » (empty when the target is met or there is no value)."""
        amount = self.goal_gap_amount(goal, progress)
        return self._catalog.text("goal.progress.remaining", amount=amount) if amount else ""

    def no_value_text(self, goal: GoalView) -> str:
        """Why a goal has no value: no qualifying set of the minimum distance, else no value."""
        if goal.min_distance_m is not None:
            distance = self.value(units.DISTANCE, goal.min_distance_m)
            return self._catalog.text("goal.progress.no_qualifying_set", distance=distance)
        return self._catalog.text("goal.progress.no_value")

    def logged_set_text(self, item: LoggedSet) -> str:
        """The distance and duration of a logged cardio set: « 1:01:40 · 10,0 km »."""
        values = {"duration": item.duration_s, "distance": item.distance_m}
        return self.set_text(SetFacts(item.type, {k: v for k, v in values.items() if v}), ())

    def estimate_source(self, item: LoggedSet) -> str:
        """The set an estimate comes from: « 5 x 85 kg »."""
        weight = self.value(units.WEIGHT, item.weight_g or 0)
        return self._catalog.text("session.set.reps_weight", reps=item.reps, weight=weight)

    def progress_basis(self, goal: GoalView, progress: GoalProgress) -> str:
        """The current value with how it was obtained: « 100,0 kg (tendance) », « 95,0 kg mesuré
        le 03/11 », « 99,2 kg estimé (Epley) : 5 x 85 kg le 12/11 », a best set, a days average."""
        text, basis = self._catalog.text, progress.basis
        value = self.goal_current(goal, progress)
        date_text = self.local_date(progress.as_of) if progress.as_of else ""
        if basis in (progress_rules.TREND, progress_rules.RAW):
            return text(f"goal.basis.{basis}", value=value)
        if basis == progress_rules.MEASURED:
            return text("goal.basis.measured", value=value, date=date_text)
        if basis == progress_rules.ESTIMATED:
            return self.estimate_text(progress)
        if basis == progress_rules.BEST_SET:
            assert progress.best_set is not None
            return text("goal.basis.best_set", set=self.logged_set_text(progress.best_set), date=date_text)
        assert progress.days is not None
        key = "goal.basis.days_average." + ("one" if progress.days.judged < 2 else "other")
        return text(key, value=value, days=progress.days.judged)

    def estimate_text(self, progress: GoalProgress) -> str:
        """« 99,2 kg estimé (Epley) : 5 x 85 kg le 12/11 » for the estimate behind a 1RM goal."""
        assert progress.estimate is not None and progress.formula is not None
        source = progress.estimate.source
        return self._catalog.text(
            "goal.basis.estimated",
            value=self.value(units.WEIGHT, progress.estimate.value_g),
            formula=self.formula(progress.formula),
            set=self.estimate_source(source),
            date=self.local_date(source.local_date),
        )

    def goal_line(self, goal: GoalView, progress: GoalProgress) -> str:
        """The second line of a goal row: the current value and how it was obtained; a best set
        is preceded by the value it gives."""
        text = self.progress_basis(goal, progress)
        if progress.basis == progress_rules.BEST_SET:
            return VALUE_SEPARATOR.join((self.goal_current(goal, progress), text))
        return text

    def _long_date(self, day: date, *, year: bool) -> str:
        name = self._catalog.text(MONTH_KEYS[day.month - 1])
        return f"{day.day} {name} {day.year}" if year else f"{day.day} {name}"

    def eta_text(self, eta: Eta) -> str:
        """The ETA range « entre le 3 mars et le 20 avril 2027 », or the state in words."""
        if eta.state != forecast.RANGE:
            return self._catalog.text(f"forecast.state.{eta.state}")
        assert eta.earliest is not None and eta.latest is not None
        same_year = eta.earliest.year == eta.latest.year
        return self._catalog.text(
            "forecast.eta_range",
            earliest=self._long_date(eta.earliest, year=not same_year),
            latest=self._long_date(eta.latest, year=True),
        )

    def eta_weeks(self, eta: Eta) -> str:
        """« dans 25 à 42 semaines » (days rounded up to weeks); empty without a range."""
        if eta.days_min is None or eta.days_max is None:
            return ""
        return self._catalog.text("forecast.eta_weeks", min=eta.weeks_min, max=eta.weeks_max)

    def rate_value(self, rate: Rate) -> str:
        """A signed daily balance: « -532 kcal/j »."""
        return self.balance_rate(rate.rounded_kcal_per_day)

    def balance_rate(self, kcal: int) -> str:
        """A signed kcal per day: « -572 kcal/j », « +300 kcal/j »."""
        number = units.format(units.ENERGY, abs(kcal)).number_text
        return self._catalog.text(
            "forecast.rate_negative" if kcal < 0 else "forecast.rate_positive", kcal=number
        )

    # --- logged energy balance of a goal (N8, D-343)

    def signed_kcal(self, kcal: int) -> str:
        """Whole kcal with sign and grouping, no unit: « 14 000 » signed, « 0 »."""
        number = units.format(units.ENERGY, abs(kcal)).number_text
        return self._signed(kcal, number)

    def balance_gap(self, scope: str, judged: Judgement) -> str:
        """The week (`scope` `week`) or per counted day (`average`) energy against the target:
        « Semaine : dépassé de 400 kcal (écart +400 kcal) » (N11, D-402)."""
        return self._catalog.text(
            f"macros.balance.{scope}.{judged.state}",
            kcal=self.kcal(judged.amount),
            signed=self.signed_kcal(judged.eaten - judged.target),
        )

    def maintenance_gap(self, scope: str, total: MaintenanceTotal) -> str:
        """The week (`scope` `week`) or per counted day (`average`) energy against maintenance:
        « Semaine : déficit de 2100 kcal (bilan -2100 kcal) » (N13); call with a counted day."""
        value = total.balance if scope == "week" else total.average
        assert value is not None
        return self._catalog.text(
            f"macros.maintenance.{scope}",
            balance=self.balance_text(value),
            signed=self.signed_kcal(value),
        )

    def balance_summary(self, found: CumulativeBalance) -> str:
        """The verdict line: deficit, surplus or an even balance, with the estimated fat change."""
        if found.total_kcal == 0:
            return self._catalog.text("goal.balance.even")
        key = "deficit" if found.total_kcal < 0 else "surplus"
        return self._catalog.text(
            f"goal.balance.{key}",
            kcal=self.signed_kcal(found.total_kcal),
            mass=self.signed_mass(found.estimated_g),
        )

    def balance_counted(self, page: GoalBalance) -> str:
        """« sur 20 jours comptés du 21/11 au 19/12 » (the goal's range)."""
        count = page.balance.counted
        return self._catalog.text(
            "goal.balance.counted_range." + ("one" if count < 2 else "other"),
            count=count,
            first=self.short_date(page.first.isoformat()),
            last=self.short_date((page.last or page.first).isoformat()),
        )

    def balance_uncounted(self, found: CumulativeBalance) -> str:
        """« 8 jours non comptés : 6 non marqués complets, … » (zero reasons left out); empty when
        every day counts."""
        total = found.uncounted_total
        if total == 0:
            return ""
        reasons = ", ".join(
            self._catalog.text(
                f"goal.balance.reason.{reason}." + ("one" if found.uncounted[reason] < 2 else "other"),
                count=found.uncounted[reason],
            )
            for reason in (forecast.INCOMPLETE, forecast.NO_INTAKE, forecast.NO_EXPENDITURE)
            if found.uncounted.get(reason)
        )
        return self._catalog.text(
            "goal.balance.uncounted." + ("one" if total < 2 else "other"), count=total, reasons=reasons
        )

    def balance_reason(self, reason: str) -> str:
        """The table text of an uncounted day: « Non marqué complet », « Énergie partielle »…"""
        return self._catalog.text(f"goal.balance.row.{reason}")

    def measured_change(self, change: body.Change) -> str:
        """The latest signed change of a measured series: signed, « 1,2 kg » with its sign."""
        return self.signed_mass(change.points[-1].value if change.points else 0)

    def measured_span(self, change: body.Change) -> str:
        """« entre le 21/11 et le 18/12 »: from the baseline to the last reading day."""
        last = change.points[-1].local_date if change.points else change.baseline.local_date
        return self._catalog.text(
            "goal.balance.measured_span",
            first=self.short_date(change.baseline.local_date),
            last=self.short_date(last),
        )

    def rate_text(self, rate: Rate) -> str:
        """The rate and its source: « bilan moyen -632 kcal/j sur 9 jours complets » or the plan's."""
        value = self.rate_value(rate)
        if rate.source == forecast.RECENT:
            return self._catalog.text("forecast.source.recent", rate=value, days=rate.days)
        return self._catalog.text("forecast.source.plan", rate=value)

    def eta_how(self, goal: GoalView, eta: Eta, reliability: Reliability) -> list[str]:
        """The lines under « Comment c'est calculé »: the rule, the rate and its source, the band,
        the reliability."""
        text = self._catalog.text
        lines = [
            text(
                "forecast.rule",
                kcal_per_kg=units.format(units.ENERGY, forecast.KCAL_PER_KG).number_text,
                remaining=self.derived_metric_value(goal.metric_key, eta.remaining_g),
                kcal=self.kcal(eta.kcal_needed),
            )
        ]
        if eta.rate is not None:
            lines.append(text("forecast.rate_line", rate=self.rate_text(eta.rate)))
        lines.append(text("forecast.band", percent=forecast.BAND_PERCENT))
        lines.append(
            text("forecast.reliability_rule", window=reliability.window, minimum=reliability.minimum)
        )
        return lines

    def reliability(self, found: Reliability) -> str:
        """« 9 jours complets sur 14 » (« 1 jour complet sur 14 »)."""
        key = "reliability.text." + ("one" if found.complete < 2 else "other")
        return self._catalog.text(key, complete=found.complete, window=found.window)

    def reliability_hint(self, found: Reliability) -> str:
        """« minimum 7 »."""
        return self._catalog.text("reliability.hint", minimum=found.minimum)

    def adherence_text(self, item: NutrientAdherence) -> str:
        """« Énergie : 4 jours sur 5 »."""
        key = "adherence.text." + ("one" if item.met < 2 else "other")
        return self._catalog.text(key, nutrient=self.plan_label(item.key), met=item.met, judged=item.judged)

    def adherence_rule(self) -> str:
        """The rule of « dans la cible », with its tolerance."""
        return self._catalog.text("adherence.rule", percent=progress_rules.TARGET_TOLERANCE_PERCENT)

    def adherence_line(self, items: Sequence[NutrientAdherence]) -> str:
        """The adherences of the window on one line, joined by « · »."""
        return VALUE_SEPARATOR.join(self.adherence_text(item) for item in items)

    def days_met_text(self, days: NutritionDays) -> str:
        """« 5 jours sur 9 dans la cible » for a legacy nutrition goal."""
        key = "goal.progress.days_met." + ("one" if days.met < 2 else "other")
        return self._catalog.text(key, met=days.met, judged=days.judged)
