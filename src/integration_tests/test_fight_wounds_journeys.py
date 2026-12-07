"""Every point of fight damage lands in a wound a heal can partly mend (#5436).

One scenario, built once: Garrick, a guard with 80 health, stands in a fight that has just
reached round 1 (a bandit's arrow and a thrown knife, an ogre's club, a cut). Each test moves
the fight to a round, lands the hits the walkthrough names and reads the wounds back. A hit is
landed the way every damage source lands it, through ``process_damage_consequences`` after the
health is taken; the heal side (the wound picker and the cast) is covered by the later journeys
of this issue, so here the healable amount is read from ``healable_left`` and tried with
``mend_wound``.

The expected numbers come from the approved spec, not from the code: 12 + 9 in round 1 is one
minor wound of 21; a minor wound is healable up to 75 percent of its size from the round after
it landed (15 of 21), 70 percent two rounds later (14) and 60 percent four rounds later (12),
because the share starts falling at the end of the round after the wound landed.

Two healers, Aldo and Brin, stand in the room with Garrick. Aldo casts Field Mend, whose
treatment mends the wound he is aimed at; Brin treats in the scene with Field Dressing. A
healer tends a wound once, and a wound never heals past the share it had.
"""

from __future__ import annotations

from django.test import override_settings
from django.urls import reverse
from evennia.utils.idmapper.models import flush_cache

from actions.factories import ActionTemplateFactory
from integration_tests.harness import JourneyCase
from world.character_sheets.factories import CharacterSheetFactory
from world.character_sheets.models import CharacterSheet
from world.checks.factories import CheckTypeFactory, CheckTypeTraitFactory
from world.checks.test_helpers import (
    SeededLevelLadderMixin,
    force_check_outcome,
    force_every_check_outcome,
)
from world.combat.factories import CombatEncounterFactory, CombatParticipantFactory
from world.combat.models import CombatEncounter
from world.conditions.constants import TreatmentTargetKind
from world.conditions.factories import ConditionTemplateFactory, TreatmentTemplateFactory
from world.conditions.models import TreatmentAttempt
from world.conditions.services import remove_condition
from world.magic.factories import (
    BinaryEffectTypeFactory,
    CharacterAnimaFactory,
    GiftFactory,
    TechniqueFactory,
)
from world.magic.models import TechniqueTreatment
from world.magic.models.techniques import ConditionTargetKind
from world.scenes.action_constants import ActionRequestStatus
from world.scenes.constants import RoundStatus
from world.scenes.factories import SceneFactory
from world.scenes.models import SceneActionRequest
from world.scenes.tests.cast_test_helpers import grant_technique
from world.seeds.modifier_values import seed_level_seam_tables
from world.traits.factories import CheckSystemSetupFactory, StatTraitFactory
from world.traits.models import CheckOutcome
from world.vitals.constants import WoundKind
from world.vitals.models import CharacterVitals, Wound
from world.vitals.seeds import seed_survivability_content
from world.vitals.services import mend_wound, process_damage_consequences
from world.vitals.wounds import choose_mend_wound, healable_left, is_open, record_minor_damage

MAX_HEALTH = 80


