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

from evennia.accounts.models import AccountDB
from evennia.objects.models import ObjectDB
from evennia.utils.ansi import strip_ansi
from evennia.utils.idmapper.models import flush_cache

from actions.definitions.imbue import ImbueAction
from integration_tests.harness import JourneyCase
from integration_tests.test_affinity_skill_journeys import _Skills
from world.action_points.models import ActionPointConfig, ActionPointPool
from world.character_sheets.models import CharacterSheet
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
from world.magic.models import CharacterGiftUnlock, Resonance, Thread, ThreadResonance
from world.magic.services.gain import get_resonance_gain_config
from world.progression.factories import ExperiencePointsDataFactory
from world.progression.models import ExperiencePointsData
from world.progression.models.rewards import DevelopmentTransaction
from world.progression.services.dev_cost import dp_cost_for_step
from world.roster.models import RosterTenure
from world.skills.factories import MagicSkillFactory
from world.skills.models import Skill
from world.traits.models import CheckOutcome
from world.traits.services import ensure_canonical_check_outcome

AMOUNT = 10
START_LEVEL = 20
WEAVING_PRICE = 40
GIFT_PRICE = 10
ACCEPT_URL = "/api/magic/teaching-offers/{}/accept/"
PURCHASE_URL = "/api/magic/gift-unlocks/purchase/"
TRAINING_CHECK = "Technique Training"


