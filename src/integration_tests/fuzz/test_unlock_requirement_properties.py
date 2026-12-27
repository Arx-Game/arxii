"""Fuzz: what an unlock asks of a character, one rule per requirement kind.

A staff member writes requirement rows on a class level, a thread crossing, a Path, a technique
or a thread perk (docs/systems/progression.md, "Path and Technique Requirements"; ADR-0090).
The gate opens when every active row is met, and names each one that is not. Each test holds
one written rule: the table of kinds and the shared gate come from progression.md, the rest from
the docstring of the requirement model it names. The world is built once; each example adds its
own rows and is rolled back.
"""

from __future__ import annotations

from collections.abc import Callable
from itertools import combinations, product
from typing import cast

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone
from evennia.objects.models import ObjectDB
from evennia.utils.idmapper.models import flush_cache
from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from world.achievements.factories import AchievementFactory, CharacterAchievementFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.character_sheets.models import CharacterSheet
from world.classes.factories import CharacterClassFactory, CharacterClassLevelFactory, PathFactory
from world.classes.models import Path, PathStage
from world.codex.constants import CodexKnowledgeStatus
from world.codex.factories import CharacterCodexKnowledgeFactory, CodexEntryFactory
from world.items.factories import ItemInstanceFactory, ItemTemplateFactory
from world.items.models import ItemTemplate
from world.magic.constants import GiftKind, TargetKind
from world.magic.factories import (
    CharacterGiftFactory,
    CharacterResonanceFactory,
    CharacterTechniqueFactory,
    EffectTypeFactory,
    GiftFactory,
    ResonanceFactory,
    ResonanceTierFactory,
    TechniqueFactory,
    ThreadPerkFactory,
)
from world.magic.models import Gift, Technique, ThreadCrossingThreshold, ThreadPerk
from world.progression.models import (
    AchievementRequirement,
    ClassLevelRequirement,
    ClassLevelUnlock,
    CodexKnowledgeRequirement,
    GiftHeldRequirement,
    ItemRequirement,
    LegendRequirement,
    LevelRequirement,
    MajorGiftTechniqueRequirement,
    MultiClassLevel,
    MultiClassRequirement,
    RelationshipRequirement,
    TechniqueKnownRequirement,
    TierRequirement,
    TraitRequirement,
)
from world.progression.services.spends import (
    check_requirements_for_path,
    check_requirements_for_technique,
    check_requirements_for_thread_crossing,
    check_requirements_for_thread_perk,
    check_requirements_for_unlock,
    concrete_requirement_types,
)
from world.relationships.factories import (
    CharacterRelationshipFactory,
    RelationshipLabelFactory,
    RelationshipTypeFactory,
)
from world.relationships.models import RelationshipType
from world.roster.factories import RosterEntryFactory
from world.societies.factories import LegendEntryFactory
from world.traits.factories import CharacterTraitValueFactory, SkillTraitFactory

GATE_LEVEL = 4

# Every boundary is an ``@example``; the draws after them look for what nobody listed.
few = settings(max_examples=25)

# The five things a requirement row can gate, and the check each gate runs.
CHECKS: dict[str, Callable[..., tuple[bool, list[str]]]] = {
    "class_level_unlock": check_requirements_for_unlock,
    "thread_crossing_threshold": check_requirements_for_thread_crossing,
    "path": check_requirements_for_path,
    "technique": check_requirements_for_technique,
    "thread_perk": check_requirements_for_thread_perk,
}
TARGETS = {
    "class_level_unlock": ClassLevelUnlock,
    "thread_crossing_threshold": ThreadCrossingThreshold,
    "path": Path,
    "technique": Technique,
    "thread_perk": ThreadPerk,
}
# Legend and items never gate a Path or a technique (LegendRequirement, ItemRequirement).
NARROW_TARGETS = {"class_level_unlock", "thread_crossing_threshold", "thread_perk"}


class _World(HypothesisTestCase):
    """Wren, who has nothing yet, and one of each thing a requirement can gate."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        sheet = CharacterSheetFactory(character__db_key="Wren")
        RosterEntryFactory(character_sheet=sheet)
        cls.sheet_pk = sheet.pk
        cls.other_pk = CharacterSheetFactory(character__db_key="Hobb").pk
        cls.effect_type = EffectTypeFactory().pk
        cls.class_pk = CharacterClassFactory(name="Duelist").pk
        prose = GiftFactory(name="Prose", kind=GiftKind.MINOR)
        cls.gated = {
            "class_level_unlock": ClassLevelUnlock.objects.create(
                character_class_id=cls.class_pk, target_level=GATE_LEVEL
            ).pk,
            "thread_crossing_threshold": ThreadCrossingThreshold.objects.create(
                target_kind=TargetKind.GIFT, level=30
            ).pk,
            "path": PathFactory(name="Path of the Ford", stage=PathStage.POTENTIAL).pk,
            "technique": TechniqueFactory(name="Ford Word", gift=prose).pk,
            "thread_perk": ThreadPerkFactory(name="Ford Sense").pk,
        }
        flush_cache()

    def setup_example(self) -> None:
        super().setup_example()
        flush_cache()  # the last example's rows are rolled back; forget them

    @property
    def sheet(self) -> CharacterSheet:
        return CharacterSheet.objects.get(pk=self.sheet_pk)

    @property
    def wren(self) -> ObjectDB:
        return self.sheet.character

    @property
    def unlock(self) -> ClassLevelUnlock:
        return ClassLevelUnlock.objects.get(pk=self.gated["class_level_unlock"])

    def target(self, name: str) -> object:
        return TARGETS[name].objects.get(pk=self.gated[name])

    def technique(self, name: str, gift: object) -> Technique:
        return cast(
            Technique, TechniqueFactory(name=name, gift=gift, effect_type_id=self.effect_type)
        )

    def assert_gate(self, *, opens: bool, says: str = "") -> None:
        """The class level's gate opens or not, and a refusal carries ``says``."""
        met, failed = check_requirements_for_unlock(self.wren, self.unlock)
        self.assertEqual((met, len(failed)), (opens, 0 if opens else 1), failed)
        if not opens:
            self.assertIn(says, failed[0])


