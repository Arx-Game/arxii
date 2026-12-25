"""Fuzz: how hard it is to sway somebody (#4145, #5381, #5405).

The rules, from ADR-4145-B, the card table on #5381 and ``world/checks/social_target.py``:

- the difficulty is the caller's base, what the target resists with, and any mindless resistance;
- each strength step of a drive the approach touches makes it one tier easier;
- the target's own cards move it by whole tiers: Painfully Naive "one tier easier", Cynical "one
  tier harder", Oblivious "one tier harder" only against an action that relies on subtlety, and
  Trusting "two tiers easier when they come from someone the character has a relationship thread
  with". A thread the other side wove, or one she has let go, is not such a thread;
- the roller's sway for the approach counts once, and once more per strength step of each drive;
- a grade can be below 0, and a caller that wants a floor holds it at 0.
"""

from __future__ import annotations

from django.utils import timezone
from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from evennia_extensions.factories import CharacterFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.character_sheets.models import CharacterSheet
from world.checks.factories import create_resistance_check_types
from world.checks.models import CheckType
from world.checks.social_target import DriveHit, SocialDifficulty, social_target_difficulty
from world.magic.constants import TargetKind
from world.magic.factories import ThreadFactory
from world.mechanics.constants import (
    SOCIAL_DEFENSE_CATEGORY_NAME,
    SOCIAL_DEFENSE_SUBTLE_TIER_TARGET_NAME,
    SOCIAL_DEFENSE_TIER_TARGET_NAME,
    SOCIAL_DEFENSE_TRUSTED_TIER_TARGET_NAME,
)
from world.mechanics.test_helpers import grant_lever, lever_target
from world.relationships.factories import (
    CharacterRelationshipFactory,
    RelationshipCapstoneFactory,
)
from world.traits.factories import ensure_level_ladder

#: One tier of difficulty, in points (docs/systems/quirks.md: "one band (15 points)").
TIER = 15

#: The thread between the two of them, if any, and which of them make the target trust the actor.
NO_THREAD, HERS, HER_CAPSTONE = "none", "one she wove toward the actor", "a capstone of hers"
LET_GO, THE_ACTORS, TO_ANOTHER = "one she let go", "one the actor wove", "one toward somebody else"
THREADS = (NO_THREAD, HERS, HER_CAPSTONE, LET_GO, THE_ACTORS, TO_ANOTHER)
TRUSTS = (HERS, HER_CAPSTONE)

card_tiers = st.lists(st.integers(min_value=-3, max_value=3), max_size=2)


def _weave(
    owner: CharacterSheet, toward: CharacterSheet, *, capstone: bool = False, retired: bool = False
) -> None:
    tie = CharacterRelationshipFactory(source=owner, target=toward)
    anchor = (
        {
            "target_kind": TargetKind.RELATIONSHIP_CAPSTONE,
            "target_capstone": RelationshipCapstoneFactory(relationship=tie),
        }
        if capstone
        else {"target_kind": TargetKind.RELATIONSHIP_TRACK, "target_relationship": tie}
    )
    ThreadFactory(
        owner=owner, target_trait=None, retired_at=timezone.now() if retired else None, **anchor
    )


