"""Journeys for spending experience, learning, training and the weekly jobs (#5828).

One scenario: Ysmay is a student who kept unspent points at character creation, which became
experience locked to them. Hobb offers to teach them a technique, and Wat mentors them in a
skill. Each journey changes the one piece it is about and reads back what the page's request
or the typed command answers.
"""

from __future__ import annotations

from datetime import timedelta

from django.test import tag
from django.utils import timezone
from evennia.objects.models import ObjectDB
from evennia.utils.ansi import strip_ansi
from evennia.utils.idmapper.models import flush_cache

from evennia_extensions.factories import CharacterFactory, RoomProfileFactory
from integration_tests.harness import JourneyCase
from world.action_points.models import ActionPointConfig, ActionPointPool
from world.areas.constants import AreaLevel
from world.areas.factories import AreaFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.factories import CheckCategoryFactory, CheckTypeFactory
from world.checks.test_helpers import force_check_outcome
from world.classes.factories import CharacterClassFactory, CharacterClassLevelFactory
from world.game_clock.models import ScheduledTaskRecord
from world.game_clock.task_registry import run_due_tasks
from world.game_clock.week_services import get_current_game_week
from world.magic.constants import GiftKind, TargetKind
from world.magic.factories import (
    CharacterGiftFactory,
    CharacterTechniqueFactory,
    GiftFactory,
    GiftUnlockFactory,
    ResonanceFactory,
    TechniqueFactory,
    TechniqueTeachingOfferFactory,
    ThreadFactory,
    ThreadWeavingTeachingOfferFactory,
    ThreadWeavingUnlockFactory,
    ThreadXPLockedLevelFactory,
)
from world.magic.models import (
    CharacterGiftUnlock,
    CharacterTechnique,
    GiftUnlock,
    TechniqueProgress,
)
from world.progression.models import (
    CharacterXPTransaction,
    ClassLevelUnlock,
    DevelopmentTransaction,
    ExperiencePointsData,
    MajorGiftTechniqueRequirement,
    XPTransaction,
)
from world.progression.services import award_cg_conversion_xp
from world.relationships.constants import LabelAwareness, TypeFamily
from world.relationships.factories import (
    CharacterRelationshipFactory,
    RelationshipLabelFactory,
    RelationshipTypeFactory,
)
from world.relationships.models import RelationshipAllocation
from world.roster.factories import RosterEntryFactory, RosterTenureFactory
from world.secrets.factories import SecretFactory
from world.seeds.modifier_values import seed_pool_and_cap_lanes
from world.skills.factories import (
    CharacterSpecializationValueFactory,
    SkillFactory,
    SkillPointBudgetFactory,
    SkillRatingFactory,
    SpecializationFactory,
)
from world.traits.factories import CheckOutcomeFactory
from world.traits.models import CheckOutcome, Trait

#: Creation points Ysmay left unspent, and the experience each one became.
UNSPENT, RATE = 10, 2
LOCKED = UNSPENT * RATE
#: The experience Ysmay's player already holds.
OWN = 10
WEEKLY_AP = 100
RUMOR = "[a rumor about Ysmay]"