class EveryRowGatesOneThing(_World):
    """``AbstractUnlockRequirement``: exactly one target is set on each row.

    Legend and items gate a level, a crossing or a perk, "never ``path`` or ``technique``".
    """

    WIDE, NARROW = ("trait", "technique"), ("legend", "item")

    def _make(self, kind: str, *targets: str) -> object:
        aim = {name: self.target(name) for name in targets}
        if kind == "trait":
            return TraitRequirement.objects.create(
                trait=SkillTraitFactory(), minimum_value=10, **aim
            )
        if kind == "technique":
            return TechniqueKnownRequirement.objects.create(
                required_technique=TechniqueFactory(), **aim
            )
        if kind == "legend":
            return LegendRequirement.objects.create(minimum_legend=1, **aim)
        return ItemRequirement.objects.create(item_template=ItemTemplateFactory(), **aim)

    def assert_kept(self, kind: str, target: str) -> None:
        with self.subTest(kind=kind, target=target):
            row = self._make(kind, target)
            others = {name: getattr(row, f"{name}_id") for name in TARGETS if name != target}
            self.assertEqual(getattr(row, f"{target}_id"), self.gated[target])
            self.assertEqual(set(others.values()), {None}, others)

    def assert_refused(self, kind: str, *targets: str) -> None:
        with (
            self.subTest(kind=kind, targets=targets),
            self.assertRaisesRegex(IntegrityError, "exactly_one_unlock_target"),
            transaction.atomic(),
        ):
            self._make(kind, *targets)

    def test_a_trait_or_technique_row_may_gate_any_one_thing(self) -> None:
        for kind, target in product(self.WIDE, TARGETS):
            self.assert_kept(kind, target)

    def test_a_legend_or_item_row_may_gate_a_level_a_crossing_or_a_perk_only(self) -> None:
        for kind, target in product(self.NARROW, TARGETS):
            if target in NARROW_TARGETS:
                self.assert_kept(kind, target)
            else:
                self.assert_refused(kind, target)

    def test_a_row_that_gates_nothing_is_refused(self) -> None:
        for kind in (*self.WIDE, *self.NARROW):
            self.assert_refused(kind)

    def test_a_row_that_gates_two_things_is_refused(self) -> None:
        for kind, two in product((*self.WIDE, *self.NARROW), combinations(TARGETS, 2)):
            self.assert_refused(kind, *two)

    def test_an_item_row_names_a_trophy_or_a_touchstone_never_both(self) -> None:
        """``ItemRequirement``: exactly one of item_template and min_touchstone_tier is set."""
        trophy = {"item_template": ItemTemplateFactory()}
        touchstone = {"min_touchstone_tier": ResonanceTierFactory()}
        for mode, kept in (
            (trophy, True),
            (touchstone, True),
            ({}, False),
            ({**trophy, **touchstone}, False),
        ):
            with self.subTest(mode=sorted(mode)):
                if kept:
                    row = ItemRequirement.objects.create(class_level_unlock=self.unlock, **mode)
                    self.assertIsNotNone(row.pk)
                    continue
                with (
                    self.assertRaisesRegex(IntegrityError, "exactly_one_mode"),
                    transaction.atomic(),
                ):
                    ItemRequirement.objects.create(class_level_unlock=self.unlock, **mode)


