"""Journeys for imbuing a thread and taking a lesson (#4456): each now rolls a check.

Staff set the bonus check (Wits, difficulty 0) with an award table where a Critical Success
adds 50 percent to an imbue and a Partial Success adds nothing. They linked Villainy to the
Abyssal affinity and Heroism to the Celestial one. Hand-worked numbers: Mirelle pours 10 of her
Abyssal Cruelty into a thread. At 50 percent the thread gains 10 + 10 * 50 // 100 = 15 points;
at 0 percent exactly 10. The paying resonance's row keeps the 10 she poured and never the bonus.
The dice are pinned by forcing every check to one tier, so nothing of ours is patched.

Lessons: staff mapped one magical skill to weaving and one to Gift learning, and authored
``LessonOutcomeAward`` rows where Success awards 12 development points and Partial Success 3.
A weaving offer costs 40 XP and a Gift unlock 10 XP, charged whatever the roll lands on.
"""

from __future__ import annotations

from decimal import Decimal

from evennia.utils.ansi import strip_ansi

from actions.definitions.imbue import ImbueAction
from integration_tests.harness import JourneyCase
from integration_tests.test_affinity_skill_journeys import _Skills
from world.action_points.models import ActionPointConfig, ActionPointPool
from world.checks.factories import CheckTypeFactory
from world.checks.test_helpers import force_every_check_outcome
from world.classes.factories import CharacterClassFactory
from world.classes.services import set_primary_class_level
from world.magic.constants import MagicActivity
from world.magic.factories import (
    CharacterAuraFactory,
    CharacterResonanceFactory,
    GiftUnlockFactory,
    ImbuingRitualFactory,
    LessonOutcomeAwardFactory,
    MagicActivitySkillFactory,
    ResonanceFactory,
    ThreadFactory,
    ThreadWeavingTeachingOfferFactory,
    ThreadWeavingUnlockFactory,
)
from world.magic.models import CharacterGiftUnlock, ThreadResonance
from world.magic.services.gain import get_resonance_gain_config
from world.progression.factories import ExperiencePointsDataFactory
from world.progression.models import ExperiencePointsData
from world.progression.models.rewards import DevelopmentTransaction
from world.progression.services.dev_cost import dp_cost_for_step
from world.roster.models import RosterTenure
from world.skills.factories import MagicSkillFactory
from world.traits.services import ensure_canonical_check_outcome

AMOUNT = 10
START_LEVEL = 20
WEAVING_PRICE = 40
GIFT_PRICE = 10
ACCEPT_URL = "/api/magic/teaching-offers/{}/accept/"
PURCHASE_URL = "/api/magic/gift-unlocks/purchase/"
TRAINING_CHECK = "Technique Training"


