"""Helpers for the migration tests: a temporary extra revision, so that the older-revision paths
(restoring an older snapshot, then upgrading it) run a real upgrade."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from upkeep.storage import migrate

REAL_UPGRADE = migrate.command.upgrade


def with_extra_revision(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Ship one more revision, a no-op numbered after the head and revising it: copy
    `migrate.MIGRATIONS` into `tmp_path`, add the revision there and point `migrate.MIGRATIONS` at
    the copy. This is how the
    older-revision paths (restore then upgrade) run a real upgrade. Build the database at the real
    head before calling it."""
    copy = tmp_path / "migrations"
    shutil.copytree(migrate.MIGRATIONS, copy, ignore=shutil.ignore_patterns("__pycache__"))
    head = migrate.head_revision()
    new = f"{int(head) + 1:04d}"
    (copy / "versions" / f"{new}_noop.py").write_text(
        f'revision = "{new}"\ndown_revision = "{head}"\nbranch_labels = None\ndepends_on = None\n\n\n'
        "def upgrade() -> None:\n    pass\n\n\ndef downgrade() -> None:\n    pass\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(migrate, "MIGRATIONS", copy)
    return copy
