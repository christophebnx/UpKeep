"""Canonical integers <-> user text (D-020, D-055)."""

from __future__ import annotations

from fractions import Fraction

import pytest

from upkeep.domain import units
from upkeep.domain.units import Display, UnitError


@pytest.mark.parametrize(
    ("kind", "raw", "value"),
    [
        ("int", "12", 12),
        ("int", " 0 ", 0),
        ("weight", "16", 16000),
        ("weight", "2,5", 2500),
        ("weight", "1.25", 1250),
        ("weight", "0,125", 125),
        ("weight", "2,500", 2500),
        ("distance", "5,2", 5200),
        ("distance", "5,2 km", 5200),
        ("distance", "5.2KM", 5200),
        ("distance", "400 m", 400),
        ("distance", "400m", 400),
        ("distance", "0,4", 400),
        ("duration", "90", 90),
        ("duration", "1:30", 90),
        ("duration", "0:45", 45),
        ("duration", "59:59", 3599),
        ("duration", "1:00:00", 3600),
        ("duration", "1:02:03", 3723),
    ],
)
def test_parse(kind: str, raw: str, value: int) -> None:
    assert units.parse(kind, raw) == value


@pytest.mark.parametrize(
    ("scale", "raw", "value"), [(1, "2,5", 25), (2, "2,5", 250), (3, "0,001", 1), (2, "3", 300)]
)
def test_parse_decimal_uses_the_scale(scale: int, raw: str, value: int) -> None:
    assert units.parse("decimal", raw, scale=scale) == value


@pytest.mark.parametrize(
    ("kind", "raw", "code"),
    [
        ("int", "", "not_a_number"),
        ("int", "abc", "not_a_number"),
        ("int", ",", "not_a_number"),
        ("int", "2,5", "too_many_decimals"),
        ("int", "-3", "negative"),
        ("weight", "-2,5", "negative"),
        ("weight", "1,2345", "too_many_decimals"),
        ("weight", "1000001", "too_large"),
        ("int", "1000000001", "too_large"),
        ("int", "123456789012345", "too_large"),
        ("distance", "400,5 m", "too_many_decimals"),
        ("distance", "km", "not_a_number"),
        ("duration", "1:5", "bad_duration"),
        ("duration", "1:60", "bad_duration"),
        ("duration", "1:00:60", "bad_duration"),
        ("duration", "1:2:3:4", "bad_duration"),
        ("duration", "1,5", "bad_duration"),
        ("duration", "abc", "bad_duration"),
        ("duration", "99999999999", "too_large"),
        ("duration", "99999999999:00", "too_large"),
    ],
)
def test_parse_refusals(kind: str, raw: str, code: str) -> None:
    with pytest.raises(UnitError) as caught:
        units.parse(kind, raw)
    assert caught.value.code == code


def test_parse_decimal_refuses_more_decimals_than_the_scale() -> None:
    with pytest.raises(UnitError, match="too_many_decimals"):
        units.parse("decimal", "2,55", scale=1)


@pytest.mark.parametrize(
    ("kind", "value", "shown"),
    [
        ("int", 12, Display("12", None)),
        ("weight", 16000, Display("16", "unit.kg")),
        ("weight", 2500, Display("2,5", "unit.kg")),
        ("weight", 1250, Display("1,25", "unit.kg")),
        ("weight", 1, Display("0,001", "unit.kg")),
        ("distance", 999, Display("999", "unit.m")),
        ("distance", 1000, Display("1", "unit.km")),
        ("distance", 5200, Display("5,2", "unit.km")),
        ("duration", 45, Display("0:45", None)),
        ("duration", 3599, Display("59:59", None)),
        ("duration", 3600, Display("1:00:00", None)),
        ("duration", 3723, Display("1:02:03", None)),
    ],
)
def test_format(kind: str, value: int, shown: Display) -> None:
    assert units.format(kind, value) == shown


def test_format_decimal_keeps_exactly_scale_decimals() -> None:
    assert units.format("decimal", 250, scale=2) == Display("2,50", None)
    assert units.format("decimal", 5, scale=1) == Display("0,5", None)