class _Imbuing(_Skills, JourneyCase):
    """Mirelle (Villainy 30) and Aldric (no Villainy), each holding 10 Cruelty, with a thread."""

    def setUp(self) -> None:
        super().setUp()
        self.author_the_skills()
        ActionPointConfig.objects.update_or_create(
            name="Default", defaults={"is_active": True, "weekly_regen": 80}
        )
        ImbuingRitualFactory()
        self.cruelty = ResonanceFactory(name="Cruelty", affinity=self.abyssal)
        self.mercy = ResonanceFactory(name="Mercy", affinity=self.celestial)
        self.room = self.make_room("The Loom Room")
        self.mirelle = self.make_player("Mirelle", room=self.room)
        self.aldric = self.make_player("Aldric", room=self.room)
        self.train(self.mirelle.sheet_data, "Villainy", 30)
        self.threads = {}
        for player in (self.mirelle, self.aldric):
            sheet = player.sheet_data
            CharacterAuraFactory(character=sheet)
            set_primary_class_level(player, CharacterClassFactory(), 3)
            for resonance in (self.cruelty, self.mercy):
                CharacterResonanceFactory(
                    character_sheet=sheet, resonance=resonance, balance=AMOUNT, lifetime_earned=1
                )
            pool = ActionPointPool.get_or_create_for_character(player)
            pool.current = pool.maximum = 500
            pool.save()
            self.threads[player.key] = ThreadFactory(
                owner=sheet,
                resonance=self.cruelty,
                level=START_LEVEL,
                developed_points=0,
                _trait_value=200,
                name=f"{player.key}'s Strand",
            )

    def imbue(self, player, outcome, *, resonance=None) -> tuple[str, object]:
        """``player`` types the rite and the imbue with every check landing on ``outcome``.

        Returns what she was told and the capture of the bonus checks the imbue rolled."""
        thread = self.threads[player.key]
        tail = f" resonance={resonance.name}" if resonance is not None else ""
        self.telnet(player, "ritual Rite of Imbuing")
        with force_every_check_outcome(outcome) as capture:
            told = strip_ansi(
                self.telnet(player, f"imbue thread={thread.pk} amount={AMOUNT}{tail}")
            )
        thread.refresh_from_db()
        return told, self.bonus_calls(capture)

    def gained(self, player) -> int:
        """Development points the thread has taken in since it stood at START_LEVEL: the
        cost of each level it climbed (the shared development cost curve) plus what is banked."""
        thread = self.threads[player.key]
        climbed = sum(dp_cost_for_step(level) for level in range(START_LEVEL, thread.level))
        return climbed + thread.developed_points

    def poured(self, player, resonance) -> int:
        row = ThreadResonance.objects.get(thread=self.threads[player.key], resonance=resonance)
        return row.amount


class ImbuingGrowsAThreadByThePayingResonancesSkill(_Imbuing):
    """The paying resonance's affinity skill rolls once and the bonus only ever adds."""

    def test_the_villain_and_the_hero_each_read_the_check_and_only_the_villain_has_points(
        self,
    ) -> None:
        told_villain, (villain_call,) = self.imbue(self.mirelle, self.crit)
        told_hero, (hero_call,) = self.imbue(self.aldric, self.crit)

        # Both rolls add Villainy, the Abyssal affinity's skill; only Mirelle's carries points.
        for call in (villain_call, hero_call):
            self.assertEqual([t.trait for t in call.extra_traits], [self.skills["Villainy"]])
        self.assertEqual(self.points_of(self.mirelle, villain_call), 30)
        self.assertEqual(self.points_of(self.aldric, hero_call), 0)
        # The same table result grows both threads by 10 + 5 and both read the same sentence.
        for told, player in ((told_villain, self.mirelle), (told_hero, self.aldric)):
            self.assertIn("Your Villainy check added 50 percent.", told)
            self.assertEqual(self.gained(player), 15)
            # The bonus grows the thread, not the resonance row: it holds what was poured.
            self.assertEqual(self.poured(player, self.cruelty), AMOUNT)

    def test_a_result_that_pays_nothing_reads_as_it_always_did(self) -> None:
        told, (call,) = self.imbue(self.mirelle, self.partial_result)

        self.assertIn("You complete the rite, imbuing Mirelle's Strand.", told)
        self.assertNotIn("check added", told)
        self.assertEqual(self.gained(self.mirelle), AMOUNT)
        self.assertEqual(call.check_type, self.bonus_check)

    def test_with_no_bonus_check_configured_nothing_rolls(self) -> None:
        cfg = get_resonance_gain_config()
        cfg.bonus_check_type = None
        cfg.save()

        told, calls = self.imbue(self.mirelle, self.crit)

        self.assertEqual(calls, [])
        self.assertNotIn("check added", told)
        self.assertEqual(self.gained(self.mirelle), AMOUNT)

    def test_a_celestial_resonance_rolls_heroism(self) -> None:
        told, (call,) = self.imbue(self.mirelle, self.crit, resonance=self.mercy)

        self.assertEqual([t.trait for t in call.extra_traits], [self.skills["Heroism"]])
        self.assertIn("Your Heroism check added 50 percent.", told)
        self.assertEqual(self.poured(self.mirelle, self.mercy), AMOUNT)

    def test_the_web_dispatch_reads_the_same_message_and_totals(self) -> None:
        self.telnet(self.mirelle, "ritual Rite of Imbuing")
        thread = self.threads["Mirelle"]
        with force_every_check_outcome(self.crit):
            outcome = self.web(self.mirelle, ImbueAction.key, thread=thread, amount=AMOUNT)

        result = outcome.detail.data["result"]
        self.assertIn("Your Villainy check added 50 percent.", outcome.detail.message)
        self.assertEqual(
            (result.developed_points_added, result.bonus_developed_points, result.bonus_percent),
            (15, 5, 50),
        )
        thread.refresh_from_db()
        self.assertEqual(self.gained(self.mirelle), 15)


