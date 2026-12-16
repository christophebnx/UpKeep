"""A catalog of exercises and templates for tests (F0, D-083): the 41 exercises and four templates
of `tests/fixtures/catalog/` written into a migrated, empty database. Upkeep ships no seed; this
builder is the port of the former seed steps, through the same domain validators and storage
queries as the UI, in one transaction, without versioning, adoption or keys in the database."""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import sqlalchemy as sa
from sqlalchemy.engine import Engine

from upkeep.domain import catalog, templates
from upkeep.domain.catalog import FieldParams
from upkeep.domain.templates import Target, TemplateDraft
from upkeep.domain.users import SINGLE_USER_ID
from upkeep.storage import exercises as queries
from upkeep.storage import templates as template_queries

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "catalog"


def _load(name: str) -> list[dict[str, Any]]:
    data = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
    assert isinstance(data, list)
    return data


def _field(item: Mapping[str, Any]) -> tuple[str, FieldParams]:
    quantity = str(item["quantity"])
    values = item.get("discrete_values")
    params = FieldParams(
        required=bool(item["required"]),
        increment=item.get("increment"),
        discrete_values=tuple(sorted(int(value) for value in values)) if values is not None else None,
    )
    catalog.check_field(catalog.core_kind(quantity), params)
    return quantity, params


def _add_exercise(connection: sa.Connection, user_id: int, item: Mapping[str, Any]) -> int:
    draft = catalog.exercise_draft(
        name=item["name"],
        category=item["category"],
        movement_pattern=item.get("movement_pattern"),
        equipment=item.get("equipment"),
        location=item["location"],
    )
    fields = [_field(field) for field in item["fields"]]
    catalog.check_measures(catalog.FieldSource(core_quantity=quantity) for quantity, _ in fields)
    draft = catalog.with_known_spellings(
        draft, queries.movement_patterns(connection, user_id), queries.equipments(connection, user_id)
    )
    exercise_id = queries.insert(connection, user_id, draft)
    for quantity, params in fields:
        queries.insert_field(connection, exercise_id, core_quantity=quantity, params=params)
    aliases: list[str] = []
    for raw in item.get("aliases", []):
        alias = catalog.alias_draft(raw, draft.name, aliases)
        queries.insert_alias(connection, exercise_id, alias)
        aliases.append(alias.alias)
    return exercise_id


@dataclass(frozen=True)
class _Slot:
    """A validated slot: one exercise key, or a menu label and its option keys."""

    keys: tuple[str, ...]
    label: str | None
    target: Target


def _target(raw: Mapping[str, Any]) -> Target:
    value = Target(
        sets=raw.get("sets"),
        reps_min=raw.get("reps_min"),
        reps_max=raw.get("reps_max"),
        duration_s=raw.get("duration_s"),
        distance_m=raw.get("distance_m"),
        note=raw.get("note"),
    )
    templates.check_target(value)
    return value


def _slot(raw: Mapping[str, Any]) -> _Slot:
    target = _target(raw.get("target", {}))
    if "menu" in raw:
        keys = tuple(str(key) for key in raw["options"])
        if not keys:
            raise ValueError(f"menu {raw['menu']!r} without option")
        return _Slot(keys, templates.menu_label(raw["menu"]), target)
    return _Slot((str(raw["exercise"]),), None, target)


def _add_template(
    connection: sa.Connection, user_id: int, raw: Mapping[str, Any], ids: Mapping[str, int]
) -> None:
    draft: TemplateDraft = templates.template_draft(name=raw["name"], location=raw["location"])
    slots = [_slot(slot) for slot in raw["slots"]]
    if len(slots) > templates.MAX_SLOTS:
        raise ValueError(f"template {draft.name!r} has too many slots")
    position = template_queries.next_position(connection, user_id)
    template_id = template_queries.insert(connection, user_id, draft, position)
    for slot in slots:
        resolved = [ids[key] for key in slot.keys]
        if slot.label is None:
            template_queries.insert_slot(connection, template_id, exercise_id=resolved[0], target=slot.target)
            continue
        slot_id = template_queries.insert_slot(connection, template_id, label=slot.label, target=slot.target)
        offered: list[int] = []
        for exercise_id in resolved:
            templates.check_option_added(offered, exercise_id)
            template_queries.insert_option(connection, slot_id, exercise_id)
            offered.append(exercise_id)


def build_catalog(
    engine: Engine, user_id: int = SINGLE_USER_ID, *, with_templates: bool = True
) -> dict[str, int]:
    """Write the fixture exercises (and, unless `with_templates` is False, the four templates)
    into an empty catalog, in one transaction; returns fixture key -> exercise id."""
    with engine.begin() as connection:
        ids = {str(item["key"]): _add_exercise(connection, user_id, item) for item in _load("exercises.json")}
        if with_templates:
            for raw in _load("templates.json"):
                _add_template(connection, user_id, raw, ids)
    return ids
