"""Food exclusion queries (SQLAlchemy Core) on a caller's `Connection` (N4, D-153). No rule is
decided here: `domain/exclusions` validates, `services/exclusions` orchestrates. Exclusions are
soft-deleted (`deleted_at`); every read and write is scoped to the user and to live rows.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from upkeep.domain.exclusions import ExclusionDraft
from upkeep.domain.vocabulary import EXCLUSION_KINDS
from upkeep.storage.schema import food, food_exclusion, recipe


def _live(user_id: int, exclusion_id: int) -> sa.ColumnElement[bool]:
    return sa.and_(
        food_exclusion.c.id == exclusion_id,
        food_exclusion.c.user_id == user_id,
        food_exclusion.c.deleted_at.is_(None),
    )


def insert(connection: sa.Connection, user_id: int, draft: ExclusionDraft, created_at: str) -> int:
    """Insert an exclusion and return its id."""
    values = {
        "user_id": user_id,
        "food_id": draft.food_id,
        "term": draft.term,
        "kind": draft.kind,
        "created_at": created_at,
    }
    return int(connection.execute(sa.insert(food_exclusion).values(values)).inserted_primary_key[0])


def set_kind(connection: sa.Connection, user_id: int, exclusion_id: int, kind: str) -> None:
    """Change the kind of a live exclusion."""
    connection.execute(sa.update(food_exclusion).where(_live(user_id, exclusion_id)).values(kind=kind))


def soft_delete(connection: sa.Connection, user_id: int, exclusion_id: int, deleted_at: str) -> None:
    """Soft delete a live exclusion."""
    query = sa.update(food_exclusion).where(_live(user_id, exclusion_id)).values(deleted_at=deleted_at)
    connection.execute(query)


def live(connection: sa.Connection, user_id: int) -> Sequence[sa.Row]:
    """The user's live exclusions with the food's `food_name`, `archived_at` and `is_recipe`
    (None / False for a term), refused first then limited, then by label."""
    kind_rank = sa.case(
        {kind: rank for rank, kind in enumerate(EXCLUSION_KINDS)}, value=food_exclusion.c.kind
    )
    query = (
        sa.select(
            food_exclusion,
            food.c.name.label("food_name"),
            food.c.archived_at,
            recipe.c.id.is_not(None).label("is_recipe"),
        )
        .select_from(
            food_exclusion.outerjoin(food, food.c.id == food_exclusion.c.food_id).outerjoin(
                recipe, recipe.c.food_id == food.c.id
            )
        )
        .where(food_exclusion.c.user_id == user_id, food_exclusion.c.deleted_at.is_(None))
        .order_by(
            kind_rank,
            sa.func.lower(sa.func.coalesce(food.c.name, food_exclusion.c.term)),
            food_exclusion.c.id,
        )
    )
    return connection.execute(query).all()