class _Lessons(JourneyCase):
    """Ysmay learns from Brannoch. Staff mapped one skill to each kind of lesson."""

    def setUp(self) -> None:
        super().setUp()
        self.room = self.make_room("The Teaching Room")
        self.ysmay = self.make_player("Ysmay", room=self.room)
        self.brannoch = self.make_player("Brannoch", room=self.room)
        self.sheet = self.ysmay.sheet_data
        self.account = self.account_of(self.ysmay)
        ExperiencePointsDataFactory(account=self.account, total_earned=500, total_spent=0)
        self.teacher_tenure = RosterTenure.objects.get(
            roster_entry__character_sheet=self.brannoch.sheet_data, end_date=None
        )
        CheckTypeFactory(name=TRAINING_CHECK)
        self.weaving = MagicSkillFactory(name="Weaving")
        self.binding = MagicSkillFactory(name="Binding")
        self.gift_skill = MagicSkillFactory(name="Gift lore")
        self.success = ensure_canonical_check_outcome("Success")
        self.partial = ensure_canonical_check_outcome("Partial Success")
        LessonOutcomeAwardFactory(outcome_tier=self.success, bonus_development_points=12)
        LessonOutcomeAwardFactory(outcome_tier=self.partial, bonus_development_points=3)
        self.map_skill(MagicActivity.THREAD_WEAVING, self.weaving)
        self.map_skill(MagicActivity.GIFT_LEARNING, self.gift_skill)

    @staticmethod
    def map_skill(activity, skill, weight: str = "1.00"):
        return MagicActivitySkillFactory(activity=activity, skill=skill, weight=Decimal(weight))

    def weaving_offer(self):
        return ThreadWeavingTeachingOfferFactory(
            teacher=self.teacher_tenure,
            unlock=ThreadWeavingUnlockFactory(xp_cost=WEAVING_PRICE),
            banked_ap=0,
        )

    def spent(self) -> int:
        return ExperiencePointsData.objects.get(account=self.account).total_spent

    def lesson_points(self, skill) -> list[int]:
        return list(
            DevelopmentTransaction.objects.filter(character_sheet=self.sheet, trait=skill)
            .order_by("pk")
            .values_list("amount", flat=True)
        )


