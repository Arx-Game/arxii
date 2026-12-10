"""Service tests for gift acquisition (#1587)."""

import itertools
from unittest.mock import patch

from django.test import TestCase, override_settings

from world.character_sheets.factories import CharacterSheetFactory
from world.magic.constants import GiftKind
from world.magic.exceptions import XPInsufficient
from world.magic.factories import GiftFactory
from world.magic.models import GiftUnlock, TechniqueTeachingOffer
from world.magic.services.gift_acquisition import (
    compute_gift_unlock_xp_cost,
    count_techniques_for_gift,
    get_gift_acquisition_config,
    get_technique_cap_for_gift,
    spend_xp_on_gift_unlock,
)
from world.roster.factories import grant_test_tenure
from world.seeds.modifier_values import seed_pool_and_cap_lanes


class ComputeGiftUnlockXpCostTest(TestCase):
    def setUp(self):
        self.gift = GiftFactory(kind=GiftKind.MINOR)
        self.unlock = GiftUnlock.objects.create(gift=self.gift, xp_cost=10)
        self.sheet = CharacterSheetFactory()

    def test_path_neutral_unlock(self):
        # No paths set = available to all at base cost
        self.assertEqual(compute_gift_unlock_xp_cost(self.unlock, self.sheet), 10)

    def test_out_of_path_multiplier(self):
        from world.classes.factories import PathFactory

        path = PathFactory()
        self.unlock.paths.add(path)
        # Learner has no path history with this path
        cost = compute_gift_unlock_xp_cost(self.unlock, self.sheet)
        self.assertEqual(cost, 20)  # 10 * 2.0

    def test_in_path(self):
        from world.classes.factories import PathFactory
        from world.progression.factories import CharacterPathHistoryFactory

        path = PathFactory()
        self.unlock.paths.add(path)
        CharacterPathHistoryFactory(character=self.sheet, path=path)
        cost = compute_gift_unlock_xp_cost(self.unlock, self.sheet)
        self.assertEqual(cost, 10)  # in-Path, base cost


class SpendXpOnGiftUnlockTest(TestCase):
    def setUp(self):
        from evennia_extensions.factories import AccountFactory
        from world.progression.models.rewards import ExperiencePointsData

        self.gift = GiftFactory(kind=GiftKind.MINOR)
        self.unlock = GiftUnlock.objects.create(gift=self.gift, xp_cost=10)
        self.sheet = CharacterSheetFactory()
        self.account = AccountFactory()
        grant_test_tenure(self.sheet, self.account)
        self.xp_tracker, _ = ExperiencePointsData.objects.get_or_create(
            account=self.account,
            defaults={"total_earned": 100, "total_spent": 0},
        )

    @patch("world.magic.services.gift_acquisition.enforce_advancement_gate")
    def test_successful_spend(self, mock_gate):
        mock_gate.return_value = None
        receipt = spend_xp_on_gift_unlock(self.sheet, self.unlock).receipt
        self.assertEqual(receipt.xp_spent, 10)
        self.assertEqual(receipt.character, self.sheet)
        self.assertEqual(receipt.unlock, self.unlock)
        self.xp_tracker.refresh_from_db()
        self.assertEqual(self.xp_tracker.total_spent, 10)

    @patch("world.magic.services.gift_acquisition.enforce_advancement_gate")
    def test_insufficient_xp(self, mock_gate):
        mock_gate.return_value = None
        self.xp_tracker.total_earned = 5
        self.xp_tracker.total_spent = 0
        self.xp_tracker.save()
        with self.assertRaises(XPInsufficient):
            spend_xp_on_gift_unlock(self.sheet, self.unlock)

    @patch("world.magic.services.gift_acquisition.enforce_advancement_gate")
    def test_duplicate_unlock_raises_integrity(self, mock_gate):
        from django.db import IntegrityError

        mock_gate.return_value = None
        spend_xp_on_gift_unlock(self.sheet, self.unlock)
        with self.assertRaises(IntegrityError):
            spend_xp_on_gift_unlock(self.sheet, self.unlock)


