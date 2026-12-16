"""Body measurements: the `body_measurement` table (B1, D-110).

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-16

Frozen once committed: never edit, add a new revision instead (D-046).
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "body_measurement",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("metric_key", sa.Text(), nullable=False),
        sa.Column("value", sa.Integer(), nullable=False),
        sa.Column("measured_on", sa.Text(), nullable=False),
        sa.Column("method", sa.Text(), nullable=True),
        sa.Column("confidence", sa.Text(), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("created_at", sa.Text(), nullable=False),
        sa.Column("deleted_at", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "method IN ('scale', 'impedance', 'caliper', 'dexa', 'tape')",
            name=op.f("ck_body_measurement_method"),
        ),
        sa.CheckConstraint(
            "confidence IN ('low', 'medium', 'high')", name=op.f("ck_body_measurement_confidence")
        ),
        sa.CheckConstraint("value > 0", name=op.f("ck_body_measurement_value_positive")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_body_measurement")),
    )
    with op.batch_alter_table("body_measurement", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_body_measurement_user_id"), ["user_id"], unique=False)
        batch_op.create_index(
            "ix_body_measurement_user_id_metric_key_measured_on",
            ["user_id", "metric_key", "measured_on"],
            unique=False,
        )


def downgrade() -> None:
    with op.batch_alter_table("body_measurement", schema=None) as batch_op:
        batch_op.drop_index("ix_body_measurement_user_id_metric_key_measured_on")
        batch_op.drop_index(batch_op.f("ix_body_measurement_user_id"))

    op.drop_table("body_measurement")
