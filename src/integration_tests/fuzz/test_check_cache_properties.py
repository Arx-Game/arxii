"""Fuzz: what the check pipeline reads from memory is what the database holds (#5373).

The rank ladder and the modifier tables are read through ``core.table_cache``. The property
is generated over sequences of every kind of write the game makes to those tables: after
each write, a cached read equals a read with nothing cached.
"""

from __future__ import annotations

from collections.abc import Callable
from decimal import Decimal
from typing import Any

from hypothesis import given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from core.table_cache import forget_table_reads
from world.checks.constants import ModifierLane, ModifierSourceKind
from world.checks.exceptions import ModifierConfigError
from world.checks.modifier_models import (
    LevelTier,
    ModifierLevelBaseline,
    ModifierSizeFraction,
    ModifierTaper,
    ModifierValue,
)
from world.checks.modifier_values import (
    load_baselines,
    load_taper_rules,
    load_tier_table,
    load_value_table,
)
from world.checks.slide import load_ranks
from world.traits.models import CheckRank

_REASON = "check cache property: a write that calls no save()"
_LANE = ModifierLane.CHECK

#: Per table: the row at ``key`` (its unique columns) and the column a write changes,
#: with that column's value for a drawn number.
TABLES: list[tuple[type, Callable[[int], dict[str, Any]], str, Callable[[int], Any]]] = [
    (CheckRank, lambda key: {"rank": key}, "name", lambda n: f"<rank {n}>"),
    (ModifierLevelBaseline, lambda key: {"lane": _LANE, "level": key}, "baseline", int),
    (LevelTier, lambda key: {"start_level": key}, "bonus_points", int),
    (
        ModifierTaper,
        lambda key: {"lane": _LANE, "source_kind": tuple(ModifierSourceKind)[key]},
        "ratio",
        lambda n: Decimal(n) / 100,
    ),
    (
        ModifierSizeFraction,
        lambda key: {"lane": _LANE, "size": key},
        "fraction",
        lambda n: Decimal(n) / 100,
    ),
    (ModifierValue, lambda key: {"lane": _LANE, "level": key, "size": 1}, "value", int),
]
#: The columns a new row needs beside its key and the changed column.
_OTHER_COLUMNS: dict[type, dict[str, Any]] = {ModifierTaper: {"floor": Decimal("0.5")}}

WRITES = (
    "create",
    "save",
    "delete",
    "queryset_delete",
    "update",
    "bulk_update",
    "bulk_create",
)

writes = st.lists(
    st.tuples(
        st.integers(min_value=0, max_value=len(TABLES) - 1),
        st.sampled_from(WRITES),
        st.integers(min_value=1, max_value=3),
        st.integers(min_value=1, max_value=90),
    ),
    min_size=1,
    max_size=8,
)


def _read(load: Callable[[], Any]) -> Any:
    try:
        return load()
    except ModifierConfigError:
        return ModifierConfigError


def _read_everything() -> list[Any]:
    return [
        _read(load_ranks),
        _read(lambda: load_baselines(_LANE)),
        _read(load_tier_table),
        _read(lambda: load_value_table(_LANE)),
        _read(lambda: load_taper_rules(_LANE)),
    ]


def _forget_everything() -> None:
    for model, *_rest in TABLES:
        forget_table_reads(model)


def _write(table: int, write: str, key: int, number: int) -> None:
    model, key_columns, column, value_of = TABLES[table]
    columns = key_columns(key)
    changed = value_of(number)
    row = model.objects.filter(**columns).first()
    new = {**columns, **_OTHER_COLUMNS.get(model, {}), column: changed}
    if row is None:
        if write == "bulk_create":
            model.objects.bulk_create([model(**new)])
        else:
            model.objects.create(**new)
    elif write == "delete":
        row.delete()
    elif write == "queryset_delete":
        model.objects.filter(**columns).delete()
    elif write == "update":
        model.objects.filter(**columns).update_with_reason(reason=_REASON, **{column: changed})
    elif write == "bulk_update":
        setattr(row, column, changed)
        model.objects.bulk_update_with_reason([row], [column], reason=_REASON)
    else:
        setattr(row, column, changed)
        row.save()


class ACachedTableReadIsTheDatabaseRead(HypothesisTestCase):
    @settings(max_examples=60, deadline=None)
    @given(sequence=writes)
    def test_after_every_write(self, sequence: list[tuple[int, str, int, int]]) -> None:
        # Each example's database is rolled back, so it starts as a fresh process does.
        _forget_everything()
        for step in sequence:
            _read_everything()
            _write(*step)
            cached = _read_everything()
            _forget_everything()
            self.assertEqual(cached, _read_everything(), step)
