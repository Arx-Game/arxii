"""Journey: a thread perk a player buys changes her roll, and refunding it takes the change away
(#4458).

Hobb fights a bandit archer with a thrown dagger, the same field as the attack roll journeys
(``test_attack_roll_perk_journeys``). He holds a thread, "Strand", at level 30. The perk
"<perk roll>" costs 4 of the 12 points a thread of that level earns, and a check-bonus row of
10 tenths for "Attack rolls" is authored on it with no vow role. A perk is sized as a share of
one level's width on the check ladder: the example ladder is 8 points wide at every level, so
10 tenths is 1.0 x 8 = +8 points on his hit roll, and the row's announce line is told to him.

He plays the same thrown Strike three times, every roll forced to Success: before he buys the
perk, after he buys it through ``buy_thread_perk``, and after he refunds it through
``refund_thread_perk``. A refund is refused while he is in a fight or in a room where a scene
runs, so he steps out of the fight and the room to refund and comes back for the round. The
refund is free here
(``refund_ap_cost`` 0), so no action point pool is needed. These journeys run on the Postgres
tier, so CI runs them.
"""

from __future__ import annotations

from integration_tests.test_attack_roll_perk_journeys import PAYOFF, _AttackRollPerkField
from world.checks.constants import ModifierLane
from world.checks.modifier_models import ModifierLevelBaseline
from world.combat.constants import ParticipantStatus
from world.combat.models import CombatParticipant
from world.combat.test_helpers import seed_damage_levels
from world.covenants.factories import VowSituationalPerkFactory
from world.covenants.perks.constants import PerkBeneficiary, PerkEffectKind, PerkRollKind
from world.magic.factories import ThreadFactory, ThreadPerkFactory
from world.magic.models.perks import ThreadPerkConfig, ThreadPerkHolding

PERK_ANSWERS = "perk answers the attack!"


class AThreadPerkBoughtAndRefundedChangesTheRoll(_AttackRollPerkField):
    """Hobb's thrown Strike hit roll gains the perk's 8 while he holds the perk and only then."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_damage_levels()

    def setUp(self) -> None:
        super().setUp()
        for level, baseline in ((10, 6), (30, 12)):
            ModifierLevelBaseline.objects.update_or_create(
                lane=ModifierLane.THREAD_PERK_POINTS, level=level, defaults={"baseline": baseline}
            )
        ThreadPerkConfig.objects.update_or_create(pk=1, defaults={"refund_ap_cost": 0})
        self.strand = ThreadFactory(owner=self.sheet, level=30, name="Strand")
        self.thread_perk = ThreadPerkFactory(name="<perk roll>", value=4, min_thread_level=10)
        VowSituationalPerkFactory(
            covenant_role=None,
            focus_pick=self.thread_perk,
            beneficiary=PerkBeneficiary.SELF,
            effect_kind=PerkEffectKind.CHECK_BONUS,
            roll_kind=PerkRollKind.ATTACK,
            magnitude_tenths=10,
            announce_template="{holder}'s perk answers the attack!",
        )
        self.hobb.threads.invalidate()

    def hit_roll(self) -> int:
        """The points of Hobb's thrown hit roll in one round of the same Strike."""
        rolled = self.play_round(self.throw)
        return next(points for name, points in rolled if name == self.thrown_check.name)

    def told_count(self) -> int:
        return self.said(self.hobb).count(PERK_ANSWERS)

    def refund(self):
        """Hobb steps out of the fight and its room, refunds the perk the way a player
        does, and comes back."""
        fighter = CombatParticipant.objects.get(
            encounter=self.encounter, character_sheet=self.sheet
        )
        fighter.status = ParticipantStatus.REMOVED
        fighter.save()
        field = self.hobb.location
        self.hobb.location = self.make_room("The Lane")
        refunded = self.web(
            self.hobb,
            "refund_thread_perk",
            holding_id=ThreadPerkHolding.objects.get(thread=self.strand, perk=self.thread_perk).pk,
        ).detail
        self.hobb.location = field
        fighter.status = ParticipantStatus.ACTIVE
        fighter.save()
        return refunded

    def test_the_hit_roll_gains_the_perks_bonus_while_held_and_not_after_a_refund(self) -> None:
        without = self.hit_roll()
        self.assertEqual(self.told_count(), 0)

        bought = self.web(
            self.hobb, "buy_thread_perk", thread_id=self.strand.pk, perk_id=self.thread_perk.pk
        ).detail
        self.assertTrue(bought.success, bought.message)
        with_perk = self.hit_roll()

        self.assertEqual(with_perk - without, PAYOFF)
        self.assertEqual(self.told_count(), 1)

        refunded = self.refund()
        self.assertTrue(refunded.success, refunded.message)
        after_refund = self.hit_roll()

        self.assertEqual(after_refund, without)
        self.assertEqual(self.told_count(), 1)