class TheGateOpensWhenEveryActiveRowIsMet(_World):
    @few
    @given(
        target=st.sampled_from(sorted(CHECKS)),
        rows=st.lists(
            st.tuples(st.booleans(), st.integers(1, 5), st.integers(0, 5)),  # active, asks, has
            max_size=4,
        ),
    )
    @example(target="path", rows=[(False, 5, 0), (True, 3, 3)])  # the one switched off asks nothing
    @example(target="path", rows=[(True, 3, 4)])
    @example(target="path", rows=[(True, 3, 3), (True, 3, 2)])
    @example(target="technique", rows=[(True, 3, 0), (True, 3, 3)])
    @example(target="thread_crossing_threshold", rows=[(True, 3, 2)])
    @example(target="thread_crossing_threshold", rows=[(True, 3, 3)])
    def test_every_active_trait_row_must_be_met_and_each_miss_is_named(
        self, target: str, rows: list[tuple[bool, int, int]]
    ) -> None:
        """No row, or only rows switched off, leaves the gate open (fail-open)."""
        gated = self.target(target)
        missing = []
        for number, (active, asks, has) in enumerate(rows):
            trait = SkillTraitFactory(name=f"Skill {number} of {len(rows)}")
            if has:
                CharacterTraitValueFactory(character=self.sheet, trait=trait, value=has * 10)
            TraitRequirement.objects.create(
                trait=trait, minimum_value=asks * 10, is_active=active, **{target: gated}
            )
            if active and has < asks:
                missing.append(trait.name)

        met, failed = CHECKS[target](self.wren, gated)

        self.assertEqual(met, not missing)
        self.assertEqual(len(failed), len(missing))
        for name in missing:
            self.assertTrue(any(name in line for line in failed), (name, failed))


class EveryKindAtEveryGate(_World):
    """progression.md, "Discovery, not a hardcoded list": no kind is written and ignored."""

    def _kinds(self) -> dict[str, tuple[Callable[[dict], object], Callable[[], object], str]]:
        """Each kind: how staff ask for it, how Wren comes to meet it, and what she is told."""
        skill = SkillTraitFactory(name="Oratory")
        achievement = AchievementFactory(name="First Crossing")
        entry = CodexEntryFactory(name="The Old Road")
        template = ItemTemplateFactory(name="Bronze Key")
        gift = GiftFactory(name="River Tongue", kind=GiftKind.MAJOR)
        word = self.technique("River Word", gift)
        warrior = CharacterClassFactory(name="Warrior")

        def warrior_at_six() -> object:
            return CharacterClassLevelFactory(
                character=self.sheet, character_class=warrior, level=6, is_primary=True
            )

        def several_classes(aim: dict) -> object:
            row = MultiClassRequirement.objects.create(**aim)
            MultiClassLevel.objects.create(
                multi_class_requirement=row, character_class=warrior, minimum_level=6
            )
            return row

        def tie() -> None:
            side = CharacterRelationshipFactory(
                source=self.sheet,
                target=CharacterSheet.objects.get(pk=self.other_pk),
                is_active=True,
                tier=2,
            )
            RelationshipLabelFactory(relationship=side)

        def know_word() -> object:
            return CharacterTechniqueFactory(character=self.sheet, technique=word)

        def hold_gift() -> object:
            return CharacterGiftFactory(character=self.sheet, gift=gift)

        return {
            "a trait at a rating": (
                lambda aim: TraitRequirement.objects.create(trait=skill, minimum_value=30, **aim),
                lambda: CharacterTraitValueFactory(character=self.sheet, trait=skill, value=30),
                "Need Oratory 30",
            ),
            "a character level": (
                lambda aim: LevelRequirement.objects.create(minimum_level=6, **aim),
                warrior_at_six,
                "no class levels",
            ),
            "a level in one class": (
                lambda aim: ClassLevelRequirement.objects.create(
                    character_class=warrior, minimum_level=6, **aim
                ),
                warrior_at_six,
                "Need Warrior level 6",
            ),
            "levels in several classes": (
                several_classes,
                warrior_at_six,
                "Need 1 class requirements",
            ),
            "a tier": (  # tier 1 is levels 1 to 5, tier 2 is 6 to 10
                lambda aim: TierRequirement.objects.create(minimum_tier=2, **aim),
                warrior_at_six,
                "no class levels",
            ),
            "an achievement": (
                lambda aim: AchievementRequirement.objects.create(achievement=achievement, **aim),
                lambda: CharacterAchievementFactory(
                    character_sheet=self.sheet, achievement=achievement
                ),
                "First Crossing",
            ),
            "a tie": (
                lambda aim: RelationshipRequirement.objects.create(minimum_tier=2, **aim),
                tie,
                "Need 1 relationship(s)",
            ),
            "legend": (
                lambda aim: LegendRequirement.objects.create(minimum_legend=12, **aim),
                lambda: LegendEntryFactory(
                    persona=self.sheet.primary_persona, base_value=4, earned_at_level=3
                ),
                "12 required",
            ),
            "a trophy": (
                lambda aim: ItemRequirement.objects.create(item_template=template, **aim),
                lambda: ItemInstanceFactory(template=template, holder_character_sheet=self.sheet),
                "Need 1x Bronze Key",
            ),
            "techniques of a major gift": (
                lambda aim: MajorGiftTechniqueRequirement.objects.create(
                    minimum_techniques=1, **aim
                ),
                lambda: (hold_gift(), know_word()),
                "have no major gift",
            ),
            "a gift": (
                lambda aim: GiftHeldRequirement.objects.create(gift=gift, **aim),
                hold_gift,
                "Need to hold River Tongue",
            ),
            "a technique": (
                lambda aim: TechniqueKnownRequirement.objects.create(
                    required_technique=word, **aim
                ),
                know_word,
                "Need to know River Word",
            ),
            "a codex entry": (
                lambda aim: CodexKnowledgeRequirement.objects.create(codex_entry=entry, **aim),
                lambda: CharacterCodexKnowledgeFactory(
                    roster_entry=self.sheet.roster_entry,
                    entry=entry,
                    status=CodexKnowledgeStatus.KNOWN,
                ),
                "Need to know: The Old Road",
            ),
        }

    def _kinds_for(self, target: str) -> dict:
        """The kinds a gate may ask for: legend and items never gate a Path or a technique."""
        kinds = self._kinds()
        self.assertEqual(len(kinds), len(concrete_requirement_types()))  # a new kind needs a line
        never = set() if target in NARROW_TARGETS else {"legend", "a trophy"}
        return {name: kind for name, kind in kinds.items() if name not in never}

    def assert_each_kind_closes(self, target: str) -> None:
        """One kind at a time: the gate is shut and says why, she meets it, the gate opens."""
        gated = self.target(target)
        for name, (ask, meet, says) in self._kinds_for(target).items():
            with self.subTest(kind=name), transaction.atomic():
                ask({target: gated})
                met, failed = CHECKS[target](self.wren, gated)
                self.assertEqual((met, len(failed)), (False, 1), failed)
                self.assertIn(says, failed[0])
                meet()
                self.assertEqual(CHECKS[target](self.wren, gated), (True, []))
                transaction.set_rollback(True)
            flush_cache()

    def test_a_class_level_asks_for_every_kind(self) -> None:
        self.assert_each_kind_closes("class_level_unlock")

    def test_a_thread_crossing_asks_for_every_kind(self) -> None:
        self.assert_each_kind_closes("thread_crossing_threshold")

    def test_a_path_asks_for_every_kind_it_may(self) -> None:
        self.assert_each_kind_closes("path")

    def test_a_technique_asks_for_every_kind_it_may(self) -> None:
        self.assert_each_kind_closes("technique")

    def test_a_thread_perk_asks_for_every_kind(self) -> None:
        self.assert_each_kind_closes("thread_perk")

    def test_a_gate_nobody_wrote_a_row_for_is_open(self) -> None:
        """Fail-open, whatever is asked at the other four gates."""
        for target, check in CHECKS.items():
            with self.subTest(target=target), transaction.atomic():
                for other in set(TARGETS) - {target}:
                    TraitRequirement.objects.create(
                        trait=SkillTraitFactory(), minimum_value=10, **{other: self.target(other)}
                    )
                self.assertEqual(check(self.wren, self.target(target)), (True, []))
                transaction.set_rollback(True)
            flush_cache()

    def test_a_row_switched_off_asks_nothing(self) -> None:
        for target, check in CHECKS.items():
            with self.subTest(target=target), transaction.atomic():
                gated = self.target(target)
                for ask, _meet, _says in self._kinds_for(target).values():
                    ask({target: gated, "is_active": False})
                self.assertEqual(check(self.wren, gated), (True, []))
                transaction.set_rollback(True)
            flush_cache()

    def test_the_misses_are_told_in_one_order_whatever_order_they_were_written(self) -> None:
        """``concrete_requirement_types``: "sorted by class name for stable iteration"."""
        kinds = self._kinds()
        # AchievementRequirement, LevelRequirement, TechniqueKnownRequirement
        in_order = ("an achievement", "a character level", "a technique")
        for name in reversed(in_order):
            kinds[name][0]({"class_level_unlock": self.unlock})
        _met, failed = check_requirements_for_unlock(self.wren, self.unlock)
        self.assertEqual(len(failed), 3)
        for name, line in zip(in_order, failed, strict=True):
            self.assertIn(kinds[name][2], line)