class SwayingSomebody(HypothesisTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        ensure_level_ladder()
        create_resistance_check_types()

    @staticmethod
    def _cards(target: CharacterSheet, name: str, tiers: list[int]) -> None:
        for value in tiers:
            grant_lever(target, SOCIAL_DEFENSE_CATEGORY_NAME, name, value)

    @staticmethod
    def _threaded(target: CharacterSheet, thread: str) -> CharacterSheet:
        """Somebody about to approach ``target``, with ``thread`` between the two of them."""
        actor = CharacterSheetFactory()
        if thread == THE_ACTORS:
            _weave(actor, target)
        elif thread == TO_ANOTHER:
            _weave(target, CharacterSheetFactory())
        elif thread != NO_THREAD:
            _weave(target, actor, capstone=thread == HER_CAPSTONE, retired=thread == LET_GO)
        return actor

    @staticmethod
    def _grade(
        actor: CharacterSheet, target: CharacterSheet, *, subtle: bool = False, base: int = 60
    ) -> SocialDifficulty:
        return social_target_difficulty(
            actor_sheet=actor,
            target_character=target.character,
            check_type=None,
            base_difficulty=base,
            resist_increment=0,
            subtle=subtle,
        )

    @settings(max_examples=30)
    @given(cards=card_tiers, subtle=st.booleans(), base=st.integers(min_value=0, max_value=120))
    @example(cards=[], subtle=False, base=60)
    @example(cards=[], subtle=True, base=60)
    @example(cards=[-1], subtle=False, base=60)  # Painfully Naive: 45
    @example(cards=[1], subtle=False, base=60)  # Cynical: 75
    @example(cards=[-1, 1], subtle=False, base=60)
    @example(cards=[-10], subtle=False, base=60)  # -90, held at 0 by a caller that floors it
    def test_a_card_against_every_approach_moves_it_by_whole_tiers(
        self, cards: list[int], subtle: bool, base: int
    ) -> None:
        target = CharacterSheetFactory()
        self._cards(target, SOCIAL_DEFENSE_TIER_TARGET_NAME, cards)

        graded = self._grade(CharacterSheetFactory(), target, subtle=subtle, base=base)

        difficulty = base + TIER * sum(cards)
        self.assertEqual(graded.difficulty, difficulty)
        self.assertEqual(graded.floored().difficulty, max(0, difficulty))

    @settings(max_examples=25)
    @given(cards=card_tiers)
    @example(cards=[1])  # Oblivious: 75 for a whisper, 60 for anything else
    def test_a_card_against_subtlety_counts_only_against_a_subtle_approach(
        self, cards: list[int]
    ) -> None:
        actor, target = CharacterSheetFactory(), CharacterSheetFactory()
        self._cards(target, SOCIAL_DEFENSE_SUBTLE_TIER_TARGET_NAME, cards)

        self.assertEqual(self._grade(actor, target).difficulty, 60)
        self.assertEqual(self._grade(actor, target, subtle=True).difficulty, 60 + TIER * sum(cards))

    def test_a_trusting_card_counts_only_for_somebody_she_holds_a_live_thread_toward(self) -> None:
        """Trusting: "two tiers easier", so 60 becomes 30."""
        for thread in THREADS:
            target = CharacterSheetFactory()
            self._cards(target, SOCIAL_DEFENSE_TRUSTED_TIER_TARGET_NAME, [-2])
            actor = self._threaded(target, thread)
            with self.subTest(thread=thread):
                self.assertEqual(
                    self._grade(actor, target).difficulty, 30 if thread in TRUSTS else 60
                )
                self.assertEqual(self._grade(CharacterSheetFactory(), target).difficulty, 60)

    @settings(max_examples=30)
    @given(
        any_action=card_tiers,
        subtle_action=card_tiers,
        trusted=card_tiers,
        thread=st.sampled_from(THREADS),
    )
    @example([1], [1], [-2], HERS)  # 60 for a whisper, 45 for anything else
    @example([0], [0], [0], HERS)
    def test_the_three_kinds_of_card_add(
        self, any_action: list[int], subtle_action: list[int], trusted: list[int], thread: str
    ) -> None:
        target = CharacterSheetFactory()
        self._cards(target, SOCIAL_DEFENSE_TIER_TARGET_NAME, any_action)
        self._cards(target, SOCIAL_DEFENSE_SUBTLE_TIER_TARGET_NAME, subtle_action)
        self._cards(target, SOCIAL_DEFENSE_TRUSTED_TIER_TARGET_NAME, trusted)
        actor = self._threaded(target, thread)

        always = sum(any_action) + (sum(trusted) if thread in TRUSTS else 0)
        self.assertEqual(self._grade(actor, target).difficulty, 60 + TIER * always)
        self.assertEqual(
            self._grade(actor, target, subtle=True).difficulty,
            60 + TIER * (always + sum(subtle_action)),
        )

    @settings(max_examples=30)
    @given(
        base=st.integers(min_value=0, max_value=120),
        level=st.integers(min_value=1, max_value=30),
        drives=st.lists(st.integers(min_value=1, max_value=3), max_size=3),
        mindless=st.integers(min_value=0, max_value=40),
        harder_by=st.integers(min_value=0, max_value=3),
        sway=st.integers(min_value=-5, max_value=12),
    )
    @example(base=0, level=1, drives=[3], mindless=30, harder_by=0, sway=0)
    @example(base=60, level=1, drives=[2], mindless=0, harder_by=0, sway=4)
    @example(base=60, level=1, drives=[], mindless=0, harder_by=0, sway=4)
    @example(base=60, level=10, drives=[], mindless=0, harder_by=1, sway=4)
    def test_what_makes_it_harder_easier_and_better_rolled(  # noqa: PLR0913 - one per drawn fact
        self,
        base: int,
        level: int,
        drives: list[int],
        mindless: int,
        harder_by: int,
        sway: int,
    ) -> None:
        actor, target = CharacterSheetFactory(), CharacterSheetFactory()
        approach = lever_target("<sway>", "<approach>")
        if sway:
            grant_lever(actor, "<sway>", "<approach>", sway)

        def graded(**who: object) -> SocialDifficulty:
            return social_target_difficulty(
                check_type=CheckType.objects.get(name="Composure"),
                base_difficulty=base,
                target_level=level,
                drive_hits=[DriveHit(label=f"<drive {n}>", strength=n) for n in drives],
                sway_target=approach,
                mindless_resistance=mindless,
                extra_bands=harder_by,
                **who,
            )

        result = graded(actor_sheet=actor, target_character=target.character)

        eased = sum(drives)
        plain = base + mindless + (harder_by - eased) * TIER
        # The target is an NPC, so it resists as its level: 18 points, 8 more a level and 24 for
        # each tier reached at levels 6, 11, 16, 21 and 26.
        tiers = 24 * sum(level >= start for start in (6, 11, 16, 21, 26))
        self.assertEqual(result.difficulty, plain + 18 + 8 * (level - 1) + tiers)
        self.assertEqual(result.eased_bands, eased)
        self.assertEqual(sum(row.value for row in result.contributions), sway * (1 + eased))
        # Somebody with no sheet has no cards and resists all the same; nobody at all does not.
        self.assertEqual(
            graded(actor_sheet=actor, target_character=CharacterFactory()).difficulty,
            result.difficulty,
        )
        nobody = graded(actor_sheet=actor, target_character=None)
        self.assertEqual(nobody.difficulty, plain)
        self.assertEqual(sum(row.value for row in nobody.contributions), sway * (1 + eased))
        preview = graded(actor_sheet=None, target_character=None)
        self.assertEqual((preview.difficulty, preview.contributions), (plain, []))
        self.assertEqual(preview.floored().difficulty, max(0, plain))
