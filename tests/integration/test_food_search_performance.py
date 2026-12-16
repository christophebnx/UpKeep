"""Food search at CIQUAL size (N1, D-123): 3 500 generated foods with one alias each, median of
30 `services.foods.search` calls under 200 ms. To time it alone:
`uv run pytest -q tests/integration/test_food_search_performance.py`."""

from __future__ import annotations

import statistics
import time

import pytest
import sqlalchemy as sa
from sqlalchemy.engine import Engine

from upkeep.domain.text import normalise
from upkeep.services import foods
from upkeep.storage import schema

pytestmark = pytest.mark.timing

USER = 1
FOODS = 3500
CALLS = 30
MEDIAN_LIMIT_S = 0.200
QUERIES = ("lentille", "poulet", "lentile", "pomme de terre", "yaourt nature")
BASES = (
    "Lentilles vertes",
    "Poulet",
    "Pomme de terre",
    "Yaourt nature",
    "Carotte",
    "Saumon",
    "Riz basmati",
    "Fromage blanc",
    "Haricots rouges",
    "Courgette",
    "Boeuf haché",
    "Pain complet",
)
WAYS = ("cuit", "cru", "sec", "bouilli", "grillé", "rôti", "en conserve", "surgelé", "au four", "vapeur")
BRANDS = ("bio", "allégé", "maison", "du commerce", "à la crème", "salé", "non salé", "épicé", "frais")


def _names() -> list[str]:
    return [
        f"{BASES[i % len(BASES)]}, {WAYS[i // 12 % len(WAYS)]}, {BRANDS[i // 120 % len(BRANDS)]}, lot {i}"
        for i in range(FOODS)
    ]


def _insert(engine: Engine) -> None:
    names = _names()
    assert len(names) == FOODS
    rows = [
        {"user_id": USER, "name": name, "state": "cooked", "energy": 100 + index % 400, "source": "ciqual",
         "ciqual_code": str(20000 + index), "created_at": "2026-12-16T00:00:00Z"}
        for index, name in enumerate(names)
    ]  # fmt: skip
    with engine.begin() as connection:
        connection.execute(sa.insert(schema.food), rows)
        ids = connection.execute(sa.select(schema.food.c.id).order_by(schema.food.c.id)).scalars().all()
        aliases = [
            {
                "food_id": food_id,
                "alias": name.split(",")[0].lower(),
                "alias_normalised": normalise(name.split(",")[0]),
            }
            for food_id, name in zip(ids, names, strict=True)
        ]
        connection.execute(sa.insert(schema.food_alias), aliases)


@pytest.mark.real_fsync(reason="the target is measured with the production synchronous mode")
def test_food_search_median_below_200_ms(migrated_engine: Engine) -> None:
    _insert(migrated_engine)
    assert len(foods.search(migrated_engine, USER, "lentille")) == 20
    timings: list[float] = []
    for index in range(CALLS):
        started = time.perf_counter()
        found = foods.search(migrated_engine, USER, QUERIES[index % len(QUERIES)])
        timings.append(time.perf_counter() - started)
        assert found
    median = statistics.median(timings)
    print(f"food search median {median * 1000:.1f} ms, worst {max(timings) * 1000:.1f} ms")
    assert median < MEDIAN_LIMIT_S