@pytest.mark.parametrize(
    ("kind", "value", "scale"),
    [
        ("int", 7, None),
        ("weight", 2500, None),
        ("distance", 100, None),
        ("distance", 5250, None),
        ("duration", 3723, None),
        ("decimal", 125, 2),
    ],
)
def test_input_text_round_trips(kind: str, value: int, scale: int | None) -> None:
    assert units.parse(kind, units.input_text(kind, value, scale=scale), scale=scale) == value


def test_input_text_of_short_distance_carries_metres() -> None:
    assert units.input_text("distance", 400) == "400 m"


def test_kind_of_quantity_and_label_units() -> None:
    assert [units.kind_of_quantity(q) for q in ("reps", "weight", "duration", "distance")] == [
        "int",
        "weight",
        "duration",
        "distance",
    ]
    assert units.input_unit_key("weight") == "unit.kg"
    assert units.input_unit_key("distance") == "unit.km"
    assert units.input_unit_key("duration") == "unit.duration"
    assert units.input_unit_key("int") is None


# --- round trips over whole ranges and boundaries (tester, L2)


@pytest.mark.parametrize("kind", ["int", "weight", "distance", "duration"])
@pytest.mark.parametrize(
    "value",
    [
        0,
        1,
        9,
        10,
        59,
        60,
        99,
        100,
        125,
        999,
        1000,
        1001,
        1250,
        2500,
        3599,
        3600,
        3601,
        5200,
        86399,
        86400,
        10**9,
    ],
)
def test_every_value_reads_back_from_its_input_text(kind: str, value: int) -> None:
    assert units.parse(kind, units.input_text(kind, value)) == value


@pytest.mark.parametrize("scale", [1, 2, 3])
@pytest.mark.parametrize("value", [0, 1, 5, 10, 99, 100, 101, 12345])
def test_decimal_values_read_back_at_every_scale(scale: int, value: int) -> None:
    text = units.input_text("decimal", value, scale=scale)
    assert len(text.split(",")[1]) == scale
    assert units.parse("decimal", text, scale=scale) == value


def test_weight_grid_round_trips() -> None:
    for grams in range(0, 50001, 125):
        shown = units.format("weight", grams)
        assert shown.unit_key == units.UNIT_KG
        assert units.parse("weight", shown.number_text) == grams
        assert units.parse("weight", shown.number_text.replace(",", ".")) == grams


def test_distance_switches_unit_at_one_kilometre() -> None:
    assert units.format("distance", 999) == Display("999", units.UNIT_M)
    assert units.format("distance", 1000) == Display("1", units.UNIT_KM)
    assert units.format("distance", 1001) == Display("1,001", units.UNIT_KM)
    for metres in range(0, 3001, 7):
        assert units.parse("distance", units.input_text("distance", metres)) == metres


def test_duration_switches_format_at_one_hour() -> None:
    assert units.format("duration", 3599).number_text == "59:59"
    assert units.format("duration", 3600).number_text == "1:00:00"
    for seconds in range(0, 7400, 13):
        text = units.format("duration", seconds).number_text
        assert units.parse("duration", text) == seconds


@pytest.mark.parametrize(
    ("kind", "raw", "value"),
    [
        ("weight", "\u00a02,5\u00a0", 2500),
        ("weight", "007", 7000),
        ("distance", "5,2KM", 5200),
        ("distance", "5,2\u00a0km", 5200),
        ("distance", "400 M", 400),
        ("distance", ",5", 500),
        ("duration", "0:00", 0),
        ("duration", "10:00:00", 36000),
        ("duration", "120:00", 7200),
        ("weight", "1000000", 10**9),
    ],
)
def test_parse_tolerates_spacing_case_and_leading_zeros(kind: str, raw: str, value: int) -> None:
    assert units.parse(kind, raw) == value


