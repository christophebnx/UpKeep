"""Row ↔ provenance mapping (D-100): the one translation between `domain.provenance.Provenance`
and the `source` / `method` / `confidence` columns that `schema.provenance_columns` adds."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import sqlalchemy as sa

from upkeep.domain.provenance import PARTS, Provenance


def values(provenance: Provenance, table: sa.Table) -> dict[str, str | None]:
    """The column values of `provenance` for the provenance columns `table` has."""
    return {name: getattr(provenance, name) for name in PARTS if name in table.c}


def of(row: Mapping[str, Any] | sa.Row[Any]) -> Provenance:
    """The provenance of a row (a mapping or a result row); a missing column reads as None."""
    data = row._mapping if isinstance(row, sa.Row) else row
    return Provenance(*(data.get(name) for name in PARTS))