class TrophiesAndTouchstones(_World):
    """``ItemRequirement``: possession only, of a trophy or of an attuned touchstone."""

    @few
    @given(
        asks=st.integers(1, 4),
        stacks=st.lists(
            # quantity, the trophy asked for, in Wren's hands, still in play
            st.tuples(st.integers(1, 3), st.booleans(), st.booleans(), st.booleans()),
            max_size=4,
        ),
    )
    @example(asks=1, stacks=[])
    @example(asks=1, stacks=[(1, True, True, True)])
    @example(asks=2, stacks=[(1, True, True, True), (1, True, True, True)])
    @example(asks=2, stacks=[(1, True, True, True)])
    @example(asks=1, stacks=[(1, True, True, False)])
    @example(asks=1, stacks=[(1, True, False, True)])
    @example(asks=1, stacks=[(1, False, True, True)])
    def test_a_trophy_counts_across_the_stacks_she_holds(
        self, asks: int, stacks: list[tuple[int, bool, bool, bool]]
    ) -> None:
        trophies = {True: ItemTemplateFactory(name="Wolf Pelt"), False: ItemTemplateFactory()}
        ItemRequirement.objects.create(
            class_level_unlock=self.unlock, item_template=trophies[True], quantity=asks
        )
        holds = 0
        for quantity, asked_for, hers, in_play in stacks:
            ItemInstanceFactory(
                template=trophies[asked_for],
                quantity=quantity,
                holder_character_sheet_id=self.sheet_pk if hers else self.other_pk,
                destroyed_at=None if in_play else timezone.now(),
            )
            holds += quantity if asked_for and hers and in_play else 0

        self.assert_gate(opens=holds >= asks, says=f"Need {asks}x Wolf Pelt, have {holds}")

    @few
    @given(
        asks=st.integers(1, 3),
        stones=st.lists(
            # tier, a resonance she claims, attuned to her, in her hands
            st.tuples(st.integers(1, 3), st.booleans(), st.booleans(), st.booleans()),
            max_size=3,
        ),
    )
    @example(asks=1, stones=[(1, True, True, True)])
    @example(asks=1, stones=[(2, True, True, True)])
    @example(asks=2, stones=[(1, True, True, True)])
    @example(asks=1, stones=[(1, True, False, True)])
    @example(asks=1, stones=[(1, False, True, True)])
    @example(asks=1, stones=[(1, True, True, False)])
    def test_a_touchstone_is_attuned_to_her_and_tied_to_a_resonance_she_claims(
        self, asks: int, stones: list[tuple[int, bool, bool, bool]]
    ) -> None:
        tiers = [ResonanceTierFactory(name=f"Rung {n}", tier_level=n) for n in (1, 2, 3)]
        resonances = {True: ResonanceFactory(name="Praedari"), False: ResonanceFactory()}
        CharacterResonanceFactory(character_sheet=self.sheet, resonance=resonances[True])
        ItemRequirement.objects.create(
            class_level_unlock=self.unlock, min_touchstone_tier=tiers[asks - 1]
        )
        for tier, claimed, attuned, held in stones:
            ItemInstanceFactory(
                template=ItemTemplateFactory(
                    tied_resonance=resonances[claimed], resonance_tier=tiers[tier - 1]
                ),
                attuned_to_character_sheet=self.sheet if attuned else None,
                holder_character_sheet=self.sheet if held else None,
            )
        qualifies = any(
            tier >= asks and claimed and attuned and held for tier, claimed, attuned, held in stones
        )

        self.assert_gate(opens=qualifies, says=f"Need an attuned touchstone (tier >= Rung {asks})")
        self.assertEqual(ItemTemplate.objects.filter(instances__isnull=False).count(), len(stones))