@pytest.mark.parametrize(
    ("kind", "raw", "code"),
    [
        ("weight", "1000000,001", "too_large"),
        ("weight", "2,5 kg", "not_a_number"),
        ("weight", "2,5,0", "not_a_number"),
        ("weight", "12 34", "not_a_number"),
        ("weight", "\u0661\u0662", "not_a_number"),
        ("weight", "+5", "not_a_number"),
        ("weight", "1e3", "not_a_number"),
        ("weight", "-0", "negative"),
        ("distance", "-400 m", "negative"),
        ("distance", "5 mi", "not_a_number"),
        ("distance", "400,5 m", "too_many_decimals"),
        ("distance", "1,0005", "too_many_decimals"),
        ("duration", "1:5", "bad_duration"),
        ("duration", "1:60", "bad_duration"),
        ("duration", "1:00:60", "bad_duration"),
        ("duration", "1:00:00:00", "bad_duration"),
        ("duration", ":30", "bad_duration"),
        ("duration", "1,5", "bad_duration"),
        ("duration", "", "bad_duration"),
        ("duration", "1000000001", "too_large"),
        ("int", "2,5", "too_many_decimals"),
        ("int", "", "not_a_number"),
    ],
)
def test_parse_refuses_with_a_stable_code(kind: str, raw: str, code: str) -> None:
    with pytest.raises(UnitError) as refused:
        units.parse(kind, raw)
    assert refused.value.code == code


@pytest.mark.parametrize(
    ("seconds", "key", "params"),
    [
        (0, units.COMPACT_SECONDS, {"seconds": "0"}),
        (45, units.COMPACT_SECONDS, {"seconds": "45"}),
        (60, units.COMPACT_MINUTES, {"minutes": "1"}),
        (1800, units.COMPACT_MINUTES, {"minutes": "30"}),
        (90, units.COMPACT_MINUTES_SECONDS, {"minutes": "1", "seconds": "30"}),
        (65, units.COMPACT_MINUTES_SECONDS, {"minutes": "1", "seconds": "05"}),
        (3600, units.COMPACT_HOURS, {"hours": "1"}),
        (4500, units.COMPACT_HOURS_MINUTES, {"hours": "1", "minutes": "15"}),
        (3900, units.COMPACT_HOURS_MINUTES, {"hours": "1", "minutes": "05"}),
        (4530, None, {"text": "1:15:30"}),
    ],
)
def test_compact_duration(seconds: int, key: str | None, params: dict[str, str]) -> None:
    assert units.compact_duration(seconds) == units.CompactDuration(key, params)


@pytest.mark.parametrize(
    ("seconds", "key", "params"),
    [
        (1, units.COMPACT_SECONDS, {"seconds": "1"}),
        (59, units.COMPACT_SECONDS, {"seconds": "59"}),
        (61, units.COMPACT_MINUTES_SECONDS, {"minutes": "1", "seconds": "01"}),
        (599, units.COMPACT_MINUTES_SECONDS, {"minutes": "9", "seconds": "59"}),
        (3540, units.COMPACT_MINUTES, {"minutes": "59"}),
        (3599, units.COMPACT_MINUTES_SECONDS, {"minutes": "59", "seconds": "59"}),
        (3601, None, {"text": "1:00:01"}),
        (3660, units.COMPACT_HOURS_MINUTES, {"hours": "1", "minutes": "01"}),
        (7140, units.COMPACT_HOURS_MINUTES, {"hours": "1", "minutes": "59"}),
        (86399, None, {"text": "23:59:59"}),
        (86400, units.COMPACT_HOURS, {"hours": "24"}),
    ],
)
def test_compact_duration_boundaries(seconds: int, key: str | None, params: dict[str, str]) -> None:
    assert units.compact_duration(seconds) == units.CompactDuration(key, params)


def test_compact_duration_never_loses_a_second() -> None:
    for seconds in range(1, 3 * 3600, 7):
        compact = units.compact_duration(seconds)
        p = {k: int(v) for k, v in compact.params.items() if k != "text"}
        if compact.key is None:
            assert units.parse(units.DURATION, compact.params["text"]) == seconds
        else:
            assert p.get("hours", 0) * 3600 + p.get("minutes", 0) * 60 + p.get("seconds", 0) == seconds


@pytest.mark.parametrize(
    ("kind", "value", "shown"),
    [
        ("pace", 320, Display("5:20", "unit.pace")),
        ("speed", 11250, Display("11,3", "unit.speed")),
        ("speed", 12000, Display("12,0", "unit.speed")),
        ("density", 750, Display("12,5", "unit.density")),
    ],
)
def test_format_computed_values(kind: str, value: int, shown: Display) -> None:
    assert units.format(kind, value) == shown