class _Scenario(JourneyCase):
    """The student, the teacher, the mentor and what each of them holds."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_pool_and_cap_lanes()
        ActionPointConfig.objects.update_or_create(
            name="Default",
            defaults={"is_active": True, "weekly_regen": WEEKLY_AP, "default_maximum": 200},
        )
        hub_area = AreaFactory(name="The Bazaar", level=AreaLevel.NEIGHBORHOOD)
        hub = RoomProfileFactory(area=hub_area, is_social_hub=True).objectdb
        ysmay = cls.make_player("Ysmay", room=hub)
        hobb = cls.make_player("Hobb", room=hub)
        wat = cls.make_player("Wat", room=hub)
        cls.hub_pk, cls.ysmay_pk, cls.hobb_pk, cls.wat_pk = hub.pk, ysmay.pk, hobb.pk, wat.pk
        sheet = ysmay.sheet_data

        # Experience: some held by the player, more locked to Ysmay from creation.
        ExperiencePointsData.objects.create(account=cls.account_of(ysmay), total_earned=OWN)
        award_cg_conversion_xp(ysmay, remaining_cg_points=UNSPENT, conversion_rate=RATE)
        cls.gift_unlock_pk = GiftUnlockFactory(
            gift=GiftFactory(name="Lantern Lore", kind=GiftKind.MINOR), xp_cost=LOCKED + 5
        ).pk

        # A major gift: two techniques known, a third on offer from Hobb.
        gift = GiftFactory(name="Emberwork", kind=GiftKind.MAJOR)
        resonance = ResonanceFactory()
        gift.resonances.add(resonance)
        CharacterGiftFactory(character=sheet, gift=gift)
        cls.thread_pk = ThreadFactory(
            owner=sheet,
            resonance=resonance,
            target_trait=None,
            target_kind=TargetKind.GIFT,
            target_gift=gift,
            level=0,
        ).pk
        first, second, third = (
            TechniqueFactory(gift=gift, name=name)
            for name in ("Ember Lance", "Cinder Veil", "Ash Step")
        )
        for technique in (first, second):
            CharacterTechniqueFactory(character=sheet, technique=technique)
        cls.second_pk, cls.third_pk = second.pk, third.pk
        teacher_pool = ActionPointPool.get_or_create_for_character(hobb)
        teacher_pool.banked = 10
        teacher_pool.save()
        cls.offer_pk = TechniqueTeachingOfferFactory(
            teacher=hobb.sheet_data.roster_entry.current_tenure,
            technique=third,
            banked_ap=5,
        ).pk

        # The step to level 2 asks for three techniques of the major gift.
        character_class = CharacterClassFactory()
        CharacterClassLevelFactory(character=sheet, character_class=character_class, level=1)
        unlock = ClassLevelUnlock.objects.create(character_class=character_class, target_level=2)
        MajorGiftTechniqueRequirement.objects.create(
            class_level_unlock=unlock, minimum_techniques=3
        )

        # Training: Ysmay at 30, Wat at 20 with Teaching 20, each calls the other mentor or
        # student at tier 2.
        cls.skill_pk = (skill := SkillFactory(name="Heraldry")).pk
        cls.spec_pk = SpecializationFactory(name="Seals", parent_skill=skill).pk
        teaching = SkillFactory(name="Teaching")
        SkillPointBudgetFactory(pk=1, teaching_skill=teaching)
        SkillRatingFactory(character=sheet, skill=skill, value=30)
        SkillRatingFactory(character=wat.sheet_data, skill=skill, value=20)
        SkillRatingFactory(character=wat.sheet_data, skill=teaching, value=20)
        student_type = RelationshipTypeFactory(name="Student", family=TypeFamily.TEACHING)
        mentor_type = RelationshipTypeFactory(
            name="Mentor", family=TypeFamily.TEACHING, counterpart=student_type
        )
        student_type.counterpart = mentor_type
        student_type.save()
        for source, target, kind in (
            (sheet, wat.sheet_data, student_type),
            (wat.sheet_data, sheet, mentor_type),
        ):
            side = CharacterRelationshipFactory(source=source, target=target, tier=2)
            RelationshipLabelFactory(
                relationship=side,
                type=kind,
                awareness=LabelAwareness.PUBLIC,
                declared_by_tenure=source.roster_entry.current_tenure,
            )

        # Gossip: Ysmay has a rumor about themself to spread.
        gossip = SpecializationFactory(name="Gossip", parent_skill=SkillFactory(name="Persuasion"))
        CharacterSpecializationValueFactory(character=sheet, specialization=gossip, value=10)
        CheckTypeFactory(name="Gossip", category=CheckCategoryFactory(name="Social"))
        cls.heard_pk = CheckOutcomeFactory(name="gossip well heard", success_level=2).pk
        SecretFactory(subject_sheet=sheet, content=RUMOR)
        flush_cache()

    # -- who is who -----------------------------------------------------------

    def ysmay(self) -> ObjectDB:
        return ObjectDB.objects.get(pk=self.ysmay_pk)

    def hobb(self) -> ObjectDB:
        return ObjectDB.objects.get(pk=self.hobb_pk)

    def wat(self) -> ObjectDB:
        return ObjectDB.objects.get(pk=self.wat_pk)

    def typed(self, line: str) -> str:
        return strip_ansi(self.telnet(self.ysmay(), line))

    # -- reading back ---------------------------------------------------------

    def ledger(self) -> dict:
        ysmay = self.ysmay()
        response = self.api_as(ysmay).get(f"/api/character-sheets/{ysmay.pk}/xp-ledger/")
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def own_xp(self) -> int:
        account = self.account_of(self.ysmay())
        return ExperiencePointsData.objects.get(account=account).current_available

    def run_tasks(self, *task_keys: str) -> None:
        """One tick of the game clock with only these jobs switched on, each one due."""
        self.only_task(task_keys[0])
        a_week_and_more_ago = timezone.now() - timedelta(days=8)
        ScheduledTaskRecord.objects.filter(task_key__in=task_keys).update_with_reason(
            reason="test: these jobs are due", enabled=True, last_run_at=a_week_and_more_ago
        )
        ScheduledTaskRecord.flush_instance_cache()
        run_due_tasks()


@tag("regression")
class ExperienceFromCreationCanBeSpent(_Scenario):
    """Regression for #5828. Locked experience pays first, for its own character only."""

    def test_a_purchase_draws_on_the_locked_experience_then_the_players_own(self) -> None:
        """Regression for #5828."""
        self.assertIn(f"XP available: {OWN + LOCKED}", self.typed("progression"))

        told = self.typed(f"learn gift {self.gift_unlock_pk}")

        self.assertIn(f"Unlocked Lantern Lore for {LOCKED + 5} XP.", told)
        self.assertEqual(self.own_xp(), OWN - 5)
        self.assertEqual(self.ledger(), {"earned": 0, "spent": LOCKED + 5, "locked": 0})
        self.assertIn(f"XP available: {OWN - 5}", self.typed("progression"))
        sheet = self.ysmay().sheet_data
        self.assertEqual(
            sorted(
                CharacterXPTransaction.objects.filter(character=sheet, amount__lt=0).values_list(
                    "amount", "transferable"
                )
            ),
            [(-LOCKED, False), (-5, True)],
        )
        self.assertEqual(
            list(XPTransaction.objects.filter(character=sheet).values_list("amount", flat=True)),
            [-5],
        )

    def test_another_characters_purchase_leaves_it_alone(self) -> None:
        """Regression for #5828."""
        player = self.ysmay().sheet_data.roster_entry.current_tenure.player_data
        other = CharacterFactory(db_key="Ysolde", location=ObjectDB.objects.get(pk=self.hub_pk))
        CharacterSheetFactory(character=other)
        entry = RosterEntryFactory(character_sheet__character=other)
        RosterTenureFactory(roster_entry=entry, player_data=player, end_date=None)
        award_cg_conversion_xp(other, remaining_cg_points=1, conversion_rate=LOCKED)

        response = self.api_as(other).post(
            "/api/magic/gift-unlocks/purchase/",
            {"gift_unlock_id": self.gift_unlock_pk},
            format="json",
        )

        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(self.own_xp(), OWN - 5)
        self.assertEqual(self.ledger()["locked"], LOCKED)
        self.assertTrue(CharacterGiftUnlock.objects.filter(character=other.sheet_data).exists())

    def test_a_gift_bought_twice_is_refused_and_paid_once(self) -> None:
        """Regression for #5828. The second purchase used to fail after the payment."""
        unlock = GiftUnlock.objects.get(pk=self.gift_unlock_pk)
        # A second payment would take the last locked experience and some of the player's own.
        unlock.xp_cost = LOCKED - 8
        unlock.save()
        self.typed(f"learn gift {self.gift_unlock_pk}")

        again = self.typed(f"learn gift {self.gift_unlock_pk}")

        self.assertIn("You have already unlocked Lantern Lore.", again)
        self.assertIn(f"XP available: {OWN + 8} (8 locked", self.typed("progression"))

    def test_a_weaving_lesson_taken_twice_is_refused_and_paid_once(self) -> None:
        """Regression for #5828. The second purchase used to fail after the payment."""
        offer = ThreadWeavingTeachingOfferFactory(
            teacher=self.hobb().sheet_data.roster_entry.current_tenure,
            unlock=ThreadWeavingUnlockFactory(xp_cost=LOCKED - 8),
            banked_ap=2,
        )
        self.typed(f"learn thread {offer.pk}")

        again = self.typed(f"learn thread {offer.pk}")

        self.assertIn(f"You have already learned to weave {offer.unlock.display_name}.", again)
        self.assertIn(f"XP available: {OWN + 8} (8 locked", self.typed("progression"))
        self.assertEqual(ActionPointPool.get_or_create_for_character(self.hobb()).banked, 8)

    def test_a_thread_boundary_is_paid_the_same_way(self) -> None:
        """Regression for #5828."""
        thread = self.ysmay().sheet_data.threads.get(pk=self.thread_pk)
        thread.level = 9
        thread.save()
        ThreadXPLockedLevelFactory(level=10, xp_cost=OWN + 5)

        told = self.typed(f"progression unlock thread {self.thread_pk} level=10")

        self.assertNotIn("Need", told)
        self.assertEqual(self.own_xp(), OWN)
        self.assertEqual(self.ledger(), {"earned": 0, "spent": OWN + 5, "locked": LOCKED - 15})