# A small gift family: each gift after the first names an earlier one as its parent, or none.
gift_families = st.lists(st.integers(-1, 3), min_size=1, max_size=4).map(
    lambda parents: [parent if -1 < parent < at else None for at, parent in enumerate(parents)]
)


def _reaches(parents: list[int | None], held: int) -> set[int]:
    """The gift itself and every gift above it."""
    reached: set[int] = set()
    at: int | None = held
    while at is not None:
        reached.add(at)
        at = parents[at]
    return reached


class HoldingAGift(_World):
    """``GiftHeldRequirement``: a held descendant reaches the named gift; blank takes any."""

    @few
    @given(
        parents=gift_families, held=st.sets(st.integers(0, 3)), named=st.none() | st.integers(0, 3)
    )
    @example(parents=[None], held=set(), named=None)
    @example(parents=[None], held={0}, named=None)
    @example(parents=[None], held=set(), named=0)
    @example(parents=[None], held={0}, named=0)
    @example(parents=[None, 0], held={1}, named=0)  # the child reaches its parent
    @example(parents=[None, 0], held={0}, named=1)  # the parent does not reach its child
    @example(parents=[None, 0, 1], held={2}, named=0)
    def test_a_gift_is_held_directly_or_through_a_descendant(
        self, parents: list[int | None], held: set[int], named: int | None
    ) -> None:
        held = {at for at in held if at < len(parents)}
        named = None if named is None else named % len(parents)
        gifts = []
        for at, parent in enumerate(parents):
            gifts.append(
                GiftFactory(name=f"Voice {at}", parent=None if parent is None else gifts[parent])
            )
        for at in held:
            CharacterGiftFactory(character=self.sheet, gift=gifts[at])
        GiftHeldRequirement.objects.create(
            class_level_unlock=self.unlock, gift=None if named is None else gifts[named]
        )
        if named is None:
            self.assert_gate(opens=bool(held), says="Need to hold a gift")
        else:
            reached = any(named in _reaches(parents, at) for at in held)
            self.assert_gate(opens=reached, says=f"Need to hold Voice {named}")


