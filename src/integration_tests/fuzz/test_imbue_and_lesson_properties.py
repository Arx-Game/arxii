"""Fuzz: the rules of imbuing and lessons rolling a check, as properties (#4456).

Each class holds one rule, quoted in the maintainer's words from the issue. Every example
builds its characters fresh with factories and calls our own services
(``spend_resonance_for_imbuing``, ``accept_thread_weaving_unlock``, ``spend_xp_on_gift_unlock``);
the shared catalog lives once in ``setUpTestData`` (a Hypothesis test's own ``setUp`` runs
outside any transaction, so it would leak rows between examples).

The dice are pinned the way the affinity skill properties pin them: ``force_every_check_outcome``
names the tier every roll lands on, so no property patches one of our own functions. The staff
tables (``ResonanceCheckAward``, ``LessonOutcomeAward``, ``MagicActivitySkill``) are rewritten in
place at the top of an example and never deleted and recreated, because the idmapper would hand
back the old row.
"""

from __future__ import annotations

from decimal import Decimal
from fractions import Fraction

from evennia.utils.idmapper.models import flush_cache
from hypothesis import given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from evennia_extensions.factories import AccountFactory
from world.action_points.factories import ActionPointPoolFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.factories import CheckTypeFactory, CheckTypeTraitFactory
from world.checks.models import CheckTypeTrait
from world.checks.test_helpers import force_every_check_outcome
from world.classes.factories import PathFactory
from world.magic.constants import MagicActivity
from world.magic.factories import (
    CharacterResonanceFactory,
    GiftUnlockFactory,
    LessonOutcomeAwardFactory,
    MagicActivitySkillFactory,
    ResonanceCheckAwardFactory,
    ResonanceFactory,
    ThreadFactory,
    ThreadWeavingTeachingOfferFactory,
    ThreadWeavingUnlockFactory,
    ensure_conversion_pairs,
)
from world.magic.models import (
    Affinity,
    CharacterGiftUnlock,
    LessonOutcomeAward,
    MagicActivitySkill,
    ResonanceCheckAward,
    ThreadResonance,
)
from world.magic.services import accept_thread_weaving_unlock
from world.magic.services.gain import get_resonance_gain_config
from world.magic.services.gift_acquisition import spend_xp_on_gift_unlock
from world.magic.services.resonance import spend_resonance_for_imbuing
from world.magic.services.technique_training import TECHNIQUE_TRAINING_CHECK_TYPE_NAME
from world.progression.factories import CharacterPathHistoryFactory
from world.progression.models import ExperiencePointsData
from world.progression.models.rewards import DevelopmentTransaction
from world.progression.services.dev_cost import dp_cost_for_step
from world.roster.factories import RosterTenureFactory, grant_test_tenure
from world.skills.factories import MagicSkillFactory
from world.traits.constants import CANONICAL_OUTCOME_LEVELS
from world.traits.factories import CheckOutcomeFactory
from world.traits.services import ensure_canonical_check_outcome

UNROWED = "Unlisted result"
ALL_TIERS = (*sorted(CANONICAL_OUTCOME_LEVELS), UNROWED)
START_LEVEL = 20
# An award table where each canonical tier is worth a different number, so a result says which
# tier its roll landed on. The unlisted tier has no row.
RANKED = {name: 7 * rank for rank, name in enumerate(sorted(CANONICAL_OUTCOME_LEVELS), start=1)}