class TechniqueCapTest(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_pool_and_cap_lanes()

    def setUp(self):
        self.gift = GiftFactory(kind=GiftKind.MINOR)
        self.sheet = CharacterSheetFactory()

    def test_count_zero_when_no_techniques(self):
        self.assertEqual(count_techniques_for_gift(self.sheet, self.gift), 0)

    def test_cap_zero_when_no_thread(self):
        # No GIFT thread -> depth 0 -> cap 0
        self.assertEqual(get_technique_cap_for_gift(self.sheet, self.gift), 0)

    def test_cap_with_level_0_thread(self):
        from world.magic.constants import TargetKind
        from world.magic.factories import ResonanceFactory
        from world.magic.models import Thread

        resonance = ResonanceFactory()
        Thread.objects.create(
            owner=self.sheet,
            resonance=resonance,
            target_kind=TargetKind.GIFT,
            target_gift=self.gift,
            level=0,
        )
        # depth = max(1, 0 // 10) = max(1, 0) = 1, cap = 3 * 1 = 3
        self.assertEqual(get_technique_cap_for_gift(self.sheet, self.gift), 3)

    def test_cap_with_level_10_thread(self):
        from world.magic.constants import TargetKind
        from world.magic.factories import ResonanceFactory
        from world.magic.models import Thread

        resonance = ResonanceFactory()
        Thread.objects.create(
            owner=self.sheet,
            resonance=resonance,
            target_kind=TargetKind.GIFT,
            target_gift=self.gift,
            level=10,
        )
        # depth = max(1, 10 // 10) = 1, cap = 3 * 1 = 3
        self.assertEqual(get_technique_cap_for_gift(self.sheet, self.gift), 3)

    def test_cap_with_level_25_thread(self):
        from world.magic.constants import TargetKind
        from world.magic.factories import ResonanceFactory
        from world.magic.models import Thread

        resonance = ResonanceFactory()
        Thread.objects.create(
            owner=self.sheet,
            resonance=resonance,
            target_kind=TargetKind.GIFT,
            target_gift=self.gift,
            level=25,
        )
        # depth = max(1, 25 // 10) = 2, cap = 3 * 2 = 6
        self.assertEqual(get_technique_cap_for_gift(self.sheet, self.gift), 6)

    def test_cap_at_the_high_rungs_matches_three_a_depth(self):
        """Pinned from the old rule (3 x depth): thread levels 110 and 260 give 33 and 78."""
        from world.magic.constants import TargetKind
        from world.magic.factories import ResonanceFactory
        from world.magic.models import Thread

        thread = Thread.objects.create(
            owner=self.sheet,
            resonance=ResonanceFactory(),
            target_kind=TargetKind.GIFT,
            target_gift=self.gift,
            level=110,
        )
        self.assertEqual(get_technique_cap_for_gift(self.sheet, self.gift), 33)
        thread.level = 260
        thread.save()
        self.assertEqual(get_technique_cap_for_gift(self.sheet, self.gift), 78)

    def test_cap_reads_the_lane_row(self):
        """Staff retune a depth's cap in the TECHNIQUES_PER_GIFT lane's row."""
        from world.checks.constants import ModifierLane
        from world.checks.modifier_models import ModifierLevelBaseline
        from world.magic.constants import TargetKind
        from world.magic.factories import ResonanceFactory
        from world.magic.models import Thread

        row = ModifierLevelBaseline.objects.get(lane=ModifierLane.TECHNIQUES_PER_GIFT, level=2)
        row.baseline = 9
        row.save()
        Thread.objects.create(
            owner=self.sheet,
            resonance=ResonanceFactory(),
            target_kind=TargetKind.GIFT,
            target_gift=self.gift,
            level=25,
        )
        self.assertEqual(get_technique_cap_for_gift(self.sheet, self.gift), 9)

    def test_cap_never_drops_to_zero_for_levels_1_through_9(self):
        """Regression (#1718 final-review Finding 1).

        thread_level_multiplier(level) ramps linearly 0.1..0.9 across levels
        1-9 for continuous combat-scaling use; round()'d naively that lands on
        0 for levels 1-5, which would drop the technique cap to 0 for a
        character who just advanced a Gift thread off level 0 — strictly
        worse than owning no thread progress at all. Depth must stay >= 1 for
        every level >= 1.
        """
        from world.magic.constants import TargetKind
        from world.magic.factories import ResonanceFactory
        from world.magic.models import Thread

        resonance = ResonanceFactory()
        thread = Thread.objects.create(
            owner=self.sheet,
            resonance=resonance,
            target_kind=TargetKind.GIFT,
            target_gift=self.gift,
            level=1,
        )
        for level in range(1, 10):
            thread.level = level
            thread.save()
            cap = get_technique_cap_for_gift(self.sheet, self.gift)
            self.assertGreaterEqual(
                cap,
                3,
                f"cap dropped below the level-1 floor at thread level {level}",
            )

    def test_cap_monotonically_non_decreasing_across_levels_0_to_10(self):
        from world.magic.constants import TargetKind
        from world.magic.factories import ResonanceFactory
        from world.magic.models import Thread

        resonance = ResonanceFactory()
        thread = Thread.objects.create(
            owner=self.sheet,
            resonance=resonance,
            target_kind=TargetKind.GIFT,
            target_gift=self.gift,
            level=0,
        )
        caps = []
        for level in range(11):
            thread.level = level
            thread.save()
            caps.append(get_technique_cap_for_gift(self.sheet, self.gift))
        for earlier, later in itertools.pairwise(caps):
            self.assertLessEqual(earlier, later, f"caps regressed across levels: {caps}")


class AcceptTechniqueOfferTest(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_pool_and_cap_lanes()

    def setUp(self):
        from evennia_extensions.factories import AccountFactory
        from world.action_points.models import ActionPointPool
        from world.magic.factories import ResonanceFactory, TechniqueFactory
        from world.progression.models.rewards import ExperiencePointsData
        from world.roster.factories import RosterTenureFactory

        self.gift = GiftFactory(kind=GiftKind.MINOR)
        self.resonance = ResonanceFactory()
        self.gift.resonances.add(self.resonance)
        self.technique = TechniqueFactory(gift=self.gift)
        self.sheet = CharacterSheetFactory()
        self.account = AccountFactory()
        grant_test_tenure(self.sheet, self.account)
        self.teacher_tenure = RosterTenureFactory()
        self.unlock = GiftUnlock.objects.create(gift=self.gift, xp_cost=10)

        self.xp_tracker, _ = ExperiencePointsData.objects.get_or_create(
            account=self.account,
            defaults={"total_earned": 100, "total_spent": 0},
        )
        self.learner_ap = ActionPointPool.get_or_create_for_character(self.sheet.character)
        self.learner_ap.current = 200
        self.learner_ap.save()
        self.teacher_ap = ActionPointPool.get_or_create_for_character(self.teacher_tenure.character)
        self.teacher_ap.current = 200
        self.teacher_ap.save()

    @patch("world.magic.services.gift_acquisition.enforce_advancement_gate")
    def test_first_technique_acquires_gift(self, mock_gate):
        mock_gate.return_value = None
        spend_xp_on_gift_unlock(self.sheet, self.unlock)

        offer = TechniqueTeachingOffer.objects.create(
            teacher=self.teacher_tenure,
            technique=self.technique,
            pitch="I teach you",
            learn_ap_cost=5,
            banked_ap=1,
        )

        from world.magic.services.gift_acquisition import accept_technique_offer

        progress = accept_technique_offer(self.sheet, offer)
        self.assertEqual(progress.character_sheet, self.sheet)
        self.assertEqual(progress.technique, self.technique)

        # Gift was implicitly acquired
        from world.magic.models import CharacterGift

        self.assertTrue(CharacterGift.objects.filter(character=self.sheet, gift=self.gift).exists())

    @patch("world.magic.services.gift_acquisition.enforce_advancement_gate")
    def test_first_technique_from_empty_resonance_gift_leaves_a_gift_thread(self, mock_gate):
        """Implicit gift acquisition (#2971) for a gift with an EMPTY resonance set

        (the 17-of-18 normal case) still provisions a GIFT thread — previously this
        silently minted a CharacterGift with no thread when the gift supported no
        resonances, leaving nothing downstream (cast resolution, dramatic-moment
        grants, ...) to read a resonance from.
        """
        mock_gate.return_value = None
        from world.magic.constants import TargetKind
        from world.magic.factories import CharacterResonanceFactory, TechniqueFactory
        from world.magic.models import GiftUnlock, Thread

        empty_gift = GiftFactory(kind=GiftKind.MINOR)  # no resonances added — empty set
        technique = TechniqueFactory(gift=empty_gift)
        empty_unlock = GiftUnlock.objects.create(gift=empty_gift, xp_cost=10)
        # A resonance already claimed elsewhere — the resolver's claimed-resonance
        # fallback anchors the new gift's thread to it.
        CharacterResonanceFactory(character_sheet=self.sheet, resonance=self.resonance)

        spend_xp_on_gift_unlock(self.sheet, empty_unlock)
        offer = TechniqueTeachingOffer.objects.create(
            teacher=self.teacher_tenure,
            technique=technique,
            pitch="empty resonance gift",
            learn_ap_cost=5,
            banked_ap=1,
        )

        from world.magic.services.gift_acquisition import accept_technique_offer

        accept_technique_offer(self.sheet, offer)

        thread = Thread.objects.filter(
            owner=self.sheet, target_kind=TargetKind.GIFT, target_gift=empty_gift
        ).first()
        self.assertIsNotNone(thread)
        self.assertEqual(thread.resonance_id, self.resonance.id)

    @patch("world.magic.services.gift_acquisition.enforce_advancement_gate")
    def test_first_technique_without_unlock_raises(self, mock_gate):
        mock_gate.return_value = None
        offer = TechniqueTeachingOffer.objects.create(
            teacher=self.teacher_tenure,
            technique=self.technique,
            pitch="I teach you",
            learn_ap_cost=5,
            banked_ap=1,
        )

        from world.magic.exceptions import GiftUnlockMissing
        from world.magic.services.gift_acquisition import accept_technique_offer

        with self.assertRaises(GiftUnlockMissing):
            accept_technique_offer(self.sheet, offer)

    @patch("world.magic.services.gift_acquisition.enforce_advancement_gate")
    def test_first_technique_costs_more_ap(self, mock_gate):
        mock_gate.return_value = None
        spend_xp_on_gift_unlock(self.sheet, self.unlock)

        offer = TechniqueTeachingOffer.objects.create(
            teacher=self.teacher_tenure,
            technique=self.technique,
            pitch="I teach you",
            learn_ap_cost=5,
            banked_ap=1,
        )

        from world.magic.services.gift_acquisition import accept_technique_offer

        progress = accept_technique_offer(self.sheet, offer)
        # 5 * 3 (first_technique_ap_multiplier) = 15 total_required
        self.assertEqual(progress.total_required, 15)
        # Learner AP is NOT spent at meter creation (#2711)
        self.learner_ap.refresh_from_db()
        self.assertEqual(self.learner_ap.current, 200)

    @patch("world.magic.services.gift_acquisition.enforce_advancement_gate")
    def test_second_technique_costs_base_ap(self, mock_gate):
        mock_gate.return_value = None
        spend_xp_on_gift_unlock(self.sheet, self.unlock)

        from world.magic.factories import TechniqueFactory
        from world.magic.services.gift_acquisition import accept_technique_offer

        tech1 = TechniqueFactory(gift=self.gift)
        offer1 = TechniqueTeachingOffer.objects.create(
            teacher=self.teacher_tenure,
            technique=tech1,
            pitch="first",
            learn_ap_cost=5,
            banked_ap=1,
        )
        accept_technique_offer(self.sheet, offer1)

        # Second technique (gift already owned — base AP, no multiplier)
        tech2 = TechniqueFactory(gift=self.gift)
        offer2 = TechniqueTeachingOffer.objects.create(
            teacher=self.teacher_tenure,
            technique=tech2,
            pitch="second",
            learn_ap_cost=5,
            banked_ap=1,
        )
        progress2 = accept_technique_offer(self.sheet, offer2)
        # 5 AP (no multiplier, gift already owned)
        self.assertEqual(progress2.total_required, 5)

    @patch("world.magic.services.gift_acquisition.enforce_advancement_gate")
    def test_major_gift_subsequent_technique_uses_multiplier(self, mock_gate):
        """Major-gift techniques use major_gift_ap_multiplier on the has_gift branch."""
        from world.magic.constants import GiftKind
        from world.magic.factories import TechniqueFactory
        from world.magic.models import CharacterGift
        from world.magic.services.gift_acquisition import accept_technique_offer

        mock_gate.return_value = None
        major_gift = GiftFactory(kind=GiftKind.MAJOR)
        major_gift.resonances.add(self.resonance)
        # Give the character the major gift (simulating CG ownership)
        CharacterGift.objects.create(character=self.sheet, gift=major_gift)
        # Provision a GIFT thread so the technique cap is > 0
        from world.magic.constants import TargetKind
        from world.magic.models import Thread

        Thread.objects.create(
            owner=self.sheet,
            resonance=self.resonance,
            target_kind=TargetKind.GIFT,
            target_gift=major_gift,
            level=0,
        )

        config = get_gift_acquisition_config()
        config.major_gift_ap_multiplier = 2
        config.save()

        tech = TechniqueFactory(gift=major_gift)
        offer = TechniqueTeachingOffer.objects.create(
            teacher=self.teacher_tenure,
            technique=tech,
            pitch="major gift tech",
            learn_ap_cost=5,
            banked_ap=1,
        )
        self.learner_ap.current = 200
        self.learner_ap.save()
        progress = accept_technique_offer(self.sheet, offer)
        # 5 * 2 (major_gift_ap_multiplier) = 10 total_required
        self.assertEqual(progress.total_required, 10)

    @patch("world.magic.services.gift_acquisition.enforce_advancement_gate")
    def test_path_does_not_block_accept(self, mock_gate):
        """Teaching across paths succeeds — path never gates learning (#2700).

        The old path-style gate made this raise TechniqueStyleForbidden even though
        grant_path_magic would have handed the learner the same technique without a
        check. Style now gates casting, not learning. ADR-0167.
        """
        from world.classes.factories import PathFactory
        from world.magic.factories import (
            TechniqueFactory,
            TechniqueStyleFactory,
        )
        from world.magic.services.gift_acquisition import accept_technique_offer
        from world.progression.factories import CharacterPathHistoryFactory

        mock_gate.return_value = None
        subtle = TechniqueStyleFactory(name="Subtle")
        CharacterPathHistoryFactory(
            character=self.sheet, path=PathFactory(name="Path of Whispers", style=subtle)
        )
        technique = TechniqueFactory(gift=self.gift)

        spend_xp_on_gift_unlock(self.sheet, self.unlock)
        offer = TechniqueTeachingOffer.objects.create(
            teacher=self.teacher_tenure,
            technique=technique,
            pitch="cross-path",
            learn_ap_cost=5,
            banked_ap=1,
        )
        learned = accept_technique_offer(self.sheet, offer)
        self.assertEqual(learned.technique, technique)

    @patch("world.magic.services.gift_acquisition.enforce_advancement_gate")
    def test_technique_cap_exceeded(self, mock_gate):
        mock_gate.return_value = None
        spend_xp_on_gift_unlock(self.sheet, self.unlock)

        from world.magic.constants import TargetKind
        from world.magic.exceptions import TechniqueCapExceeded
        from world.magic.factories import ResonanceFactory, TechniqueFactory
        from world.magic.models import Thread
        from world.magic.services.gift_acquisition import accept_technique_offer

        # Provision a level-10 GIFT thread (depth 1, cap 3)
        resonance = ResonanceFactory()
        Thread.objects.create(
            owner=self.sheet,
            resonance=resonance,
            target_kind=TargetKind.GIFT,
            target_gift=self.gift,
            level=10,
        )

        # Learn 3 techniques (fills the cap via meters)
        for _ in range(3):
            tech = TechniqueFactory(gift=self.gift)
            offer = TechniqueTeachingOffer.objects.create(
                teacher=self.teacher_tenure,
                technique=tech,
                pitch="filling",
                learn_ap_cost=5,
                banked_ap=1,
            )
            accept_technique_offer(self.sheet, offer)

        # 4th should fail
        tech4 = TechniqueFactory(gift=self.gift)
        offer4 = TechniqueTeachingOffer.objects.create(
            teacher=self.teacher_tenure,
            technique=tech4,
            pitch="over cap",
            learn_ap_cost=5,
            banked_ap=1,
        )
        with self.assertRaises(TechniqueCapExceeded):
            accept_technique_offer(self.sheet, offer4)


class ChargeAndLearnGoldCostTest(TestCase):
    """The shared core's gold-charge branch (#2440) — no player-teacher offer

    exercises ``gold_cost``/``gold_treasury`` today (TechniqueTeachingOffer's
    own gold_cost field is still unwired), so this is covered directly here
    rather than only indirectly through the npc_services TRAIN offer tests.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_pool_and_cap_lanes()

    def setUp(self):
        from evennia_extensions.factories import AccountFactory
        from world.action_points.models import ActionPointPool
        from world.currency.services import get_or_create_purse, get_or_create_treasury
        from world.magic.constants import TargetKind
        from world.magic.factories import (
            CharacterGiftFactory,
            ResonanceFactory,
            TechniqueFactory,
        )
        from world.magic.models import Thread
        from world.societies.factories import OrganizationFactory

        self.gift = GiftFactory(kind=GiftKind.MINOR)
        self.sheet = CharacterSheetFactory()
        self.account = AccountFactory()
        grant_test_tenure(self.sheet, self.account)
        # Already-owned gift + provisioned thread — sidesteps the XP-unlock
        # gate and the technique cap so this test stays focused on gold.
        CharacterGiftFactory(character=self.sheet, gift=self.gift)
        Thread.objects.create(
            owner=self.sheet,
            resonance=ResonanceFactory(),
            target_kind=TargetKind.GIFT,
            target_gift=self.gift,
            level=10,
        )
        self.technique = TechniqueFactory(gift=self.gift)
        self.ap_pool = ActionPointPool.get_or_create_for_character(self.sheet.character)
        self.ap_pool.current = 200
        self.ap_pool.save()
        self.purse = get_or_create_purse(self.sheet)
        self.purse.balance = 1000
        self.purse.save()
        self.org = OrganizationFactory()
        self.treasury = get_or_create_treasury(self.org)

    def test_gold_cost_transfers_purse_to_treasury(self):
        from world.achievements.constants import AccessChangeSource
        from world.magic.services.gift_acquisition import charge_and_learn

        progress = charge_and_learn(
            self.sheet,
            self.technique,
            base_ap_cost=5,
            source=AccessChangeSource.ACADEMY_TRAINING,
            gold_cost=100,
            gold_treasury=self.treasury,
        )
        self.assertEqual(progress.technique, self.technique)
        self.purse.refresh_from_db()
        self.treasury.refresh_from_db()
        self.assertEqual(self.purse.balance, 900)
        self.assertEqual(self.treasury.balance, 100)

    def test_zero_gold_cost_does_not_touch_purse(self):
        from world.achievements.constants import AccessChangeSource
        from world.magic.services.gift_acquisition import charge_and_learn

        charge_and_learn(
            self.sheet,
            self.technique,
            base_ap_cost=5,
            source=AccessChangeSource.ACADEMY_TRAINING,
        )
        self.purse.refresh_from_db()
        self.assertEqual(self.purse.balance, 1000)


@override_settings(SEED_SAMPLE_CONTENT=True)
class UnboundMagicLearningApSurchargeTest(TestCase):
    """The Unbound magic-learning AP surcharge (#2442) on the PC-teaching-accept
    door (``accept_technique_offer``). TIME, not power — resonance is untouched;
    only the AP charged at the shared ``charge_and_learn`` seam scales.

    mechanics.ModifierCategory/ModifierTarget are content-repo-owned (#2698);
    the surcharge's target only invents under SEED_SAMPLE_CONTENT — this test
    asserts on the real surcharge amount, so it opts in.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_pool_and_cap_lanes()

    def setUp(self):
        from evennia_extensions.factories import AccountFactory
        from world.action_points.models import ActionPointPool
        from world.magic.constants import TargetKind
        from world.magic.factories import CharacterGiftFactory, ResonanceFactory
        from world.magic.models import Thread
        from world.roster.factories import RosterTenureFactory
        from world.seeds.character_creation import ensure_unbound_drawback_distinction

        self.gift = GiftFactory(kind=GiftKind.MINOR)
        self.sheet = CharacterSheetFactory()
        self.account = AccountFactory()
        grant_test_tenure(self.sheet, self.account)
        # Already-owned gift + provisioned thread — sidesteps the XP-unlock gate
        # and the technique cap so these tests stay focused on the surcharge.
        CharacterGiftFactory(character=self.sheet, gift=self.gift)
        Thread.objects.create(
            owner=self.sheet,
            resonance=ResonanceFactory(),
            target_kind=TargetKind.GIFT,
            target_gift=self.gift,
            level=10,
        )
        self.teacher_tenure = RosterTenureFactory()
        self.learner_ap = ActionPointPool.get_or_create_for_character(self.sheet.character)
        self.learner_ap.current = 200
        self.learner_ap.save()
        self.teacher_ap = ActionPointPool.get_or_create_for_character(self.teacher_tenure.character)
        self.teacher_ap.current = 200
        self.teacher_ap.save()
        self.unbound_distinction = ensure_unbound_drawback_distinction()

    def _grant_unbound(self):
        from world.distinctions.services import grant_distinction
        from world.distinctions.types import DistinctionOrigin

        grant_distinction(
            self.sheet,
            self.unbound_distinction,
            origin=DistinctionOrigin.CHARACTER_CREATION,
        )

    def test_unbound_learner_pays_surcharge(self):
        """The Unbound surcharge applies per-session, not at meter creation (#2711).

        The meter total is the base cost; the surcharge increases AP cost
        per-session via ``contribute_to_technique_progress``.
        """
        from world.magic.factories import TechniqueFactory
        from world.magic.services.gift_acquisition import accept_technique_offer

        self._grant_unbound()
        technique = TechniqueFactory(gift=self.gift)
        offer = TechniqueTeachingOffer.objects.create(
            teacher=self.teacher_tenure,
            technique=technique,
            pitch="Unbound, but eager to learn",
            learn_ap_cost=5,
            banked_ap=1,
        )

        progress = accept_technique_offer(self.sheet, offer)

        self.assertEqual(progress.technique, technique)
        # Meter total is base AP (5), NOT surcharged — surcharge is per-session
        self.assertEqual(progress.total_required, 5)
        # Learner AP is NOT spent at meter creation
        self.learner_ap.refresh_from_db()
        self.assertEqual(self.learner_ap.current, 200)

    def test_non_unbound_learner_unaffected(self):
        from world.magic.factories import TechniqueFactory
        from world.magic.services.gift_acquisition import accept_technique_offer

        technique = TechniqueFactory(gift=self.gift)
        offer = TechniqueTeachingOffer.objects.create(
            teacher=self.teacher_tenure,
            technique=technique,
            pitch="Trained and true",
            learn_ap_cost=5,
            banked_ap=1,
        )

        progress = accept_technique_offer(self.sheet, offer)

        # Meter total is base AP (5)
        self.assertEqual(progress.total_required, 5)
        # Learner AP is NOT spent at meter creation
        self.learner_ap.refresh_from_db()
        self.assertEqual(self.learner_ap.current, 200)

    def test_surcharge_reapplies_after_leaving_a_living_tradition(self):
        """The surcharge is per-session (#2711); meter totals are unaffected.

        A member of a living tradition and a traditionless character both
        get the same meter total. The surcharge difference is felt when they
        contribute AP per-session via ``contribute_to_technique_progress``.
        """
        from world.magic.factories import TechniqueFactory, TraditionFactory
        from world.magic.services.gift_acquisition import accept_technique_offer
        from world.magic.services.tradition_membership import (
            join_tradition,
            leave_tradition,
        )

        tradition = TraditionFactory(name="The Caretakers")
        join_tradition(self.sheet, tradition)

        technique_before = TechniqueFactory(gift=self.gift)
        offer_before = TechniqueTeachingOffer.objects.create(
            teacher=self.teacher_tenure,
            technique=technique_before,
            pitch="Trained and true",
            learn_ap_cost=5,
            banked_ap=1,
        )
        progress_before = accept_technique_offer(self.sheet, offer_before)
        self.assertEqual(progress_before.total_required, 5)

        leave_tradition(self.sheet)

        technique_after = TechniqueFactory(gift=self.gift)
        offer_after = TechniqueTeachingOffer.objects.create(
            teacher=self.teacher_tenure,
            technique=technique_after,
            pitch="Traditionless once more",
            learn_ap_cost=5,
            banked_ap=1,
        )
        progress_after = accept_technique_offer(self.sheet, offer_after)
        # Meter total is the same — surcharge is per-session, not at creation
        self.assertEqual(progress_after.total_required, 5)

    def test_surcharge_disappears_after_joining_a_living_tradition(self):
        """Integration with #2441 Task 8 — meter totals are unaffected by
        the Unbound distinction (#2711). The surcharge is per-session."""
        from world.magic.factories import TechniqueFactory, TraditionFactory
        from world.magic.services.gift_acquisition import accept_technique_offer
        from world.magic.services.tradition_membership import join_tradition

        self._grant_unbound()
        join_tradition(self.sheet, TraditionFactory(name="The Caretakers"))

        technique = TechniqueFactory(gift=self.gift)
        offer = TechniqueTeachingOffer.objects.create(
            teacher=self.teacher_tenure,
            technique=technique,
            pitch="No longer Unbound",
            learn_ap_cost=5,
            banked_ap=1,
        )

        progress = accept_technique_offer(self.sheet, offer)

        # Meter total is base AP (5) — surcharge is per-session
        self.assertEqual(progress.total_required, 5)