class TechniquesOfAMajorGift(_World):
    """``MajorGiftTechniqueRequirement``: a count within one gift, never summed across gifts."""

    def _learn(self, name: str, kind: GiftKind, knows: int, parent: Gift | None = None) -> Gift:
        """Wren holds a gift of this name and knows ``knows`` of its techniques."""
        gift = cast(Gift, GiftFactory(name=name, kind=kind, parent=parent))
        CharacterGiftFactory(character=self.sheet, gift=gift)
        self._study(gift, knows)
        return gift

    def _study(self, gift: Gift, knows: int) -> None:
        for number in range(knows):
            CharacterTechniqueFactory(
                character=self.sheet, technique=self.technique(f"{gift.name} {number}", gift)
            )

    def _ask(self, count: int, gift: Gift | None = None) -> MajorGiftTechniqueRequirement:
        return MajorGiftTechniqueRequirement.objects.create(
            class_level_unlock=self.unlock, minimum_techniques=count, gift=gift
        )

    @few
    @given(
        asks=st.integers(1, 4),
        major=st.none() | st.integers(0, 5),  # None: she holds no major gift
        minor=st.none() | st.integers(0, 5),
    )
    @example(asks=3, major=None, minor=None)
    @example(asks=3, major=None, minor=3)
    @example(asks=3, major=2, minor=None)
    @example(asks=3, major=3, minor=None)
    @example(asks=3, major=0, minor=3)
    def test_a_major_gift_must_reach_the_count_and_a_minor_one_never_helps(
        self, asks: int, major: int | None, minor: int | None
    ) -> None:
        if major is not None:
            self._learn("Tempest", GiftKind.MAJOR, major)
        if minor is not None:
            self._learn("Lantern", GiftKind.MINOR, minor)
        self._ask(asks)
        if major is None:
            self.assert_gate(opens=False, says="have no major gift")
        else:
            self.assert_gate(
                opens=major >= asks, says=f"Need {asks} techniques of Tempest, have {major}"
            )

    @few
    @given(asks=st.integers(1, 4), knows=st.lists(st.integers(0, 5), min_size=2, max_size=3))
    @example(asks=3, knows=[2, 3])
    @example(asks=3, knows=[3, 2])
    @example(asks=3, knows=[2, 2])  # four together is still two each
    @example(asks=3, knows=[1, 1])
    def test_of_several_major_gifts_one_must_reach_the_count_alone(
        self, asks: int, knows: list[int]
    ) -> None:
        """A miss names the closest gift, the first by name when two tie."""
        names = ("Aldermoth", "Brackwater", "Zephyrwing")[: len(knows)]
        # Given in reverse order of name, so the order rows were made in cannot pass for it.
        for name, count in reversed(list(zip(names, knows, strict=True))):
            self._learn(name, GiftKind.MAJOR, count)
        self._ask(asks)
        most = max(knows)
        closest = names[knows.index(most)]
        self.assert_gate(
            opens=most >= asks, says=f"Need {asks} techniques of {closest}, have {most}"
        )

    @few
    @given(asks=st.integers(1, 4), of_named=st.integers(0, 4), elsewhere=st.integers(0, 5))
    @example(asks=3, of_named=2, elsewhere=5)
    @example(asks=3, of_named=3, elsewhere=0)
    def test_with_a_gift_named_only_that_gift_counts(
        self, asks: int, of_named: int, elsewhere: int
    ) -> None:
        named = self._learn("Named", GiftKind.MAJOR, of_named)
        self._learn("Other", GiftKind.MAJOR, elsewhere)
        self._ask(asks, named)
        self.assert_gate(
            opens=of_named >= asks, says=f"Need {asks} techniques of Named, have {of_named}"
        )

    def test_staff_may_name_only_a_major_gift(self) -> None:
        row = self._ask(3, cast(Gift, GiftFactory(name="Tempest", kind=GiftKind.MAJOR)))
        row.full_clean()
        row.gift = GiftFactory(name="Lantern", kind=GiftKind.MINOR)
        with self.assertRaises(ValidationError) as refused:
            row.full_clean()
        self.assertEqual(set(refused.exception.message_dict), {"gift"})

    @few
    @given(asks=st.integers(1, 4), of_parent=st.integers(0, 3), of_child=st.integers(0, 3))
    @example(asks=3, of_parent=3, of_child=0)
    @example(asks=3, of_parent=1, of_child=1)
    def test_a_named_gift_reached_by_a_held_descendant_counts_the_whole_line(
        self, asks: int, of_parent: int, of_child: int
    ) -> None:
        umbrella = cast(Gift, GiftFactory(name="Umbrella", kind=GiftKind.MAJOR))
        self._study(umbrella, of_parent)  # known, though she holds only its child
        self._learn("Child", GiftKind.MAJOR, of_child, parent=umbrella)
        self._ask(asks, umbrella)
        knows = of_parent + of_child
        self.assert_gate(
            opens=knows >= asks, says=f"Need {asks} techniques of Umbrella, have {knows}"
        )


class KnowingAThing(_World):
    @few
    @given(status=st.sampled_from([None, *CodexKnowledgeStatus]))
    @example(status=None)
    @example(status=CodexKnowledgeStatus.UNCOVERED)
    @example(status=CodexKnowledgeStatus.KNOWN)
    def test_an_entry_only_uncovered_is_not_yet_known(
        self, status: CodexKnowledgeStatus | None
    ) -> None:
        """``CodexKnowledgeRequirement``: the entry must be KNOWN."""
        entry = CodexEntryFactory(name="The Old Road")
        if status is not None:
            CharacterCodexKnowledgeFactory(
                roster_entry=self.sheet.roster_entry, entry=entry, status=status
            )
        CodexKnowledgeRequirement.objects.create(class_level_unlock=self.unlock, codex_entry=entry)
        self.assert_gate(opens=status == CodexKnowledgeStatus.KNOWN, says="The Old Road")

    @few
    @given(asked=st.integers(0, 2), known=st.sets(st.integers(0, 2)))
    @example(asked=0, known=set())
    @example(asked=0, known={0})
    @example(asked=0, known={1, 2})
    def test_only_the_technique_asked_for_will_do(self, asked: int, known: set[int]) -> None:
        """``TechniqueKnownRequirement``: a specific technique."""
        gift = GiftFactory(name="River Tongue")
        words = [self.technique(f"Word {number}", gift) for number in range(3)]
        for at in known:
            CharacterTechniqueFactory(character=self.sheet, technique=words[at])
        TechniqueKnownRequirement.objects.create(
            class_level_unlock=self.unlock, required_technique=words[asked]
        )
        self.assert_gate(opens=asked in known, says=f"Need to know Word {asked}")


