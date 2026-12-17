"""Food service (N1, D-120 to D-124): create, update, archive, aliases, portions, search; every
rule through `services/foods` on a migrated database."""

from __future__ import annotations

import random
from datetime import UTC, datetime

import pytest
import sqlalchemy as sa
from sqlalchemy.engine import Engine

from upkeep.domain import foods as rules
from upkeep.domain import units
from upkeep.domain.catalog import CatalogError
from upkeep.domain.errors import NotFoundError
from upkeep.services import foods
from upkeep.services.foods import FoodForm
from upkeep.storage import schema

USER = 1
OTHER = 2
NOW = datetime(2026, 12, 16, 9, 0, tzinfo=UTC)
LENTILS = FoodForm("Lentilles vertes, cuites", "cooked", "medium", {"energy": "116", "protein": "8,9"})


def codes(call: object) -> dict[str, str]:
    with pytest.raises(CatalogError) as caught:
        call()  # type: ignore[operator]
    return {problem.field: problem.code for problem in caught.value.problems}


def ciqual(engine: Engine, name: str = "Lentilles vertes, sèches, CIQUAL") -> int:
    row = {
        "user_id": USER,
        "name": name,
        "state": "raw",
        "energy": 353,
        "source": "ciqual",
        "ciqual_code": "20502",
        "created_at": "2026-12-16T00:00:00Z",
    }
    with engine.begin() as connection:
        return int(connection.execute(sa.insert(schema.food).values(row)).inserted_primary_key[0])


def test_create_and_read_back(migrated_engine: Engine) -> None:
    food_id = foods.create(migrated_engine, USER, LENTILS, NOW)
    detail = foods.get_detail(migrated_engine, USER, food_id)
    food = detail.food
    assert (food.name, food.state, food.editable, food.archived) == (
        "Lentilles vertes, cuites",
        "cooked",
        True,
        False,
    )
    assert food.nutrients.of("energy") == 116 and food.nutrients.of("protein") == 8900
    assert food.nutrients.of("fat") is None
    assert (food.provenance.source, food.provenance.confidence) == ("manual", "medium")
    assert detail.aliases == () and detail.portions == ()


def test_a_personal_name_is_unique_but_a_ciqual_name_is_not(migrated_engine: Engine) -> None:
    foods.create(migrated_engine, USER, LENTILS, NOW)
    same = FoodForm("lentilles VERTES cuites", "cooked", None, {"energy": "1"})
    assert codes(lambda: foods.create(migrated_engine, USER, same, NOW)) == {"name": "food_name_taken"}
    ciqual(migrated_engine, "Pain")
    foods.create(migrated_engine, USER, FoodForm("Pain", "as_sold", None, {"energy": "265"}), NOW)


def test_llm_estimate_is_created_low(migrated_engine: Engine) -> None:
    food_id = foods.create(migrated_engine, USER, LENTILS, NOW, source="llm_estimate")
    provenance = foods.get_detail(migrated_engine, USER, food_id).food.provenance
    assert (provenance.source, provenance.confidence) == ("llm_estimate", "low")


def test_update_keeps_the_source_and_changes_the_confidence(migrated_engine: Engine) -> None:
    food_id = foods.create(migrated_engine, USER, LENTILS, NOW, source="llm_estimate")
    corrected = FoodForm("Lentilles cuites", "cooked", "high", {"energy": "120", "fibre": "7,9"})
    foods.update(migrated_engine, USER, food_id, corrected)
    food = foods.get_detail(migrated_engine, USER, food_id).food
    assert (food.name, food.nutrients.of("energy"), food.nutrients.of("fibre")) == (
        "Lentilles cuites",
        120,
        7900,
    )
    assert (food.provenance.source, food.provenance.confidence) == ("llm_estimate", "high")
    assert food.nutrients.of("protein") is None
    foods.update(migrated_engine, USER, food_id, corrected)  # its own name is not a clash


def test_archive_restore_and_the_readers(migrated_engine: Engine) -> None:
    food_id = foods.create(migrated_engine, USER, LENTILS, NOW)
    foods.set_archived(migrated_engine, USER, food_id, NOW)
    assert foods.get_detail(migrated_engine, USER, food_id).food.archived
    assert foods.list_foods(migrated_engine, USER) == []
    assert [f.id for f in foods.list_foods(migrated_engine, USER, archived=True)] == [food_id]
    assert foods.search(migrated_engine, USER, "lentille") == []
    assert [f.id for f in foods.search(migrated_engine, USER, "lentille", include_archived=True)] == [food_id]
    foods.set_archived(migrated_engine, USER, food_id, None)
    assert [f.id for f in foods.search(migrated_engine, USER, "lentille")] == [food_id]


