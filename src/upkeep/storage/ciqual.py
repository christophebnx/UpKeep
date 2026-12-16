"""Locating and reading the CIQUAL XML release (N2, D-130). Reads raw texts, decides nothing:
`domain/ciqual` checks and rounds them. The standard library parser streams the 69 MB
`compo` file in about two seconds.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from upkeep.storage.errors import CiqualFileError

REFUSED_SUFFIXES = (".7z", ".xlsx", ".xls")
ALIM_GROUP_PREFIX = "alim_grp"


@dataclass(frozen=True)
class CiqualFiles:
    """The two files an import reads."""

    alim: Path
    compo: Path


def _one(folder: Path, pattern: str, label: str, *, skip: str = "") -> Path:
    found = sorted(p for p in folder.glob(pattern) if p.is_file() and not (skip and p.name.startswith(skip)))
    if len(found) != 1:
        names = ", ".join(p.name for p in found) or "none"
        raise CiqualFileError(f"expected exactly one {label} file in {folder}, found: {names}")
    return found[0]


def locate(path: Path) -> CiqualFiles:
    """The `alim_*.xml` and `compo_*.xml` of a release: `path` is their folder or one of them."""
    if path.suffix.lower() in REFUSED_SUFFIXES:
        raise CiqualFileError(
            f"{path.name} is an archive or a spreadsheet: extract the 7z archive "
            "(CIQUAL XML release) and pass the folder"
        )
    if not path.exists():
        raise CiqualFileError(f"not found: {path}")
    folder = path if path.is_dir() else path.parent
    alim = _one(folder, "alim_*.xml", "alim_*.xml", skip=ALIM_GROUP_PREFIX)
    return CiqualFiles(alim, _one(folder, "compo_*.xml", "compo_*.xml"))


class _MissingElementError(Exception):
    """A record lacks an element the import reads."""


def _records[T](path: Path, tag: str, read: Callable[[ET.Element], T | None]) -> list[T]:
    found: list[T] = []
    try:
        for _, element in ET.iterparse(path, events=("end",)):
            if element.tag == tag:
                item = read(element)
                if item is not None:
                    found.append(item)
                element.clear()
    except (ET.ParseError, OSError, _MissingElementError) as error:
        raise CiqualFileError(f"malformed CIQUAL file {path}: {error}") from error
    return found


def _text(record: ET.Element, name: str) -> str:
    child = record.find(name)
    if child is None:
        raise _MissingElementError(f"a {record.tag} record has no {name}")
    return child.text or ""


def read_alims(path: Path) -> list[tuple[str, str]]:
    """The raw `(alim_code, alim_nom_fr)` of every food."""
    return _records(path, "ALIM", lambda r: (_text(r, "alim_code"), _text(r, "alim_nom_fr")))


def read_values(path: Path, const_codes: frozenset[str]) -> list[tuple[str, str, str]]:
    """The raw `(alim_code, const_code, teneur)` of the rows whose constituent is in `const_codes`."""

    def read(record: ET.Element) -> tuple[str, str, str] | None:
        constituent = _text(record, "const_code")
        if constituent.strip() not in const_codes:
            return None
        return _text(record, "alim_code"), constituent, _text(record, "teneur")

    return _records(path, "COMPO", read)