@override_settings(SEED_SAMPLE_CONTENT=True)
class FightWoundsScenario(SeededLevelLadderMixin, JourneyCase):
    """Garrick in a fight at round 1; each test varies the round and the hits."""

    encounter_pk: int
    garrick_pk: int
    failure_pk: int
    success_pk: int
    aldo_pk: int
    brin_pk: int
    scene_pk: int
    field_mend_pk: int
    field_dressing_pk: int

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        # The check system's own outcomes and ranks; a heal reads its amount from the healing
        # range at its level (#5424).
        CheckSystemSetupFactory.create()
        seed_level_seam_tables()
        seed_survivability_content()
        room = cls.make_room("The Gatehouse")
        garrick = cls.make_player("Garrick", room=room)
        CharacterVitals.objects.create(
            character_sheet=garrick.sheet_data,
            health=MAX_HEALTH,
            max_health=MAX_HEALTH,
            base_max_health=MAX_HEALTH,
        )
        encounter = CombatEncounterFactory(room=room, status=RoundStatus.RESOLVING, round_number=1)
        CombatParticipantFactory(encounter=encounter, character_sheet=garrick.sheet_data)
        cls.encounter_pk = encounter.pk
        cls.garrick_pk = garrick.sheet_data.pk
        cls.failure_pk = CheckOutcome.objects.get(name="Failure").pk
        cls.success_pk = CheckOutcome.objects.get(name="Success").pk
        cls.scene_pk = SceneFactory(room=room).pk
        cls.build_the_healers(room)
        # The class holds keys only; nothing built above may be handed to a test warm.
        flush_cache()

    @classmethod
    def build_the_healers(cls, room) -> None:
        """Aldo (a cast, Field Mend) and Brin (a scene treatment, Field Dressing), in the room."""
        torn_shoulder = ConditionTemplateFactory(name="Torn Shoulder")
        field_mend = TreatmentTemplateFactory(
            name="Field Mend Treatment",
            target_kind=TreatmentTargetKind.PRIMARY,
            target_condition=torn_shoulder,
            check_type=CheckTypeFactory(),
            target_difficulty_level=0,
            scene_required=False,
            once_per_scene_per_helper=False,
            once_per_wound_per_helper=True,
            mend_on_success=5,
        )
        check_type = CheckTypeFactory()
        CheckTypeTraitFactory(check_type=check_type, trait=StatTraitFactory(), weight=1)
        technique = TechniqueFactory(
            name="Field Mend",
            gift=GiftFactory(),
            anima_cost=1,
            effect_type=BinaryEffectTypeFactory(),
            damage_profile=False,
            action_template=ActionTemplateFactory(check_type=check_type),
        )
        TechniqueTreatment.objects.create(
            technique=technique,
            treatment_template=field_mend,
            target_kind=ConditionTargetKind.ALLY,
            minimum_success_level=1,
        )
        # Costing anima makes it a magical treatment: it heals to the share, with no first-aid cap.
        dressing = TreatmentTemplateFactory(
            name="Field Dressing",
            target_kind=TreatmentTargetKind.PRIMARY,
            target_condition=torn_shoulder,
            check_type=CheckTypeFactory(),
            target_difficulty_level=0,
            scene_required=False,
            once_per_scene_per_helper=False,
            once_per_wound_per_helper=True,
            anima_cost=1,
            mend_on_success=500,
        )
        for name in ("Aldo", "Brin"):
            healer = cls.make_player(name, room=room)
            CharacterAnimaFactory(character=healer.sheet_data, current=30, maximum=40)
            CharacterVitals.objects.create(
                character_sheet=healer.sheet_data,
                health=MAX_HEALTH,
                max_health=MAX_HEALTH,
                base_max_health=MAX_HEALTH,
            )
            setattr(cls, f"{name.lower()}_pk", healer.pk)
            grant_technique(healer.sheet_data.primary_persona, technique)
        cls.field_mend_pk = technique.pk
        cls.field_dressing_pk = dressing.pk

    # -- reading the scenario back ---------------------------------------------------

    def garrick(self) -> CharacterSheet:
        return CharacterSheet.objects.get(pk=self.garrick_pk)

    def encounter(self) -> CombatEncounter:
        return CombatEncounter.objects.get(pk=self.encounter_pk)

    def in_round(self, number: int, *, status: str = RoundStatus.RESOLVING) -> None:
        fight = self.encounter()
        fight.round_number = number
        fight.status = status
        fight.save(update_fields=["round_number", "status"])

    def hit(self, amount: int, *, outcome_pk: int | None = None) -> None:
        """Garrick takes ``amount``: health first, then the consequences, as every source does."""
        vitals = CharacterVitals.objects.get(character_sheet=self.garrick())
        vitals.health = MAX_HEALTH - amount
        vitals.save(update_fields=["health"])
        if outcome_pk is None:
            process_damage_consequences(self.garrick(), amount, None)
            return
        from world.traits.models import CheckOutcome

        with force_check_outcome(CheckOutcome.objects.get(pk=outcome_pk)):
            process_damage_consequences(self.garrick(), amount, None)

    def wounds(self, kind: str) -> list[Wound]:
        return list(Wound.objects.filter(character_sheet=self.garrick(), kind=kind))

    def minor_wound(self) -> Wound:
        [wound] = self.wounds(WoundKind.MINOR)
        return wound

    def mended_with_a_huge_heal(self, wound: Wound) -> int:
        vitals = CharacterVitals.objects.get(character_sheet=self.garrick())
        vitals.health = 1
        vitals.save(update_fields=["health"])
        return mend_wound(CharacterSheetFactory(), self.garrick(), wound, amount=500)

    def healer(self, pk: int):
        return CharacterSheet.objects.get(pk=pk).character

    def garrick_health(self) -> int:
        return CharacterVitals.objects.get(character_sheet=self.garrick()).health

    def set_garrick_health(self, health: int) -> None:
        vitals = CharacterVitals.objects.get(character_sheet=self.garrick())
        vitals.health = health
        vitals.save(update_fields=["health"])

    def casts_field_mend_on_garrick(self, healer_pk: int):
        """A healer casts Field Mend on the web seam; the cast roll succeeds."""
        caster = self.healer(healer_pk)
        with (
            force_every_check_outcome(CheckOutcome.objects.get(pk=self.success_pk)),
            self.captureOnCommitCallbacks(execute=True),
        ):
            return self.web(
                caster,
                "cast_technique",
                technique_id=self.field_mend_pk,
                target_persona_id=self.garrick().primary_persona.pk,
                confirm_soulfray_risk=True,
            )

    def brin_offers_field_dressing(self, wound: Wound):
        """Brin asks, through the scene's REST seam, to dress one wound of Garrick's."""
        brin = self.healer(self.brin_pk)
        return self.api(self.account_of(brin)).post(
            reverse("sceneactionrequest-list"),
            {
                "scene": self.scene_pk,
                "initiator_persona": CharacterSheet.objects.get(pk=self.brin_pk).primary_persona.pk,
                "target_persona": self.garrick().primary_persona.pk,
                "action_key": "treat_condition",
                "treatment_id": self.field_dressing_pk,
                "target_wound_id": wound.pk,
            },
            format="json",
            headers={"X-Character-ID": str(brin.pk)},
        )

    def garrick_accepts(self, offer_pk: int):
        garrick = self.garrick().character
        with (
            force_every_check_outcome(CheckOutcome.objects.get(pk=self.success_pk)),
            self.captureOnCommitCallbacks(execute=True),
        ):
            return self.api(self.account_of(garrick)).post(
                reverse("sceneactionrequest-respond", args=[offer_pk]),
                {"decision": "accept"},
                format="json",
                headers={"X-Character-ID": str(garrick.pk)},
            )

    # -- journeys -------------------------------------------------------------------

    def test_two_small_hits_make_one_minor_wound_and_a_big_one_a_major_wound(self) -> None:
        self.hit(12)
        self.hit(9)
        minor = self.minor_wound()
        self.assertEqual((minor.damage_taken, minor.created_round), (21, 1))
        self.assertIsNone(minor.condition_instance)

        self.in_round(2)
        self.hit(45, outcome_pk=self.failure_pk)
        [major] = self.wounds(WoundKind.MAJOR)
        self.assertEqual((major.damage_taken, major.created_round), (45, 2))
        self.assertIsNotNone(major.condition_instance)
        self.assertEqual(self.minor_wound().damage_taken, 21)

    def test_a_second_big_hit_is_its_own_wound(self) -> None:
        self.in_round(2)
        self.hit(45, outcome_pk=self.failure_pk)
        self.hit(41, outcome_pk=self.failure_pk)

        sizes = sorted(wound.damage_taken for wound in self.wounds(WoundKind.MAJOR))
        self.assertEqual(sizes, [41, 45])

    def test_a_minor_wound_heals_up_to_its_share_and_the_share_falls_each_round(self) -> None:
        self.hit(12)
        self.hit(9)

        self.in_round(2)
        self.assertEqual(healable_left(self.minor_wound()), 15)
        self.in_round(3)
        self.assertEqual(healable_left(self.minor_wound()), 14)
        self.in_round(5)
        self.assertEqual(healable_left(self.minor_wound()), 12)
        self.assertEqual(self.mended_with_a_huge_heal(self.minor_wound()), 12)

    def test_a_minor_wound_cannot_be_healed_in_the_round_it_fills(self) -> None:
        self.in_round(3)
        self.hit(8)
        filling = self.minor_wound()

        self.assertFalse(is_open(filling))
        self.assertIsNone(choose_mend_wound(self.garrick(), filling))

        self.in_round(4)
        self.assertTrue(is_open(self.minor_wound()))

    def test_a_big_hit_that_passes_its_wound_check_is_still_a_major_wound(self) -> None:
        self.in_round(2)
        self.hit(45, outcome_pk=self.success_pk)

        [major] = self.wounds(WoundKind.MAJOR)
        self.assertEqual(major.damage_taken, 45)
        self.assertIsNone(major.condition_instance)
        self.assertEqual(major.created_round, 2)

    def test_damage_before_round_one_lands_in_round_one(self) -> None:
        self.in_round(0)
        self.hit(7)

        self.assertEqual(self.minor_wound().created_round, 1)

    def test_a_heal_mends_the_wound_with_the_most_left_unless_one_is_named(self) -> None:
        self.hit(12)
        self.hit(9)
        self.in_round(2)
        self.hit(45, outcome_pk=self.failure_pk)
        self.in_round(3)
        [major] = self.wounds(WoundKind.MAJOR)
        minor = self.minor_wound()

        self.assertEqual(choose_mend_wound(self.garrick(), None), major)
        self.assertEqual(choose_mend_wound(self.garrick(), minor), minor)

    def test_a_named_wound_that_belongs_to_someone_else_falls_back_to_the_best(self) -> None:
        self.hit(12)
        self.hit(9)
        self.in_round(2)
        other = Wound.objects.create(
            character_sheet=CharacterSheetFactory(),
            kind=WoundKind.MAJOR,
            damage_taken=99,
        )

        self.assertEqual(choose_mend_wound(self.garrick(), other), self.minor_wound())

    def test_after_the_fight_ends_the_share_stays_at_the_last_rounds(self) -> None:
        self.hit(12)
        self.hit(9)

        self.in_round(4, status=RoundStatus.COMPLETED)

        # Four rounds in: 0.75 - 2 x 0.05 = 0.65 of 21. Ending the fight never restores 75%.
        self.assertEqual(healable_left(self.minor_wound()), 13)
        self.assertEqual(self.mended_with_a_huge_heal(self.minor_wound()), 13)

    def test_damage_outside_a_fight_or_to_a_body_with_no_sheet_makes_no_minor_wound(self) -> None:
        self.in_round(2, status=RoundStatus.COMPLETED)
        loner = CharacterSheetFactory()

        self.assertIsNone(record_minor_damage(loner, 10))
        self.assertIsNone(record_minor_damage(None, 10))
        self.assertIsNone(record_minor_damage(self.garrick(), 10))
        self.assertEqual(Wound.objects.count(), 0)

    def test_a_healer_tends_a_wound_once_and_another_healer_tops_it_up(self) -> None:
        self.watch(self.healer(self.aldo_pk), self.healer(self.brin_pk))
        self.in_round(2)
        self.hit(45, outcome_pk=self.failure_pk)
        self.in_round(3)
        [major] = self.wounds(WoundKind.MAJOR)
        self.assertEqual(healable_left(major), 33)
        self.set_garrick_health(10)

        first = self.casts_field_mend_on_garrick(self.aldo_pk)
        self.assertTrue(first.detail.success, first.detail.message)
        after_first = self.garrick_health()
        major.refresh_from_db()
        self.assertGreater(after_first, 10)
        self.assertEqual(major.health_mended_total, after_first - 10)
        self.assertEqual(
            TreatmentAttempt.objects.get(
                helper=CharacterSheet.objects.get(pk=self.aldo_pk)
            ).target_wound,
            major,
        )

        # Aldo's second heal on the same wound is refused and mends nothing.
        self.casts_field_mend_on_garrick(self.aldo_pk)
        self.assertEqual(self.garrick_health(), after_first)
        self.assertTold(self.healer(self.aldo_pk), "You have already tended that wound.")

        # Brin has not tended it, so Brin's heal tops it up, never past the share of 33.
        self.casts_field_mend_on_garrick(self.brin_pk)
        major.refresh_from_db()
        self.assertGreater(self.garrick_health(), after_first)
        self.assertLessEqual(major.health_mended_total, 33)

    def test_after_the_fight_a_scene_treatment_mends_at_most_the_share_it_last_had(self) -> None:
        self.hit(12)
        self.hit(9)
        minor = self.minor_wound()
        self.in_round(4, status=RoundStatus.COMPLETED)
        self.seed_social_engagement()
        self.set_garrick_health(1)

        offered = self.brin_offers_field_dressing(minor)
        self.assertEqual(offered.status_code, 201, offered.content)
        accepted = self.garrick_accepts(offered.json()["id"])
        self.assertEqual(accepted.status_code, 200, accepted.content)

        # Four rounds in the share is 0.65 of 21 (13), though the dressing offers 500.
        minor.refresh_from_db()
        self.assertEqual(minor.health_mended_total, 13)
        self.assertEqual(self.garrick_health(), 14)
        request = SceneActionRequest.objects.get(pk=offered.json()["id"])
        self.assertEqual(request.status, ActionRequestStatus.RESOLVED)
        self.assertEqual(request.target_wound, minor)

    def test_the_treat_panel_lists_a_wound_whose_condition_was_cured_even_at_full_health(
        self,
    ) -> None:
        self.in_round(2)
        self.hit(45, outcome_pk=self.failure_pk)
        self.in_round(3)
        [major] = self.wounds(WoundKind.MAJOR)
        remove_condition(self.garrick().character, major.condition_instance.condition)
        self.set_garrick_health(MAX_HEALTH)
        brin = self.healer(self.brin_pk)

        listed = self.api(self.account_of(brin)).get(
            reverse("treatment-candidate-list"),
            {"target_persona_id": self.garrick().primary_persona.pk},
            headers={"X-Character-ID": str(brin.pk)},
        )

        self.assertEqual(listed.status_code, 200, listed.content)
        rows = [c for c in listed.json()["candidates"] if c["target_effect_type"] == "wound"]
        self.assertEqual([row["wound"]["id"] for row in rows], [major.pk, major.pk])
        self.assertEqual(rows[0]["wound"]["healable_left"], 33)
        self.assertIsNone(rows[0]["target_effect"])
        major.refresh_from_db()
        self.assertIsNone(major.condition_instance)
        self.assertEqual(self.mended_with_a_huge_heal(major), 33)

    def test_the_treat_command_lists_the_wounds_and_offers_one(self) -> None:
        self.hit(12)
        self.hit(9)
        self.in_round(2)
        brin = self.healer(self.brin_pk)

        listed = self.telnet(brin, "treat Garrick")
        self.assertIn(
            "Field Dressing on Round 1 injuries (round 1, size 21, can still heal 15)", listed
        )

        number = next(
            line.split(".")[0] for line in listed.splitlines() if "Field Dressing on" in line
        )
        offered = self.telnet(brin, f"treat Garrick {number}")
        self.assertIn("You offer to treat Garrick for Round 1 injuries", offered)
        self.assertEqual(SceneActionRequest.objects.get().target_wound, self.minor_wound())
