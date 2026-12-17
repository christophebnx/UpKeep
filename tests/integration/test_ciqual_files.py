"""`storage/ciqual`: locating and reading the CIQUAL XML files (N2, D-130), and the whole-file
refusals through `services.ciqual.read_release`."""

from __future__ import annotations

from pathlib import Path

import pytest
from support.ciqual_files import FULL, alim, compo, release, write

from upkeep.domain.ciqual import CONSTITUENTS, CiqualError
from upkeep.services import ciqual
from upkeep.storage import ciqual as files
from upkeep.storage.errors import CiqualFileError

CODES = frozenset(CONSTITUENTS.values())


def test_locate_a_folder_or_either_file(tmp_path: Path) -> None:
    folder = release(tmp_path / "r")
    write(folder / "alim_grp_2025_11_03.xml", "")  # ignored
    for given in (folder, folder / "alim_2025_11_03.xml", folder / "compo_2025_11_03.xml"):
        found = files.locate(given)
        assert (found.alim.name, found.compo.name) == ("alim_2025_11_03.xml", "compo_2025_11_03.xml")


@pytest.mark.parametrize("name", ["x.7z", "x.XLSX", "x.xls"])
def test_archives_and_spreadsheets_are_refused(tmp_path: Path, name: str) -> None:
    (tmp_path / name).write_bytes(b"x")
    with pytest.raises(CiqualFileError, match="extract the 7z archive"):
        files.locate(tmp_path / name)


def test_a_missing_path_is_refused(tmp_path: Path) -> None:
    with pytest.raises(CiqualFileError, match="not found"):
        files.locate(tmp_path / "nope")


@pytest.mark.parametrize("missing", ["alim_2025_11_03.xml", "compo_2025_11_03.xml"])
def test_a_missing_file_names_what_was_found(tmp_path: Path, missing: str) -> None:
    folder = release(tmp_path / "r")
    (folder / missing).unlink()
    with pytest.raises(CiqualFileError, match="found: none"):
        files.locate(folder)


@pytest.mark.parametrize("prefix", ["alim", "compo"])
def test_two_files_of_a_kind_are_refused(tmp_path: Path, prefix: str) -> None:
    folder = release(tmp_path / "r")
    write(folder / f"{prefix}_2026_01_01.xml", "")
    with pytest.raises(CiqualFileError, match=rf"exactly one {prefix}_\*\.xml.*{prefix}_2025_11_03"):
        files.locate(folder)


def test_a_group_file_alone_is_not_an_alim_file(tmp_path: Path) -> None:
    folder = release(tmp_path / "r")
    (folder / "alim_2025_11_03.xml").unlink()
    write(folder / "alim_grp_2025_11_03.xml", "")
    with pytest.raises(CiqualFileError, match="found: none"):
        files.locate(folder)


def test_read_values_keeps_only_the_wanted_constituents_raw(tmp_path: Path) -> None:
    body = compo("7", "328", "59,5") + compo("7", "1", "9") + compo("8", "25000", "-")
    found = files.read_values(write(tmp_path / "c.xml", body), CODES)
    assert found == [(" 7 ", " 328 ", " 59,5 "), (" 8 ", " 25000 ", " - ")]  # padding kept: the domain strips


def test_read_alims_returns_the_raw_texts(tmp_path: Path) -> None:
    path = write(tmp_path / "a.xml", alim("1", "Pain") + alim("2", "Riz"))
    assert [(c.strip(), n.strip()) for c, n in files.read_alims(path)] == [("1", "Pain"), ("2", "Riz")]


def test_malformed_xml_is_a_file_error(tmp_path: Path) -> None:
    path = tmp_path / "a.xml"
    path.write_bytes(b"<TABLE><ALIM><alim_code>1</alim_code>")
    with pytest.raises(CiqualFileError, match="malformed CIQUAL file"):
        files.read_alims(path)


def test_a_missing_element_is_a_file_error(tmp_path: Path) -> None:
    path = write(tmp_path / "a.xml", "<ALIM><alim_code>1</alim_code></ALIM>")
    with pytest.raises(CiqualFileError, match="no alim_nom_fr"):
        files.read_alims(path)
    path = write(tmp_path / "c.xml", "<COMPO><alim_code>1</alim_code><const_code>328</const_code></COMPO>")
    with pytest.raises(CiqualFileError, match="no teneur"):
        files.read_values(path, CODES)


def test_a_file_that_is_not_readable_is_a_file_error(tmp_path: Path) -> None:
    with pytest.raises(CiqualFileError, match="malformed CIQUAL file"):
        files.read_alims(tmp_path)  # a folder


def test_an_empty_value_element_reads_as_empty_text(tmp_path: Path) -> None:
    path = write(
        tmp_path / "c.xml", "<COMPO><alim_code>1</alim_code><const_code>328</const_code><teneur/></COMPO>"
    )
    assert files.read_values(path, CODES) == [("1", "328", "")]


def test_a_release_without_foods_is_refused(tmp_path: Path) -> None:
    folder = tmp_path / "r"
    folder.mkdir()
    write(folder / "alim_2025_11_03.xml", "")
    write(folder / "compo_2025_11_03.xml", "")
    with pytest.raises(CiqualError, match="no food"):
        ciqual.read_release(folder)


def test_read_release_reads_the_date_and_the_foods(tmp_path: Path) -> None:
    folder = release(tmp_path / "r", {"007": ("Pain", FULL)})
    read = ciqual.read_release(folder / "compo_2025_11_03.xml")
    assert (read.folder, read.release_date) == (folder, "2025-11-03")
    assert [(f.code, f.name) for f in read.foods] == [("7", "Pain")]


def test_read_release_without_a_date_in_the_name(tmp_path: Path) -> None:
    folder = release(tmp_path / "r", stamp="latest")
    assert ciqual.read_release(folder).release_date is None


@pytest.mark.parametrize(
    ("text", "message"),
    [("beaucoup", "unreadable value"), ("1 000 000", "unreadable value"), ("99999", "is above")],
)
def test_one_bad_value_fails_the_whole_read(tmp_path: Path, text: str, message: str) -> None:
    foods = {"1": ("Pain", FULL), "2": ("Riz", {**FULL, "40000": text})}
    with pytest.raises(CiqualError, match=message):
        ciqual.read_release(release(tmp_path / "r", foods))


def test_duplicate_alim_or_compo_rows_are_refused(tmp_path: Path) -> None:
    folder = release(tmp_path / "r")
    path = folder / "alim_2025_11_03.xml"
    write(path, alim("1", "Pain") + alim("01", "Autre"))
    with pytest.raises(CiqualError, match="listed twice"):
        ciqual.read_release(folder)
    folder = release(tmp_path / "s")
    path = folder / "compo_2025_11_03.xml"
    path.write_bytes(path.read_bytes().replace(b"</TABLE>", compo("1", "328", "3").encode() + b"</TABLE>"))
    with pytest.raises(CiqualError, match="listed twice"):
        ciqual.read_release(folder)