class _World:
    """The shared catalog: affinity skills, the check types, one award row for every tier."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.celestial, cls.primal, cls.abyssal = ensure_conversion_pairs()
        villainy = MagicSkillFactory(name="Villainy")
        cls.abyssal.skill = villainy
        cls.abyssal.save()
        Affinity.objects.clear_cache()
        cls.resonance = ResonanceFactory(name="Cruelty", affinity=cls.abyssal)
        cls.outcomes = {name: ensure_canonical_check_outcome(name) for name in RANKED}
        cls.outcomes[UNROWED] = CheckOutcomeFactory(name=UNROWED, success_level=0)
        cls.bonus_check = CheckTypeFactory(name="Resonance bonus")
        cls.training_check = CheckTypeFactory(name=TECHNIQUE_TRAINING_CHECK_TYPE_NAME)
        for name in RANKED:
            ResonanceCheckAwardFactory(outcome_tier=cls.outcomes[name], gain_bonus_percent=0)
            LessonOutcomeAwardFactory(outcome_tier=cls.outcomes[name], bonus_development_points=0)
        cls.weaving_skills = [MagicSkillFactory(name=f"Weave {n}") for n in "ABC"]
        # The check type itself weights the first weaving skill (rewritten in place per example).
        cls.own_weight_row = CheckTypeTraitFactory(
            check_type=cls.training_check, trait=cls.weaving_skills[0], weight=Decimal(0)
        )
        cls.weaving_rows = [
            MagicActivitySkillFactory(
                activity=MagicActivity.THREAD_WEAVING, skill=skill, weight=Decimal(0)
            )
            for skill in cls.weaving_skills
        ]
        flush_cache()

    # -- one example's staff tables, rewritten in place -------------------------------------

    def set_gain_percents(self, percent: dict[str, int] | int, *, bonus_on: bool = True) -> None:
        cfg = get_resonance_gain_config()
        cfg.bonus_check_type = self.bonus_check if bonus_on else None
        cfg.save()
        for name in RANKED:
            row = ResonanceCheckAward.objects.get(outcome_tier=self.outcomes[name])
            row.gain_bonus_percent = percent[name] if isinstance(percent, dict) else percent
            row.save()

    def set_lesson_points(self, points: dict[str, int]) -> None:
        for name in RANKED:
            row = LessonOutcomeAward.objects.get(outcome_tier=self.outcomes[name])
            row.bonus_development_points = points[name]
            row.save()

    def set_weaving_weights(self, weights: list[int]) -> None:
        """Weight 0 is an unmapped skill: it adds no term and takes no points."""
        for row, weight in zip(self.weaving_rows, weights, strict=True):
            fresh = MagicActivitySkill.objects.get(pk=row.pk)
            fresh.weight = Decimal(weight) / 4
            fresh.save()

    # -- a learner with XP ------------------------------------------------------------------

    def learner(self):
        sheet = CharacterSheetFactory()
        account = AccountFactory()
        grant_test_tenure(sheet, account)
        ExperiencePointsData.objects.update_or_create(
            account=account, defaults={"total_earned": 5000, "total_spent": 0}
        )
        return sheet, account

    @staticmethod
    def spent(account) -> int:
        return ExperiencePointsData.objects.get(account=account).total_spent

    def teacher(self):
        tenure = RosterTenureFactory()
        ActionPointPoolFactory(
            character=tenure.roster_entry.character_sheet, current=0, maximum=200, banked=5
        )
        return tenure


class ImbuingOnlyAddsOnTopOfOneForOne(_World, HypothesisTestCase):
    """ "only more. it can never take away development points." (#4456, rule 1)"""

    @settings(max_examples=40, deadline=None)
    @given(
        amount=st.integers(1, 40),
        percent=st.integers(0, 300),
        tier=st.sampled_from(ALL_TIERS),
    )
    def test_the_thread_gains_the_amount_plus_the_share_and_never_less(
        self, amount: int, percent: int, tier: str
    ) -> None:
        # Every canonical tier pays ``percent``; the unlisted tier has no row and pays 0.
        self.set_gain_percents(percent)
        sheet = CharacterSheetFactory()
        ActionPointPoolFactory(character=sheet, current=500, maximum=500)
        CharacterResonanceFactory(character_sheet=sheet, resonance=self.resonance, balance=amount)
        thread = ThreadFactory(
            owner=sheet, resonance=self.resonance, level=START_LEVEL, _trait_value=200,
            _class_level=3,
        )  # fmt: skip

        with force_every_check_outcome(self.outcomes[tier]):
            result = spend_resonance_for_imbuing(sheet, thread, self.resonance, amount)

        # The rule in numbers: never fewer than the amount, and at most the amount plus the
        # table's percent of it, with any part of a point dropped. The exact figure is in the
        # journey (10 at 50 percent gains 15).
        paid = percent if tier != UNROWED else 0
        most = Fraction(amount * (100 + paid), 100)
        climbed = sum(dp_cost_for_step(level) for level in range(START_LEVEL, thread.level))
        gained = climbed + thread.developed_points
        self.assertGreaterEqual(result.developed_points_added, amount)
        self.assertLessEqual(result.developed_points_added, most)
        self.assertGreater(result.developed_points_added, most - 1)
        self.assertEqual(gained, result.developed_points_added)
        # The line promises a gain only when a whole point came of it.
        self.assertEqual(bool(result.bonus_line), result.bonus_developed_points > 0)
        # The bonus grows the thread and never the resonance row, which holds what was poured.
        row = ThreadResonance.objects.get(thread=thread, resonance=self.resonance)
        self.assertEqual(row.amount, amount)


class XPIsTheUnlockPriceWhateverTheRollLandsOn(_World, HypothesisTestCase):
    """ "xp price is an unlock and should be charged when something is unlocked" (#4456, rule 3)

    Both lessons are mapped to a skill here, so the roll happens on both branches."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        MagicActivitySkillFactory(
            activity=MagicActivity.GIFT_LEARNING,
            skill=MagicSkillFactory(name="Gift lore"),
            weight=Decimal(1),
        )
        flush_cache()

    @settings(max_examples=40, deadline=None)
    @given(
        tier=st.sampled_from(ALL_TIERS),
        in_path=st.booleans(),
        cost=st.integers(1, 200),
        taught=st.booleans(),
        weaving=st.booleans(),
    )
    def test_the_xp_debited_is_the_computed_price(
        self, tier: str, in_path: bool, cost: int, taught: bool, weaving: bool
    ) -> None:
        self.set_lesson_points(dict(RANKED))
        self.set_weaving_weights([4, 0, 0])
        learner, account = self.learner()
        mine, other = PathFactory(), PathFactory()
        CharacterPathHistoryFactory(character=learner, path=mine if in_path else other)
        teacher = self.teacher()
        before = self.spent(account)

        with force_every_check_outcome(self.outcomes[tier]):
            if weaving:
                unlock = ThreadWeavingUnlockFactory(
                    xp_cost=cost, out_of_path_multiplier=Decimal("2.0")
                )
                unlock.paths.add(mine)
                offer = ThreadWeavingTeachingOfferFactory(
                    teacher=teacher, unlock=unlock, banked_ap=5
                )
                receipt = accept_thread_weaving_unlock(learner, offer).receipt
            else:
                gift_unlock = GiftUnlockFactory(xp_cost=cost, out_of_path_multiplier=Decimal("2.0"))
                gift_unlock.paths.add(mine)
                receipt = spend_xp_on_gift_unlock(
                    learner, gift_unlock, teacher=teacher if taught else None
                ).receipt

        # The price is the unlock's cost, doubled outside the learner's Path (multiplier 2.0).
        price = cost if in_path else cost * 2
        self.assertEqual(self.spent(account) - before, price)
        self.assertEqual(receipt.xp_spent, price)


class TheTiersPointsAreSharedAcrossMappedSkills(_World, HypothesisTestCase):
    """ "how much development points are awarded on top of/after the unlock" (#4456, rule 4)"""

    @settings(max_examples=40, deadline=None)
    @given(
        tier=st.sampled_from(ALL_TIERS),
        weights=st.lists(st.integers(0, 8), min_size=3, max_size=3),
    )
    def test_the_points_across_skills_sum_to_the_tiers_value(
        self, tier: str, weights: list[int]
    ) -> None:
        self.set_lesson_points(dict(RANKED))
        self.set_weaving_weights(weights)
        learner, _account = self.learner()
        unlock = ThreadWeavingUnlockFactory(xp_cost=10)
        offer = ThreadWeavingTeachingOfferFactory(
            teacher=self.teacher(), unlock=unlock, banked_ap=5
        )

        with force_every_check_outcome(self.outcomes[tier]):
            lesson = accept_thread_weaving_unlock(learner, offer)

        mapped = [
            skill for skill, weight in zip(self.weaving_skills, weights, strict=True) if weight
        ]
        tier_points = RANKED.get(tier, 0)
        awarded = {
            tx.trait_id: tx.amount
            for tx in DevelopmentTransaction.objects.filter(character_sheet=learner)
        }
        # A tier with no row awards none; with no skill of weight there is nobody to take them.
        expected = tier_points if mapped else 0
        self.assertEqual(sum(awarded.values()), expected)
        self.assertEqual(lesson.bonus.total_points, expected)
        # Only a skill with weight takes points, and none takes a negative share.
        unmapped = {s.pk for s in self.weaving_skills} - {s.pk for s in mapped}
        self.assertFalse(unmapped & set(awarded))
        self.assertTrue(all(points > 0 for points in awarded.values()))


class ALessonWithNoSkillMappedNeverRollsOrRefuses(_World, HypothesisTestCase):
    """Nothing is mapped to Gift learning, so a Gift lesson is bought as it always was (#4456)."""

    @settings(max_examples=25, deadline=None)
    @given(tier=st.sampled_from(ALL_TIERS), taught=st.booleans(), cost=st.integers(1, 100))
    def test_it_awards_nothing_and_rolls_nothing(self, tier: str, taught: bool, cost: int) -> None:
        self.set_lesson_points(dict(RANKED))
        learner, account = self.learner()
        unlock = GiftUnlockFactory(xp_cost=cost)
        before = self.spent(account)

        with force_every_check_outcome(self.outcomes[tier]) as capture:
            lesson = spend_xp_on_gift_unlock(
                learner, unlock, teacher=self.teacher() if taught else None
            )

        self.assertEqual(self.spent(account) - before, cost)
        self.assertEqual(lesson.bonus.total_points, 0)
        self.assertFalse(DevelopmentTransaction.objects.filter(character_sheet=learner).exists())
        self.assertFalse([call for call in capture.calls if call.check_type == self.training_check])
        self.assertTrue(
            CharacterGiftUnlock.objects.filter(character=learner, unlock=unlock).exists()
        )


class ALessonRollNeverAddsOneSkillTwice(_World, HypothesisTestCase):
    """ "one roll never adds a skill twice" (the coordinator's ruling on #4456, magic CLAUDE.md)"""

    @settings(max_examples=40, deadline=None)
    @given(own=st.integers(0, 8), mapped=st.integers(1, 8))
    def test_a_skill_the_check_type_weights_counts_once_at_the_larger_weight(
        self, own: int, mapped: int
    ) -> None:
        row = CheckTypeTrait.objects.get(pk=self.own_weight_row.pk)
        row.weight = Decimal(own) / 4
        row.save()
        self.set_lesson_points(dict(RANKED))
        self.set_weaving_weights([mapped, 0, 0])
        learner, _account = self.learner()
        offer = ThreadWeavingTeachingOfferFactory(
            teacher=self.teacher(), unlock=ThreadWeavingUnlockFactory(xp_cost=10), banked_ap=5
        )

        with force_every_check_outcome(self.outcomes["Success"]) as capture:
            lesson = accept_thread_weaving_unlock(learner, offer)

        (call,) = [c for c in capture.calls if c.check_type == self.training_check]
        skill = self.weaving_skills[0]
        added = sum((t.weight for t in call.extra_traits if t.trait.pk == skill.pk), Decimal(0))
        # The roll weighs the skill once: the check type's own weight plus what is added on
        # top is the larger of the two, and nothing is added when the check type's is larger.
        self.assertEqual(Decimal(own) / 4 + added, max(Decimal(own), Decimal(mapped)) / 4)
        self.assertGreaterEqual(added, 0)
        # The points still go to the mapped skill, so a lesson pays it the whole tier's value.
        self.assertEqual(lesson.bonus.total_points, RANKED["Success"])