@pytest.mark.parametrize(
    ("kind", "value", "number"),
    [
        ("weight", 102500, 102.5),
        ("distance", 5230, 5.23),
        ("duration", 90, 90.0),
        ("int", 12, 12.0),
        ("percent", 310, 31.0),
        ("length", 955, 95.5),
        ("nutrient", 120_000, 120.0),
        ("nutrient", 12_345, 12.3),
    ],
)
def test_chart_number(kind: str, value: int, number: float) -> None:
    assert units.chart_number(kind, value) == number


@pytest.mark.parametrize(
    ("low", "high", "step"),
    [
        (69, 96, 5),  # « Planche » 1:09 to 1:36: ticks every 0:05
        (95, 95, 2),  # a flat line spans a tenth of the value
        (0, 0, 1),
        (1200, 1800, 120),
        (1500, 2700, 300),
        (3600, 9000, 900),
        (0, 10**9, 86400),
    ],
)
def test_chart_duration_step(low: int, high: int, step: int) -> None:
    assert units.chart_duration_step(low, high) == step
    assert step in units.CHART_DURATION_STEPS_S


@pytest.mark.parametrize(
    ("kind", "value", "text"),
    [
        ("weight", 117500, "117,5"),
        ("distance", 400, "0,4"),
        ("distance", 5230, "5,23"),
        ("pace", 320, "5:20"),
    ],
)
def test_column_number_keeps_one_unit_per_column(kind: str, value: int, text: str) -> None:
    assert units.column_number(kind, value) == text


@pytest.mark.parametrize(
    ("kind", "text", "value"),
    [
        (units.PERCENT, "20", 200),
        (units.PERCENT, "20,5", 205),
        (units.LENGTH, "95,5", 955),
        (units.LENGTH, "95", 950),
        (units.ENERGY, "2\u202f200", 2200),
        (units.NUTRIENT, "50", 50000),
        (units.NUTRIENT, "0,25", 250),
        (units.NUTRIENT, "5,5", 5500),
        (units.PACE, "6:00", 360),
        (units.PACE, "5:20", 320),
    ],
)
def test_catalogue_kinds_parse_and_read_back(kind: str, text: str, value: int) -> None:
    assert units.parse(kind, text) == value
    assert units.parse(kind, units.input_text(kind, value)) == value
    assert units.format(kind, value).number_text == text


@pytest.mark.parametrize(
    ("kind", "text", "code"),
    [
        (units.PERCENT, "20,55", "too_many_decimals"),
        (units.LENGTH, "95,55", "too_many_decimals"),
        (units.ENERGY, "2200,5", "too_many_decimals"),
        (units.NUTRIENT, "0,0005", "too_many_decimals"),
        (units.PERCENT, "-1", "negative"),
        (units.LENGTH, "abc", "not_a_number"),
        (units.PACE, "6:5", "bad_duration"),
        (units.PACE, "fast", "bad_pace"),
        (units.PACE, "6:xx", "bad_duration"),
        (units.ENERGY, "99999999999", "too_large"),
    ],
)
def test_catalogue_kinds_refuse_bad_input(kind: str, text: str, code: str) -> None:
    with pytest.raises(units.UnitError) as error:
        units.parse(kind, text)
    assert error.value.code == code


@pytest.mark.parametrize("kind", [units.PERCENT, units.LENGTH, units.ENERGY, units.NUTRIENT, units.PACE])
@pytest.mark.parametrize(
    "value", [0, 1, 9, 10, 99, 205, 999, 1000, 3599, 3600, 86399, 123456, units.MAX_VALUE]
)
def test_catalogue_kinds_round_trip(kind: str, value: int) -> None:
    assert units.parse(kind, units.input_text(kind, value)) == value


def test_catalogue_kinds_unit_keys() -> None:
    assert units.format(units.PERCENT, 205).unit_key == units.UNIT_PERCENT
    assert units.format(units.LENGTH, 955).unit_key == units.UNIT_CM
    assert units.format(units.ENERGY, 2200).unit_key == units.UNIT_KCAL
    assert units.format(units.NUTRIENT, 250).unit_key == units.UNIT_G
    assert units.input_unit_key(units.LENGTH) == units.UNIT_CM
    assert units.input_unit_key(units.PACE) == units.UNIT_DURATION


# --- GRAMS (N1, D-122): whole grams typed and shown in g