class _Imbuing(_Skills, JourneyCase):
    """Mirelle (Villainy 30) and Aldric (no Villainy), each holding 10 Cruelty, with a thread.

    The scenario is built once in ``setUpTestData``; the class keeps only primary keys (and the
    catalog rows no test changes), the last line flushes the idmapper, and every accessor
    re-fetches by key. A test changes one piece inside its own savepoint."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.author_the_skills(cls)  # staff's authoring: affinity skills, bonus check, awards
        ActionPointConfig.objects.update_or_create(
            name="Default", defaults={"is_active": True, "weekly_regen": 80}
        )
        ImbuingRitualFactory()
        cruelty = ResonanceFactory(name="Cruelty", affinity=cls.abyssal)
        mercy = ResonanceFactory(name="Mercy", affinity=cls.celestial)
        cls.cruelty_pk, cls.mercy_pk = cruelty.pk, mercy.pk
        room = cls.make_room("The Loom Room")
        cls.player_pks: dict[str, int] = {}
        cls.thread_pks: dict[str, int] = {}
        for name in ("Mirelle", "Aldric"):
            player = cls.make_player(name, room=room)
            cls.player_pks[name] = player.pk
            sheet = player.sheet_data
            CharacterAuraFactory(character=sheet)
            set_primary_class_level(player, CharacterClassFactory(), 3)
            for resonance in (cruelty, mercy):
                CharacterResonanceFactory(
                    character_sheet=sheet, resonance=resonance, balance=AMOUNT, lifetime_earned=1
                )
            pool = ActionPointPool.get_or_create_for_character(player)
            pool.current = pool.maximum = 500
            pool.save()
            thread = ThreadFactory(
                owner=sheet,
                resonance=cruelty,
                level=START_LEVEL,
                developed_points=0,
                _trait_value=200,
                name=f"{name}'s Strand",
            )
            cls.thread_pks[name] = thread.pk
        cls.train(
            cls, ObjectDB.objects.get(pk=cls.player_pks["Mirelle"]).sheet_data, "Villainy", 30
        )
        flush_cache()

    @property
    def mirelle(self) -> ObjectDB:
        return ObjectDB.objects.get(pk=self.player_pks["Mirelle"])

    @property
    def aldric(self) -> ObjectDB:
        return ObjectDB.objects.get(pk=self.player_pks["Aldric"])

    @property
    def cruelty(self) -> Resonance:
        return Resonance.objects.get(pk=self.cruelty_pk)

    @property
    def mercy(self) -> Resonance:
        return Resonance.objects.get(pk=self.mercy_pk)

    def thread_of(self, player: ObjectDB) -> Thread:
        return Thread.objects.get(pk=self.thread_pks[player.key])

    def imbue(self, player, outcome, *, resonance=None) -> tuple[str, list]:
        """``player`` types the rite and the imbue with every check landing on ``outcome``.

        Returns what she was told and the bonus checks the imbue rolled."""
        tail = f" resonance={resonance.name}" if resonance is not None else ""
        self.telnet(player, "ritual Rite of Imbuing")
        with force_every_check_outcome(outcome) as capture:
            told = strip_ansi(
                self.telnet(
                    player, f"imbue thread={self.thread_of(player).pk} amount={AMOUNT}{tail}"
                )
            )
        return told, self.bonus_calls(capture)

    def gained(self, player) -> int:
        """Development points the thread has taken in since it stood at START_LEVEL: the
        cost of each level it climbed (the shared development cost curve) plus what is banked."""
        thread = self.thread_of(player)
        climbed = sum(dp_cost_for_step(level) for level in range(START_LEVEL, thread.level))
        return climbed + thread.developed_points

    def poured(self, player, resonance) -> int:
        row = ThreadResonance.objects.get(thread=self.thread_of(player), resonance=resonance)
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
        thread = self.thread_of(self.mirelle)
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
    """Ysmay learns from Brannoch. Staff mapped one skill to each kind of lesson.

    Built once in ``setUpTestData`` on primary keys, like ``_Imbuing``."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        room = cls.make_room("The Teaching Room")
        ysmay = cls.make_player("Ysmay", room=room)
        brannoch = cls.make_player("Brannoch", room=room)
        cls.ysmay_pk = ysmay.pk
        cls.sheet_pk = ysmay.sheet_data.pk
        cls.account_pk = cls.account_of(ysmay).pk
        ExperiencePointsDataFactory(account=cls.account_of(ysmay), total_earned=500, total_spent=0)
        cls.teacher_tenure_pk = RosterTenure.objects.get(
            roster_entry__character_sheet=brannoch.sheet_data, end_date=None
        ).pk
        CheckTypeFactory(name=TRAINING_CHECK)
        cls.skill_pks = {
            name: MagicSkillFactory(name=name).pk for name in ("Weaving", "Binding", "Gift lore")
        }
        cls.success_pk = ensure_canonical_check_outcome("Success").pk
        cls.partial_pk = ensure_canonical_check_outcome("Partial Success").pk
        cls.unlisted_pk = ensure_canonical_check_outcome("Failure").pk  # no award row
        LessonOutcomeAwardFactory(outcome_tier_id=cls.success_pk, bonus_development_points=12)
        LessonOutcomeAwardFactory(outcome_tier_id=cls.partial_pk, bonus_development_points=3)
        cls.map_skill(MagicActivity.THREAD_WEAVING, cls.skill("Weaving"))
        cls.map_skill(MagicActivity.GIFT_LEARNING, cls.skill("Gift lore"))
        flush_cache()

    @classmethod
    def skill(cls, name: str) -> Skill:
        return Skill.objects.get(pk=cls.skill_pks[name])

    @staticmethod
    def map_skill(activity, skill, weight: str = "1.00"):
        return MagicActivitySkillFactory(activity=activity, skill=skill, weight=Decimal(weight))

    @property
    def ysmay(self) -> ObjectDB:
        return ObjectDB.objects.get(pk=self.ysmay_pk)

    @property
    def sheet(self) -> CharacterSheet:
        return CharacterSheet.objects.get(pk=self.sheet_pk)

    @property
    def account(self) -> AccountDB:
        return AccountDB.objects.get(pk=self.account_pk)

    @property
    def teacher_tenure(self) -> RosterTenure:
        return RosterTenure.objects.get(pk=self.teacher_tenure_pk)

    def outcome(self, pk: int) -> CheckOutcome:
        return CheckOutcome.objects.get(pk=pk)

    def weaving_offer(self):
        return ThreadWeavingTeachingOfferFactory(
            teacher=self.teacher_tenure,
            unlock=ThreadWeavingUnlockFactory(xp_cost=WEAVING_PRICE),
            banked_ap=0,
        )

    def spent(self) -> int:
        return ExperiencePointsData.objects.get(account=self.account).total_spent

    def lesson_points(self, skill_name: str) -> list[int]:
        return list(
            DevelopmentTransaction.objects.filter(
                character_sheet=self.sheet, trait=self.skill(skill_name)
            )
            .order_by("pk")
            .values_list("amount", flat=True)
        )