@tag("regression")
class ATechniqueInTrainingIsNotYetKnown(_Scenario):
    """Regression for #5828. Training that has begun is said to have begun, and counts once."""

    def test_the_step_to_level_two_counts_only_what_is_known(self) -> None:
        """Regression for #5828."""
        self.typed(f"learn technique {self.offer_pk}")

        response = self.api_as(self.ysmay()).get("/api/progression/durance/status/")

        self.assertEqual(response.status_code, 200, response.content)
        gate = response.json()["unlock_gate"]
        self.assertFalse(gate["requirements_met"])
        self.assertEqual(gate["failed_requirements"], ["Need 3 techniques of Emberwork, have 2"])

    def test_the_line_says_training_has_begun_and_how_to_go_on(self) -> None:
        """Regression for #5828."""
        told = self.typed(f"learn technique {self.offer_pk}")

        total = TechniqueProgress.objects.get().total_required
        self.assertIn(f"You begin training Ash Step: 0 of {total} points.", told)
        self.assertIn("Continue with 'train technique Ash Step'.", told)
        self.assertNotIn("You learn", told)

    def test_a_second_offer_is_refused_and_nothing_is_charged(self) -> None:
        """Regression for #5828."""
        # One technique fewer, so the gift still has room and the limit is not what refuses.
        CharacterTechnique.objects.get(technique_id=self.second_pk).delete()
        self.typed(f"learn technique {self.offer_pk}")

        told = self.typed(f"learn technique {self.offer_pk}")

        self.assertIn("You are already training Ash Step.", told)
        self.assertEqual(TechniqueProgress.objects.count(), 1)
        self.assertEqual(ActionPointPool.get_or_create_for_character(self.hobb()).banked, 5)


