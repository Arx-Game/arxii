"""Fuzz: what the check pipeline reads from memory is what the database holds (#5373).

The rank ladder and the modifier tables are read through ``core.table_cache``; the rows a
check type, a condition, a result chart or a character owns are cached on that owner. Each
property is generated over sequences of every kind of write the game makes to those rows:
after each write, a cached read equals a read with nothing cached.
"""

from __future__ import annotations

from collections.abc import Callable
from decimal import Decimal
from typing import Any

from django.core.serializers.base import DeserializedObject
from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from core.table_cache import forget_table_reads
from evennia_extensions.factories import CharacterFactory
from web.admin.services import save_deserialized
from world.character_sheets.factories import CharacterSheetFactory
from world.character_sheets.models import CharacterSheet
from world.checks.constants import ModifierLane, ModifierSourceKind
from world.checks.exceptions import ModifierConfigError
from world.checks.factories import CheckTypeFactory
from world.checks.models import (
    CheckTypeAspect,
    CheckTypeCapabilityModifier,
    CheckTypeSpecialization,
    CheckTypeTrait,
)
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
from world.classes.factories import AspectFactory, CharacterClassFactory
from world.classes.models import CharacterClassLevel
from world.classes.services import set_primary_class_level
from world.conditions.factories import CapabilityTypeFactory, ConditionTemplateFactory
from world.conditions.models import ConditionCheckModifier, ConditionStage
from world.progression.services.skill_development import get_character_path_level
from world.skills.factories import SpecializationFactory
from world.traits.factories import CheckOutcomeFactory, ResultChartFactory, TraitFactory
from world.traits.models import CheckRank, ResultChartOutcome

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


#: A write to a row an owner caches. ``import`` is the admin's data import, which saves
#: without calling the model's ``save()``.
OWNED_WRITES = ("create", "import", "save", "move", "delete", "queryset_delete")

owned_writes = st.lists(
    st.tuples(
        st.integers(min_value=0, max_value=7),
        st.sampled_from(OWNED_WRITES),
        st.integers(min_value=0, max_value=1),
        st.integers(min_value=0, max_value=1),
        st.integers(min_value=1, max_value=90),
    ),
    min_size=1,
    max_size=8,
)


