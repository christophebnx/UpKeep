"""Provenance of a fact (D-085, D-100): where a value comes from, how it was measured, how far it
can be trusted. Every part is optional; `None` is « unknown ». Tables embed the parts they need
(`storage/schema.provenance_columns`); the key sets live in `vocabulary`."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from upkeep.domain.catalog import Problem

SOURCE = "source"
METHOD = "method"
CONFIDENCE = "confidence"
PARTS: tuple[str, ...] = (SOURCE, METHOD, CONFIDENCE)


@dataclass(frozen=True)
class Provenance:
    """Where, how and how reliably a fact was obtained; each part a vocabulary key or None."""

    source: str | None = None
    method: str | None = None
    confidence: str | None = None

    @property
    def is_unknown(self) -> bool:
        """True when no part is known."""
        return self.source is None and self.method is None and self.confidence is None


UNKNOWN = Provenance()


def _part(problems: list[Problem], name: str, raw: str | None, allowed: Sequence[str]) -> str | None:
    """`raw` when it is one of `allowed`; empty or missing → None; anything else `invalid_choice`."""
    value = (raw or "").strip()
    if not value:
        return None
    if value not in allowed:
        problems.append(Problem(name, "invalid_choice"))
        return None
    return value


def provenance_draft(
    problems: list[Problem],
    raw_source: str | None,
    raw_method: str | None,
    raw_confidence: str | None,
    *,
    sources: Sequence[str],
    methods: Sequence[str],
    confidences: Sequence[str],
) -> Provenance:
    """The provenance typed in a form: every part optional, a key outside the subset the caller
    allows is an `invalid_choice` on that part's field (problems are collected, not raised)."""
    return Provenance(
        _part(problems, SOURCE, raw_source, sources),
        _part(problems, METHOD, raw_method, methods),
        _part(problems, CONFIDENCE, raw_confidence, confidences),
    )