def test_unknown_and_foreign_ids_are_not_found(migrated_engine: Engine) -> None:
    food_id = foods.create(migrated_engine, USER, LENTILS, NOW)
    calls = [
        lambda user, fid: foods.get_detail(migrated_engine, user, fid),
        lambda user, fid: foods.update(migrated_engine, user, fid, LENTILS),
        lambda user, fid: foods.set_archived(migrated_engine, user, fid, NOW),
        lambda user, fid: foods.add_alias(migrated_engine, user, fid, "x"),
        lambda user, fid: foods.add_portion(migrated_engine, user, fid, "un bol", "200"),
        lambda user, fid: foods.remove_alias(migrated_engine, user, fid, 1),
        lambda user, fid: foods.remove_portion(migrated_engine, user, fid, 1, NOW),
    ]
    for call in calls:
        with pytest.raises(NotFoundError):
            call(OTHER, food_id)
        with pytest.raises(NotFoundError):
            call(USER, 999)
    with pytest.raises(NotFoundError):
        foods.remove_alias(migrated_engine, USER, food_id, 999)
    with pytest.raises(NotFoundError):
        foods.update_portion(migrated_engine, USER, food_id, 999, "un bol", "200")


def test_an_archived_food_refuses_every_write(migrated_engine: Engine) -> None:
    food_id = foods.create(migrated_engine, USER, LENTILS, NOW)
    alias_id_text = "lentilles"
    foods.add_alias(migrated_engine, USER, food_id, alias_id_text)
    portion_id = foods.add_portion(migrated_engine, USER, food_id, "un bol", "200")
    foods.set_archived(migrated_engine, USER, food_id, NOW)
    refusal = {"name": "food_archived"}
    assert codes(lambda: foods.update(migrated_engine, USER, food_id, LENTILS)) == refusal
    assert codes(lambda: foods.add_alias(migrated_engine, USER, food_id, "autre")) == refusal
    assert codes(lambda: foods.add_portion(migrated_engine, USER, food_id, "une tasse", "150")) == refusal
    assert (
        codes(lambda: foods.update_portion(migrated_engine, USER, food_id, portion_id, "un bol", "210"))
        == refusal
    )
    assert codes(lambda: foods.remove_portion(migrated_engine, USER, food_id, portion_id, NOW)) == refusal
    detail = foods.get_detail(migrated_engine, USER, food_id)
    assert len(detail.aliases) == 1 and len(detail.portions) == 1


def test_a_ciqual_food_is_read_only_but_takes_aliases_and_portions(migrated_engine: Engine) -> None:
    food_id = ciqual(migrated_engine)
    assert codes(lambda: foods.update(migrated_engine, USER, food_id, LENTILS)) == {"name": "food_read_only"}
    foods.add_alias(migrated_engine, USER, food_id, "lentilles")
    foods.add_portion(migrated_engine, USER, food_id, "un bol", "200")
    detail = foods.get_detail(migrated_engine, USER, food_id)
    assert not detail.food.editable and detail.food.ciqual_code == "20502"
    assert detail.portions[0].amounts.values["energy"] == 706
    foods.set_archived(migrated_engine, USER, food_id, NOW)
    assert foods.list_foods(migrated_engine, USER) == []


def test_list_foods_excludes_ciqual_and_orders_by_name(migrated_engine: Engine) -> None:
    ciqual(migrated_engine)
    for name in ("Épinards", "avoine", "Zeste"):
        foods.create(migrated_engine, USER, FoodForm(name, "raw", None, {"energy": "10"}), NOW)
    assert [f.name for f in foods.list_foods(migrated_engine, USER)] == ["avoine", "Épinards", "Zeste"]


def test_aliases(migrated_engine: Engine) -> None:
    food_id = foods.create(migrated_engine, USER, LENTILS, NOW)
    assert foods.add_alias(migrated_engine, USER, food_id, " Lentilles ") == "Lentilles"
    assert codes(lambda: foods.add_alias(migrated_engine, USER, food_id, "lentilles")) == {
        "alias": "alias_taken"
    }
    assert codes(lambda: foods.add_alias(migrated_engine, USER, food_id, LENTILS.name)) == {
        "alias": "alias_is_name"
    }
    assert codes(lambda: foods.add_alias(migrated_engine, USER, food_id, " ")) == {"alias": "required"}
    other = foods.create(migrated_engine, USER, FoodForm("Autre", "raw", None, {"energy": "1"}), NOW)
    foods.add_alias(migrated_engine, USER, other, "lentilles")  # unique per food
    assert foods.search(migrated_engine, USER, "lentilles")[0].id in {food_id, other}
    detail = foods.get_detail(migrated_engine, USER, food_id)
    assert foods.remove_alias(migrated_engine, USER, food_id, detail.aliases[0].id) == "Lentilles"
    assert foods.get_detail(migrated_engine, USER, food_id).aliases == ()


