"""The database schema (brief section 7.2) as SQLAlchemy Core tables (D-016, D-046).

Conventions: integer ids from the database, `user_id` on root tables (no FK until V2), UTC ISO 8601
text timestamps, nullable `archived_at` / `deleted_at` / `revoked_at`, `position` for order, JSON
only for definition lists, enumerated values from `domain.vocabulary` as `CHECK`, no `ON DELETE`.
Migrations never import this module: `storage/migrations/versions/` holds frozen snapshots.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from upkeep.domain import metrics, vocabulary
from upkeep.domain.provenance import PARTS

NAMING_CONVENTION = {
    "pk": "pk_%(table_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
}

metadata = sa.MetaData(naming_convention=NAMING_CONVENTION)


def _one_of(column: str, values: Sequence[str]) -> sa.CheckConstraint:
    listed = ", ".join(f"'{value}'" for value in values)
    return sa.CheckConstraint(f"{column} IN ({listed})", name=column)


def _exactly_one(first: str, second: str, name: str) -> sa.CheckConstraint:
    rule = f"({first} IS NOT NULL AND {second} IS NULL) OR ({first} IS NULL AND {second} IS NOT NULL)"
    return sa.CheckConstraint(rule, name=name)


def _id() -> sa.Column[int]:
    return sa.Column("id", sa.Integer, primary_key=True)


def _user_id() -> sa.Column[int]:
    return sa.Column("user_id", sa.Integer, nullable=False, index=True)


def _both_or_neither(first: str, second: str, name: str) -> sa.CheckConstraint:
    return sa.CheckConstraint(
        f"({first} IS NULL AND {second} IS NULL) OR ({first} IS NOT NULL AND {second} IS NOT NULL)",
        name=name,
    )


def _fk(name: str, target: str, *, nullable: bool = False) -> sa.Column[int]:
    return sa.Column(name, sa.Integer, sa.ForeignKey(f"{target}.id"), nullable=nullable)


def _text(name: str, *, nullable: bool = False) -> sa.Column[str]:
    return sa.Column(name, sa.Text, nullable=nullable)


def _int(name: str, *, nullable: bool = True) -> sa.Column[int]:
    return sa.Column(name, sa.Integer, nullable=nullable)


def _position() -> sa.Column[int]:
    return sa.Column("position", sa.Integer, nullable=False)


def _values() -> list[sa.SchemaItem]:
    """`value_int` / `value_text`, exactly one set (setting and measure value tables)."""
    return [
        _int("value_int"),
        _text("value_text", nullable=True),
        _exactly_one("value_int", "value_text", "one_value"),
    ]


def provenance_columns(
    *,
    sources: Sequence[str] | None = None,
    methods: Sequence[str] | None = None,
    confidences: Sequence[str] | None = None,
) -> list[sa.SchemaItem]:
    """The provenance parts (D-100) a table embeds: for each subset given (keys of
    `vocabulary.PROVENANCE_*`), a nullable `source` / `method` / `confidence` column and its
    `CHECK`. `NULL` is « unknown » and passes the check. Names never vary, so one mapper
    (`storage/provenance`) serves every table."""
    items: list[sa.SchemaItem] = []
    for name, subset in zip(PARTS, (sources, methods, confidences), strict=True):
        if subset is not None:
            items += [_text(name, nullable=True), _one_of(name, subset)]
    return items


def nutrient_columns(*, positive: bool = False) -> list[sa.SchemaItem]:
    """One nullable integer column per key of `metrics.NUTRIENTS`, each `CHECK >= 0` (N1, D-120):
    the amount per 100 g in the canonical unit of the metric `nutrition.<key>` (kcal or mg).
    `NULL` is unknown, never zero. `positive=True` makes it `CHECK > 0` (plan targets, D-150)."""
    items: list[sa.SchemaItem] = []
    bound = ">" if positive else ">="
    for key in metrics.NUTRIENTS:
        items += [_int(key), sa.CheckConstraint(f"{key} {bound} 0", name=key)]
    return items


variable = sa.Table(
    "variable",
    metadata,
    _id(),
    _user_id(),
    _text("code"),
    _text("label"),
    _text("type"),
    _text("unit", nullable=True),
    _text("scope"),
    sa.Column("enum_values", sa.JSON, nullable=True),
    _int("decimal_scale"),
    _text("archived_at", nullable=True),
    sa.UniqueConstraint("user_id", "code"),
    _one_of("type", vocabulary.VARIABLE_TYPES),
    _one_of("scope", vocabulary.VARIABLE_SCOPES),
    sa.CheckConstraint(
        "(type = 'enum' AND enum_values IS NOT NULL) OR (type != 'enum' AND enum_values IS NULL)",
        name="enum_values",
    ),
    sa.CheckConstraint(
        "(type = 'decimal' AND decimal_scale IS NOT NULL AND decimal_scale BETWEEN 1 AND 6) OR "
        "(type != 'decimal' AND decimal_scale IS NULL)",
        name="decimal_scale",
    ),
)

exercise = sa.Table(
    "exercise",
    metadata,
    _id(),
    _user_id(),
    _text("name"),
    _text("category"),
    _text("movement_pattern", nullable=True),
    _text("equipment", nullable=True),
    _text("location"),
    _text("archived_at", nullable=True),
    _text("energy_method", nullable=True),
    _int("met_tenths"),
    sa.UniqueConstraint("user_id", "name"),
    _one_of("category", vocabulary.EXERCISE_CATEGORIES),
    _one_of("location", vocabulary.LOCATIONS),
    _one_of("energy_method", vocabulary.ENERGY_METHODS),
    sa.CheckConstraint("met_tenths BETWEEN 10 AND 200", name="met_tenths"),
)

exercise_field = sa.Table(
    "exercise_field",
    metadata,
    _id(),
    _fk("exercise_id", "exercise"),
    _text("core_quantity", nullable=True),
    _fk("variable_id", "variable", nullable=True),
    sa.Column(
        "required",
        sa.Boolean(create_constraint=True, name="required"),
        nullable=False,
        server_default=sa.false(),
    ),
    _int("increment"),
    _int("default_int"),
    _text("default_text", nullable=True),
    sa.Column("discrete_values", sa.JSON, nullable=True),
    _position(),
    _exactly_one("core_quantity", "variable_id", "one_source"),
    _one_of("core_quantity", vocabulary.CORE_QUANTITIES),
    sa.CheckConstraint("increment > 0", name="increment"),
    sa.CheckConstraint("default_int IS NULL OR default_text IS NULL", name="one_default"),
    sa.UniqueConstraint("exercise_id", "core_quantity"),
    sa.UniqueConstraint("exercise_id", "variable_id"),
)

exercise_alias = sa.Table(
    "exercise_alias",
    metadata,
    _id(),
    _fk("exercise_id", "exercise"),
    _text("alias"),
    _text("alias_normalised", nullable=False),
    sa.UniqueConstraint("exercise_id", "alias_normalised"),
    sa.Index(None, "alias_normalised"),
)

template = sa.Table(
    "template",
    metadata,
    _id(),
    _user_id(),
    _text("name"),
    _text("location"),
    _position(),
    _text("archived_at", nullable=True),
    _one_of("location", vocabulary.LOCATIONS),
    sa.Index("uq_template_user_id_name", "user_id", "name", unique=True),
)

template_slot = sa.Table(
    "template_slot",
    metadata,
    _id(),
    _fk("template_id", "template"),
    _position(),
    _fk("exercise_id", "exercise", nullable=True),
    _text("movement_pattern", nullable=True),
    _int("target_sets"),
    _int("target_reps_min"),
    _int("target_reps_max"),
    _int("target_duration_s"),
    _int("target_distance_m"),
    _text("target_note", nullable=True),
    _text("deleted_at", nullable=True),
    _exactly_one("exercise_id", "movement_pattern", "one_source"),
    sa.CheckConstraint("target_sets > 0", name="target_sets"),
    sa.CheckConstraint("target_reps_min >= 0", name="target_reps_min"),
    sa.CheckConstraint("target_reps_max >= 0", name="target_reps_max"),
    sa.CheckConstraint("target_duration_s > 0", name="target_duration_s"),
    sa.CheckConstraint("target_distance_m > 0", name="target_distance_m"),
    sa.CheckConstraint("target_reps_min <= target_reps_max", name="target_reps_order"),
)

template_slot_option = sa.Table(
    "template_slot_option",
    metadata,
    _id(),
    _fk("template_slot_id", "template_slot"),
    _fk("exercise_id", "exercise"),
    _position(),
    sa.UniqueConstraint("template_slot_id", "exercise_id"),
)

session = sa.Table(
    "session",
    metadata,
    _id(),
    _user_id(),
    _text("local_date"),
    _text("time_zone"),
    _text("started_at"),
    _text("ended_at", nullable=True),
    _text("location"),
    _fk("template_id", "template", nullable=True),
    _text("notes", nullable=True),
    _text("status"),
    _text("deleted_at", nullable=True),
    _int("measured_kcal"),
    *provenance_columns(sources=vocabulary.SESSION_ENERGY_SOURCES),
    _one_of("location", vocabulary.SESSION_LOCATIONS),
    _one_of("status", vocabulary.SESSION_STATUSES),
    sa.CheckConstraint("measured_kcal BETWEEN 1 AND 5000", name="measured_kcal"),
    sa.CheckConstraint("source IS NULL OR measured_kcal IS NOT NULL", name="source_needs_kcal"),
    sa.CheckConstraint(
        "(status = 'open' AND ended_at IS NULL) OR (status = 'closed' AND ended_at IS NOT NULL)",
        name="status_ended_at",
    ),
    sa.Index(
        "uq_session_one_open",
        "user_id",
        unique=True,
        sqlite_where=sa.text("status = 'open' AND deleted_at IS NULL"),
        postgresql_where=sa.text("status = 'open' AND deleted_at IS NULL"),
    ),
)

session_exercise = sa.Table(
    "session_exercise",
    metadata,
    _id(),
    _fk("session_id", "session"),
    _fk("exercise_id", "exercise"),
    _fk("template_slot_id", "template_slot", nullable=True),
    _position(),
    _text("notes", nullable=True),
    sa.Index(None, "session_id"),
    sa.Index(None, "exercise_id"),
)

exercise_setting = sa.Table(
    "exercise_setting",
    metadata,
    _id(),
    _fk("session_exercise_id", "session_exercise"),
    _fk("variable_id", "variable"),
    *_values(),
    sa.UniqueConstraint("session_exercise_id", "variable_id"),
)

set_entry = sa.Table(
    "set_entry",
    metadata,
    _id(),
    _fk("session_exercise_id", "session_exercise"),
    _position(),
    sa.Column("type", sa.Text, nullable=False, server_default="work"),
    _int("reps"),
    _int("weight_g"),
    _int("duration_s"),
    _int("distance_m"),
    _text("completed_at", nullable=True),
    _text("deleted_at", nullable=True),
    _one_of("type", vocabulary.SET_TYPES),
    *(
        sa.CheckConstraint(f"{name} >= 0", name=name)
        for name in ("reps", "weight_g", "duration_s", "distance_m")
    ),
    sa.Index(None, "session_exercise_id"),
)

set_value = sa.Table(
    "set_value",
    metadata,
    _id(),
    _fk("set_entry_id", "set_entry"),
    _fk("variable_id", "variable"),
    *_values(),
    sa.UniqueConstraint("set_entry_id", "variable_id"),
)

rm_measured = sa.Table(
    "rm_measured",
    metadata,
    _id(),
    _user_id(),
    _fk("exercise_id", "exercise"),
    _int("n", nullable=False),
    _int("weight_g", nullable=False),
    _text("measured_on"),
    _text("created_at"),
    _text("deleted_at", nullable=True),
    sa.CheckConstraint("n >= 1", name="n"),
    sa.CheckConstraint("weight_g > 0", name="weight_g"),
)

goal = sa.Table(
    "goal",
    metadata,
    _id(),
    _user_id(),
    _text("metric_key"),
    _text("comparator"),
    _int("target_value", nullable=False),
    _fk("exercise_id", "exercise", nullable=True),
    _int("min_distance_m"),
    _text("deadline", nullable=True),
    _text("name", nullable=True),
    sa.Column("status", sa.Text, nullable=False, server_default="active"),
    _text("created_at"),
    _text("status_changed_at", nullable=True),
    _text("deleted_at", nullable=True),
    _one_of("comparator", vocabulary.COMPARATORS),
    _one_of("status", vocabulary.GOAL_STATUSES),
    sa.CheckConstraint("target_value > 0", name="target_value"),
    sa.CheckConstraint("min_distance_m > 0", name="min_distance_m"),
    sa.CheckConstraint("min_distance_m IS NULL OR exercise_id IS NOT NULL", name="min_distance_exercise"),
    sa.CheckConstraint(
        "(status = 'active' AND status_changed_at IS NULL) OR "
        "(status <> 'active' AND status_changed_at IS NOT NULL)",
        name="status_changed_at",
    ),
    sa.Index("ix_goal_exercise_id", "exercise_id"),
)

body_measurement = sa.Table(
    "body_measurement",
    metadata,
    _id(),
    _user_id(),
    _text("metric_key"),
    _int("value", nullable=False),
    _text("measured_on"),
    *provenance_columns(
        methods=tuple(
            method
            for method in vocabulary.PROVENANCE_METHODS
            if any(method in metric.methods for metric in metrics.of_family(metrics.BODY))
        ),
        confidences=vocabulary.PROVENANCE_CONFIDENCES,
    ),
    _text("note", nullable=True),
    _text("created_at"),
    _text("deleted_at", nullable=True),
    sa.CheckConstraint("value > 0", name="value_positive"),
    sa.Index("ix_body_measurement_user_id_metric_key_measured_on", "user_id", "metric_key", "measured_on"),
)

food = sa.Table(
    "food",
    metadata,
    _id(),
    _user_id(),
    _text("name"),
    _text("state", nullable=True),
    *nutrient_columns(),
    *provenance_columns(sources=vocabulary.FOOD_SOURCES, confidences=vocabulary.PROVENANCE_CONFIDENCES),
    _text("ciqual_code", nullable=True),
    _fk("copied_from_id", "food", nullable=True),
    _text("created_at"),
    _text("archived_at", nullable=True),
    _one_of("state", vocabulary.FOOD_STATES),
    sa.CheckConstraint(
        "(ciqual_code IS NOT NULL AND source = 'ciqual') OR "
        "(ciqual_code IS NULL AND (source IS NULL OR source <> 'ciqual'))",
        name="ciqual_code",
    ),
    sa.Index("uq_food_user_id_ciqual_code", "user_id", "ciqual_code", unique=True),
)

food_alias = sa.Table(
    "food_alias",
    metadata,
    _id(),
    _fk("food_id", "food"),
    _text("alias"),
    _text("alias_normalised", nullable=False),
    sa.UniqueConstraint("food_id", "alias_normalised"),
    sa.Index(None, "alias_normalised"),
)

food_portion = sa.Table(
    "food_portion",
    metadata,
    _id(),
    _fk("food_id", "food"),
    _text("label"),
    _text("label_key"),
    _int("grams", nullable=False),
    _text("deleted_at", nullable=True),
    sa.CheckConstraint("grams > 0", name="grams"),
    sa.Index(None, "food_id"),
)

recipe = sa.Table(
    "recipe",
    metadata,
    _id(),
    _fk("food_id", "food"),
    sa.Column("servings", sa.Integer, nullable=False),
    _int("cooked_grams"),
    sa.CheckConstraint("servings BETWEEN 1 AND 100", name="servings"),
    sa.CheckConstraint("cooked_grams > 0", name="cooked_grams"),
    sa.UniqueConstraint("food_id"),
)

recipe_item = sa.Table(
    "recipe_item",
    metadata,
    _id(),
    _fk("recipe_id", "recipe"),
    _fk("food_id", "food"),
    _int("grams", nullable=False),
    _position(),
    _text("deleted_at", nullable=True),
    _fk("portion_id", "food_portion", nullable=True),
    _int("portion_count"),
    sa.CheckConstraint("grams > 0", name="grams"),
    sa.CheckConstraint("portion_count > 0", name="portion_count"),
    _both_or_neither("portion_id", "portion_count", "portion_pair"),
    sa.Index(None, "recipe_id"),
)

food_entry = sa.Table(
    "food_entry",
    metadata,
    _id(),
    _user_id(),
    _text("local_date"),
    _text("meal"),
    _fk("food_id", "food"),
    _int("grams"),
    _int("servings"),
    _fk("portion_id", "food_portion", nullable=True),
    _text("precision"),
    _text("created_at"),
    _text("deleted_at", nullable=True),
    _int("portion_count"),
    _one_of("meal", vocabulary.MEALS),
    _one_of("precision", vocabulary.ENTRY_PRECISIONS),
    sa.CheckConstraint("grams > 0", name="grams"),
    sa.CheckConstraint("servings > 0", name="servings"),
    sa.CheckConstraint("portion_count > 0", name="portion_count"),
    _both_or_neither("portion_id", "portion_count", "portion_pair"),
    _exactly_one("grams", "servings", "quantity"),
    sa.CheckConstraint("portion_id IS NULL OR grams IS NOT NULL", name="portion_grams"),
    sa.Index(None, "food_id"),
    sa.Index(None, "user_id", "local_date"),
)

food_day = sa.Table(
    "food_day",
    metadata,
    _id(),
    _user_id(),
    _text("local_date"),
    _text("completed_at", nullable=True),
    sa.UniqueConstraint("user_id", "local_date"),
)

macro_set = sa.Table(
    "macro_set",
    metadata,
    _id(),
    _user_id(),
    _text("name"),
    *nutrient_columns(),
    _text("created_at"),
    _text("archived_at", nullable=True),
    sa.CheckConstraint("energy IS NOT NULL AND energy > 0", name="energy_required"),
)

quick_entry = sa.Table(
    "quick_entry",
    metadata,
    _id(),
    _user_id(),
    _text("local_date"),
    _text("meal"),
    _text("label", nullable=True),
    *nutrient_columns(),
    _text("created_at"),
    _text("deleted_at", nullable=True),
    _fk("macro_set_id", "macro_set", nullable=True),
    _int("macro_set_count"),
    _one_of("meal", vocabulary.MEALS),
    sa.CheckConstraint("energy IS NOT NULL AND energy > 0", name="energy_required"),
    sa.CheckConstraint("macro_set_count > 0", name="macro_set_count"),
    _both_or_neither("macro_set_id", "macro_set_count", "macro_set_pair"),
    sa.Index(None, "user_id", "local_date"),
)

raw_input = sa.Table(
    "raw_input",
    metadata,
    _id(),
    sa.Column("user_id", sa.Integer, nullable=False),  # indexed by the (user_id, id) index below
    _text("kind"),
    _text("subject"),
    _text("text"),
    _text("local_date", nullable=True),
    _text("meal", nullable=True),
    _text("status"),
    _text("prompt_version", nullable=True),
    _text("model", nullable=True),
    _text("run_id", nullable=True),
    _text("parse_json", nullable=True),
    _text("error_code", nullable=True),
    _text("upstream_code", nullable=True),
    _text("created_at"),
    _text("processed_at", nullable=True),
    _text("committed_at", nullable=True),
    _text("deleted_at", nullable=True),
    sa.Column("session_id", sa.Integer, sa.ForeignKey("session.id"), nullable=True),
    _one_of("kind", vocabulary.RAW_INPUT_KINDS),
    _one_of("subject", vocabulary.RAW_INPUT_SUBJECTS),
    _one_of("meal", vocabulary.MEALS),
    _one_of("status", vocabulary.RAW_INPUT_STATUSES),
    sa.CheckConstraint(
        "subject <> 'meal' OR (local_date IS NOT NULL AND meal IS NOT NULL)", name="meal_fields"
    ),
    sa.CheckConstraint(
        "subject <> 'session' OR (local_date IS NOT NULL AND meal IS NULL)", name="session_fields"
    ),
    sa.CheckConstraint(
        "session_id IS NULL OR (subject = 'session' AND status = 'committed')", name="session_link"
    ),
    sa.CheckConstraint("status NOT IN ('parsed', 'committed') OR parse_json IS NOT NULL", name="parsed"),
    sa.CheckConstraint("status <> 'failed' OR error_code IS NOT NULL", name="failed"),
    sa.CheckConstraint(
        "(status <> 'committed' OR committed_at IS NOT NULL) AND "
        "(status = 'committed' OR committed_at IS NULL)",
        name="committed",
    ),
    sa.Index(None, "user_id", "id"),
)

nutrition_plan = sa.Table(
    "nutrition_plan",
    metadata,
    _id(),
    _user_id(),
    _text("name", nullable=True),
    _text("start_date"),
    _text("end_date", nullable=True),
    *nutrient_columns(positive=True),
    _text("created_at"),
    _text("deleted_at", nullable=True),
    sa.CheckConstraint("end_date IS NULL OR end_date >= start_date", name="period"),
    sa.CheckConstraint("energy IS NOT NULL", name="energy_required"),
)

food_exclusion = sa.Table(
    "food_exclusion",
    metadata,
    _id(),
    _user_id(),
    _fk("food_id", "food", nullable=True),
    _text("term", nullable=True),
    _text("kind"),
    _text("created_at"),
    _text("deleted_at", nullable=True),
    _one_of("kind", vocabulary.EXCLUSION_KINDS),
    _exactly_one("food_id", "term", "target"),
)

device = sa.Table(
    "device",
    metadata,
    _id(),
    _user_id(),
    _text("name"),
    _text("token_hash", nullable=True),
    _text("created_at"),
    _text("last_seen_at", nullable=True),
    _text("revoked_at", nullable=True),
    sa.UniqueConstraint("token_hash"),
    sa.Index(
        "uq_device_active_name",
        "user_id",
        "name",
        unique=True,
        sqlite_where=sa.text("revoked_at IS NULL"),
        postgresql_where=sa.text("revoked_at IS NULL"),
    ),
)

pairing_code = sa.Table(
    "pairing_code",
    metadata,
    _id(),
    _fk("device_id", "device"),
    _text("code_hash"),
    _text("expires_at"),
    sa.Column("attempts", sa.Integer, nullable=False, server_default="0"),
    _text("used_at", nullable=True),
    sa.CheckConstraint("attempts >= 0", name="attempts"),
)

app_setting = sa.Table(
    "app_setting",
    metadata,
    _id(),
    _user_id(),
    _text("key"),
    _text("value"),
    sa.UniqueConstraint("user_id", "key"),
)

aiport_setting = sa.Table(
    "aiport_setting",
    metadata,
    _id(),
    _user_id(),
    _text("base_url", nullable=True),
    _text("model", nullable=True),
    _text("api_key", nullable=True),
    _int("timeout_seconds"),
    _text("stt_profile", nullable=True),
    _text("stt_language", nullable=True),
    _text("updated_at"),
    sa.UniqueConstraint("user_id"),
    sa.CheckConstraint("timeout_seconds IS NULL OR timeout_seconds BETWEEN 5 AND 300", name="timeout_range"),
)
