import pytest

from upkeep.domain.catalog import FieldKind, FieldParams
from upkeep.domain.indicators import Series
from upkeep.domain.macros import MaintenanceTotal
from upkeep.domain.sessions import SessionField
from upkeep.domain.templates import Target
from upkeep.domain.vocabulary import CORE_QUANTITIES
from upkeep.services.progress import Evolution
from upkeep.services.sessions import FieldInfo
from upkeep.web.app import CATALOG
from upkeep.web.display import QUANTITY_KEYS, Display
from upkeep.web.locale import load_catalog


def test_every_core_quantity_has_a_word() -> None:
    catalog = load_catalog(CATALOG)
    show = Display(catalog)
    assert set(QUANTITY_KEYS) == set(CORE_QUANTITIES)
    for quantity in CORE_QUANTITIES:
        assert show.quantity(quantity) == catalog.text(QUANTITY_KEYS[quantity])
        assert show.quantity(quantity) != QUANTITY_KEYS[quantity]


NBSP = "\u00a0"
TIMES = f"{NBSP}\u00d7{NBSP}"
EN_DASH = "\u2013"


@pytest.mark.parametrize(
    ("target", "text"),
    [
        (Target(sets=4, note="par côté"), f"Séries{NBSP}: 4 · par côté"),
        (Target(sets=20, reps_min=1, reps_max=100), f"20{TIMES}1{EN_DASH}100"),
        (
            Target(sets=2, duration_s=90, distance_m=400, reps_min=5, reps_max=5),
            f"2{TIMES}1{NBSP}min{NBSP}30 / 400{NBSP}m / 5",
        ),
        (Target(duration_s=86400), f"24{NBSP}h"),
        (Target(duration_s=59), f"59{NBSP}s"),
        (Target(duration_s=3660), f"1{NBSP}h{NBSP}01"),
    ],
)
def test_target_text_edges(target: Target, text: str) -> None:
    assert Display(load_catalog(CATALOG)).target(target) == text


# --- the food log (N3)


@pytest.mark.parametrize(
    ("hundredths", "text"),
    [
        (100, "1 portion"),
        (150, "1,5 portion"),
        (50, "0,5 portion"),
        (200, "2 portions"),
        (25, "0,25 portion"),
    ],
)
def test_servings_text(hundredths: int, text: str) -> None:
    assert Display(load_catalog(CATALOG)).servings(hundredths) == text


def test_meal_precision_quantity_and_day_title() -> None:
    from datetime import date

    show = Display(load_catalog(CATALOG))
    assert [show.meal(k) for k in ("breakfast", "lunch", "snack", "dinner")] == [
        "Petit-déjeuner", "Déjeuner", "Collation", "Dîner",
    ]  # fmt: skip
    assert (show.precision("weighed"), show.precision("estimated")) == ("Pesé", "Estimé")
    assert show.entry_quantity(200, None) == f"200{NBSP}g"
    assert show.entry_quantity(None, 150) == "1,5 portion"
    assert show.day_title(date(2026, 12, 16)) == "Mercredi 16 décembre 2026"
    assert show.day_title(date(2026, 1, 1)) == "Jeudi 1 janvier 2026"


def test_amount_and_energy_of_partial_totals() -> None:
    from upkeep.domain.foods import UNKNOWN, Nutrients, amounts

    show = Display(load_catalog(CATALOG))
    known = amounts([(Nutrients.from_mapping({"energy": 116}), 200)])
    assert show.amount("energy", known) == f"232{NBSP}kcal"
    assert show.energy_of(known) == f"232{NBSP}kcal"
    nothing = amounts([(UNKNOWN, 0)])
    assert show.energy_of(nothing) == "inconnu"


# --- thousands separator (D-200)

NNBSP = "\u202f"


def _show() -> Display:
    return Display(load_catalog(CATALOG))


def test_years_are_not_grouped() -> None:
    from datetime import date

    show = _show()
    assert show.local_date("2026-11-03") == "03/11/2026"
    assert show.day_title(date(2026, 11, 3)) == "Mardi 3 novembre 2026"
    assert NNBSP not in show.day_title(date(2026, 11, 3))


def test_number_cell_and_target_group() -> None:
    show = _show()
    assert show.number(12345) == f"12{NNBSP}345"
    assert show.number(999) == "999"
    assert show.cell("int", 1000) == f"1{NNBSP}000"
    assert show.target(Target(reps_min=1000, reps_max=1000)).startswith(f"1{NNBSP}000")


def test_kcal_and_rates_group() -> None:
    show = _show()
    assert show.kcal(2200) == f"2{NNBSP}200\u00a0kcal"
    assert show.kcal(999) == "999\u00a0kcal"
    assert show.balance_rate(-1234) == show.balance_rate(-1234).replace("1234", f"1{NNBSP}234")
    assert f"1{NNBSP}234" in show.balance_rate(-1234) and "1234" not in show.balance_rate(-1234)


def test_said_groups_a_big_quantity() -> None:
    show = _show()
    assert f"1{NNBSP}250" in show.said("riz", 1250.0, "g")
    assert "1,5" in show.said("riz", 1.5, "kg")


def test_said_writes_a_tiny_or_long_quantity_in_full() -> None:
    """The model's decimal is written as it is, never with an exponent or rounded to 6 digits."""
    show = _show()
    assert "0,00001 g" in show.said("sel", 0.00001, "g")
    assert f"1{NNBSP}234{NNBSP}567,5" in show.said("eau", 1234567.5, "g")
    assert "0,0000001" in show.said("x", 1e-7, None)


