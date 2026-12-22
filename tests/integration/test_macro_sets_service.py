"""N9 `services/macro_sets` and the set side of `services/food_log` (D-350 to D-355): CRUD, live-only
name uniqueness, loggable order, `log_set` (count, rounding, label, link), the quick « save as set »
in one transaction, the link kept or cleared on edit, the count form without a write."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest
import sqlalchemy as sa
from sqlalchemy.engine import Engine

from upkeep.domain.catalog import CatalogError
from upkeep.domain.errors import NotFoundError
from upkeep.services import food_log, macro_sets
from upkeep.services.food_log import QuickInput
from upkeep.services.macro_sets import MacroSetForm
from upkeep.storage import schema

USER = 1
OTHER = 2
NOW = datetime(2026, 11, 3, 18, 4, 5, tzinfo=UTC)
TODAY = date(2026, 11, 3)
PIZZA = {
    "energy": "1100",
    "protein": "45",
    "carbohydrate": "120,5",
    "fat": "50",
    "salt": "2,3",
}


def make(
    engine: Engine,
    name: str = "Pizza 4 fromages",
    nutrients: dict[str, str] | None = None,
    now: datetime = NOW,
    user: int = USER,
) -> int:
    return macro_sets.create(engine, user, MacroSetForm(name, nutrients or PIZZA), now)


def codes(call: object) -> set[tuple[str, str]]:
    assert callable(call)
    with pytest.raises(CatalogError) as caught:
        call()
    return {(p.field, p.code) for p in caught.value.problems}


def quick_rows(engine: Engine) -> list[sa.Row]:
    with engine.connect() as connection:
        return list(connection.execute(sa.select(schema.quick_entry).order_by(schema.quick_entry.c.id)))


def set_rows(engine: Engine) -> list[sa.Row]:
    with engine.connect() as connection:
        return list(connection.execute(sa.select(schema.macro_set).order_by(schema.macro_set.c.id)))


# --- services/macro_sets


def test_create_get_list_and_the_amounts(migrated_engine: Engine) -> None:
    set_id = make(migrated_engine)
    view = macro_sets.get(migrated_engine, USER, set_id)
    assert (view.name, view.archived) == ("Pizza 4 fromages", False)
    assert view.nutrients.of("energy") == 1100 and view.nutrients.of("protein") == 45_000
    assert view.nutrients.of("carbohydrate") == 120_500 and view.nutrients.of("sugars") is None
    assert view.amounts.values["energy"] == 1100
    assert [v.id for v in macro_sets.list_sets(migrated_engine, USER)] == [set_id]
    assert macro_sets.list_sets(migrated_engine, USER, archived=True) == []


def test_the_list_is_sorted_by_name_ignoring_case_and_accents(migrated_engine: Engine) -> None:
    for name in ("zebra", "Éclair", "apple"):
        make(migrated_engine, name)
    assert [v.name for v in macro_sets.list_sets(migrated_engine, USER)] == ["apple", "Éclair", "zebra"]


def test_unknown_and_foreign_ids_are_not_found(migrated_engine: Engine) -> None:
    set_id = make(migrated_engine)
    form = MacroSetForm("X", PIZZA)
    for call in (
        lambda: macro_sets.get(migrated_engine, USER, 999),
        lambda: macro_sets.get(migrated_engine, OTHER, set_id),
        lambda: macro_sets.update(migrated_engine, USER, 999, form),
        lambda: macro_sets.update(migrated_engine, OTHER, set_id, form),
        lambda: macro_sets.set_archived(migrated_engine, USER, 999, NOW),
        lambda: macro_sets.set_archived(migrated_engine, OTHER, set_id, NOW),
    ):
        with pytest.raises(NotFoundError):
            call()
    assert macro_sets.get(migrated_engine, USER, set_id).name == "Pizza 4 fromages"


def test_a_foreign_user_set_is_never_offered(migrated_engine: Engine) -> None:
    make(migrated_engine, "Mine")
    make(migrated_engine, "Theirs", user=OTHER)
    assert [s.name for s in macro_sets.loggable(migrated_engine, USER, "")] == ["Mine"]
    assert [s.name for s in macro_sets.loggable(migrated_engine, USER, "theirs")] == []


@pytest.mark.parametrize(
    ("form", "expected"),
    [
        (MacroSetForm("", {"energy": "100"}), {("name", "required")}),
        (MacroSetForm(None, {"energy": "100"}), {("name", "required")}),
        (MacroSetForm("   ", {"energy": "100"}), {("name", "required")}),
        (MacroSetForm("x" * 61, {"energy": "100"}), {("name", "too_long")}),
        (MacroSetForm("X", {}), {("energy", "required")}),
        (MacroSetForm("X", {"energy": "0"}), {("energy", "must_be_positive")}),
    ],
)
def test_create_refuses_invalid_forms_and_writes_nothing(
    migrated_engine: Engine, form: MacroSetForm, expected: set[tuple[str, str]]
) -> None:
    assert expected <= codes(lambda: macro_sets.create(migrated_engine, USER, form, NOW))
    assert set_rows(migrated_engine) == []


def test_a_60_character_name_is_accepted(migrated_engine: Engine) -> None:
    make(migrated_engine, "x" * 60)
    assert len(set_rows(migrated_engine)[0].name) == 60


def test_names_are_unique_among_live_sets_after_normalisation(migrated_engine: Engine) -> None:
    make(migrated_engine)
    assert ("name", "macro_set_name_taken") in codes(lambda: make(migrated_engine, "  PIZZA 4 fromagés "))
    assert len(set_rows(migrated_engine)) == 1


def test_an_archived_name_is_reusable_and_the_restore_is_then_refused(migrated_engine: Engine) -> None:
    first = make(migrated_engine)
    archived = macro_sets.set_archived(migrated_engine, USER, first, NOW)
    assert archived.archived
    second = make(migrated_engine)  # the archived name does not block
    assert ("name", "macro_set_name_taken") in codes(
        lambda: macro_sets.set_archived(migrated_engine, USER, first, None)
    )
    assert macro_sets.get(migrated_engine, USER, first).archived
    macro_sets.set_archived(migrated_engine, USER, second, NOW)
    assert not macro_sets.set_archived(migrated_engine, USER, first, None).archived


def test_update_renames_keeps_its_own_name_and_refuses_a_taken_one(migrated_engine: Engine) -> None:
    first = make(migrated_engine)
    other = make(migrated_engine, "Kebab")
    same = macro_sets.update(migrated_engine, USER, first, MacroSetForm("pizza 4 fromages", PIZZA))
    assert same.name == "pizza 4 fromages"
    assert ("name", "macro_set_name_taken") in codes(
        lambda: macro_sets.update(migrated_engine, USER, other, MacroSetForm("Pizza 4 Fromages", PIZZA))
    )
    changed = macro_sets.update(migrated_engine, USER, other, MacroSetForm("Kebab XL", {"energy": "900"}))
    assert changed.nutrients.of("energy") == 900 and changed.nutrients.of("protein") is None


def test_an_archived_set_cannot_be_updated(migrated_engine: Engine) -> None:
    set_id = make(migrated_engine)
    macro_sets.set_archived(migrated_engine, USER, set_id, NOW)
    assert ("macro_set", "macro_set_archived") in codes(
        lambda: macro_sets.update(migrated_engine, USER, set_id, MacroSetForm("Z", PIZZA))
    )


def test_a_set_row_is_never_deleted(migrated_engine: Engine) -> None:
    set_id = make(migrated_engine)
    macro_sets.set_archived(migrated_engine, USER, set_id, NOW)
    macro_sets.set_archived(migrated_engine, USER, set_id, None)
    macro_sets.set_archived(migrated_engine, USER, set_id, NOW)
    (row,) = set_rows(migrated_engine)
    assert row.id == set_id and row.archived_at is not None


def test_loggable_empty_query_orders_by_last_use_and_caps_at_four(migrated_engine: Engine) -> None:
    yesterday = NOW - timedelta(days=1)
    used = make(migrated_engine, "Used yesterday", now=yesterday - timedelta(days=5))
    fresh = make(migrated_engine, "Created today", now=NOW)
    old = make(migrated_engine, "Old unused", now=yesterday - timedelta(days=9))
    food_log.log_set(migrated_engine, USER, TODAY - timedelta(days=1), used, "lunch", "1", yesterday, TODAY)
    assert [s.id for s in macro_sets.loggable(migrated_engine, USER, "")] == [fresh, used, old]
    for index in range(4):
        make(migrated_engine, f"Extra {index}", now=NOW - timedelta(hours=index + 1))
    assert len(macro_sets.loggable(migrated_engine, USER, "")) == macro_sets.RECENT_SETS == 4


def test_a_deleted_log_does_not_count_as_a_use(migrated_engine: Engine) -> None:
    older = make(migrated_engine, "Older", now=NOW - timedelta(days=3))
    newer = make(migrated_engine, "Newer", now=NOW - timedelta(days=2))
    change = food_log.log_set(migrated_engine, USER, TODAY, older, "lunch", "1", NOW, TODAY)
    assert [s.id for s in macro_sets.loggable(migrated_engine, USER, "")] == [older, newer]
    food_log.delete_quick(migrated_engine, USER, change.entry_id, NOW)
    assert [s.id for s in macro_sets.loggable(migrated_engine, USER, "")] == [newer, older]


def test_loggable_search_ranks_by_name_and_never_offers_an_archived_set(migrated_engine: Engine) -> None:
    pizza = make(migrated_engine)
    make(migrated_engine, "Kebab")
    gone = make(migrated_engine, "Pizza reine")
    macro_sets.set_archived(migrated_engine, USER, gone, NOW)
    found = macro_sets.loggable(migrated_engine, USER, "pizza")
    assert [(s.id, s.energy) for s in found] == [(pizza, 1100)]
    assert macro_sets.loggable(migrated_engine, USER, "zzz") == []
    assert [s.name for s in macro_sets.loggable(migrated_engine, USER, "PIZZÀ")] == ["Pizza 4 fromages"]


# --- services/food_log.log_set


def test_log_set_stores_the_scaled_facts_label_and_link(migrated_engine: Engine) -> None:
    set_id = make(migrated_engine)
    change = food_log.log_set(migrated_engine, USER, TODAY, set_id, "lunch", "2", NOW, TODAY)
    assert (change.meal, change.name, change.date) == ("lunch", "Pizza 4 fromages", TODAY)
    (row,) = quick_rows(migrated_engine)
    assert row.id == change.entry_id and row.label == "Pizza 4 fromages"
    assert (row.macro_set_id, row.macro_set_count) == (set_id, 200)
    assert (row.energy, row.protein, row.carbohydrate, row.fat, row.salt) == (
        2200,
        90_000,
        241_000,
        100_000,
        4600,
    )
    assert row.sugars is None  # unknown stays unknown


@pytest.mark.parametrize(
    ("count", "energy", "protein", "carbohydrate", "salt", "stored_count"),
    [
        ("1", 1100, 45_000, 120_500, 2300, 100),
        ("0,5", 550, 22_500, 60_250, 1150, 50),
        ("2", 2200, 90_000, 241_000, 4600, 200),
        (" 1,5 ", 1650, 67_500, 180_750, 3450, 150),
        ("1.5", 1650, 67_500, 180_750, 3450, 150),
        ("", None, None, None, None, None),
    ],
)
def test_log_set_counts(
    migrated_engine: Engine,
    count: str,
    energy: int | None,
    protein: int | None,
    carbohydrate: int | None,
    salt: int | None,
    stored_count: int | None,
) -> None:
    set_id = make(migrated_engine)
    if energy is None:
        assert ("count", "required") in codes(
            lambda: food_log.log_set(migrated_engine, USER, TODAY, set_id, "lunch", count, NOW, TODAY)
        )
        assert quick_rows(migrated_engine) == []
        return
    food_log.log_set(migrated_engine, USER, TODAY, set_id, "lunch", count, NOW, TODAY)
    (row,) = quick_rows(migrated_engine)
    assert (row.energy, row.protein, row.carbohydrate, row.salt) == (energy, protein, carbohydrate, salt)
    assert row.macro_set_count == stored_count


def test_log_set_rounds_half_up_once_per_nutrient(migrated_engine: Engine) -> None:
    set_id = make(migrated_engine, "Tiny", {"energy": "1", "protein": "0,003", "fat": "0,001"})
    food_log.log_set(migrated_engine, USER, TODAY, set_id, "snack", "0,5", NOW, TODAY)
    (row,) = quick_rows(migrated_engine)
    assert row.energy == 1  # 0.5 kcal rounds up, not to even
    assert row.protein == 2  # 1.5 mg -> 2
    assert row.fat == 1  # 0.5 mg -> 1


@pytest.mark.parametrize(
    ("count", "expected"),
    [
        ("0", {("count", "macro_set_count_range")}),
        ("-1", {("count", "negative")}),
        ("50,5", {("count", "macro_set_count_range")}),
        ("60", {("count", "macro_set_count_range")}),
        ("abc", {("count", "not_a_number")}),
        ("1,234", {("count", "too_many_decimals")}),
        ("5", {("count", "macro_set_total_too_large")}),  # 5 x 1100 kcal > 5 000
    ],
)
def test_log_set_refuses_bad_counts_and_writes_nothing(
    migrated_engine: Engine, count: str, expected: set[tuple[str, str]]
) -> None:
    set_id = make(migrated_engine)
    assert expected <= codes(
        lambda: food_log.log_set(migrated_engine, USER, TODAY, set_id, "lunch", count, NOW, TODAY)
    )
    assert quick_rows(migrated_engine) == []


def test_log_set_boundaries_of_the_total(migrated_engine: Engine) -> None:
    set_id = make(migrated_engine, "Fifth", {"energy": "1000", "protein": "100"})
    food_log.log_set(migrated_engine, USER, TODAY, set_id, "lunch", "5", NOW, TODAY)  # 5 000 kcal, 500 g
    assert quick_rows(migrated_engine)[0].energy == 5000
    assert ("count", "macro_set_total_too_large") in codes(
        lambda: food_log.log_set(migrated_engine, USER, TODAY, set_id, "lunch", "5,01", NOW, TODAY)
    )
    assert len(quick_rows(migrated_engine)) == 1


def test_log_set_scaled_energy_zero_is_refused(migrated_engine: Engine) -> None:
    set_id = make(migrated_engine, "One", {"energy": "1"})
    assert ("count", "must_be_positive") in codes(
        lambda: food_log.log_set(migrated_engine, USER, TODAY, set_id, "lunch", "0,01", NOW, TODAY)
    )


def test_log_set_refusals_unknown_meal_future_day_unknown_and_archived(migrated_engine: Engine) -> None:
    set_id = make(migrated_engine)
    assert ("meal", "invalid_choice") in codes(
        lambda: food_log.log_set(migrated_engine, USER, TODAY, set_id, "brunch", "1", NOW, TODAY)
    )
    tomorrow = TODAY + timedelta(days=1)
    assert any(
        code == "date_in_future"
        for _, code in codes(
            lambda: food_log.log_set(migrated_engine, USER, tomorrow, set_id, "lunch", "1", NOW, TODAY)
        )
    )
    with pytest.raises(NotFoundError):
        food_log.log_set(migrated_engine, USER, TODAY, 999, "lunch", "1", NOW, TODAY)
    with pytest.raises(NotFoundError):
        food_log.log_set(migrated_engine, OTHER, TODAY, set_id, "lunch", "1", NOW, TODAY)
    macro_sets.set_archived(migrated_engine, USER, set_id, NOW)
    assert ("macro_set", "macro_set_archived") in codes(
        lambda: food_log.log_set(migrated_engine, USER, TODAY, set_id, "lunch", "1", NOW, TODAY)
    )
    assert quick_rows(migrated_engine) == []


def test_every_problem_is_reported_at_once(migrated_engine: Engine) -> None:
    set_id = make(migrated_engine)
    found = codes(lambda: food_log.log_set(migrated_engine, USER, TODAY, set_id, "brunch", "abc", NOW, TODAY))
    assert {("meal", "invalid_choice"), ("count", "not_a_number")} <= found


def test_a_logged_entry_never_follows_later_edits_of_the_set(migrated_engine: Engine) -> None:
    set_id = make(migrated_engine)
    food_log.log_set(migrated_engine, USER, TODAY, set_id, "lunch", "2", NOW, TODAY)
    before = quick_rows(migrated_engine)[0]
    macro_sets.update(migrated_engine, USER, set_id, MacroSetForm("Renamed", {"energy": "10"}))
    macro_sets.set_archived(migrated_engine, USER, set_id, NOW)
    after = quick_rows(migrated_engine)[0]
    assert tuple(after) == tuple(before) and after.label == "Pizza 4 fromages"
    view = food_log.day(migrated_engine, USER, TODAY, TODAY)
    assert view.totals.values["energy"] == 2200


# --- add_quick(save_as_set), update_quick


def test_save_as_set_writes_the_set_and_the_entry_together(migrated_engine: Engine) -> None:
    item = QuickInput("lunch", "Resto midi", {"energy": "850", "protein": "40"}, save_as_set=True)
    entry = food_log.add_quick(migrated_engine, USER, TODAY, item, NOW, TODAY)
    (row,) = quick_rows(migrated_engine)
    (saved,) = set_rows(migrated_engine)
    assert row.id == entry and (row.macro_set_id, row.macro_set_count) == (saved.id, 100)
    assert (saved.name, saved.energy, saved.protein) == ("Resto midi", 850, 40_000)
    assert (row.energy, row.label) == (850, "Resto midi")


def test_save_as_set_with_a_taken_name_writes_neither(migrated_engine: Engine) -> None:
    make(migrated_engine, "Resto midi")
    item = QuickInput("lunch", "resto MIDI", {"energy": "850"}, save_as_set=True)
    assert ("label", "macro_set_name_taken") in codes(
        lambda: food_log.add_quick(migrated_engine, USER, TODAY, item, NOW, TODAY)
    )
    assert quick_rows(migrated_engine) == [] and len(set_rows(migrated_engine)) == 1


def test_save_as_set_without_a_label_and_with_a_bad_energy_writes_neither(migrated_engine: Engine) -> None:
    for item in (
        QuickInput("lunch", "", {"energy": "850"}, save_as_set=True),
        QuickInput("lunch", None, {"energy": "850"}, save_as_set=True),
        QuickInput("lunch", "Ok", {"energy": "0"}, save_as_set=True),
        QuickInput("lunch", "x" * 61, {"energy": "5"}, save_as_set=True),
    ):
        with pytest.raises(CatalogError):
            food_log.add_quick(migrated_engine, USER, TODAY, item, NOW, TODAY)
    assert quick_rows(migrated_engine) == [] and set_rows(migrated_engine) == []


def test_a_plain_quick_entry_has_no_link_and_creates_no_set(migrated_engine: Engine) -> None:
    food_log.add_quick(migrated_engine, USER, TODAY, QuickInput("lunch", "A", {"energy": "5"}), NOW, TODAY)
    (row,) = quick_rows(migrated_engine)
    assert row.macro_set_id is None and row.macro_set_count is None and set_rows(migrated_engine) == []


def test_update_keeps_the_link_on_a_meal_or_label_change_and_clears_it_on_a_nutrient_change(
    migrated_engine: Engine,
) -> None:
    set_id = make(migrated_engine)
    entry = food_log.log_set(migrated_engine, USER, TODAY, set_id, "lunch", "2", NOW, TODAY).entry_id
    same = {key: str(value) for key, value in {"energy": 2200}.items()}
    # the stored values of the entry: 2200 kcal, 90 g, 241 g, 100 g, 4,6 g
    full = {**same, "protein": "90", "carbohydrate": "241", "fat": "100", "salt": "4,6"}
    food_log.update_quick(migrated_engine, USER, entry, QuickInput("dinner", "Autre nom", full), TODAY)
    row = quick_rows(migrated_engine)[0]
    assert (row.meal, row.label) == ("dinner", "Autre nom")
    assert (row.macro_set_id, row.macro_set_count) == (set_id, 200)
    food_log.update_quick(
        migrated_engine, USER, entry, QuickInput("dinner", "Autre nom", {**full, "fat": "99"}), TODAY
    )
    row = quick_rows(migrated_engine)[0]
    assert (row.macro_set_id, row.macro_set_count, row.fat) == (None, None, 99_000)
    view = food_log.day(migrated_engine, USER, TODAY, TODAY)
    quick = next(m for m in view.meals if m.key == "dinner").quick_entries[0]
    assert quick.macro_set_id is None and quick.count is None


def test_the_view_exposes_the_link(migrated_engine: Engine) -> None:
    set_id = make(migrated_engine)
    food_log.log_set(migrated_engine, USER, TODAY, set_id, "lunch", "1,5", NOW, TODAY)
    view = food_log.day(migrated_engine, USER, TODAY, TODAY)
    quick = next(m for m in view.meals if m.key == "lunch").quick_entries[0]
    assert (quick.macro_set_id, quick.count) == (set_id, 150)


# --- set_form


def test_set_form_steps_the_count_and_writes_nothing(migrated_engine: Engine) -> None:
    set_id = make(migrated_engine)
    up = food_log.set_form(migrated_engine, USER, set_id, "1", "count:up", "lunch")
    assert up.count == "1,5" and up.result is not None and up.result.of("energy") == 1650
    down = food_log.set_form(migrated_engine, USER, set_id, "1", "count:down", "lunch")
    assert down.count == "0,5" and down.result is not None and down.result.of("energy") == 550
    start = food_log.set_form(migrated_engine, USER, set_id, None, None, "lunch")
    assert start.count == "1" and start.result is not None and start.result.of("energy") == 1100
    assert (start.name, start.meal, start.set_id) == ("Pizza 4 fromages", "lunch", set_id)
    assert quick_rows(migrated_engine) == []


def test_set_form_with_an_unreadable_count_has_no_result(migrated_engine: Engine) -> None:
    set_id = make(migrated_engine)
    for raw in ("abc", "0", "1,234", "99"):
        shown = food_log.set_form(migrated_engine, USER, set_id, raw, None, "lunch")
        assert shown.result is None and shown.count == raw


def test_set_form_refuses_archived_unknown_and_foreign_sets(migrated_engine: Engine) -> None:
    set_id = make(migrated_engine)
    with pytest.raises(NotFoundError):
        food_log.set_form(migrated_engine, USER, 999, "1", None, "lunch")
    with pytest.raises(NotFoundError):
        food_log.set_form(migrated_engine, OTHER, set_id, "1", None, "lunch")
    macro_sets.set_archived(migrated_engine, USER, set_id, NOW)
    with pytest.raises(NotFoundError):
        food_log.set_form(migrated_engine, USER, set_id, "1", None, "lunch")


def test_search_foods_is_unchanged_by_sets(migrated_engine: Engine) -> None:
    make(migrated_engine, "Pizza")
    assert food_log.search_foods(migrated_engine, USER, "pizza", "lunch") == []
    assert food_log.search_foods(migrated_engine, USER, "", "lunch") == []