class AWeavingLessonSetsBonusDevelopmentPoints(_Lessons):
    def test_a_tier_sets_the_points_and_never_the_price_over_telnet(self) -> None:
        for outcome, points in ((self.success_pk, 12), (self.partial_pk, 3)):
            offer = self.weaving_offer()
            before = self.spent()
            with force_every_check_outcome(self.outcome(outcome)):
                told = strip_ansi(self.telnet(self.ysmay, f"learn thread {offer.pk}"))

            self.assertIn(f"Learned to weave {offer.unlock} for {WEAVING_PRICE} XP.", told)
            self.assertIn(f"The lesson sinks in. Weaving gains {points} development points.", told)
            self.assertEqual(self.spent() - before, WEAVING_PRICE)
        transactions = DevelopmentTransaction.objects.filter(
            character_sheet=self.sheet, trait=self.skill("Weaving")
        )
        self.assertEqual([t.amount for t in transactions.order_by("pk")], [12, 3])
        self.assertIn("Weaving lesson", transactions.first().description)

    def test_the_web_answer_carries_the_line_and_the_points(self) -> None:
        offer = self.weaving_offer()
        with force_every_check_outcome(self.outcome(self.success_pk)):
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
        self.assertEqual(self.lesson_points("Weaving"), [12])

    def test_two_mapped_skills_share_the_points_by_weight_and_sum_exactly(self) -> None:
        self.map_skill(MagicActivity.THREAD_WEAVING, self.skill("Binding"), "0.50")
        offer = self.weaving_offer()
        with force_every_check_outcome(self.outcome(self.success_pk)):
            told = strip_ansi(self.telnet(self.ysmay, f"learn thread {offer.pk}"))

        # Weights 1.00 and 0.50 share 12 as 8 and 4.
        self.assertIn("Weaving gains 8 development points and Binding gains 4", told)
        self.assertEqual(self.lesson_points("Weaving"), [8])
        self.assertEqual(self.lesson_points("Binding"), [4])

    def test_a_tier_with_no_award_row_buys_the_lesson_and_says_nothing_more(self) -> None:
        offer = self.weaving_offer()
        before = self.spent()
        with force_every_check_outcome(self.outcome(self.unlisted_pk)):
            told = strip_ansi(self.telnet(self.ysmay, f"learn thread {offer.pk}"))

        self.assertIn(f"Learned to weave {offer.unlock} for {WEAVING_PRICE} XP.", told)
        self.assertNotIn("The lesson sinks in", told)
        self.assertEqual(self.spent() - before, WEAVING_PRICE)
        self.assertEqual(self.lesson_points("Weaving"), [])

    def test_with_no_skill_mapped_the_lesson_is_bought_and_awards_nothing(self) -> None:
        self.skill("Weaving").magic_activity_rows.all().delete()
        offer = self.weaving_offer()
        before = self.spent()
        with force_every_check_outcome(self.outcome(self.success_pk)) as capture:
            told = strip_ansi(self.telnet(self.ysmay, f"learn thread {offer.pk}"))

        self.assertIn(f"Learned to weave {offer.unlock} for {WEAVING_PRICE} XP.", told)
        self.assertNotIn("The lesson sinks in", told)
        self.assertEqual(self.spent() - before, WEAVING_PRICE)
        self.assertFalse([call for call in capture.calls if call.check_type.name == TRAINING_CHECK])
        self.assertEqual(self.lesson_points("Weaving"), [])


class ATaughtGiftUnlockFollowsTheSameRule(_Lessons):
    def purchase(self, unlock, *, teacher: bool):
        body = {"gift_unlock_id": unlock.pk, "learner_sheet_id": self.sheet.pk}
        if teacher:
            body["teacher_tenure_id"] = self.teacher_tenure.pk
        return self.api(self.account).post(PURCHASE_URL, body, format="json")

    def test_a_taught_unlock_charges_xp_then_awards_the_roll(self) -> None:
        unlock = GiftUnlockFactory(xp_cost=GIFT_PRICE)
        before = self.spent()
        with force_every_check_outcome(self.outcome(self.success_pk)):
            response = self.purchase(unlock, teacher=True)

        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(self.spent() - before, GIFT_PRICE)
        self.assertEqual(response.data["bonus_development_points"], 12)
        self.assertEqual(
            response.data["message"],
            f"Unlocked {unlock.gift.name} for {GIFT_PRICE} XP. "
            "The lesson sinks in. Gift lore gains 12 development points.",
        )
        self.assertEqual(self.lesson_points("Gift lore"), [12])
        self.assertEqual(self.lesson_points("Weaving"), [])

    def test_an_unlock_bought_with_no_teacher_charges_xp_and_rolls_nothing(self) -> None:
        unlock = GiftUnlockFactory(xp_cost=GIFT_PRICE)
        before = self.spent()
        with force_every_check_outcome(self.outcome(self.success_pk)) as capture:
            response = self.purchase(unlock, teacher=False)

        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(self.spent() - before, GIFT_PRICE)
        self.assertEqual(response.data["bonus_development_points"], 0)
        self.assertEqual(response.data["message"], f"Unlocked {unlock.gift.name} for 10 XP.")
        self.assertFalse([call for call in capture.calls if call.check_type.name == TRAINING_CHECK])
        self.assertTrue(
            CharacterGiftUnlock.objects.filter(character=self.sheet, unlock=unlock).exists()
        )
