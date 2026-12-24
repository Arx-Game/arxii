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
    """``AbstractUnlockRequirement``: exactly one target is set on each row."""

    @few
    @given(
        kind=st.sampled_from(["trait", "technique", "legend", "item"]),
        targets=st.sets(st.sampled_from(sorted(TARGETS)), max_size=3),
    )
    @example(kind="technique", targets=set())
    @example(kind="technique", targets={"technique"})
    @example(kind="item", targets=set())
    @example(kind="item", targets={"class_level_unlock"})
    @example(kind="item", targets={"thread_crossing_threshold"})
    @example(kind="item", targets={"class_level_unlock", "thread_crossing_threshold"})
    @example(kind="item", targets={"class_level_unlock", "technique"})
    @example(kind="item", targets={"path"})
    @example(kind="legend", targets={"class_level_unlock", "technique"})
    @example(kind="legend", targets={"technique"})
    @example(kind="legend", targets={"thread_perk"})
    @example(kind="trait", targets={"thread_crossing_threshold"})
    def test_a_row_is_kept_only_with_one_target_it_may_gate(
        self, kind: str, targets: set[str]
    ) -> None:
        aim = {name: self.target(name) for name in targets}
        make = {
            "trait": lambda: TraitRequirement.objects.create(
                trait=SkillTraitFactory(), minimum_value=10, **aim
            ),
            "technique": lambda: TechniqueKnownRequirement.objects.create(
                required_technique=TechniqueFactory(), **aim
            ),
            "legend": lambda: LegendRequirement.objects.create(minimum_legend=1, **aim),
            "item": lambda: ItemRequirement.objects.create(
                item_template=ItemTemplateFactory(), **aim
            ),
        }[kind]
        may_gate = NARROW_TARGETS if kind in {"legend", "item"} else set(TARGETS)
        if len(targets) == 1 and targets <= may_gate:
            self.assertIsNotNone(make().pk)
        else:
            with self.assertRaises(IntegrityError), transaction.atomic():
                make()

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
                    ItemRequirement.objects.create(class_level_unlock=self.unlock, **mode)
                    continue
                with self.assertRaises(IntegrityError), transaction.atomic():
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
    @example(target="class_level_unlock", rows=[])
    @example(target="path", rows=[])
    @example(target="technique", rows=[])
    @example(target="thread_crossing_threshold", rows=[])
    @example(target="path", rows=[(False, 5, 0)])
    @example(target="technique", rows=[(False, 5, 0)])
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

    def _kinds(self) -> dict[str, tuple[Callable[[dict], object], Callable[[], object]]]:
        """Each requirement kind: how staff ask for it, and how Wren comes to meet it."""
        skill = SkillTraitFactory(name="Oratory")
        achievement = AchievementFactory()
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
            ),
            "a character level": (
                lambda aim: LevelRequirement.objects.create(minimum_level=6, **aim),
                warrior_at_six,
            ),
            "a level in one class": (
                lambda aim: ClassLevelRequirement.objects.create(
                    character_class=warrior, minimum_level=6, **aim
                ),
                warrior_at_six,
            ),
            "levels in several classes": (several_classes, warrior_at_six),
            "a tier": (  # tier 1 is levels 1 to 5, tier 2 is 6 to 10
                lambda aim: TierRequirement.objects.create(minimum_tier=2, **aim),
                warrior_at_six,
            ),
            "an achievement": (
                lambda aim: AchievementRequirement.objects.create(achievement=achievement, **aim),
                lambda: CharacterAchievementFactory(
                    character_sheet=self.sheet, achievement=achievement
                ),
            ),
            "a tie": (
                lambda aim: RelationshipRequirement.objects.create(minimum_tier=2, **aim),
                tie,
            ),
            "legend": (
                lambda aim: LegendRequirement.objects.create(minimum_legend=12, **aim),
                lambda: LegendEntryFactory(
                    persona=self.sheet.primary_persona, base_value=4, earned_at_level=3
                ),
            ),
            "a trophy": (
                lambda aim: ItemRequirement.objects.create(item_template=template, **aim),
                lambda: ItemInstanceFactory(template=template, holder_character_sheet=self.sheet),
            ),
            "techniques of a major gift": (
                lambda aim: MajorGiftTechniqueRequirement.objects.create(
                    minimum_techniques=1, **aim
                ),
                lambda: (hold_gift(), know_word()),
            ),
            "a gift": (
                lambda aim: GiftHeldRequirement.objects.create(gift=gift, **aim),
                hold_gift,
            ),
            "a technique": (
                lambda aim: TechniqueKnownRequirement.objects.create(
                    required_technique=word, **aim
                ),
                know_word,
            ),
            "a codex entry": (
                lambda aim: CodexKnowledgeRequirement.objects.create(codex_entry=entry, **aim),
                lambda: CharacterCodexKnowledgeFactory(
                    roster_entry=self.sheet.roster_entry,
                    entry=entry,
                    status=CodexKnowledgeStatus.KNOWN,
                ),
            ),
        }

    def test_every_kind_of_requirement_closes_the_gate_until_it_is_met(self) -> None:
        """progression.md, "Discovery, not a hardcoded list": no kind is written and ignored."""
        kinds = self._kinds()
        self.assertEqual(len(kinds), len(concrete_requirement_types()))  # a new kind needs a line
        for name, (ask, meet) in kinds.items():
            with self.subTest(kind=name), transaction.atomic():
                ask({"class_level_unlock": self.unlock})
                met, failed = check_requirements_for_unlock(self.wren, self.unlock)
                self.assertEqual((met, len(failed)), (False, 1), failed)
                meet()
                self.assertEqual(check_requirements_for_unlock(self.wren, self.unlock), (True, []))
                transaction.set_rollback(True)
            flush_cache()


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

    @few
    @given(
        asks=st.integers(1, 4),
        gifts=st.lists(st.tuples(st.booleans(), st.integers(0, 5)), max_size=3),  # major, knows
    )
    @example(asks=3, gifts=[])
    @example(asks=3, gifts=[(True, 2)])
    @example(asks=3, gifts=[(True, 3)])
    @example(asks=3, gifts=[(False, 3)])
    @example(asks=3, gifts=[(True, 0), (False, 3)])
    @example(asks=3, gifts=[(True, 2), (True, 3)])
    @example(asks=3, gifts=[(True, 2), (True, 2)])  # four together is still two each
    @example(asks=3, gifts=[(True, 1), (True, 1)])
    def test_with_no_gift_named_one_held_major_gift_must_reach_the_count(
        self, asks: int, gifts: list[tuple[bool, int]]
    ) -> None:
        """A miss names the closest gift, the first by name when two tie."""
        MajorGiftTechniqueRequirement.objects.create(
            class_level_unlock=self.unlock, minimum_techniques=asks
        )
        # Given in reverse order of name, so the order rows were made in cannot pass for it.
        for at in reversed(range(len(gifts))):
            major, knows = gifts[at]
            gift = GiftFactory(
                name=f"Gift {'ABC'[at]}", kind=GiftKind.MAJOR if major else GiftKind.MINOR
            )
            CharacterGiftFactory(character=self.sheet, gift=gift)
            for number in range(knows):
                CharacterTechniqueFactory(
                    character=self.sheet, technique=self.technique(f"Word {at}.{number}", gift)
                )
        counts = {f"Gift {'ABC'[at]}": knows for at, (major, knows) in enumerate(gifts) if major}
        if not counts:
            self.assert_gate(opens=False, says="have no major gift")
            return
        most = max(counts.values())
        closest = min(name for name, knows in counts.items() if knows == most)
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
        for name, knows in (("Named", of_named), ("Other", elsewhere)):
            gift = GiftFactory(name=name, kind=GiftKind.MAJOR)
            CharacterGiftFactory(character=self.sheet, gift=gift)
            for number in range(knows):
                CharacterTechniqueFactory(
                    character=self.sheet, technique=self.technique(f"{name} {number}", gift)
                )
        row = MajorGiftTechniqueRequirement.objects.create(
            class_level_unlock=self.unlock,
            minimum_techniques=asks,
            gift=Gift.objects.get(name="Named"),
        )
        self.assert_gate(
            opens=of_named >= asks, says=f"Need {asks} techniques of Named, have {of_named}"
        )
        row.full_clean()
        row.gift = GiftFactory(name="Prose")  # a minor gift
        with self.assertRaises(ValidationError):
            row.full_clean()

    @few
    @given(asks=st.integers(1, 4), of_parent=st.integers(0, 3), of_child=st.integers(0, 3))
    @example(asks=3, of_parent=3, of_child=0)
    @example(asks=3, of_parent=1, of_child=1)
    def test_a_named_gift_reached_by_a_held_descendant_counts_the_whole_line(
        self, asks: int, of_parent: int, of_child: int
    ) -> None:
        umbrella = GiftFactory(name="Umbrella", kind=GiftKind.MAJOR)
        child = GiftFactory(name="Child", kind=GiftKind.MAJOR, parent=umbrella)
        CharacterGiftFactory(character=self.sheet, gift=child)
        for gift, knows in ((umbrella, of_parent), (child, of_child)):
            for number in range(knows):
                CharacterTechniqueFactory(
                    character=self.sheet, technique=self.technique(f"{gift.name} {number}", gift)
                )
        MajorGiftTechniqueRequirement.objects.create(
            class_level_unlock=self.unlock, minimum_techniques=asks, gift=umbrella
        )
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

    @few
    @given(
        asked_type=st.none() | st.just("Trust"),
        asks_tier=st.integers(1, 3),
        asks_count=st.integers(1, 3),
        sides=st.lists(
            # tier, tie active, the labels on it, the labels that have ended
            st.tuples(
                st.integers(0, 3),
                st.booleans(),
                st.sets(st.sampled_from(["Trust", "Rivalry"])),
                st.sets(st.sampled_from(["Trust", "Rivalry"])),
            ),
            max_size=3,
        ),
    )
    @example(asked_type="Trust", asks_tier=1, asks_count=1, sides=[])
    @example(asked_type="Trust", asks_tier=2, asks_count=1, sides=[(1, True, {"Trust"}, set())])
    @example(asked_type="Trust", asks_tier=2, asks_count=1, sides=[(2, True, {"Trust"}, set())])
    @example(asked_type="Trust", asks_tier=2, asks_count=1, sides=[(3, True, {"Trust"}, set())])
    @example(asked_type="Trust", asks_tier=1, asks_count=1, sides=[(1, True, {"Rivalry"}, set())])
    @example(asked_type=None, asks_tier=1, asks_count=1, sides=[(1, True, {"Rivalry"}, set())])
    @example(asked_type=None, asks_tier=1, asks_count=2, sides=[(1, True, {"Trust"}, set())])
    @example(asked_type=None, asks_tier=1, asks_count=2, sides=[(1, True, {"Trust"}, set())] * 2)
    # Two labels on one tie are one side.
    @example(
        asked_type=None, asks_tier=1, asks_count=2, sides=[(1, True, {"Trust", "Rivalry"}, set())]
    )
    @example(asked_type=None, asks_tier=1, asks_count=1, sides=[(1, False, {"Trust"}, set())])
    @example(asked_type=None, asks_tier=1, asks_count=1, sides=[(1, True, {"Trust"}, {"Trust"})])
    def test_enough_of_her_own_ties_stand_at_the_tier(
        self,
        asked_type: str | None,
        asks_tier: int,
        asks_count: int,
        sides: list[tuple[int, bool, set[str], set[str]]],
    ) -> None:
        RelationshipRequirement.objects.create(
            class_level_unlock=self.unlock,
            required_type_id=self.types[asked_type] if asked_type else None,
            minimum_tier=asks_tier,
            minimum_count=asks_count,
        )
        counted = 0
        for friend, (tier, active, labels, ended) in zip(self.friends, sides, strict=False):
            side = CharacterRelationshipFactory(
                source=self.sheet,
                target=CharacterSheet.objects.get(pk=friend),
                is_active=active,
                tier=tier,
            )
            for name in labels:
                RelationshipLabelFactory(
                    relationship=side,
                    type=RelationshipType.objects.get(pk=self.types[name]),
                    ended_at=timezone.now() if name in ended else None,
                )
            standing = labels - ended
            counted += bool(
                active
                and tier >= asks_tier
                and (asked_type in standing if asked_type else standing)
            )
        self.assert_gate(opens=counted >= asks_count, says=f"have {counted}")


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
                with self.assertRaises(ValidationError):
                    row.full_clean()
                if learned == needed:  # the database refuses it too
                    with self.assertRaises(IntegrityError), transaction.atomic():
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
