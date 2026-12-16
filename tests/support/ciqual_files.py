"""Tiny CIQUAL XML releases written in `tmp_path` for the N2 tests (the real layout: BOM, CRLF,
padded values). `release(folder, foods)` writes `alim_2025_11_03.xml` and `compo_2025_11_03.xml`."""

from __future__ import annotations

from pathlib import Path

from upkeep.domain.ciqual import CONSTITUENTS

BOM = "﻿"
HEAD = f'{BOM}<?xml version="1.0" encoding="utf-8" ?>\r\n<TABLE>\r\n'
FULL = {code: "1,5" for code in CONSTITUENTS.values()}


def alim(code: str, name: str) -> str:
    return f"<ALIM><alim_code> {code} </alim_code><alim_nom_fr> {name} </alim_nom_fr></ALIM>\r\n"


def compo(code: str, constituent: str, text: str) -> str:
    return (
        f"<COMPO><alim_code> {code} </alim_code><const_code> {constituent} </const_code>"
        f"<teneur> {text} </teneur></COMPO>\r\n"
    )


def write(path: Path, body: str) -> Path:
    path.write_bytes((HEAD + body + "</TABLE>\r\n").encode())
    return path


def release(
    folder: Path,
    foods: dict[str, tuple[str, dict[str, str]]] | None = None,
    stamp: str = "2025_11_03",
) -> Path:
    """`foods` maps a code to (name, {const_code: teneur}); default: two complete foods."""
    foods = foods or {"1": ("Pain", FULL), "2": ("Riz", FULL)}
    folder.mkdir(parents=True, exist_ok=True)
    write(folder / f"alim_{stamp}.xml", "".join(alim(c, n) for c, (n, _) in foods.items()))
    rows = "".join(compo(c, k, t) for c, (_, values) in foods.items() for k, t in values.items())
    write(folder / f"compo_{stamp}.xml", rows + compo("1", "999", "abc"))  # an unmapped row is ignored
    return folder