@pytest.mark.parametrize(("raw", "value"), [("200", 200), (" 5000 ", 5000), ("0", 0), ("007", 7)])
def test_grams_parse_whole_numbers(raw: str, value: int) -> None:
    assert units.parse(units.GRAMS, raw) == value


@pytest.mark.parametrize(
    ("raw", "code"),
    [("12,5", "too_many_decimals"), ("-1", "negative"), ("abc", "not_a_number"), ("", "not_a_number")],
)
def test_grams_refuse_the_rest(raw: str, code: str) -> None:
    with pytest.raises(units.UnitError) as error:
        units.parse(units.GRAMS, raw)
    assert error.value.code == code


def test_grams_format_and_input() -> None:
    assert units.format(units.GRAMS, 200) == units.Display("200", units.UNIT_G)
    assert units.input_unit_key(units.GRAMS) == units.UNIT_G
    assert units.input_text(units.GRAMS, 200) == "200"
    assert all(units.parse(units.GRAMS, units.input_text(units.GRAMS, v)) == v for v in range(0, 5001))


# --- thousands grouping (D-200, D-201)

NNBSP = "\u202f"
NBSP = "\u00a0"
SEPARATORS = (" ", NBSP, NNBSP)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("0", "0"),
        ("999", "999"),
        ("1000", f"1{NNBSP}000"),
        ("12345", f"12{NNBSP}345"),
        ("1234567", f"1{NNBSP}234{NNBSP}567"),
        ("1234,5", f"1{NNBSP}234,5"),
        ("0,1234", "0,1234"),
        ("-1234", f"-1{NNBSP}234"),
        ("\u221212345", f"\u221212{NNBSP}345"),
        ("+1000", f"+1{NNBSP}000"),
        ("-999", "-999"),
        ("", ""),
        ("1:30:00", "1:30:00"),
        ("abc", "abc"),
        ("1234 kg", "1234 kg"),
    ],
)
def test_grouped(text: str, expected: str) -> None:
    assert units.grouped(text) == expected
    assert units.grouped(units.grouped(text)) == expected  # idempotent


@pytest.mark.parametrize(
    ("kind", "value", "scale", "text"),
    [
        (units.ENERGY, 2200, None, f"2{NNBSP}200"),
        (units.ENERGY, 999, None, "999"),
        (units.GRAMS, 1000, None, f"1{NNBSP}000"),
        (units.INT, 12345, None, f"12{NNBSP}345"),
        (units.INT, 0, None, "0"),
        (units.WEIGHT, 1_234_500, None, f"1{NNBSP}234,5"),
        (units.DISTANCE, 999, None, "999"),
        (units.DISTANCE, 12_345_000, None, f"12{NNBSP}345"),
        (units.DECIMAL, 12345, 1, f"1{NNBSP}234,5"),
        (units.NUTRIENT, 1_234_000, None, f"1{NNBSP}234"),
        (units.PERCENT, 12345, None, f"1{NNBSP}234,5"),
        (units.LENGTH, 12345, None, f"1{NNBSP}234,5"),
        (units.DURATION, 3_600_000, None, "1000:00:00"),
    ],
)
def test_format_groups_four_or_more_integer_digits(
    kind: str, value: int, scale: int | None, text: str
) -> None:
    assert units.format(kind, value, scale=scale).number_text == text


def test_format_leaves_clock_texts_alone() -> None:
    assert units.format(units.DURATION, 3723).number_text == "1:02:03"
    assert units.format(units.PACE, 320).number_text == "5:20"
    assert NNBSP not in units.format(units.DURATION, 36_000).number_text


@pytest.mark.parametrize(
    ("value", "decimals", "keep", "text"),
    [
        (1234500, 3, False, f"1{NNBSP}234,5"),
        (999, 0, False, "999"),
        (1000, 0, False, f"1{NNBSP}000"),
        (1000, 3, True, "1,000"),
        (1_000_000, 0, False, f"1{NNBSP}000{NNBSP}000"),
    ],
)
def test_decimal_text_groups(value: int, decimals: int, keep: bool, text: str) -> None:
    assert units.decimal_text(value, decimals, keep_zeros=keep) == text


