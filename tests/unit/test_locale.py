import logging
from pathlib import Path

import pytest

from upkeep.web.locale import Catalog, LocaleError, load_catalog


def test_placeholders_are_filled() -> None:
    assert Catalog({"a": "Code {status}"}).text("a", status=404) == "Code 404"


def test_missing_key_renders_the_key_and_warns_once(caplog: pytest.LogCaptureFixture) -> None:
    catalog = Catalog({})
    with caplog.at_level(logging.WARNING):
        assert catalog.text("nope") == "nope"
        assert catalog.text("nope") == "nope"
    assert len([r for r in caplog.records if "nope" in r.getMessage()]) == 1


def test_missing_parameter_is_an_error() -> None:
    with pytest.raises(LocaleError):
        Catalog({"a": "Code {status}"}).text("a")


@pytest.mark.parametrize(
    "content",
    ["[]", '{"a": 1}', '{"a": "{0}"}', '{"a": "{x!r}"}', '{"a": "{x:>3}"}', '{"a": "{"}', "not json"],
)
def test_malformed_catalog(tmp_path: Path, content: str) -> None:
    path = tmp_path / "fr.json"
    path.write_text(content, encoding="utf-8")
    with pytest.raises(LocaleError):
        load_catalog(path)


def test_bom_is_accepted(tmp_path: Path) -> None:
    path = tmp_path / "fr.json"
    path.write_text('{"a": "é"}', encoding="utf-8-sig")
    assert load_catalog(path).text("a") == "é"


# --- thousands separator (D-200)

NNBSP = "\u202f"


def test_int_placeholders_are_grouped_but_not_bool_str_or_float() -> None:
    catalog = Catalog({"a": "{n} / {s} / {b} / {f} / {year}"})
    text = catalog.text("a", n=2200, s="2200", b=True, f=1234.5, year="2026")
    assert text == f"2{NNBSP}200 / 2200 / True / 1234.5 / 2026"
    assert Catalog({"a": "{n}"}).text("a", n=999) == "999"
    assert Catalog({"a": "{n}"}).text("a", n=-12345) == f"-12{NNBSP}345"


def test_catalog_values_hold_no_ungrouped_run_of_four_digits() -> None:
    import json
    import re

    from upkeep.web.app import CATALOG

    pattern = re.compile(r"(?<![\d\u202f])\d{4,}")
    values = json.loads(CATALOG.read_text(encoding="utf-8-sig"))
    assert [key for key, text in values.items() if pattern.search(text)] == []


def test_unit_with_value_keeps_the_no_break_space() -> None:
    from upkeep.web.app import CATALOG

    assert (
        load_catalog(CATALOG).text("unit.with_value", number="2\u202f200", unit="kcal")
        == "2\u202f200\u00a0kcal"
    )