@tag("regression")
class TrainingSharesTheWeek(_Scenario):
    """Regression for #5828. The card, the list and the server agree on what is left."""

    url = "/api/skills/training-allocations/"

    def _plan(self, **body: int):
        return self.api_as(self.ysmay()).post(self.url, body, format="json")

    def test_action_points_promised_to_a_relationship_are_not_offered_again(self) -> None:
        """Regression for #5828."""
        side = self.ysmay().sheet_data.relationships_as_source.get()
        RelationshipAllocation.objects.create(
            relationship=side, ap_amount=40, game_week=get_current_game_week()
        )

        page = self.api_as(self.ysmay()).get(self.url)

        self.assertEqual(page.json()["remaining_weekly_budget"], 60)
        self.assertIn("40/100 AP used (60 left)", self.typed("train skill"))
        planned = self._plan(skill_id=self.skill_pk, ap_amount=60)
        self.assertEqual(planned.status_code, 201, planned.content)
        self.assertEqual(planned.json()["remaining_weekly_budget"], 0)

    def test_a_second_training_of_one_skill_says_what_to_do_instead(self) -> None:
        """Regression for #5828."""
        for target, name in (
            (("skill_id", self.skill_pk), "Heraldry"),
            (("specialization_id", self.spec_pk), "Seals"),
        ):
            body = {target[0]: target[1], "ap_amount": 5}
            self.assertEqual(self._plan(**body).status_code, 201)

            again = self._plan(**body)

            self.assertEqual(again.status_code, 400, again.content)
            self.assertEqual(
                again.json(),
                [f"You are already training {name}. Change that training instead."],
            )

    def test_a_skill_the_game_already_holds_can_be_typed(self) -> None:
        """Regression for #5828. A running server has every trait in memory, and a skill read
        after that is the same object, which is no ``Skill`` to ``isinstance``."""
        self.assertEqual(type(Trait.objects.get(pk=self.skill_pk)), Trait)

        self.typed("train skill add heraldry ap=5")

        self.assertIn("Heraldry: 5 AP", self.typed("train skill"))

    def test_the_mentored_gain_is_what_the_formula_gives(self) -> None:
        """Regression for #5828. 5 x 5 AP + (5 + 20) x (20 + 20) / 30 x (2 + 1) = 125."""
        planned = self._plan(
            skill_id=self.skill_pk,
            ap_amount=5,
            mentor_persona_id=self.wat().sheet_data.primary_persona.pk,
        )
        accepted = self.api_as(self.wat()).post(
            f"{self.url}{planned.json()['id']}/accept-mentoring/"
        )
        self.assertEqual(accepted.status_code, 200, accepted.content)

        self.run_tasks("skills.weekly_training")

        self.assertEqual(
            list(DevelopmentTransaction.objects.values_list("amount", flat=True)), [125]
        )


@tag("regression")
class TheTimedJobs(_Scenario):
    """Regression for #5828. One weekly payment, and rumors that cool while the game runs."""

    def test_the_weekly_action_points_are_paid_once(self) -> None:
        """Regression for #5828."""
        ysmay = self.ysmay()
        pool = ActionPointPool.get_or_create_for_character(ysmay)
        pool.current = 0
        pool.save()

        self.run_tasks("weekly_rollover", "ap.weekly_regen")

        response = self.api_as(ysmay).get(f"/api/action-points/{ysmay.pk}/")
        self.assertEqual(response.json()["current"], WEEKLY_AP)

    def test_a_rumor_cools_between_two_tellings(self) -> None:
        """Regression for #5828."""
        with force_check_outcome(CheckOutcome.objects.get(pk=self.heard_pk)):
            self.assertIn("Heat in this region: 2.", self.typed("gossip plant 1"))

        self.run_tasks("secrets.gossip_decay")

        self.assertIn("(heat here: 1)", self.typed("gossip"))
        with force_check_outcome(CheckOutcome.objects.get(pk=self.heard_pk)):
            self.assertIn("Heat in this region: 3.", self.typed("gossip plant 1"))
