---
name: audit
description: Audits the whole codebase (not just a diff) for duplicated responsibilities, layering leaks, docs that no longer match the code, and untested modules. Read-only except for the report it writes. Use periodically, before a release, after a long /build-roadmap run, or when the user asks for an audit or a health check.
---

# Codebase audit

You audit; you change no code, test or rule. The only file you write is the report.

1. **Mechanical checks.** Run and keep the output:
   - `uv run pytest -q -n auto -m "not live" --cov=rack_overflow --cov-report=term-missing` (with `tests/unit/test_layering.py`, the layering check);
   - `uv run ruff check .` and `uv run ruff format --check .`;
   - `uv run pylint --disable=all --enable=duplicate-code src`.
2. **Duplicated responsibilities** (the part the duplicate-code tool cannot see). For each package, list its public functions and classes and name each one's responsibility in a few words. Group equal responsibilities across the whole tree, even when implemented differently (two date parsers, two slug rules, two places that compute the same status). Use the **reviewer** agent's rule: would these two always change together? Similar-looking code with different responsibilities is not a finding.
3. **Responsibility map coverage.** Cross-cutting responsibilities used by two packages or more that the map in docs/architecture.md does not list.
4. **Layering and invariants.** Every package under `src/rack_overflow/` follows the layers of D-039 and the rules of its own `CLAUDE.md`, and its module table lists its modules. Every invariant of CLAUDE.md and of each package CLAUDE.md, checked on the whole tree: imports, I/O in the domain layer, file writes outside the writer of CLAUDE.md invariant 3, clocks or environment read implicitly, project-specific invariants.
5. **Docs drift.** Statements in CLAUDE.md files, docs/architecture.md and docs/decisions.md that the code contradicts; decision numbers referenced in code or docs that do not exist; roadmap items marked done whose acceptance criteria no test covers.
6. **Tests.** Modules with no unit test file (`tests/unit/test_<module>.py`); public functions no test calls; `live` tests that never ran (ask the user).

Write the report to `docs/architecture/<yyyy-mm-dd>-audit.md`: one section per step, each finding tagged BLOCKING, TO FIX or SUGGESTION with file:line (both locations for a duplication) and the fix proposed (which implementation to keep). Commit it as `docs(docs): add audit <yyyy-mm-dd>` with the current `Milestone:` footer.

Fixes are not part of the audit: propose to run `/fix` or `/feature` for the BLOCKING and TO FIX items, grouped by package.

Report (at most ten lines): counts per tag, the three most important findings, the report path.
