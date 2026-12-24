"""Fuzz: who may lead a Ritual of the Durance, and which Paths it opens.

The rules are docs/systems/progression.md, "Class-Level Advancement", "Path and Technique
Requirements" and "Path Selectors", and the stage levels are docs/systems/classes.md's (1, 3, 6,
11, 16, 21). Each example grows its own small tree of Paths, where a Path may have several
parents (#2538). The rite as a player lives it is ``test_walking_the_durance_journeys``.
"""

from __future__ import annotations

from typing import cast

from evennia.utils.idmapper.models import flush_cache
from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from world.character_sheets.factories import CharacterSheetFactory
from world.character_sheets.models import CharacterSheet
from world.classes.factories import CharacterClassFactory, CharacterClassLevelFactory, PathFactory
from world.classes.models import CharacterClass, CharacterClassLevel, Path, PathStage
from world.progression.exceptions import OfficiantIneligibleError, PathRequirementsNotMet
from world.progression.models import CharacterPathHistory, TraitRequirement
from world.progression.selectors import (
    current_path_for_character,
    eligible_advanced_paths_for,
    next_path_options,
    resolve_advanced_path_by_name,
)
from world.progression.services.advancement import (
    apply_class_level_advance,
    assert_can_officiate,
    cross_into_path,
    primary_class_level,
)
from world.traits.factories import CharacterTraitValueFactory, SkillTraitFactory

few = settings(max_examples=25)

# docs/systems/classes.md: the level each stage begins at.
STAGE_BEGINS = {
    PathStage.PROSPECT: 1,
    PathStage.POTENTIAL: 3,
    PathStage.PUISSANT: 6,
    PathStage.TRUE: 11,
    PathStage.GRAND: 16,
    PathStage.TRANSCENDENT: 21,
}


