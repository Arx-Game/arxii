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

Cade is in the fight beside Garrick, with Field Mend. He declares the heal in the round's
declaration phase and names the wound, the way the web client's wound picker does, and the
round resolves it. Mallory is in another room and in no fight: she may not read Garrick's wounds.
"""

from __future__ import annotations

from django.test import override_settings, tag
from django.urls import reverse
from evennia.utils.idmapper.models import flush_cache

from actions.constants import ActionBackend
from actions.errors import ActionDispatchError
from actions.factories import ActionTemplateFactory
from actions.player_interface import dispatch_player_action
from actions.types import ActionRef
from integration_tests.harness import JourneyCase
from world.character_sheets.factories import CharacterSheetFactory
from world.character_sheets.models import CharacterSheet
from world.checks.factories import CheckTypeFactory, CheckTypeTraitFactory
from world.checks.test_helpers import (
    SeededLevelLadderMixin,
    force_check_outcome,
    force_every_check_outcome,
)
from world.combat.constants import ParticipantStatus
from world.combat.factories import (
    CombatEncounterFactory,
    CombatOpponentFactory,
    CombatParticipantFactory,
)
from world.combat.models import CombatEncounter, CombatRoundAction
from world.combat.services import resolve_round
from world.conditions.constants import TreatmentTargetKind
from world.conditions.factories import ConditionTemplateFactory, TreatmentTemplateFactory
from world.conditions.models import TreatmentAttempt
from world.conditions.services import remove_condition
from world.covenants.perks.context import SituationContext, SituationParams
from world.covenants.perks.evaluators import wound_source_affinity
from world.fatigue.constants import EffortLevel
from world.magic.factories import (
    AffinityFactory,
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
from world.scenes.models import Scene, SceneActionRequest
from world.scenes.tests.cast_test_helpers import grant_technique
from world.seeds.modifier_values import seed_level_seam_tables
from world.traits.factories import CheckSystemSetupFactory, StatTraitFactory
from world.traits.models import CheckOutcome
from world.vitals.constants import WoundKind
from world.vitals.models import CharacterVitals, Wound
from world.vitals.seeds import seed_survivability_content
from world.vitals.services import mend_wound, process_damage_consequences
from world.vitals.wounds import healable_left, is_open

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
    cade_pk: int
    mallory_pk: int
    garrick_participant_pk: int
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
        garrick_participant = CombatParticipantFactory(
            encounter=encounter, character_sheet=garrick.sheet_data
        )
        CombatOpponentFactory(encounter=encounter, name="Ogre", health=300, max_health=300)
        cls.garrick_participant_pk = garrick_participant.pk
        cls.encounter_pk = encounter.pk
        cls.garrick_pk = garrick.sheet_data.pk
        cls.failure_pk = CheckOutcome.objects.get(name="Failure").pk
        cls.success_pk = CheckOutcome.objects.get(name="Success").pk
        cls.scene_pk = SceneFactory(room=room).pk
        cls.build_the_healers(room)
        CombatParticipantFactory(
            encounter=encounter, character_sheet=CharacterSheet.objects.get(pk=cls.cade_pk)
        )
        cls.mallory_pk = cls.make_player("Mallory", room=cls.make_room("Elsewhere")).pk
        # The class holds keys only; nothing built above may be handed to a test warm.
        flush_cache()

    @classmethod
    def build_the_healers(cls, room) -> None:
        """Aldo and Cade (a cast, Field Mend) and Brin (a scene treatment, Field Dressing)."""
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
        for name in ("Aldo", "Brin", "Cade"):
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

    def casts_field_mend_on_garrick(self, healer_pk: int, **extra: object):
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
                **extra,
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

    def cade_declares_field_mend(self, **wound_kwargs: int):
        """Cade declares Field Mend at Garrick through the web client's combat dispatch."""
        ref = ActionRef(
            backend=ActionBackend.COMBAT, technique_id=self.field_mend_pk, action_slot="focused"
        )
        return dispatch_player_action(
            self.healer(self.cade_pk),
            ref,
            {
                "effort_level": EffortLevel.MEDIUM,
                "focused_ally_target_id": self.garrick_participant_pk,
                **wound_kwargs,
            },
        )

    def the_round_resolves(self) -> None:
        with force_every_check_outcome(CheckOutcome.objects.get(pk=self.success_pk)):
            resolve_round(self.encounter())

    def assertTheTableSawTheHeal(self) -> None:  # noqa: N802 - unittest style
        """Cade and Garrick were pushed the round's heal lines: the declaration, then the act."""
        for who in (self.healer(self.cade_pk), self.garrick().character):
            self.assertShownRow(who, "Field Mend at Garrick")
            self.assertShownRow(who, "Cade uses Field Mend.")

    def wounds_listed_for(self, requester_pk: int):
        """The wound list as the picker reads it: the endpoint, as ``requester`` plays."""
        requester = self.healer(requester_pk)
        return self.api(self.account_of(requester)).get(
            reverse("vitals:wound-list"),
            {"participant": self.garrick_participant_pk},
            headers={"X-Character-ID": str(requester.pk)},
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

    def test_after_the_fight_ends_the_share_stays_at_the_last_rounds(self) -> None:
        self.hit(12)
        self.hit(9)

        self.in_round(4, status=RoundStatus.COMPLETED)

        # Four rounds in: 0.75 - 2 x 0.05 = 0.65 of 21. Ending the fight never restores 75%.
        self.assertEqual(healable_left(self.minor_wound()), 13)
        self.assertEqual(self.mended_with_a_huge_heal(self.minor_wound()), 13)

    def test_a_healer_tends_a_wound_once_and_another_healer_tops_it_up(self) -> None:
        self.watch(self.healer(self.aldo_pk), self.healer(self.brin_pk), self.garrick().character)
        self.in_round(2)
        self.hit(45, outcome_pk=self.failure_pk)
        self.in_round(3)
        [major] = self.wounds(WoundKind.MAJOR)
        self.assertEqual(healable_left(major), 33)
        self.set_garrick_health(10)

        first = self.casts_field_mend_on_garrick(self.aldo_pk)
        self.assertTrue(first.detail.success, first.detail.message)
        self.assertShownRow(self.garrick().character, "Aldo casts Field Mend at Garrick: Success.")
        self.assertShownRow(self.healer(self.aldo_pk), "Aldo casts Field Mend at Garrick: Success.")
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
        self.assertShownRow(self.garrick().character, "Brin casts Field Mend at Garrick: Success.")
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
        brin = self.healer(self.brin_pk)
        self.watch(brin, self.garrick().character)

        offered = self.brin_offers_field_dressing(minor)
        self.assertEqual(offered.status_code, 201, offered.content)
        accepted = self.garrick_accepts(offered.json()["id"])
        self.assertEqual(accepted.status_code, 200, accepted.content)
        for who in (self.garrick().character, brin):
            self.assertShownRow(
                who, "Brin applies Field Dressing to Garrick. The treatment takes hold."
            )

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
        offered = self.telnet(brin, f"treat Garrick={number}")
        self.assertIn("You offer to treat Garrick for Round 1 injuries", offered)
        self.assertEqual(SceneActionRequest.objects.get().target_wound, self.minor_wound())

    # -- naming a wound in a fight ---------------------------------------------------

    def garrick_hurt_in_every_round(self) -> tuple[Wound, Wound]:
        """Round 1 hits of 12 and 9, round 2 hits of 45 and 41, round 3 a hit of 8 (the spec's
        Verification 7), then the fight is in round 3. Returns the 45 wound and the minor wound."""
        self.hit(12)
        self.hit(9)
        self.in_round(2)
        self.hit(45, outcome_pk=self.failure_pk)
        self.hit(41, outcome_pk=self.failure_pk)
        self.in_round(3)
        self.hit(8)
        big = Wound.objects.get(character_sheet=self.garrick(), damage_taken=45)
        return big, Wound.objects.get(
            character_sheet=self.garrick(), kind=WoundKind.MINOR, created_round=1
        )

    def test_a_declared_heal_mends_the_wound_it_names_not_the_one_with_most_left(self) -> None:
        big, minor = self.garrick_hurt_in_every_round()
        self.in_round(4, status=RoundStatus.DECLARING)
        self.set_garrick_health(10)
        self.assertGreater(healable_left(big), healable_left(minor))
        self.watch(self.healer(self.cade_pk), self.garrick().character)

        declared = self.cade_declares_field_mend(focused_wound_id=minor.pk)

        self.assertTrue(declared.deferred, declared)
        action = CombatRoundAction.objects.get(
            participant__character_sheet_id=self.cade_pk, round_number=4
        )
        self.assertEqual(action.focused_wound, minor)
        self.assertNotShownRow(self.garrick().character, "Cade uses Field Mend.")
        self.the_round_resolves()
        self.assertTheTableSawTheHeal()
        minor.refresh_from_db()
        big.refresh_from_db()
        self.assertGreater(minor.health_mended_total, 0)
        self.assertEqual(big.health_mended_total, 0)
        self.assertEqual(self.garrick_health(), 10 + minor.health_mended_total)

    def test_a_declared_heal_naming_no_wound_mends_the_one_with_most_left(self) -> None:
        big, minor = self.garrick_hurt_in_every_round()
        self.in_round(4, status=RoundStatus.DECLARING)
        self.set_garrick_health(10)
        self.watch(self.healer(self.cade_pk), self.garrick().character)

        self.cade_declares_field_mend()
        self.the_round_resolves()

        self.assertTheTableSawTheHeal()
        big.refresh_from_db()
        minor.refresh_from_db()
        self.assertGreater(big.health_mended_total, 0)
        self.assertEqual(minor.health_mended_total, 0)

    def test_a_wound_that_closes_before_the_round_resolves_falls_back_to_the_best(self) -> None:
        big, minor = self.garrick_hurt_in_every_round()
        self.in_round(4, status=RoundStatus.DECLARING)
        self.set_garrick_health(10)
        self.watch(self.healer(self.cade_pk), self.garrick().character)
        self.cade_declares_field_mend(focused_wound_id=minor.pk)
        # Another healer takes the last of the minor wound's share before the round resolves.
        minor.health_mended_total += healable_left(minor)
        minor.save(update_fields=["health_mended_total"])

        self.the_round_resolves()

        self.assertTheTableSawTheHeal()
        big.refresh_from_db()
        self.assertGreater(big.health_mended_total, 0)

    def test_a_declaration_naming_a_wound_it_cannot_mend_is_refused(self) -> None:
        big, _minor = self.garrick_hurt_in_every_round()
        filling = Wound.objects.get(character_sheet=self.garrick(), created_round=3)
        spent = Wound.objects.create(
            character_sheet=self.garrick(),
            kind=WoundKind.MAJOR,
            damage_taken=50,
            health_mended_total=37,
        )
        aldos = Wound.objects.create(
            character_sheet=CharacterSheet.objects.get(pk=self.aldo_pk),
            kind=WoundKind.MAJOR,
            damage_taken=50,
        )
        self.in_round(3, status=RoundStatus.DECLARING)
        expected = {
            "not theirs": (aldos, "That is not a valid target."),
            "nothing left": (spent, "That cannot be done now."),
            "still filling": (filling, "That cannot be done now."),
        }

        for label, (wound, message) in expected.items():
            with self.subTest(label), self.assertRaises(ActionDispatchError) as refused:
                self.cade_declares_field_mend(focused_wound_id=wound.pk)
            self.assertEqual(refused.exception.user_message, message)
        with self.assertRaises(ActionDispatchError) as refused:
            dispatch_player_action(
                self.healer(self.cade_pk),
                ActionRef(
                    backend=ActionBackend.COMBAT,
                    technique_id=self.field_mend_pk,
                    action_slot="focused",
                ),
                {"effort_level": EffortLevel.MEDIUM, "focused_wound_id": big.pk},
            )
        self.assertEqual(refused.exception.user_message, "Choose a target first.")
        with self.assertRaises(ActionDispatchError) as refused:
            self.cade_declares_field_mend(focused_wound_id=0)
        self.assertEqual(refused.exception.user_message, "That is not a valid target.")
        self.assertFalse(CombatRoundAction.objects.filter(round_number=3).exists())

    def test_the_wound_list_shows_each_wound_with_its_size_and_what_can_still_be_healed(
        self,
    ) -> None:
        self.garrick_hurt_in_every_round()

        listed = self.wounds_listed_for(self.cade_pk)

        self.assertEqual(listed.status_code, 200, listed.content)
        rows = [
            (
                row["kind"],
                row["created_round"],
                row["damage_taken"],
                row["healable_left"],
                row["heals_next_round"],
            )
            for row in listed.json()["results"]
        ]
        self.assertEqual(
            rows,
            [
                ("major", 2, 45, 33, False),
                ("major", 2, 41, 30, False),
                ("minor", 1, 21, 14, False),
                ("minor", 3, 8, 6, True),
            ],
        )
        # The web wound picker reads exactly these fields, so the payload shape is pinned.
        for row in listed.json()["results"]:
            self.assertEqual(
                set(row),
                {
                    "id",
                    "kind",
                    "created_round",
                    "damage_taken",
                    "healable_left",
                    "heals_next_round",
                },
            )

    def test_the_wound_list_is_open_to_the_people_at_the_table_and_no_one_else(self) -> None:
        self.garrick_hurt_in_every_round()

        # Brin stands in the Gatehouse scene's room but not in the fight; Mallory is in neither.
        self.assertEqual(self.wounds_listed_for(self.brin_pk).status_code, 200)
        self.assertEqual(self.wounds_listed_for(self.garrick_pk).status_code, 200)
        self.assertEqual(self.wounds_listed_for(self.mallory_pk).status_code, 403)

        # Mallory, in another room, is let in once she is in Garrick's fight, and out again
        # when she flees it.
        mallory = CombatParticipantFactory(
            encounter=self.encounter(),
            character_sheet=CharacterSheet.objects.get(pk=self.mallory_pk),
        )
        self.assertEqual(self.wounds_listed_for(self.mallory_pk).status_code, 200)
        mallory.status = ParticipantStatus.FLED
        mallory.save(update_fields=["status"])
        self.assertEqual(self.wounds_listed_for(self.mallory_pk).status_code, 403)

    def test_the_wound_list_needs_a_patient_and_a_character_of_the_players(self) -> None:
        self.garrick_hurt_in_every_round()
        cade = self.healer(self.cade_pk)
        client = self.api(self.account_of(cade))

        no_patient = client.get(
            reverse("vitals:wound-list"), headers={"X-Character-ID": str(cade.pk)}
        )
        no_header = client.get(
            reverse("vitals:wound-list"), {"participant": self.garrick_participant_pk}
        )
        not_his = client.get(
            reverse("vitals:wound-list"),
            {"participant": self.garrick_participant_pk},
            headers={"X-Character-ID": str(self.garrick().pk)},
        )
        no_such_participant = client.get(
            reverse("vitals:wound-list"),
            {"participant": self.garrick_participant_pk + 1000},
            headers={"X-Character-ID": str(cade.pk)},
        )

        self.assertEqual(no_patient.status_code, 400)
        # With no header the request acts as the saved selection, who is Cade (#5593).
        self.assertEqual(no_header.status_code, 200, no_header.content)
        self.assertEqual(no_header.json(), self.wounds_listed_for(self.cade_pk).json())
        self.assertEqual(not_his.status_code, 403)
        self.assertEqual(no_such_participant.status_code, 403)

    # -- the telnet verbs ------------------------------------------------------------

    def test_the_wounds_command_lists_each_wound_by_the_number_a_cast_takes(self) -> None:
        self.garrick_hurt_in_every_round()

        listed = self.telnet(self.healer(self.cade_pk), "wounds Garrick")

        self.assertEqual(
            listed.splitlines(),
            [
                "Wounds on Garrick:",
                "1. Major wound (round 2, size 45, can still heal 33)",
                "2. Major wound (round 2, size 41, can still heal 30)",
                "3. Round 1 injuries (round 1, size 21, can still heal 14)",
                "4. Round 3 injuries (round 3, size 8, heals next round)",
            ],
        )
        self.assertNotIn("Torn Shoulder", listed)

    def test_the_wounds_command_is_open_to_the_table_and_refuses_everyone_else(self) -> None:
        self.garrick_hurt_in_every_round()
        brin = self.healer(self.brin_pk)
        mallory = self.healer(self.mallory_pk)

        self.assertIn("Major wound", self.telnet(brin, "wounds Garrick"))
        self.assertIn("Major wound", self.telnet(self.garrick().character, "wounds Garrick"))
        # With the scene over, Brin is in the room but at no table with Garrick.
        for scene in Scene.objects.filter(is_active=True):
            scene.is_active = False
            scene.save(update_fields=["is_active"])
        self.assertEqual(self.telnet(brin, "wounds Garrick"), "'Garrick' not found.")
        self.assertIn("Major wound", self.telnet(self.healer(self.cade_pk), "wounds Garrick"))
        # Mallory stands in another room, so she cannot even find Garrick to look at.
        self.assertIn("'Garrick' not found.", self.telnet(mallory, "wounds Garrick"))
        self.assertIn("wounds <target>", self.telnet(self.healer(self.cade_pk), "wounds"))
        # The ogre is in the room but is not a person, so the shared not-found line answers.
        self.assertEqual(
            self.telnet(self.healer(self.cade_pk), "wounds Ogre"),
            "'Ogre' not found.",
        )

    def test_a_character_with_no_wound_a_heal_can_reach_says_so(self) -> None:
        told = self.telnet(self.healer(self.cade_pk), "wounds Garrick")

        self.assertEqual(told, "Wounds on Garrick:\nNone.")

    def cade_casts_field_mend(self, tail: str) -> str:
        return self.telnet(self.healer(self.cade_pk), f"cast Field Mend at Garrick{tail}")

    def test_a_cast_naming_a_wound_number_mends_that_wound(self) -> None:
        big, minor = self.garrick_hurt_in_every_round()
        self.in_round(3, status=RoundStatus.DECLARING)
        self.set_garrick_health(10)
        self.watch(self.garrick().character)

        told = self.cade_casts_field_mend(" wound=3")

        self.assertEqual(told, "You ready your action for this round.")
        action = CombatRoundAction.objects.get(
            participant__character_sheet_id=self.cade_pk, round_number=3
        )
        self.assertEqual(action.focused_wound, minor)
        self.the_round_resolves()
        self.assertTheTableSawTheHeal()
        big.refresh_from_db()
        minor.refresh_from_db()
        self.assertGreater(minor.health_mended_total, 0)
        self.assertEqual(big.health_mended_total, 0)

    def test_a_cast_naming_no_wound_mends_the_one_with_the_most_left(self) -> None:
        big, minor = self.garrick_hurt_in_every_round()
        self.in_round(3, status=RoundStatus.DECLARING)
        self.set_garrick_health(10)

        told = self.cade_casts_field_mend("")

        self.assertEqual(told, "You ready your action for this round.")
        action = CombatRoundAction.objects.get(
            participant__character_sheet_id=self.cade_pk, round_number=3
        )
        self.assertIsNone(action.focused_wound)
        self.the_round_resolves()
        big.refresh_from_db()
        minor.refresh_from_db()
        self.assertGreater(big.health_mended_total, 0)
        self.assertEqual(minor.health_mended_total, 0)

    def test_a_cast_naming_a_wound_it_cannot_take_is_refused_and_declares_nothing(self) -> None:
        self.garrick_hurt_in_every_round()
        self.in_round(3, status=RoundStatus.DECLARING)
        refused = {
            " wound=9": "That is not a valid target.",
            " wound=0": "'wound' must be a whole number of 1 or more.",
            " wound=two": "'wound' must be a whole number of 1 or more.",
            " wound=4": "That cannot be done now.",
        }

        for tail, message in refused.items():
            with self.subTest(tail):
                self.assertIn(message, self.cade_casts_field_mend(tail))
        self.assertIn(
            "Choose a target first.",
            self.telnet(self.healer(self.cade_pk), "cast Field Mend wound=1"),
        )
        self.assertFalse(CombatRoundAction.objects.filter(round_number=3).exists())

    def test_a_scene_cast_naming_a_wound_it_cannot_take_is_refused_by_the_shared_lines(
        self,
    ) -> None:
        big, _minor = self.garrick_hurt_in_every_round()
        self.in_round(5, status=RoundStatus.COMPLETED)
        self.set_garrick_health(10)
        spent = Wound.objects.create(
            character_sheet=self.garrick(),
            kind=WoundKind.MAJOR,
            damage_taken=50,
            health_mended_total=37,
        )
        aldos = Wound.objects.create(
            character_sheet=CharacterSheet.objects.get(pk=self.aldo_pk),
            kind=WoundKind.MAJOR,
            damage_taken=50,
        )
        expected = {
            "not theirs": (aldos.pk, "That is not a valid target."),
            "no such wound": (0, "That is not a valid target."),
            "nothing left": (spent.pk, "That cannot be done now."),
        }

        for label, (wound_pk, message) in expected.items():
            with self.subTest(label):
                refused = self.casts_field_mend_on_garrick(self.cade_pk, focused_wound_id=wound_pk)
                self.assertFalse(refused.detail.success)
                self.assertEqual(refused.detail.message, message)
        self.assertEqual(self.garrick_health(), 10)
        big.refresh_from_db()
        self.assertEqual(big.health_mended_total, 0)

    def test_a_scene_cast_after_the_fight_mends_the_wound_it_names(self) -> None:
        big, minor = self.garrick_hurt_in_every_round()
        self.in_round(5, status=RoundStatus.COMPLETED)
        self.set_garrick_health(10)
        self.assertGreater(healable_left(big), healable_left(minor))
        # Garrick is addressable in the scene once he has posed.
        self.telnet(self.garrick().character, "pose leans on his spear, bleeding.")

        with (
            force_every_check_outcome(CheckOutcome.objects.get(pk=self.success_pk)),
            self.captureOnCommitCallbacks(execute=True),
        ):
            told = self.cade_casts_field_mend(" wound=3")

        self.assertEqual(told, "Your technique resolves.")
        for who in (self.healer(self.cade_pk), self.garrick().character):
            self.assertShownRow(who, "Cade casts Field Mend at Garrick: Success.")
        big.refresh_from_db()
        minor.refresh_from_db()
        self.assertGreater(minor.health_mended_total, 0)
        self.assertEqual(big.health_mended_total, 0)

    @tag("regression")
    def test_a_perk_about_a_wounds_affinity_answers_only_a_wound_garrick_still_carries(
        self,
    ) -> None:
        """Regression for #5436. A healer's perk that answers a wound by the affinity that made
        it holds while Garrick's round 1 injuries can still be healed and stops holding once
        they are mended; before the fix it held for every wound he had ever taken."""
        abyss = AffinityFactory(name="Wound Source Abyss")
        self.in_round(1)
        self.hit(12)
        wound = self.minor_wound()
        wound.source_affinity = abyss
        wound.save(update_fields=["source_affinity"])
        self.in_round(2)
        context = SituationContext(
            holder=self.garrick(), subject=self.garrick(), target=self.garrick(), resolution=None
        )
        params = SituationParams(affinity=abyss)
        self.assertTrue(wound_source_affinity(context, params))

        self.mended_with_a_huge_heal(Wound.objects.get(pk=wound.pk))

        self.assertEqual(healable_left(Wound.objects.get(pk=wound.pk)), 0)
        self.assertFalse(wound_source_affinity(context, params))
