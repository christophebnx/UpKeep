"""Allowed values of the enumerated columns (stable English keys, never labels; D-032, D-046).

The schema turns each tuple into a `CHECK (col IN (...))`. Adding a value needs a migration.
"""

from __future__ import annotations

VARIABLE_TYPES: tuple[str, ...] = ("int", "decimal", "duration", "distance", "weight", "enum", "bool", "text")
"""Value type of a variable (brief section 6, L2); decimal is an integer with a scale, enum a stored key."""

VARIABLE_SCOPES: tuple[str, ...] = ("set", "setting")
"""A measure changes on every set; a setting is fixed for the exercise within a session (D-019)."""

CORE_QUANTITIES: tuple[str, ...] = ("reps", "weight", "duration", "distance")
"""The four quantities stored as `set_entry` columns (D-018)."""

EXERCISE_CATEGORIES: tuple[str, ...] = ("strength", "kettlebell", "bodyweight", "cardio", "intervals")
"""Kind of training of an exercise."""

ENERGY_METHODS: tuple[str, ...] = ("per_km", "met", "none")
"""How an exercise burns energy (D-170): 1 kcal per kg and km, MET x kg x h, or never counted;
no value means the default of its category."""

SESSION_ENERGY_SOURCES: tuple[str, ...] = ("device", "manual")
"""Where a session's measured kcal comes from (D-170): read on a watch, or typed by hand."""

LOCATIONS: tuple[str, ...] = ("gym", "home", "both")
"""Where an exercise or a template can be done."""

SESSION_LOCATIONS: tuple[str, ...] = ("gym", "home")
"""Where a session took place."""

SESSION_STATUSES: tuple[str, ...] = ("open", "closed")
"""Life cycle of a session; at most one open session per user."""

SET_TYPES: tuple[str, ...] = ("warmup", "work", "rm_test")
"""Type of a set; warm-ups never count for records or volume, work and RM-test sets do (D-064)."""

PROVENANCE_SOURCES: tuple[str, ...] = ("manual", "ciqual", "llm_estimate", "device")
"""Where a fact comes from (D-085, D-100): typed by the user, CIQUAL import, last-resort LLM
estimate, a number read on a device and typed by hand. Keys are appended, never renamed."""

PROVENANCE_METHODS: tuple[str, ...] = ("scale", "impedance", "caliper", "dexa", "tape")
"""How a body value was measured."""

PROVENANCE_CONFIDENCES: tuple[str, ...] = ("low", "medium", "high")
"""How far a fact can be trusted."""

GOAL_STATUSES: tuple[str, ...] = ("active", "reached", "abandoned")
"""Life cycle of a goal (D-103); any status can follow any other."""

COMPARATORS: tuple[str, ...] = ("at_most", "at_least")
"""Which side of its target a goal's value must reach."""

FOOD_STATES: tuple[str, ...] = ("raw", "cooked", "as_sold")
"""State a food's nutrients describe (D-120): raw, cooked, as sold."""

FOOD_SOURCES: tuple[str, ...] = ("manual", "ciqual", "llm_estimate")
"""The subset of `PROVENANCE_SOURCES` a food accepts (D-120)."""

MEALS: tuple[str, ...] = ("breakfast", "lunch", "snack", "dinner")
"""The meal slots of the food log, in display order (D-143)."""

ENTRY_PRECISIONS: tuple[str, ...] = ("weighed", "estimated")
"""How well a logged quantity is known (D-143)."""

RAW_INPUT_KINDS: tuple[str, ...] = ("text", "voice")
"""What a raw input is made of (A1, D-160; A2b adds a transcribed voice recording, D-207); photo is 2.x."""

RAW_INPUT_SUBJECTS: tuple[str, ...] = ("meal", "session")
"""What a raw input describes (A1, D-160; A2b adds a training session, D-207)."""

RAW_INPUT_STATUSES: tuple[str, ...] = ("pending", "parsed", "failed", "committed")
"""Life of a raw input (A1, D-160)."""
EXCLUSION_KINDS: tuple[str, ...] = ("refused", "limited")
"""How an excluded food is warned about (D-153): refused outranks limited."""