class AWeavingLessonSetsBonusDevelopmentPoints(_Lessons):
    def test_a_tier_sets_the_points_and_never_the_price_over_telnet(self) -> None:
        for outcome, points in ((self.success, 12), (self.partial, 3)):
            offer = self.weaving_offer()
            before = self.spent()
            with force_every_check_outcome(outcome):
                told = strip_ansi(self.telnet(self.ysmay, f"learn thread {offer.pk}"))

            self.assertIn(f"Learned to weave {offer.unlock} for {WEAVING_PRICE} XP.", told)
            self.assertIn(f"The lesson sinks in. Weaving gains {points} development points.", told)
            self.assertEqual(self.spent() - before, WEAVING_PRICE)
        transactions = DevelopmentTransaction.objects.filter(
            character_sheet=self.sheet, trait=self.weaving
        )
        self.assertEqual([t.amount for t in transactions.order_by("pk")], [12, 3])
        self.assertIn("Weaving lesson", transactions.first().description)

    def test_the_web_answer_carries_the_line_and_the_points(self) -> None:
        offer = self.weaving_offer()
        with force_every_check_outcome(self.success):
            response = self.api(self.account).post(
                ACCEPT_URL.format(offer.pk), {"learner_sheet_id": self.sheet.pk}, format="json"
            )

        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(response.data["xp_spent"], WEAVING_PRICE)
        self.assertEqual(response.data["bonus_development_points"], 12)
        self.assertEqual(
            response.data["message"],
            f"Learned to weave {offer.unlock} for {WEAVING_PRICE} XP. "
            "The lesson sinks in. Weaving gains 12 development points.",
        )
        self.assertEqual(self.lesson_points(self.weaving), [12])

    def test_two_mapped_skills_share_the_points_by_weight_and_sum_exactly(self) -> None:
        self.map_skill(MagicActivity.THREAD_WEAVING, self.binding, "0.50")
        offer = self.weaving_offer()
        with force_every_check_outcome(self.success):
            told = strip_ansi(self.telnet(self.ysmay, f"learn thread {offer.pk}"))

        # Weights 1.00 and 0.50 share 12 as 8 and 4.
        self.assertIn("Weaving gains 8 development points and Binding gains 4", told)
        self.assertEqual(self.lesson_points(self.weaving), [8])
        self.assertEqual(self.lesson_points(self.binding), [4])

    def test_with_no_skill_mapped_the_lesson_is_bought_and_awards_nothing(self) -> None:
        self.weaving.magic_activity_rows.all().delete()
        offer = self.weaving_offer()
        before = self.spent()
        with force_every_check_outcome(self.success) as capture:
            told = strip_ansi(self.telnet(self.ysmay, f"learn thread {offer.pk}"))

        self.assertIn(f"Learned to weave {offer.unlock} for {WEAVING_PRICE} XP.", told)
        self.assertNotIn("The lesson sinks in", told)
        self.assertEqual(self.spent() - before, WEAVING_PRICE)
        self.assertFalse([call for call in capture.calls if call.check_type.name == TRAINING_CHECK])
        self.assertEqual(self.lesson_points(self.weaving), [])


class ATaughtGiftUnlockFollowsTheSameRule(_Lessons):
    def purchase(self, unlock, *, teacher: bool):
        body = {"gift_unlock_id": unlock.pk, "learner_sheet_id": self.sheet.pk}
        if teacher:
            body["teacher_tenure_id"] = self.teacher_tenure.pk
        return self.api(self.account).post(PURCHASE_URL, body, format="json")

    def test_a_taught_unlock_charges_xp_then_awards_the_roll(self) -> None:
        unlock = GiftUnlockFactory(xp_cost=GIFT_PRICE)
        before = self.spent()
        with force_every_check_outcome(self.success):
            response = self.purchase(unlock, teacher=True)

        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(self.spent() - before, GIFT_PRICE)
        self.assertEqual(response.data["bonus_development_points"], 12)
        self.assertEqual(
            response.data["message"],
            f"Unlocked {unlock.gift.name} for {GIFT_PRICE} XP. "
            "The lesson sinks in. Gift lore gains 12 development points.",
        )
        self.assertEqual(self.lesson_points(self.gift_skill), [12])
        self.assertEqual(self.lesson_points(self.weaving), [])

    def test_an_unlock_bought_with_no_teacher_charges_xp_and_rolls_nothing(self) -> None:
        unlock = GiftUnlockFactory(xp_cost=GIFT_PRICE)
        before = self.spent()
        with force_every_check_outcome(self.success) as capture:
            response = self.purchase(unlock, teacher=False)

        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(self.spent() - before, GIFT_PRICE)
        self.assertEqual(response.data["bonus_development_points"], 0)
        self.assertEqual(response.data["message"], f"Unlocked {unlock.gift.name} for 10 XP.")
        self.assertFalse([call for call in capture.calls if call.check_type.name == TRAINING_CHECK])
        self.assertTrue(
            CharacterGiftUnlock.objects.filter(character=self.sheet, unlock=unlock).exists()
        )