def test_portions_are_soft_deleted_and_their_label_is_reusable(migrated_engine: Engine) -> None:
    food_id = foods.create(migrated_engine, USER, LENTILS, NOW)
    portion = foods.add_portion(migrated_engine, USER, food_id, "un bol", "200")
    assert codes(lambda: foods.add_portion(migrated_engine, USER, food_id, "Le bol", "100")) == {
        "label": "portion_taken"
    }
    detail = foods.get_detail(migrated_engine, USER, food_id)
    assert (detail.portions[0].grams, detail.portions[0].amounts.values["energy"]) == (200, 232)
    foods.update_portion(migrated_engine, USER, food_id, portion, "un bol", "250")  # own key is free
    foods.remove_portion(migrated_engine, USER, food_id, portion, NOW)
    assert foods.get_detail(migrated_engine, USER, food_id).portions == ()
    with migrated_engine.connect() as connection:
        row = connection.execute(sa.select(schema.food_portion)).one()
    assert row.deleted_at is not None and row.grams == 250
    foods.add_portion(migrated_engine, USER, food_id, "un bol", "180")
    with pytest.raises(NotFoundError):
        foods.update_portion(migrated_engine, USER, food_id, portion, "un bol", "1")


def test_portions_list_by_grams(migrated_engine: Engine) -> None:
    food_id = foods.create(migrated_engine, USER, LENTILS, NOW)
    for label, grams in (("un bol", "200"), ("une cuillère", "15"), ("une assiette", "300")):
        foods.add_portion(migrated_engine, USER, food_id, label, grams)
    assert [p.grams for p in foods.get_detail(migrated_engine, USER, food_id).portions] == [15, 200, 300]


def test_search_by_name_alias_and_empty_query(migrated_engine: Engine) -> None:
    lentils = foods.create(migrated_engine, USER, LENTILS, NOW)
    dry = foods.create(
        migrated_engine, USER, FoodForm("Lentilles vertes, sèches", "raw", None, {"energy": "353"}), NOW
    )
    rice = foods.create(migrated_engine, USER, FoodForm("Riz", "raw", None, {"energy": "350"}), NOW)
    foods.add_alias(migrated_engine, USER, rice, "pdt")
    assert {f.id for f in foods.search(migrated_engine, USER, "lentille")} == {lentils, dry}
    assert [f.id for f in foods.search(migrated_engine, USER, "pdt")] == [rice]
    assert foods.search(migrated_engine, USER, "  ") == []
    assert foods.search(migrated_engine, OTHER, "lentille") == []
    assert [f.energy for f in foods.search(migrated_engine, USER, "riz")] == [350]


def _mg_text(generator: random.Random, high: int) -> tuple[int, str]:
    value = generator.randint(0, high)
    return value, units.input_text(units.NUTRIENT, value)


def _random_form(generator: random.Random, index: int) -> FoodForm:
    """Texts typed by hand in the accepted spellings; each nutrient unknown one time in three,
    a part never above its total."""
    typed: dict[str, str | None] = {"energy": str(generator.randint(0, rules.ENERGY_MAX_KCAL))}
    for total, part in (
        ("carbohydrate", "sugars"),
        ("fat", "saturated_fat"),
        ("protein", "fibre"),
        ("salt", None),
    ):
        high, text = _mg_text(generator, rules.MASS_MAX_MG)
        typed[total] = None if generator.random() < 0.33 else text
        if part is not None:
            typed[part] = (
                None if typed[total] is None or generator.random() < 0.33 else _mg_text(generator, high)[1]
            )
    return FoodForm(f"Aliment {index}", "raw", None, typed)


def test_every_value_survives_create_display_update(migrated_engine: Engine) -> None:
    """200 seeded-random foods (unknowns included): the texts an edit form shows re-save the same row."""
    generator = random.Random(120)
    for index in range(200):
        food_id = foods.create(migrated_engine, USER, _random_form(generator, index), NOW)
        before = _row(migrated_engine, food_id)
        nutrients = foods.get_detail(migrated_engine, USER, food_id).food.nutrients
        shown = {
            key: "" if value is None else units.input_text(rules.nutrient_kind(key), value)
            for key, value in nutrients.items()
        }
        foods.update(migrated_engine, USER, food_id, FoodForm(f"Aliment {index}", "raw", None, shown))
        assert _row(migrated_engine, food_id) == before


def _row(engine: Engine, food_id: int) -> tuple[object, ...]:
    with engine.connect() as connection:
        return tuple(connection.execute(sa.select(schema.food).where(schema.food.c.id == food_id)).one())


# --- personal copy of a CIQUAL food (N2, D-134)

COPY = FoodForm("Ma version", "cooked", None, {"energy": "120", "protein": "9"})