class TiesThatCount(_World):
    """``RelationshipRequirement``: her own open labelled sides, one per tie."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.friends = [CharacterSheetFactory().pk for _ in range(3)]
        cls.types = {name: RelationshipTypeFactory(name=name).pk for name in ("Trust", "Rivalry")}
        flush_cache()

    def _side(self, at: int, tier: int, labels: set[str], **fields: object) -> None:
        """Her side of one tie, ``tier`` high, with these labels standing on it."""
        side = CharacterRelationshipFactory(
            source=self.sheet,
            target=CharacterSheet.objects.get(pk=self.friends[at]),
            tier=tier,
            **{"is_active": True, **fields},
        )
        for name in labels:
            RelationshipLabelFactory(
                relationship=side, type=RelationshipType.objects.get(pk=self.types[name])
            )

    def _ask(self, *, tier: int, count: int = 1, named: str | None = None) -> None:
        RelationshipRequirement.objects.create(
            class_level_unlock=self.unlock,
            required_type_id=self.types[named] if named else None,
            minimum_tier=tier,
            minimum_count=count,
        )

    def test_a_tie_counts_from_the_tier_asked_for_up(self) -> None:
        """Every tier asked for from 1 to 3, against no tie at all and a side at 0 to 3."""
        for asks, tier in product((1, 2, 3), (None, 0, 1, 2, 3)):
            with self.subTest(asks=asks, tier=tier), transaction.atomic():
                self._ask(tier=asks, named="Trust")
                if tier is not None:
                    self._side(0, tier, {"Trust"})
                self.assert_gate(opens=tier is not None and tier >= asks, says="have 0")
                transaction.set_rollback(True)
            flush_cache()

    def test_a_named_type_counts_only_itself_and_a_blank_one_any_label(self) -> None:
        for named, labels, counts in (
            ("Trust", {"Trust"}, True),
            ("Trust", {"Rivalry"}, False),
            ("Trust", {"Trust", "Rivalry"}, True),
            (None, {"Rivalry"}, True),
            (None, set(), False),  # a tie with no label on it is no labelled tie
        ):
            with self.subTest(named=named, labels=sorted(labels)), transaction.atomic():
                self._ask(tier=1, named=named)
                self._side(0, 1, labels)
                self.assert_gate(opens=counts, says="have 0")
                transaction.set_rollback(True)
            flush_cache()

    @few
    @given(
        asks=st.integers(1, 3),
        sides=st.lists(st.sets(st.sampled_from(["Trust", "Rivalry"])), max_size=3),
    )
    @example(asks=2, sides=[{"Trust"}])
    @example(asks=2, sides=[{"Trust"}, {"Trust"}])
    @example(asks=1, sides=[{"Trust", "Rivalry"}])
    @example(asks=2, sides=[{"Trust", "Rivalry"}])
    def test_two_labels_on_one_tie_are_one_tie(self, asks: int, sides: list[set[str]]) -> None:
        """``minimum_count``: that many sides, not that many labels."""
        self._ask(tier=1, count=asks)
        for at, labels in enumerate(sides):
            self._side(at, 1, labels)
        counted = sum(1 for labels in sides if labels)
        self.assert_gate(opens=counted >= asks, says=f"have {counted}")

    def test_only_her_own_side_of_a_tie_still_standing_counts(self) -> None:
        """An ended label, a tie no longer active and the other person's side count for nothing."""
        self._ask(tier=1)
        self._side(0, 1, {"Trust"}, is_active=False)
        self._side(1, 1, set())
        RelationshipLabelFactory(
            relationship=self.sheet.relationships_as_source.get(target_id=self.friends[1]),
            type=RelationshipType.objects.get(pk=self.types["Trust"]),
            ended_at=timezone.now(),
        )
        theirs = CharacterRelationshipFactory(
            source=CharacterSheet.objects.get(pk=self.friends[2]),
            target=self.sheet,
            is_active=True,
            tier=1,
        )
        RelationshipLabelFactory(relationship=theirs)
        self.assert_gate(opens=False, says="have 0")
        self._side(2, 1, {"Trust"})
        self.assert_gate(opens=True)


