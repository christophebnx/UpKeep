"""D-250: a service call that only reads opens a deferred read transaction, so a page never waits
for the write lock held by a set being logged."""

from __future__ import annotations

import pytest
from sqlalchemy.engine import Engine

from upkeep.services import exercises, food_log, foods, history, progress, sessions, templates, variables
from upkeep.storage import db

USER = 1


def test_page_reads_neither_wait_for_nor_take_the_write_lock(
    migrated_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(db, "BUSY_TIMEOUT_MS", 0)  # a wait for the write lock would fail at once
    migrated_engine.dispose()  # new connections take the patched timeout
    with migrated_engine.begin() as writer:  # holds the write lock (BEGIN IMMEDIATE)
        writer.exec_driver_sql("INSERT INTO app_setting (user_id, key, value) VALUES (1, 'pending', 'x')")
        assert history.history_page(migrated_engine, USER).months == ()
        assert exercises.list_exercises(migrated_engine, USER) == []
        assert variables.list_variables(migrated_engine, USER) == []
        assert templates.list_templates(migrated_engine, USER) == []
        assert foods.list_foods(migrated_engine, USER) == []
        assert food_log.recent_foods(migrated_engine, USER, "lunch") == []
        assert progress.progress_index(migrated_engine, USER) == ()
        assert sessions.start_page(migrated_engine, USER).open is None
