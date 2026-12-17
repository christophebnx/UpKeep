"""Edge cases of `storage.migrate` and `storage.db` on real temporary databases."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import sqlalchemy as sa
from alembic.config import Config
from sqlalchemy.engine import Engine
from support.migrations import REAL_UPGRADE

from upkeep.cli import main
from upkeep.config import Settings
from upkeep.domain import metrics
from upkeep.storage import db, migrate, schema
from upkeep.storage.errors import MigrationError


def _unknown_message(subject: str, revision: str) -> str:
    return (
        f"{subject} is at revision {revision}, unknown to this version (head {migrate.head_revision()}): "
        "it needs newer code, or it comes from release 1.0.0, which cannot be upgraded (D-082)"
    )


def _tables(engine: Engine) -> set[str]:
    return set(sa.inspect(engine).get_table_names())


def test_upgrade_from_empty_creates_every_table(settings: Settings) -> None:
    engine = db.create_engine(settings.database_path)
    try:
        migrate.upgrade_to_head(engine)
        assert _tables(engine) == set(schema.metadata.tables) | {"alembic_version"}
    finally:
        engine.dispose()


def test_second_upgrade_keeps_the_data(migrated_engine: Engine) -> None:
    row = {"user_id": 1, "name": "Squat", "category": "strength", "location": "gym"}
    with migrated_engine.begin() as connection:
        connection.execute(sa.insert(schema.exercise).values(row))
    migrate.upgrade_to_head(migrated_engine)
    with migrated_engine.connect() as connection:
        assert connection.execute(sa.select(schema.exercise.c.name)).scalars().all() == ["Squat"]


def test_foreign_keys_are_back_on_after_an_upgrade(settings: Settings) -> None:
    engine = db.create_engine(settings.database_path)
    try:
        migrate.upgrade_to_head(engine)
        with engine.connect() as connection:  # the pooled connection used by the upgrade
            assert connection.exec_driver_sql("PRAGMA foreign_keys").scalar_one() == 1
    finally:
        engine.dispose()


def test_upgrade_breaking_a_foreign_key_is_rolled_back(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    def upgrade_leaving_an_orphan(config: Config, revision: str, **kwargs: Any) -> None:
        REAL_UPGRADE(config, revision, **kwargs)
        connection: sa.Connection = config.attributes["connection"]
        connection.execute(
            sa.insert(schema.exercise_alias).values(exercise_id=999, alias="x", alias_normalised="x")
        )

    monkeypatch.setattr(migrate.command, "upgrade", upgrade_leaving_an_orphan)
    engine = db.create_engine(settings.database_path)
    try:
        with pytest.raises(MigrationError, match="1 foreign key"):
            migrate.upgrade_to_head(engine)
        assert migrate.current_revision(engine) is None
        assert _tables(engine) == set()
        with engine.connect() as connection:
            assert connection.exec_driver_sql("PRAGMA foreign_keys").scalar_one() == 1
    finally:
        engine.dispose()


def test_failing_upgrade_leaves_the_database_at_its_revision(
    settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    def failing_upgrade(config: Config, revision: str, **kwargs: Any) -> None:
        REAL_UPGRADE(config, revision, **kwargs)
        raise RuntimeError("disk full")

    monkeypatch.setattr(migrate.command, "upgrade", failing_upgrade)
    engine = db.create_engine(settings.database_path)
    try:
        with pytest.raises(RuntimeError):
            migrate.upgrade_to_head(engine)
        assert migrate.current_revision(engine) is None
        assert _tables(engine) == set()
    finally:
        engine.dispose()


def test_no_migration_shipped_is_an_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    scripts = tmp_path / "migrations"
    (scripts / "versions").mkdir(parents=True)
    (scripts / "env.py").write_text("", encoding="utf-8")
    monkeypatch.setattr(migrate, "MIGRATIONS", scripts)
    with pytest.raises(MigrationError, match="no migration found"):
        migrate.head_revision()


def test_unknown_synchronous_mode_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(db, "SYNCHRONOUS", "FAST")
    engine = db.create_engine(tmp_path / "x.sqlite")
    try:
        with pytest.raises(ValueError, match="invalid synchronous mode"):
            engine.connect()
    finally:
        engine.dispose()


@pytest.mark.real_fsync(reason="checks the production synchronous pragma")
def test_synchronous_full_outside_the_test_suite(tmp_path: Path) -> None:
    engine = db.create_engine(tmp_path / "x.sqlite")
    try:
        with engine.connect() as connection:
            assert connection.exec_driver_sql("PRAGMA synchronous").scalar_one() == 2  # FULL
    finally:
        engine.dispose()


def test_transactions_take_the_write_lock_up_front(migrated_engine: Engine, settings: Settings) -> None:
    other = db.create_engine(settings.database_path)
    try:
        with migrated_engine.begin(), other.connect() as connection:
            driver = connection.connection.driver_connection  # no SQLAlchemy autobegin
            driver.execute("PRAGMA busy_timeout = 0")
            with pytest.raises(sa.exc.OperationalError, match="locked"):
                connection.begin()
            assert driver.execute("SELECT count(*) FROM exercise").fetchone() == (0,)  # WAL: reads still pass
    finally:
        other.dispose()


@pytest.mark.parametrize("revision", ["0012", "0012", "9999"])
def test_unknown_revision_is_refused_before_any_write(settings: Settings, revision: str) -> None:
    engine = db.create_engine(settings.database_path)
    try:
        migrate.upgrade_to_head(engine)
        with engine.begin() as connection:
            connection.exec_driver_sql("UPDATE alembic_version SET version_num = ?", (revision,))
        assert not migrate.is_up_to_date(engine)
        message = _unknown_message("database", revision)
        with pytest.raises(MigrationError) as caught:
            migrate.upgrade_to_head(engine)
        assert str(caught.value) == message
        with pytest.raises(MigrationError, match="unknown to this version"):
            migrate.pending(engine)
        assert migrate.current_revision(engine) == revision
    finally:
        engine.dispose()


@pytest.mark.parametrize("revision", ["0012", "9999"])
def test_migrate_refuses_an_unknown_revision_without_snapshot(
    settings: Settings, settings_file: Path, revision: str, capsys: pytest.CaptureFixture[str]
) -> None:
    engine = db.create_engine(settings.database_path)
    try:
        migrate.upgrade_to_head(engine)
        with engine.begin() as connection:
            connection.exec_driver_sql("UPDATE alembic_version SET version_num = ?", (revision,))
    finally:
        engine.dispose()
    assert main(["migrate", "--config", str(settings_file)]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == f"upkeep: error: {_unknown_message('database', revision)}\n"
    assert not settings.backups_dir.exists() or list(settings.backups_dir.iterdir()) == []
    assert migrate.revision_of_file(settings.database_path) == revision


def test_pending_is_true_for_an_empty_database_and_false_at_the_head(settings: Settings) -> None:
    engine = db.create_engine(settings.database_path)
    try:
        assert migrate.pending(engine)
        migrate.upgrade_to_head(engine)
        assert not migrate.pending(engine)
    finally:
        engine.dispose()


def test_check_known_names_the_subject() -> None:
    migrate.check_known("0001", "snapshot")
    with pytest.raises(MigrationError, match=r"^snapshot is at revision 0012, unknown"):
        migrate.check_known("0012", "snapshot")


def test_non_database_file_is_a_migration_error(settings: Settings) -> None:
    settings.database_path.write_bytes(b"this is not a database" * 300)
    engine = db.create_engine(settings.database_path)
    try:
        with pytest.raises(MigrationError, match="cannot be read"):
            migrate.current_revision(engine)
        with pytest.raises(MigrationError, match="cannot be read"):
            migrate.upgrade_to_head(engine)
    finally:
        engine.dispose()


def test_template_names_are_unique_per_user(migrated_engine: Engine) -> None:
    row = {"user_id": 1, "name": "Salle A", "location": "gym", "position": 0}
    with migrated_engine.begin() as connection:
        connection.execute(sa.insert(schema.template).values(row))
        connection.execute(sa.insert(schema.template).values({**row, "user_id": 2}))
    with pytest.raises(sa.exc.IntegrityError), migrated_engine.begin() as connection:
        connection.execute(sa.insert(schema.template).values({**row, "position": 1}))


def test_head_is_0011_and_the_squash_goals_body_foods_food_log_and_plans_ship() -> None:
    assert migrate.head_revision() == "0011"
    assert migrate.known_revisions() == [
        "0001",
        "0002",
        "0003",
        "0004",
        "0005",
        "0006",
        "0007",
        "0008",
        "0009",
        "0010",
        "0011",
    ]
    shipped = sorted(path.name for path in (migrate.MIGRATIONS / "versions").glob("*.py"))
    assert shipped == [
        "0001_initial_schema.py",
        "0002_goals.py",
        "0003_body_measurement.py",
        "0004_foods.py",
        "0005_food_log.py",
        "0006_nutrition_plans.py",
        "0007_raw_input.py",
        "0008_energy.py",
        "0009_aiport_connection.py",
        "0010_raw_input_audio.py",
        "0011_nutrition_plan_default.py",
    ]


def _description(engine: Engine) -> dict[str, Any]:
    """Tables, columns (type, nullability, default), indexes (uniqueness, partial `WHERE`), unique
    constraints, foreign keys and normalised check constraints of every table but `alembic_version`."""
    inspector = sa.inspect(engine)
    with engine.connect() as connection:
        partial = dict(
            connection.exec_driver_sql(
                "SELECT name, sql FROM sqlite_master WHERE type = 'index' AND sql LIKE '%WHERE%'"
            ).all()
        )
    described: dict[str, Any] = {}
    for table in sorted(set(inspector.get_table_names()) - {"alembic_version"}):
        described[table] = {
            "columns": [
                (c["name"], str(c["type"]), c["nullable"], str(c["default"]))
                for c in inspector.get_columns(table)
            ],
            "pk": inspector.get_pk_constraint(table)["constrained_columns"],
            "indexes": sorted(
                (
                    i["name"],
                    tuple(i["column_names"]),
                    bool(i["unique"]),
                    " ".join(partial.get(i["name"], "").split()),
                )
                for i in inspector.get_indexes(table)
            ),
            "unique": sorted(
                (u["name"], tuple(u["column_names"])) for u in inspector.get_unique_constraints(table)
            ),
            "foreign_keys": sorted(
                (
                    f["name"],
                    tuple(f["constrained_columns"]),
                    f["referred_table"],
                    tuple(f["referred_columns"]),
                )
                for f in inspector.get_foreign_keys(table)
            ),
            "checks": sorted(
                (c["name"], " ".join(c["sqltext"].split()).replace("(", "").replace(")", ""))
                for c in inspector.get_check_constraints(table)
            ),
        }
    return described


def test_the_migrated_schema_equals_the_metadata(tmp_path: Path, settings: Settings) -> None:
    migrated = db.create_engine(settings.database_path)
    created = sa.create_engine(f"sqlite:///{tmp_path / 'created.sqlite'}")
    try:
        migrate.upgrade_to_head(migrated)
        schema.metadata.create_all(created)
        assert _description(migrated) == _description(created)
        assert set(_description(migrated)) == set(schema.metadata.tables)
    finally:
        migrated.dispose()
        created.dispose()


def test_downgrade_to_base_then_upgrade_again(migrated_engine: Engine) -> None:
    with migrated_engine.connect() as connection:
        driver = connection.connection.driver_connection
        driver.execute("PRAGMA foreign_keys = OFF")
        try:
            with connection.begin():
                migrate.command.downgrade(migrate._config(connection), "base")
        finally:
            driver.execute("PRAGMA foreign_keys = ON")
    assert migrate.current_revision(migrated_engine) is None
    assert _tables(migrated_engine) == {"alembic_version"}
    migrate.upgrade_to_head(migrated_engine)
    assert migrate.current_revision(migrated_engine) == "0011"
    assert _tables(migrated_engine) == set(schema.metadata.tables) | {"alembic_version"}


def test_the_schema_has_no_seed_key(migrated_engine: Engine) -> None:
    columns = {column["name"] for column in sa.inspect(migrated_engine).get_columns("exercise")}
    assert "seed_key" not in columns


# --- 0002: goals (C1, D-103)


def _goal(**values: object) -> dict[str, object]:
    base = {
        "user_id": 1,
        "metric_key": "body.weight",
        "comparator": "at_most",
        "target_value": 85000,
        "status": "active",
        "created_at": "2026-11-03T18:04:05Z",
    }
    return {**base, **values}


@pytest.mark.parametrize(
    "values",
    [
        {"status": "reached"},
        {"status": "active", "status_changed_at": "2026-11-04T00:00:00Z"},
        {"target_value": 0},
        {"comparator": "equal"},
        {"status": "done", "status_changed_at": "2026-11-04T00:00:00Z"},
        {"min_distance_m": 10000},
        {"exercise_id": 1, "min_distance_m": 0},
    ],
)
def test_goal_checks_refuse_invalid_rows(migrated_engine: Engine, values: dict[str, object]) -> None:
    exercise = {"user_id": 1, "name": "Course", "category": "cardio", "location": "gym"}
    with migrated_engine.begin() as connection:
        connection.execute(sa.insert(schema.exercise).values(exercise))
    with pytest.raises(sa.exc.IntegrityError), migrated_engine.begin() as connection:
        connection.execute(sa.insert(schema.goal).values(_goal(**values)))


def test_goal_accepts_valid_rows(migrated_engine: Engine) -> None:
    exercise = {"user_id": 1, "name": "Course", "category": "cardio", "location": "gym"}
    with migrated_engine.begin() as connection:
        connection.execute(sa.insert(schema.exercise).values(exercise))
        connection.execute(sa.insert(schema.goal).values(_goal()))
        connection.execute(
            sa.insert(schema.goal).values(
                _goal(
                    status="reached",
                    status_changed_at="2026-11-04T00:00:00Z",
                    exercise_id=1,
                    min_distance_m=10000,
                )
            )
        )
        assert connection.execute(sa.select(sa.func.count()).select_from(schema.goal)).scalar_one() == 2


def test_a_0001_database_upgrades_to_0002_keeping_its_data(settings: Settings) -> None:
    engine = db.create_engine(settings.database_path)
    try:
        with engine.begin() as connection:
            migrate.command.upgrade(migrate._config(connection), "0001")
        assert migrate.current_revision(engine) == "0001" and "goal" not in _tables(engine)
        row = {"user_id": 1, "name": "Squat", "category": "strength", "location": "gym"}
        with engine.begin() as connection:
            connection.execute(sa.insert(schema.exercise).values(row))
        assert migrate.pending(engine)
        migrate.upgrade_to_head(engine)
        assert migrate.current_revision(engine) == "0011" and "goal" in _tables(engine)
        with engine.connect() as connection:
            assert connection.execute(sa.select(schema.exercise.c.name)).scalars().all() == ["Squat"]
    finally:
        engine.dispose()


def test_downgrade_to_0001_drops_goals_and_up_again_restores_them(migrated_engine: Engine) -> None:
    with migrated_engine.connect() as connection, connection.begin():
        migrate.command.downgrade(migrate._config(connection), "0001")
    assert migrate.current_revision(migrated_engine) == "0001"
    assert "goal" not in _tables(migrated_engine)
    migrate.upgrade_to_head(migrated_engine)
    assert "goal" in _tables(migrated_engine)


# --- 0003: body measurements (B1, D-110)


def _measurement(**values: object) -> dict[str, object]:
    row: dict[str, object] = {
        "user_id": 1,
        "metric_key": "body.weight",
        "value": 99_400,
        "measured_on": "2026-12-15",
        "created_at": "2026-12-16T08:00:00Z",
    }
    return {**row, **values}


@pytest.mark.parametrize(
    "values",
    [{"value": 0}, {"value": -1}, {"method": "scale_x"}, {"confidence": "sure"}, {"value": None}],
)
def test_body_measurement_checks_refuse_invalid_rows(
    migrated_engine: Engine, values: dict[str, object]
) -> None:
    with pytest.raises(sa.exc.IntegrityError), migrated_engine.begin() as connection:
        connection.execute(sa.insert(schema.body_measurement).values(_measurement(**values)))


def test_body_measurement_accepts_unknown_and_known_provenance(migrated_engine: Engine) -> None:
    with migrated_engine.begin() as connection:
        connection.execute(sa.insert(schema.body_measurement).values(_measurement()))
        connection.execute(
            sa.insert(schema.body_measurement).values(
                _measurement(method="tape", confidence="high", note="x")
            )
        )
        count = connection.execute(
            sa.select(sa.func.count()).select_from(schema.body_measurement)
        ).scalar_one()
    assert count == 2


def test_a_0002_database_upgrades_to_the_head_keeping_its_goals(settings: Settings) -> None:
    engine = db.create_engine(settings.database_path)
    try:
        with engine.begin() as connection:
            migrate.command.upgrade(migrate._config(connection), "0002")
        assert "body_measurement" not in _tables(engine)
        row = {
            "user_id": 1,
            "metric_key": "body.weight",
            "comparator": "at_most",
            "target_value": 85_000,
            "created_at": "2026-12-16T08:00:00Z",
        }
        with engine.begin() as connection:
            connection.execute(sa.insert(schema.goal).values(row))
        migrate.upgrade_to_head(engine)
        assert migrate.current_revision(engine) == "0011" and "body_measurement" in _tables(engine)
        with engine.connect() as connection:
            assert connection.execute(sa.select(schema.goal.c.target_value)).scalars().all() == [85_000]
    finally:
        engine.dispose()


def test_downgrade_to_0002_drops_body_measurements_and_up_again_restores_them(
    migrated_engine: Engine,
) -> None:
    with migrated_engine.connect() as connection, connection.begin():
        migrate.command.downgrade(migrate._config(connection), "0002")
    assert migrate.current_revision(migrated_engine) == "0002"
    assert "body_measurement" not in _tables(migrated_engine)
    migrate.upgrade_to_head(migrated_engine)
    assert "body_measurement" in _tables(migrated_engine)


# --- 0004: foods (N1, D-120, D-122)

FOOD_TABLES = {"food", "food_alias", "food_portion"}


def _food(**values: object) -> dict[str, object]:
    base = {"user_id": 1, "name": "Lentilles", "created_at": "2026-12-16T00:00:00Z", "source": "manual"}
    return {**base, **values}


def test_food_columns_include_every_nutrient() -> None:
    assert set(metrics.NUTRIENTS) <= set(schema.food.c.keys())


def test_a_0002_database_upgrades_to_0004_keeping_its_goals(settings: Settings) -> None:
    engine = db.create_engine(settings.database_path)
    try:
        with engine.begin() as connection:
            migrate.command.upgrade(migrate._config(connection), "0002")
            connection.execute(sa.insert(schema.goal).values(_goal()))
        assert FOOD_TABLES.isdisjoint(_tables(engine))
        migrate.upgrade_to_head(engine)
        assert _tables(engine) >= FOOD_TABLES
        with engine.connect() as connection:
            assert connection.execute(sa.select(sa.func.count()).select_from(schema.goal)).scalar_one() == 1
    finally:
        engine.dispose()


def test_0004_downgrades_to_0003_and_back(migrated_engine: Engine) -> None:
    with migrated_engine.connect() as connection:
        driver = connection.connection.driver_connection
        driver.execute("PRAGMA foreign_keys = OFF")
        try:
            with connection.begin():
                migrate.command.downgrade(migrate._config(connection), "0003")
        finally:
            driver.execute("PRAGMA foreign_keys = ON")
    assert migrate.current_revision(migrated_engine) == "0003"
    assert FOOD_TABLES.isdisjoint(_tables(migrated_engine)) and "body_measurement" in _tables(migrated_engine)
    migrate.upgrade_to_head(migrated_engine)
    assert _tables(migrated_engine) >= FOOD_TABLES


@pytest.mark.parametrize(
    "values",
    [
        {"energy": -1},
        {"salt": -1},
        {"source": "ciqual"},
        {"ciqual_code": "20502"},
        {"ciqual_code": "20502", "source": "manual"},
        {"source": "device"},
        {"state": "frozen"},
        {"confidence": "sure"},
    ],
)
def test_food_checks_refuse_invalid_rows(migrated_engine: Engine, values: dict[str, object]) -> None:
    with pytest.raises(sa.exc.IntegrityError), migrated_engine.begin() as connection:
        connection.execute(sa.insert(schema.food).values(_food(**values)))


def test_food_accepts_valid_rows_and_checks_its_unique_code(migrated_engine: Engine) -> None:
    ciqual = {"source": "ciqual", "ciqual_code": "20502"}
    with migrated_engine.begin() as connection:
        connection.execute(sa.insert(schema.food).values(_food(energy=0, state="raw")))
        connection.execute(sa.insert(schema.food).values(_food(source=None)))  # two NULL codes
        connection.execute(sa.insert(schema.food).values(_food(**ciqual)))
        connection.execute(sa.insert(schema.food).values(_food(user_id=2, **ciqual)))
    with pytest.raises(sa.exc.IntegrityError), migrated_engine.begin() as connection:
        connection.execute(sa.insert(schema.food).values(_food(**ciqual)))


def test_food_children_checks(migrated_engine: Engine) -> None:
    with migrated_engine.begin() as connection:
        food_id = connection.execute(sa.insert(schema.food).values(_food())).inserted_primary_key[0]
        connection.execute(
            sa.insert(schema.food_alias).values(
                food_id=food_id, alias="Lentilles", alias_normalised="lentilles"
            )
        )
        connection.execute(
            sa.insert(schema.food_portion).values(food_id=food_id, label="un bol", label_key="bol", grams=200)
        )
    with pytest.raises(sa.exc.IntegrityError), migrated_engine.begin() as connection:
        connection.execute(
            sa.insert(schema.food_alias).values(
                food_id=food_id, alias="LENTILLES", alias_normalised="lentilles"
            )
        )
    with pytest.raises(sa.exc.IntegrityError), migrated_engine.begin() as connection:
        connection.execute(
            sa.insert(schema.food_portion).values(food_id=food_id, label="rien", label_key="rien", grams=0)
        )
    with pytest.raises(sa.exc.IntegrityError), migrated_engine.begin() as connection:
        connection.execute(
            sa.insert(schema.food_portion).values(food_id=999, label="x", label_key="x", grams=1)
        )


# --- 0005: recipes and the food log (N3, D-140, D-142, D-144)

FOOD_LOG_TABLES = {"recipe", "recipe_item", "food_entry", "food_day"}


def test_a_0004_database_upgrades_to_0005_keeping_its_foods(settings: Settings) -> None:
    engine = db.create_engine(settings.database_path)
    try:
        with engine.begin() as connection:
            migrate.command.upgrade(migrate._config(connection), "0004")
            connection.execute(sa.insert(schema.food).values(_food(name="Lentilles")))
        assert FOOD_LOG_TABLES.isdisjoint(_tables(engine))
        migrate.upgrade_to_head(engine)
        assert _tables(engine) >= FOOD_LOG_TABLES
        with engine.connect() as connection:
            assert connection.execute(sa.select(sa.func.count()).select_from(schema.food)).scalar_one() == 1
    finally:
        engine.dispose()


def test_0005_downgrades_to_0004_and_back(migrated_engine: Engine) -> None:
    with migrated_engine.connect() as connection:
        driver = connection.connection.driver_connection
        driver.execute("PRAGMA foreign_keys = OFF")
        try:
            with connection.begin():
                migrate.command.downgrade(migrate._config(connection), "0004")
        finally:
            driver.execute("PRAGMA foreign_keys = ON")
    assert migrate.current_revision(migrated_engine) == "0004"
    assert FOOD_LOG_TABLES.isdisjoint(_tables(migrated_engine)) and _tables(migrated_engine) >= FOOD_TABLES
    migrate.upgrade_to_head(migrated_engine)
    assert _tables(migrated_engine) >= FOOD_LOG_TABLES
    with migrated_engine.connect() as connection:
        indexes = {row[1] for row in connection.exec_driver_sql("PRAGMA index_list(food_entry)")}
    assert {"ix_food_entry_user_id_local_date", "ix_food_entry_food_id", "ix_food_entry_user_id"} <= indexes


# --- 0006: nutrition plans and food exclusions (N4, D-150, D-153)

PLAN_TABLES = {"nutrition_plan", "food_exclusion"}


def _plan(**values: object) -> dict[str, object]:
    base = {"user_id": 1, "start_date": "2027-01-01", "energy": 2200, "created_at": "2026-12-16T00:00:00Z"}
    return {**base, **values}


def _exclusion(**values: object) -> dict[str, object]:
    base = {"user_id": 1, "term": "porc", "kind": "refused", "created_at": "2026-12-16T00:00:00Z"}
    return {**base, **values}


def test_a_0005_database_upgrades_to_0006_keeping_its_food_log(settings: Settings) -> None:
    engine = db.create_engine(settings.database_path)
    try:
        with engine.begin() as connection:
            migrate.command.upgrade(migrate._config(connection), "0005")
            connection.execute(sa.insert(schema.food).values(_food(name="Lentilles")))
        assert PLAN_TABLES.isdisjoint(_tables(engine))
        migrate.upgrade_to_head(engine)
        assert _tables(engine) >= PLAN_TABLES
        with engine.connect() as connection:
            assert connection.execute(sa.select(sa.func.count()).select_from(schema.food)).scalar_one() == 1
    finally:
        engine.dispose()


def test_0006_downgrades_to_0005_and_back_keeping_the_food_log(migrated_engine: Engine) -> None:
    with migrated_engine.begin() as connection:
        food_id = connection.execute(sa.insert(schema.food).values(_food())).inserted_primary_key[0]
        connection.execute(
            sa.insert(schema.food_entry).values(
                user_id=1, local_date="2026-11-03", meal="lunch", food_id=food_id, grams=100,
                precision="weighed", created_at="2026-11-03T10:00:00Z",
            )
        )  # fmt: skip
    with migrated_engine.connect() as connection:
        driver = connection.connection.driver_connection
        driver.execute("PRAGMA foreign_keys = OFF")
        try:
            with connection.begin():
                migrate.command.downgrade(migrate._config(connection), "0005")
        finally:
            driver.execute("PRAGMA foreign_keys = ON")
    assert migrate.current_revision(migrated_engine) == "0005"
    assert PLAN_TABLES.isdisjoint(_tables(migrated_engine)) and _tables(migrated_engine) >= FOOD_LOG_TABLES
    migrate.upgrade_to_head(migrated_engine)
    assert _tables(migrated_engine) >= PLAN_TABLES
    with migrated_engine.connect() as connection:
        assert connection.execute(sa.select(sa.func.count()).select_from(schema.food_entry)).scalar_one() == 1
        for table in PLAN_TABLES:
            indexes = {row[1] for row in connection.exec_driver_sql(f"PRAGMA index_list({table})")}
            assert f"ix_{table}_user_id" in indexes


@pytest.mark.parametrize(
    "values",
    [
        {"energy": None},
        {"energy": 0},
        {"energy": -5},
        {"protein": 0},
        {"salt": -1},
        {"start_date": "2027-02-01", "end_date": "2027-01-31"},
        {"start_date": None},
    ],
)
def test_nutrition_plan_checks_refuse_invalid_rows(
    migrated_engine: Engine, values: dict[str, object]
) -> None:
    with pytest.raises(sa.exc.IntegrityError), migrated_engine.begin() as connection:
        connection.execute(sa.insert(schema.nutrition_plan).values(_plan(**values)))


def test_nutrition_plan_accepts_valid_rows(migrated_engine: Engine) -> None:
    with migrated_engine.begin() as connection:
        connection.execute(sa.insert(schema.nutrition_plan).values(_plan()))  # open-ended, energy only
        connection.execute(
            sa.insert(schema.nutrition_plan).values(
                _plan(start_date="2027-03-01", end_date="2027-03-01", protein=1, salt=6000, name="Un jour")
            )
        )  # a one-day period is valid
        assert (
            connection.execute(sa.select(sa.func.count()).select_from(schema.nutrition_plan)).scalar_one()
            == 2
        )


@pytest.mark.parametrize(
    "values",
    [
        {"kind": "banned"},
        {"term": None},  # neither a food nor a term
        {"food_id": 1},  # both
        {"term": None, "food_id": 999},  # unknown food
        {"kind": None},
    ],
)
def test_food_exclusion_checks_refuse_invalid_rows(
    migrated_engine: Engine, values: dict[str, object]
) -> None:
    with migrated_engine.begin() as connection:
        connection.execute(sa.insert(schema.food).values(_food()))
    with pytest.raises(sa.exc.IntegrityError), migrated_engine.begin() as connection:
        connection.execute(sa.insert(schema.food_exclusion).values(_exclusion(**values)))


def test_food_exclusion_accepts_a_food_or_a_term(migrated_engine: Engine) -> None:
    with migrated_engine.begin() as connection:
        food_id = connection.execute(sa.insert(schema.food).values(_food())).inserted_primary_key[0]
        connection.execute(sa.insert(schema.food_exclusion).values(_exclusion(kind="limited")))
        connection.execute(
            sa.insert(schema.food_exclusion).values(_exclusion(term=None, food_id=food_id, kind="refused"))
        )
        assert (
            connection.execute(sa.select(sa.func.count()).select_from(schema.food_exclusion)).scalar_one()
            == 2
        )


def test_energy_columns_keep_the_open_session_index_and_refuse_bad_values(migrated_engine: Engine) -> None:
    with migrated_engine.connect() as connection:
        index = connection.exec_driver_sql(
            "SELECT sql FROM sqlite_master WHERE name = 'uq_session_one_open'"
        ).scalar_one()
    assert "UNIQUE" in index and "status = 'open' AND deleted_at IS NULL" in index
    exercise = {"user_id": 1, "category": "strength", "location": "gym"}
    session = {
        "user_id": 1,
        "local_date": "2026-12-16",
        "time_zone": "UTC",
        "started_at": "2026-12-16T10:00:00Z",
        "ended_at": "2026-12-16T11:00:00Z",
        "location": "gym",
        "status": "closed",
    }
    bad = [
        (schema.exercise, {**exercise, "name": "a", "met_tenths": 5}),
        (schema.exercise, {**exercise, "name": "b", "met_tenths": 250}),
        (schema.exercise, {**exercise, "name": "c", "energy_method": "swim"}),
        (schema.session, {**session, "measured_kcal": 0}),
        (schema.session, {**session, "measured_kcal": 6000}),
        (schema.session, {**session, "source": "device"}),
        (schema.session, {**session, "measured_kcal": 650, "source": "scale"}),
    ]
    for table, row in bad:
        with pytest.raises(sa.exc.IntegrityError), migrated_engine.begin() as connection:
            connection.execute(sa.insert(table).values(row))
    with migrated_engine.begin() as connection:
        connection.execute(
            sa.insert(schema.session).values({**session, "measured_kcal": 650, "source": "device"})
        )


# --- 0007: raw inputs of the AI ingestion (A1, D-160)


def test_0007_downgrades_to_0006_and_back_keeping_the_plans(migrated_engine: Engine) -> None:
    with migrated_engine.begin() as connection:
        connection.execute(
            sa.insert(schema.raw_input).values(
                user_id=1, kind="text", subject="meal", text="un yaourt", local_date="2026-11-03",
                meal="lunch", status="pending", created_at="2026-11-03T10:00:00Z",
            )
        )  # fmt: skip
    with migrated_engine.connect() as connection, connection.begin():
        migrate.command.downgrade(migrate._config(connection), "0006")
    assert migrate.current_revision(migrated_engine) == "0006"
    assert "raw_input" not in _tables(migrated_engine) and _tables(migrated_engine) >= PLAN_TABLES
    migrate.upgrade_to_head(migrated_engine)
    assert migrate.current_revision(migrated_engine) == "0011" and "raw_input" in _tables(migrated_engine)


# --- 0009: the aiport connection edited in the app (A2a, D-201)


def _connection_row(**changes: object) -> dict[str, object]:
    return {
        "user_id": 1, "enabled": True, "base_url": "http://aiport.test", "model": "fast",
        "timeout_seconds": 60, "stt_profile": None, "stt_language": "fr", "stt_timeout_seconds": 180,
        "api_key": None, "api_key_set_at": None, "updated_at": "2026-12-17T10:00:00Z", **changes,
    }  # fmt: skip


def test_0009_downgrades_to_0008_and_back(migrated_engine: Engine) -> None:
    with migrated_engine.begin() as connection:
        connection.execute(sa.insert(schema.aiport_connection).values(_connection_row()))
    with migrated_engine.connect() as connection, connection.begin():
        migrate.command.downgrade(migrate._config(connection), "0008")
    assert migrate.current_revision(migrated_engine) == "0008"
    assert "aiport_connection" not in _tables(migrated_engine) and "raw_input" in _tables(migrated_engine)
    migrate.upgrade_to_head(migrated_engine)
    assert "aiport_connection" in _tables(migrated_engine)


@pytest.mark.parametrize(
    "changes",
    [
        {"timeout_seconds": 4},
        {"timeout_seconds": 301},
        {"stt_timeout_seconds": 9},
        {"stt_timeout_seconds": 901},
        {"stt_language": "f"},
        {"stt_language": "frfr"},
        {"stt_language": "FR"},
    ],
)
def test_0009_checks_refuse_their_case(migrated_engine: Engine, changes: dict[str, object]) -> None:
    with pytest.raises(sa.exc.IntegrityError), migrated_engine.begin() as connection:
        connection.execute(sa.insert(schema.aiport_connection).values(_connection_row(**changes)))


def test_0009_keeps_one_connection_per_user(migrated_engine: Engine) -> None:
    with migrated_engine.begin() as connection:
        connection.execute(sa.insert(schema.aiport_connection).values(_connection_row()))
    with pytest.raises(sa.exc.IntegrityError), migrated_engine.begin() as connection:
        connection.execute(sa.insert(schema.aiport_connection).values(_connection_row()))