@pytest.mark.parametrize(
    "kind",
    [
        units.INT,
        units.ENERGY,
        units.GRAMS,
        units.WEIGHT,
        units.NUTRIENT,
        units.PERCENT,
        units.LENGTH,
        units.DISTANCE,
    ],
)
@pytest.mark.parametrize("value", [0, 999, 1000, 12345, 5_000_000])
def test_input_text_grouped_round_trips(kind: str, value: int) -> None:
    assert units.parse(kind, units.input_text(kind, value)) == value


def test_input_text_round_trip_with_a_scale() -> None:
    assert units.parse(units.DECIMAL, units.input_text(units.DECIMAL, 12345, scale=1), scale=1) == 12345


@pytest.mark.parametrize("separator", SEPARATORS)
@pytest.mark.parametrize(
    ("kind", "raw", "value"),
    [
        (units.INT, "1{s}000", 1000),
        (units.INT, "12{s}345", 12345),
        (units.INT, "1{s}234{s}567", 1234567),
        (units.ENERGY, "2{s}200", 2200),
        (units.GRAMS, "1{s}250", 1250),
        (units.WEIGHT, "1{s}234,5", 1_234_500),
        (units.DISTANCE, "1{s}000 m", 1000),
        (units.DISTANCE, "12{s}345 km", 12_345_000),
        (units.DURATION, "3{s}600", 3600),
        (units.NUTRIENT, "1{s}234,5", 1_234_500),
    ],
)
def test_parse_accepts_every_group_separator(kind: str, raw: str, value: int, separator: str) -> None:
    assert units.parse(kind, raw.format(s=separator)) == value
    assert units.parse(kind, raw.format(s="")) == value


def test_parse_accepts_a_grouped_decimal_with_a_scale() -> None:
    assert units.parse(units.DECIMAL, f"1{NNBSP}234,5", scale=1) == 12345


@pytest.mark.parametrize(
    ("kind", "raw", "code"),
    [
        (units.INT, "12 34", "not_a_number"),
        (units.INT, "1 2345", "not_a_number"),
        (units.INT, "1  000", "not_a_number"),
        (units.INT, "1 \u00a0000", "not_a_number"),
        (units.INT, "10 5", "not_a_number"),
        (units.WEIGHT, "0,123 4", "not_a_number"),
        (units.WEIGHT, "1,234 567", "not_a_number"),
        (units.INT, "-1 000", "negative"),
    ],
)
def test_parse_refuses_a_bad_grouping(kind: str, raw: str, code: str) -> None:
    with pytest.raises(UnitError) as error:
        units.parse(kind, raw)
    assert error.value.code == code


def test_parse_still_checks_the_maximum_after_ungrouping() -> None:
    with pytest.raises(UnitError) as error:
        units.parse(units.INT, "1 000 000 000 000")
    assert error.value.code == "too_large"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (f"1{NNBSP}000", "1000"),
        ("1 000 2 000", "1000 2000"),
        ("12 34", "12 34"),
        ("1,234 567", "1,234 567"),
        ("", ""),
    ],
)
def test_ungrouped(text: str, expected: str) -> None:
    assert units.ungrouped(text) == expected


def test_parse_strips_a_trailing_space_before_grouping() -> None:
    assert units.parse(units.INT, " 1 000 ") == 1000


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (Fraction(1, 100000), "0,00001"),
        (Fraction(3, 2), "1,5"),
        (Fraction(1250), f"1{units.THOUSANDS_SEPARATOR}250"),
        (Fraction(-25, 4), "-6,25"),
        (Fraction(24691357, 20), f"1{units.THOUSANDS_SEPARATOR}234{units.THOUSANDS_SEPARATOR}567,85"),
        (Fraction(0), "0"),
    ],
)
def test_fraction_text_writes_a_decimal_fraction_in_full(value: Fraction, expected: str) -> None:
    assert units.fraction_text(value) == expected


def test_fraction_text_refuses_a_fraction_without_a_finite_decimal() -> None:
    with pytest.raises(ValueError, match="finite decimal"):
        units.fraction_text(Fraction(1, 3))


def test_decimal_chart_and_column_numbers_apply_the_scale() -> None:
    assert units.chart_number(units.DECIMAL, 75, scale=1) == 7.5
    assert units.chart_number(units.DECIMAL, 75) == 75.0
    assert units.chart_number(units.DECIMAL, 75, scale=0) == 75.0
    assert units.column_number(units.DECIMAL, 750, scale=2) == "7,50"