class AnOwnersCachedRowsAreItsRows(HypothesisTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.check_types = [CheckTypeFactory(name=f"<check {n}>") for n in range(2)]
        cls.conditions = [ConditionTemplateFactory(name=f"<condition {n}>") for n in range(2)]
        stages = [
            ConditionStage.objects.create(condition=cls.conditions[0], stage_order=n, name="<s>")
            for n in (8, 9)
        ]
        cls.charts = [ResultChartFactory(rank_difference=n) for n in (-1, 1)]
        outcome = CheckOutcomeFactory(name="<outcome>")
        # Per cached list: the row model, the owner's column, the owners, the column that
        # tells two rows of one owner apart with its choices, the column a save changes,
        # the columns a new row also needs, and the name of the owner's cached list.
        cls.families = [
            (
                CheckTypeTrait,
                "check_type",
                cls.check_types,
                "trait",
                [TraitFactory(name=f"<trait {n}>") for n in range(2)],
                "weight",
                {},
                "cached_trait_rows",
            ),
            (
                CheckTypeSpecialization,
                "check_type",
                cls.check_types,
                "specialization",
                [SpecializationFactory() for _ in range(2)],
                "weight",
                {},
                "cached_specialization_rows",
            ),
            (
                CheckTypeCapabilityModifier,
                "check_type",
                cls.check_types,
                "capability",
                [CapabilityTypeFactory(name=f"<capability {n}>") for n in range(2)],
                "weight",
                {},
                "cached_capability_rows",
            ),
            (
                CheckTypeAspect,
                "check_type",
                cls.check_types,
                "aspect",
                [AspectFactory(name=f"<aspect {n}>") for n in range(2)],
                "weight",
                {},
                "cached_aspect_rows",
            ),
            (
                ConditionCheckModifier,
                "condition",
                cls.conditions,
                "check_type",
                cls.check_types,
                "modifier_value",
                {},
                "cached_check_modifiers",
            ),
            (
                ConditionCheckModifier,
                "stage",
                stages,
                "check_type",
                cls.check_types,
                "modifier_value",
                {},
                "cached_check_modifiers",
            ),
            (
                ConditionStage,
                "condition",
                cls.conditions,
                "stage_order",
                [1, 2],
                "severity_threshold",
                {"name": "<stage>"},
                "cached_stages",
            ),
            (
                ResultChartOutcome,
                "chart",
                cls.charts,
                "min_roll",
                [1, 2],
                "max_roll",
                {"outcome": outcome},
                "cached_outcome_rows",
            ),
        ]

    @staticmethod
    def _shared(instance: Any) -> Any:
        """The identity-mapped instance every reader holds; ``setUpTestData`` hands a test a
        copy of its own.
        """
        return type(instance).objects.get(pk=instance.pk)

    def _assert_cached_is_stored(self, step: object) -> None:
        for model, owner_column, owners, _key, _keys, column, _other, cache in self.families:
            for owner in map(self._shared, owners):
                cached = sorted((row.pk, getattr(row, column)) for row in getattr(owner, cache))
                stored = sorted(
                    model.objects.filter(**{owner_column: owner}).values_list("pk", column)
                )
                self.assertEqual(cached, stored, (step, cache, owner))

    def _write(self, family: int, write: str, owner: int, key: int, number: int) -> None:
        model, owner_column, owners, key_column, keys, column, other, _cache = self.families[family]
        owners = [self._shared(each) for each in owners]
        columns = {owner_column: owners[owner], key_column: keys[key]}
        row = model.objects.filter(**columns).first()
        if row is None:
            new = model(**columns, **other, **{column: number})
            if write == "import":
                save_deserialized(DeserializedObject(new, {}))
            else:
                new.save()
        elif write == "delete":
            row.delete()
        elif write == "queryset_delete":
            model.objects.filter(pk=row.pk).delete()
        elif write == "move":
            elsewhere = {**columns, owner_column: owners[1 - owner]}
            if not model.objects.filter(**elsewhere).exists():
                setattr(row, owner_column, owners[1 - owner])
                row.save()
        else:
            setattr(row, column, number)
            row.save()

    @settings(max_examples=60, deadline=None)
    @given(sequence=owned_writes)
    # Every kind of row, deleted by a queryset, which calls no model ``delete()``.
    @example(
        sequence=[
            (family, write, 0, 0, 1)
            for family in range(8)
            for write in ("create", "queryset_delete")
        ]
    )
    def test_after_every_write(self, sequence: list[tuple[int, str, int, int, int]]) -> None:
        self._forget_everything()
        for step in sequence:
            self._assert_cached_is_stored(step)
            self._write(*step)
            self._assert_cached_is_stored(step)

    def _forget_everything(self) -> None:
        # The previous example's rows were rolled back; start with nothing cached.
        for _model, _column, owners, *_rest, cache in self.families:
            for owner in map(self._shared, owners):
                owner.__dict__.pop(cache, None)


#: A write to a character's class levels; ``set`` is ``set_primary_class_level``.
level_writes = st.lists(
    st.tuples(
        st.sampled_from(("set", "save", "delete", "queryset_delete")),
        st.integers(min_value=0, max_value=1),
        st.integers(min_value=1, max_value=30),
        st.booleans(),
    ),
    min_size=1,
    max_size=6,
)


class TheLevelAChecksReadsIsTheStoredLevel(HypothesisTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        character = CharacterFactory(db_key="<leveled>")
        cls.sheet_pk = CharacterSheetFactory(character=character).pk
        cls.classes = [CharacterClassFactory(name=f"<class {n}>") for n in range(2)]

    def _fetch(self) -> None:
        """The identity-mapped sheet and character, as play holds them."""
        self.sheet = CharacterSheet.objects.get(pk=self.sheet_pk)
        self.character = self.sheet.character
        assert self.character.sheet_data is self.sheet

    def _stored_level(self) -> int:
        rows = list(
            CharacterClassLevel.objects.filter(character=self.sheet).values_list(
                "level", "is_primary"
            )
        )
        primary = [level for level, is_primary in rows if is_primary]
        return max(primary or [level for level, _ in rows], default=1)

    def _write(self, write: str, which: int, level: int, primary: bool) -> None:
        character_class = self.classes[which]
        if write == "set":
            set_primary_class_level(self.character, character_class, level)
            return
        rows = CharacterClassLevel.objects.filter(
            character=self.sheet, character_class=character_class
        )
        row = rows.first()
        if row is None:
            CharacterClassLevel.objects.create(
                character=self.sheet,
                character_class=character_class,
                level=level,
                is_primary=primary,
            )
        elif write == "delete":
            row.delete()
        elif write == "queryset_delete":
            rows.delete()
        else:
            row.level = level
            row.is_primary = primary
            row.save()

    @settings(max_examples=60, deadline=None)
    @given(sequence=level_writes)
    def test_after_every_write(self, sequence: list[tuple[str, int, int, bool]]) -> None:
        self._fetch()
        self.sheet.invalidate_class_level_cache()
        for step in sequence:
            get_character_path_level(self.character)
            self._write(*step)
            self.assertEqual(get_character_path_level(self.character), self._stored_level(), step)