def test_copy_form_is_the_detail_of_a_ciqual_food(migrated_engine: Engine) -> None:
    food_id = ciqual(migrated_engine)
    assert foods.copy_form(migrated_engine, USER, food_id) == foods.get_detail(migrated_engine, USER, food_id)


def test_copy_creates_a_manual_linked_food_with_portions_and_no_alias(migrated_engine: Engine) -> None:
    original = ciqual(migrated_engine)
    foods.add_alias(migrated_engine, USER, original, "lentilles")
    foods.add_portion(migrated_engine, USER, original, "un bol", "200")
    gone = foods.add_portion(migrated_engine, USER, original, "une louche", "80")
    foods.remove_portion(migrated_engine, USER, original, gone, NOW)
    before = foods.get_detail(migrated_engine, USER, original)
    copy_id = foods.create_copy(migrated_engine, USER, original, COPY, NOW)
    copy = foods.get_detail(migrated_engine, USER, copy_id)
    assert (copy.food.provenance.source, copy.food.ciqual_code, copy.food.editable) == ("manual", None, True)
    assert (copy.food.copied_from_id, copy.food.copied_from_name) == (original, before.food.name)
    assert [(p.label, p.grams) for p in copy.portions] == [("un bol", 200)]
    assert copy.aliases == ()
    assert copy.food.nutrients.of("protein") == 9000
    assert foods.get_detail(migrated_engine, USER, original) == before


def test_several_copies_with_different_names_and_a_taken_name(migrated_engine: Engine) -> None:
    original = ciqual(migrated_engine)
    foods.create_copy(migrated_engine, USER, original, COPY, NOW)
    foods.create_copy(migrated_engine, USER, original, FoodForm("Autre", "raw", None, {"energy": "1"}), NOW)
    assert codes(lambda: foods.create_copy(migrated_engine, USER, original, COPY, NOW)) == {
        "name": "food_name_taken"
    }


def test_a_long_ciqual_name_is_refused_as_too_long_in_the_copy(migrated_engine: Engine) -> None:
    original = ciqual(migrated_engine, "x" * 191)
    form = FoodForm("x" * 191, "raw", None, {"energy": "100"})
    assert codes(lambda: foods.create_copy(migrated_engine, USER, original, form, NOW)) == {
        "name": "too_long"
    }
    assert foods.create_copy(
        migrated_engine, USER, original, FoodForm("x" * 160, "raw", None, {"energy": "1"}), NOW
    )


def test_the_copy_requires_an_energy_and_a_state(migrated_engine: Engine) -> None:
    original = ciqual(migrated_engine)
    found = codes(
        lambda: foods.create_copy(migrated_engine, USER, original, FoodForm("Z", None, None, {}), NOW)
    )
    assert found == {"state": "required", "energy": "required"}
    with migrated_engine.connect() as connection:
        assert connection.execute(sa.select(sa.func.count()).select_from(schema.food)).scalar() == 1


def test_only_a_live_ciqual_food_has_a_copy_page(migrated_engine: Engine) -> None:
    personal = foods.create(migrated_engine, USER, LENTILS, NOW)
    archived = ciqual(migrated_engine)
    foods.set_archived(migrated_engine, USER, archived, NOW)
    for food_id in (personal, archived, 9999):
        with pytest.raises(NotFoundError):
            foods.copy_form(migrated_engine, USER, food_id)
        with pytest.raises(NotFoundError):
            foods.create_copy(migrated_engine, USER, food_id, COPY, NOW)
    with pytest.raises(NotFoundError):
        foods.copy_form(migrated_engine, OTHER, archived)


def test_a_foreign_ciqual_food_cannot_be_copied(migrated_engine: Engine) -> None:
    original = ciqual(migrated_engine)
    with pytest.raises(NotFoundError):
        foods.create_copy(migrated_engine, OTHER, original, COPY, NOW)


def test_ciqual_release_is_read_for_ciqual_foods_and_copies_only(migrated_engine: Engine) -> None:
    original = ciqual(migrated_engine)
    personal = foods.create(migrated_engine, USER, LENTILS, NOW)
    copy = foods.create_copy(migrated_engine, USER, original, COPY, NOW)
    assert foods.get_detail(migrated_engine, USER, original).ciqual_release is None
    with migrated_engine.begin() as connection:
        connection.execute(
            sa.insert(schema.app_setting).values(user_id=USER, key="ciqual.release_date", value="2025-11-03")
        )
    assert foods.get_detail(migrated_engine, USER, original).ciqual_release == "2025-11-03"
    assert foods.get_detail(migrated_engine, USER, copy).ciqual_release == "2025-11-03"
    detail = foods.get_detail(migrated_engine, USER, personal)
    assert detail.ciqual_release is None and detail.food.copied_from_id is None