class LegendWonNearTheStep(_World):
    """#3463: only a deed won near the step counts, and it counts by its station."""

    @few
    @given(
        asks=st.integers(1, 60),
        offset=st.integers(0, 5),
        deeds=st.lists(
            st.tuples(st.integers(1, 20), st.integers(0, 6), st.booleans()),  # value, station, kept
            max_size=3,
        ),
    )
    @example(asks=50, offset=1, deeds=[])
    @example(asks=50, offset=1, deeds=[(10, 3, True)])
    @example(asks=30, offset=1, deeds=[(10, 3, True)])  # the lowest station that counts, times 3
    @example(asks=31, offset=1, deeds=[(10, 3, True)])
    @example(asks=50, offset=1, deeds=[(5_000, 2, True)])  # one station too low
    @example(asks=50, offset=5, deeds=[(1_000_000, 0, True)])  # safe play, however large
    @example(asks=50, offset=1, deeds=[(5_000, 1, True)])
    @example(asks=50, offset=1, deeds=[(60, 5, True)])
    @example(asks=50, offset=1, deeds=[(5, 5, True)])  # 25 of the 50
    @example(asks=50, offset=1, deeds=[(100_000, 0, True)])
    @example(asks=5, offset=1, deeds=[(10, 3, False)])
    def test_deeds_near_the_step_count_by_their_station(
        self, asks: int, offset: int, deeds: list[tuple[int, int, bool]]
    ) -> None:
        LegendRequirement.objects.create(
            class_level_unlock=self.unlock, minimum_legend=asks, counts_from_level_offset=offset
        )
        total = 0
        for value, station, kept in deeds:
            LegendEntryFactory(
                persona=self.sheet.primary_persona,
                base_value=value,
                earned_at_level=station,
                is_active=kept,
            )
            if kept and station > 0 and GATE_LEVEL - station <= offset:
                total += value * station
        self.assert_gate(opens=total >= asks, says=f"Legend {total} won at station")
        if total < asks:
            _met, (line,) = check_requirements_for_unlock(self.wren, self.unlock)
            self.assertIn(f"{asks} required", line)


class CrossingsAndCycles(_World):
    @few
    @given(level=st.integers(1, 250), stage=st.sampled_from(list(PathStage)))
    @example(level=30, stage=PathStage.POTENTIAL)
    @example(level=30, stage=PathStage.PUISSANT)
    @example(level=40, stage=PathStage.POTENTIAL)
    @example(level=50, stage=PathStage.POTENTIAL)
    @example(level=60, stage=PathStage.PUISSANT)
    @example(level=70, stage=PathStage.PUISSANT)
    @example(level=110, stage=PathStage.TRUE)
    @example(level=160, stage=PathStage.GRAND)
    @example(level=210, stage=PathStage.TRANSCENDENT)
    def test_a_thread_crossing_stands_only_where_a_path_changes_stage(
        self, level: int, stage: PathStage
    ) -> None:
        """``ThreadCrossingThreshold``: 30, 60, 110, 160 and 210, each into its own stage."""
        crossings = {
            30: PathStage.POTENTIAL,
            60: PathStage.PUISSANT,
            110: PathStage.TRUE,
            160: PathStage.GRAND,
            210: PathStage.TRANSCENDENT,
        }
        row = ThreadCrossingThreshold(target_kind=TargetKind.TRAIT, level=level, stage=stage)
        if crossings.get(level) == stage:
            row.full_clean()
            unset = ThreadCrossingThreshold.objects.create(
                target_kind=TargetKind.TRAIT, level=level
            )
            self.assertEqual(unset.stage, stage)
            return
        with self.assertRaises(ValidationError) as refused:
            row.full_clean()
        why = "does not match" if level in crossings else "is not a crossing"
        self.assertIn(why, str(refused.exception))

    @few
    @given(
        asks=st.lists(
            st.tuples(st.integers(0, 3), st.integers(0, 3)), min_size=1, max_size=6, unique=True
        )
    )
    @example(asks=[(0, 0)])
    @example(asks=[(0, 1), (1, 0)])
    @example(asks=[(0, 1), (1, 2)])
    @example(asks=[(0, 1), (1, 2), (2, 0)])
    def test_no_technique_ever_needs_itself(self, asks: list[tuple[int, int]]) -> None:
        """``TechniqueKnownRequirement.clean``: no self reference, no cycle; a chain is fine."""
        gift = GiftFactory(name="River Tongue")
        words = [self.technique(f"Word {number}", gift) for number in range(4)]
        needs: dict[int, set[int]] = {at: set() for at in range(4)}

        def leads_to(start: int, goal: int) -> bool:
            return start == goal or any(leads_to(further, goal) for further in needs[start])

        for learned, needed in asks:
            row = TechniqueKnownRequirement(
                technique=words[learned], required_technique=words[needed]
            )
            if leads_to(needed, learned):
                why = "cannot require itself" if learned == needed else "prerequisite cycle"
                with self.assertRaisesRegex(ValidationError, why):
                    row.full_clean()
                if learned == needed:  # the database refuses it too
                    with (
                        self.assertRaisesRegex(IntegrityError, "no_self_prerequisite"),
                        transaction.atomic(),
                    ):
                        row.save()
                continue
            row.full_clean()
            row.save()
            needs[learned].add(needed)

    def test_a_row_with_no_technique_named_is_refused_for_that_alone(self) -> None:
        row = TechniqueKnownRequirement(technique=self.target("technique"))
        with self.assertRaises(ValidationError) as refused:
            row.full_clean()
        self.assertEqual(set(refused.exception.message_dict), {"required_technique"})
