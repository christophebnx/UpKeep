"""`catalog.choice_input` and `catalog.unit_input`, the shared form-field parsers."""

from __future__ import annotations

from datetime import time

import pytest

from upkeep.domain import units
from upkeep.domain.catalog import Problem, choice_input, time_input, unit_input


@pytest.mark.parametrize(
    ("raw", "required", "value", "codes"),
    [
        ("a", True, "a", []),
        (None, True, None, ["required"]),
        ("", True, None, ["required"]),
        ("z", True, None, ["invalid_choice"]),
        (None, False, None, []),
        ("  ", False, None, []),
        (" a ", False, "a", []),
        ("z", False, None, ["invalid_choice"]),
    ],
)
def test_choice_input(raw: str | None, required: bool, value: str | None, codes: list[str]) -> None:
    problems: list[Problem] = []
    assert choice_input(problems, "f", raw, ("a", "b"), required=required) == value
    assert [problem.code for problem in problems] == codes


@pytest.mark.parametrize(
    ("kind", "raw", "required", "value", "codes"),
    [
        (units.WEIGHT, "2,5", True, 2500, []),
        (units.WEIGHT, " ", True, None, ["required"]),
        (units.WEIGHT, None, False, None, []),
        (units.WEIGHT, "abc", False, None, ["not_a_number"]),
        (units.PACE, "6", False, None, ["bad_pace"]),
        (units.PACE, "6:00", False, 360, []),
    ],
)
def test_unit_input(kind: str, raw: str | None, required: bool, value: int | None, codes: list[str]) -> None:
    problems: list[Problem] = []
    assert unit_input(problems, "f", kind, raw, required=required) == value
    assert [problem.code for problem in problems] == codes


def test_unit_input_passes_the_scale() -> None:
    problems: list[Problem] = []
    assert unit_input(problems, "f", units.DECIMAL, "1,20", required=True, scale=2) == 120
    assert problems == []


@pytest.mark.parametrize(
    ("raw", "required", "value", "codes"),
    [
        ("18:00", True, time(18, 0), []),
        ("00:00", True, time(0, 0), []),
        ("23:59", True, time(23, 59), []),
        ("", True, None, ["required"]),
        (None, False, None, []),
        ("24:00", True, None, ["bad_time"]),
        ("7:5", True, None, ["bad_time"]),
        ("18h", True, None, ["bad_time"]),
        ("\uff11\uff18:\uff10\uff10", True, None, ["bad_time"]),
    ],
)
def test_time_input(raw: str | None, required: bool, value: time | None, codes: list[str]) -> None:
    problems: list[Problem] = []
    assert time_input(problems, "start", raw, required=required) == value
    assert [p.code for p in problems] == codes