class _Walkers(HypothesisTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.maren_pk = CharacterSheetFactory(character__db_key="Maren").pk
        cls.wren_pk = CharacterSheetFactory(character__db_key="Wren").pk
        cls.class_pks = [CharacterClassFactory().pk for _ in range(3)]
        flush_cache()

    def setup_example(self) -> None:
        super().setup_example()
        flush_cache()  # the last example's rows are rolled back; forget them

    @property
    def maren(self) -> CharacterSheet:
        return CharacterSheet.objects.get(pk=self.maren_pk)

    @property
    def wren(self) -> CharacterSheet:
        return CharacterSheet.objects.get(pk=self.wren_pk)

    def give_level(
        self, sheet: CharacterSheet, level: int, *, at: int = 0, primary: bool = True
    ) -> None:
        CharacterClassLevelFactory(
            character=sheet,
            character_class=CharacterClass.objects.get(pk=self.class_pks[at]),
            level=level,
            is_primary=primary,
        )


def _tree(parents_of: list[set[int]]) -> list[Path]:
    """One Path per entry; an entry names the earlier Paths it grows from."""
    paths: list[Path] = []
    for at, parents in enumerate(parents_of):
        path = cast(Path, PathFactory(name=f"Road {at}", stage=at + 1))
        path.parent_paths.add(*[paths[parent] for parent in parents if parent < at])
        paths.append(path)
    return paths


class WhoMayLeadTheRite(_Walkers):
    @few
    @given(
        parents_of=st.lists(st.sets(st.integers(0, 2)), min_size=4, max_size=4),
        maren_walks=st.none() | st.integers(0, 3),
        wren_walks=st.none() | st.integers(0, 3),
        maren_level=st.integers(1, 12),
        target_level=st.integers(2, 12),
    )
    @example([set(), set(), set(), set()], 0, 0, 10, 3)
    @example([set(), set(), set(), set()], 0, 0, 4, 3)
    @example([set(), set(), set(), set()], 0, 0, 3, 3)  # level with the step is not above it
    @example([set(), set(), set(), set()], 0, 1, 10, 3)  # unrelated Paths
    @example([set(), {0}, set(), set()], 1, 0, 10, 3)  # hers grew from Wren's
    @example([set(), {0}, {1}, set()], 2, 0, 10, 3)  # two steps on
    @example([set(), {0}, set(), set()], 0, 1, 10, 3)  # Wren is further along
    @example([set(), set(), {0, 1}, set()], 2, 1, 10, 3)  # either parent of a hybrid
    @example([set(), set(), set(), set()], None, 0, 10, 3)
    @example([set(), set(), set(), set()], 0, None, 10, 3)
    def test_the_officiant_stands_above_the_step_on_the_same_road(
        self,
        parents_of: list[set[int]],
        maren_walks: int | None,
        wren_walks: int | None,
        maren_level: int,
        target_level: int,
    ) -> None:
        """``assert_can_officiate``: strictly above the level sought, and on the inductee's Path
        or one that grew out of it. With no Path on record there is no lineage to share."""
        paths = _tree(parents_of)
        self.give_level(self.maren, maren_level)
        for sheet, walks in ((self.maren, maren_walks), (self.wren, wren_walks)):
            if walks is not None:
                CharacterPathHistory.objects.create(character=sheet, path=paths[walks])

        def grew_from(at: int) -> set[int]:
            earlier = {parent for parent in parents_of[at] if parent < at}
            return {at}.union(*(grew_from(parent) for parent in earlier))

        shares_the_road = (
            maren_walks is not None
            and wren_walks is not None
            and wren_walks in grew_from(maren_walks)
        )

        def lead() -> None:
            assert_can_officiate(
                officiant_sheet=self.maren, inductee_sheet=self.wren, target_level=target_level
            )

        if shares_the_road and maren_level > target_level:
            lead()
        else:
            with self.assertRaises(OfficiantIneligibleError):
                lead()


roads = st.lists(
    st.tuples(
        st.sampled_from([PathStage.POTENTIAL, PathStage.PUISSANT]),
        st.booleans(),  # still offered (is_active)
        st.sampled_from(["open", "met", "unmet"]),  # what it asks of her
        st.sets(st.integers(0, 2)),  # the starting Paths it grows from
    ),
    max_size=3,
)
POTENTIAL, PUISSANT = PathStage.POTENTIAL, PathStage.PUISSANT


class WhichPathsOpen(_Walkers):
    def _grow(self, offered: list[tuple[PathStage, bool, str, set[int]]]) -> list[Path]:
        self.starts = [PathFactory(name=f"Start {n}", stage=PathStage.PROSPECT) for n in range(3)]
        skill = SkillTraitFactory(name="Oratory")
        CharacterTraitValueFactory(character=self.wren, trait=skill, value=30)
        grown = []
        for at, (stage, active, gate, parents) in enumerate(offered):
            path = PathFactory(name=f"Road of Ash {at}", stage=stage, is_active=active)
            path.parent_paths.add(*[self.starts[parent] for parent in parents])
            if gate != "open":
                TraitRequirement.objects.create(
                    path=path, trait=skill, minimum_value=30 if gate == "met" else 40
                )
            grown.append(path)
        return grown

    @few
    @given(level=st.integers(1, 8), walks=st.none() | st.integers(0, 2), offered=roads)
    @example(2, 0, [(POTENTIAL, True, "open", {0})])
    @example(2, 0, [(POTENTIAL, True, "met", {0}), (POTENTIAL, True, "unmet", {0})])
    @example(2, 0, [(POTENTIAL, True, "met", {0, 1})])  # a hybrid, from either parent
    @example(2, 1, [(POTENTIAL, True, "met", {0, 1})])
    @example(2, 2, [(POTENTIAL, True, "met", {0, 1, 2})])
    @example(2, 1, [(POTENTIAL, True, "open", {0})])
    @example(2, 0, [(POTENTIAL, False, "open", {0}), (PUISSANT, True, "open", {0})])
    @example(1, 0, [(POTENTIAL, True, "open", {0})])  # the next level is no new stage for it
    @example(5, 0, [(PUISSANT, True, "open", {0})])
    @example(2, None, [(POTENTIAL, True, "open", {0})])
    def test_a_path_is_offered_at_its_stage_to_those_who_meet_it(
        self,
        level: int,
        walks: int | None,
        offered: list[tuple[PathStage, bool, str, set[int]]],
    ) -> None:
        """The rite offers active children at the next level's stage whose requirements she
        meets; the general picker offers every active child."""
        grown = self._grow(offered)
        self.give_level(self.wren, level)
        if walks is None:
            self.assertIsNone(current_path_for_character(self.wren.character))
        else:
            CharacterPathHistory.objects.create(character=self.wren, path=self.starts[walks])
            self.assertEqual(current_path_for_character(self.wren.character), self.starts[walks])
        next_stage = max(stage for stage, begins in STAGE_BEGINS.items() if begins <= level + 1)
        children = [
            (path, stage, gate)
            for path, (stage, active, gate, parents) in zip(grown, offered, strict=True)
            if active and walks in parents
        ]
        at_the_rite = {
            path.pk for path, stage, gate in children if stage == next_stage and gate != "unmet"
        }

        self.assertEqual({p.pk for p in eligible_advanced_paths_for(self.wren)}, at_the_rite)
        self.assertEqual(
            {p.pk for p in next_path_options(self.wren.character)}, {p.pk for p, _, _ in children}
        )
        for path in grown:  # a typed name finds it in any case, and only when it is offered
            found = resolve_advanced_path_by_name(self.wren, f" {path.name.upper()} ")
            self.assertEqual(found, path if path.pk in at_the_rite else None)

    @few
    @given(offered=roads.filter(bool))
    @example([(POTENTIAL, True, "open", {0})])
    @example([(POTENTIAL, True, "met", {0})])
    @example([(POTENTIAL, True, "unmet", {0})])
    def test_a_crossing_needs_what_the_path_asks_and_the_last_one_taken_is_current(
        self, offered: list[tuple[PathStage, bool, str, set[int]]]
    ) -> None:
        """``cross_into_path``: unmet requirements refuse it by name and change nothing."""
        grown = self._grow(offered)
        CharacterPathHistory.objects.create(character=self.wren, path=self.starts[0])
        walked = [self.starts[0].pk]
        for path, (_, _, gate, _) in zip(grown, offered, strict=True):
            if gate == "unmet":
                with self.assertRaises(PathRequirementsNotMet) as refused:
                    cross_into_path(self.wren, path)
                self.assertIn(path.name, refused.exception.user_message)
                self.assertIn("Oratory", refused.exception.user_message)
            else:
                cross_into_path(self.wren, path)
                walked.append(path.pk)
            self.assertEqual(current_path_for_character(self.wren.character).pk, walked[-1])
        self.assertEqual(
            sorted(self.wren.path_history.values_list("path_id", flat=True)), sorted(walked)
        )


class WhichLevelRises(_Walkers):
    @few
    @given(
        levels=st.lists(st.integers(1, 12), max_size=3, unique=True),
        primary=st.none() | st.integers(0, 2),
        rises_to=st.integers(1, 21),
    )
    @example(levels=[], primary=None, rises_to=3)
    @example(levels=[10, 1], primary=1, rises_to=2)
    @example(levels=[3, 7], primary=None, rises_to=8)
    def test_the_primary_class_rises_or_else_the_highest(
        self, levels: list[int], primary: int | None, rises_to: int
    ) -> None:
        """``primary_class_level``: the marked row, else the highest, else none. An advance
        writes that row alone, and a character with no class level is left without one."""
        for at, level in enumerate(levels):
            self.give_level(self.wren, level, at=at, primary=at == primary)
        rising = primary if primary is not None and primary < len(levels) else None
        if rising is None and levels:
            rising = levels.index(max(levels))
        found = primary_class_level(self.wren.character)
        self.assertEqual(
            found and found.character_class_id, None if rising is None else self.class_pks[rising]
        )

        apply_class_level_advance(self.wren, level_after=rises_to)

        after = dict(
            CharacterClassLevel.objects.filter(character=self.wren).values_list(
                "character_class_id", "level"
            )
        )
        expected = dict(zip(self.class_pks, levels, strict=False))
        if rising is not None:
            expected[self.class_pks[rising]] = rises_to
        self.assertEqual(after, expected)
        # The sheet reads the new level at once: the highest across her classes.
        self.assertEqual(self.wren.current_level, max(expected.values(), default=0))