def test_servings_text_groups() -> None:
    assert f"1{NNBSP}000" in _show().servings(100_000)


def test_report_reps_are_grouped_like_every_number() -> None:
    """D-200: a dictated « 1 000 » reps reads with the narrow no-break space."""
    from upkeep.domain.session_report import ReportedSets
    from upkeep.services.session_text import Reason

    show = Display(load_catalog(CATALOG))
    assert show.report_line(ReportedSets(reps=1000)) == "1\u202f000"
    assert "1\u202f000" in show.report_line(ReportedSets(count=2, reps=1000))
    reason = Reason("not_recorded", {"quantity": "reps", "value": 1000, "exercise": "Gainage"})
    assert "1\u202f000 " in show.report_reason(reason)


# --- portion counts (N6, D-314)


@pytest.mark.parametrize(
    ("args", "text"),
    [
        ((200, None, "un bol", 100), f"un bol · 200{NBSP}g"),
        ((200, None, "un bol", None), f"un bol · 200{NBSP}g"),
        ((400, None, "un bol", 200), f"2 \u00d7 un bol · 400{NBSP}g"),
        ((300, None, "un bol", 150), f"1,5 \u00d7 un bol · 300{NBSP}g"),
        ((200, None, None, None), f"200{NBSP}g"),
        ((None, 150, None, None), "1,5 portion"),
    ],
)
def test_entry_quantity_reads_the_count(
    args: tuple[int | None, int | None, str | None, int | None], text: str
) -> None:
    show = Display(load_catalog(CATALOG))
    grams, servings, label, count = args
    assert show.entry_quantity(grams, servings, label, count) == text


def test_count_shows_hundredths_as_a_decimal() -> None:
    show = Display(load_catalog(CATALOG))
    assert (show.count(150), show.count(200), show.count(50)) == ("1,5", "2", "0,5")


def test_evolution_texts() -> None:
    catalog = load_catalog(CATALOG)
    show = Display(catalog)
    field = SessionField("var_1", FieldKind("decimal", 1), FieldParams(), variable_id=1)
    data = Evolution((), {1: FieldInfo(field, "Hauteur", "cran")})
    core = {key: Series(key, kind, ()) for key, kind in (("sets", "int"), ("top_load", "weight"))}
    total = Series("total_duration", "duration", ())
    distance = Series("total_distance", "distance", ())
    height = Series("var_1", "decimal", (), scale=1, variable_id=1)

    assert show.evolution_label(core["top_load"], data) == catalog.text("progress.evolution.series.top_load")
    assert show.evolution_value(core["sets"], 3, data) == "3"
    assert show.evolution_value(core["top_load"], 72500, data) == f"72,5{NBSP}kg"
    assert show.evolution_value(total, 1800, data) == f"30{NBSP}min"
    assert show.evolution_value(distance, 5200, data) == f"5,2{NBSP}km"
    assert show.evolution_value(height, 75, data) == f"7,5{NBSP}cran"
    assert (show.evolution_axis(height, data), show.evolution_unit(height, data)) == ("Hauteur", "cran")
    assert show.evolution_unit(core["sets"], data) is None
    assert show.evolution_unit(total, data) is None


@pytest.mark.parametrize(
    ("scope", "eaten", "text"),
    [
        ("week", 2600, "Semaine : dépassé de 400 kcal (écart +400 kcal)"),
        ("week", 800, "Semaine : restant 1400 kcal (écart \u22121400 kcal)"),
        ("week", 2200, "Semaine : restant 0 kcal (écart 0 kcal)"),
        ("average", 2280, "Par jour compté : dépassé de 80 kcal (écart +80 kcal)"),
        ("average", 2120, "Par jour compté : restant 80 kcal (écart \u221280 kcal)"),
    ],
)
def test_balance_gap_names_the_state_and_signs_the_net(scope: str, eaten: int, text: str) -> None:
    from upkeep.domain.nutrition_plans import Judgement

    state, amount = ("remaining", 2200 - eaten) if eaten <= 2200 else ("exceeded", eaten - 2200)
    judged = Judgement("energy", "target", 2200, eaten, state, amount, False)
    found = Display(load_catalog(CATALOG)).balance_gap(scope, judged)
    assert found.replace("\u202f", "").replace(NBSP, " ") == text


def _maintenance(balance: int | None, counted: int, open_days: int = 0) -> MaintenanceTotal:
    average = None if balance is None else round(balance / counted)
    return MaintenanceTotal(balance, average, counted, open_days, False, (), ())


def test_maintenance_basis_counts_days_and_open_days() -> None:
    show = _show()
    assert show.maintenance_basis(_maintenance(None, 0)) == ""
    assert show.maintenance_basis(_maintenance(-300, 1)) == "Sur 1 jour avec saisie et maintenance"
    assert show.maintenance_basis(_maintenance(-2100, 5, 1)) == (
        "Sur 5 jours avec saisie et maintenance · 1 journée non terminée"
    )


def test_maintenance_gap_gives_the_week_and_the_average() -> None:
    show = _show()
    total = _maintenance(-2100, 5)
    week = show.maintenance_gap("week", total).replace("\u202f", " ").replace("\u00a0", " ")
    average = show.maintenance_gap("average", total).replace("\u202f", " ").replace("\u00a0", " ")
    assert week.startswith("Semaine : ") and week.endswith("(bilan \u22122 100 kcal)")
    assert average.startswith("Par jour compté : ") and average.endswith("(bilan \u2212420 kcal)")
