"""Journeys through the conditions a character carries (#3657, tranche 1 pilot).

Each journey types what a player types, or sends what the web client sends,
and asserts what the player was told. The die is pinned (``ROLL_WELL``): the
roll is the one thing a journey cannot drive and still be a journey.
"""

from __future__ import annotations

from unittest.mock import patch

from django.test import override_settings, tag
from django.urls import reverse

from evennia_extensions.models import RoomProfile
from integration_tests.harness import AdminJourneyCase, JourneyCase
from world.checks.factories import CheckTypeFactory
from world.checks.models import ConsequenceEffect
from world.checks.test_helpers import SeededLevelLadderMixin, force_check_outcome
from world.combat.factories import LethalDuelFactory, ThreatPoolEntryFactory, ThreatPoolFactory
from world.combat.models import CombatOpponentAction, CombatRoundAction
from world.combat.services import acknowledge_encounter_risk, resolve_round
from world.combat.test_helpers import seed_damage_levels
from world.conditions.constants import BreakFreeMode, DurationType, TreatmentTargetKind
from world.conditions.factories import (
    CapabilityTypeFactory,
    ConditionCapabilityEffectFactory,
    ConditionCategoryFactory,
    ConditionInstanceFactory,
    ConditionTemplateFactory,
    TreatmentTemplateFactory,
)
from world.conditions.models import BreathHoldDurationAward, ConditionInstance
from world.conditions.services import (
    apply_condition,
    get_breath_hold_config,
    has_condition,
    process_round_end,
)
from world.gm.constants import GMLevel
from world.gm.factories import GMProfileFactory
from world.locations.services import transfer_ownership
from world.magic.factories import (
    BerserkConditionTemplateFactory,
    CharacterAnimaFactory,
    ResonanceFactory,
    RestoreToSenseActionTemplateFactory,
    ensure_conversion_pairs,
)
from world.room_features.models import DefenseProgressionDetails
from world.scenes.action_constants import ActionRequestStatus
from world.scenes.action_models import SceneActionRequest
from world.scenes.factories import PersonaFactory, SceneFactory, SceneParticipationFactory
from world.scenes.models import Interaction, Scene
from world.seeds.game_content.social import SocialContent
from world.traits.factories import CheckSystemSetupFactory
from world.traits.models import CheckOutcome
from world.vitals.constants import SLEEPING_CONDITION_NAME, WOUND_CRIPPLING_NAME, WoundKind
from world.vitals.models import CharacterVitals, Wound
from world.vitals.seeds import seed_survivability_content

# A roll of 95 lands in the top band of every chart CheckSystemSetupFactory builds.
ROLL_WELL = patch("world.checks.services.random.randint", return_value=95)
# A roll of 1 lands in the bottom band.
ROLL_BADLY = patch("world.checks.services.random.randint", return_value=1)


def severity_of(instance: ConditionInstance) -> int:
    """The severity the database holds (``refresh_from_db`` is a no-op on idmapper rows)."""
    return ConditionInstance.objects.filter(pk=instance.pk).values_list("severity", flat=True).get()


def feed_of(scene: Scene) -> list[str]:
    """What the scene's feed shows, oldest first. Outcome and narration lines are
    recorded here and pushed to connected sessions; a harness character has no
    session, so the feed row is the player-facing copy a journey can read."""
    rows = Interaction.objects.filter(scene=scene).order_by("pk")
    return list(rows.values_list("content", flat=True))


def fresh_check_system() -> None:
    """Outcomes and charts for the roll (the chart cache is emptied between tests)."""
    CheckSystemSetupFactory.create()


#: The rounds a Success on the breath roll buys, and the condition's own default.
ROUNDS_HELD = 2


class ShakingOffACharm(JourneyCase):
    """Ysmay is under a charm that alters her behavior and fights it off herself."""

    def setUp(self) -> None:
        super().setUp()
        fresh_check_system()
        self.room = self.make_room("The Lantern")
        self.ysmay = self.make_player("Ysmay", room=self.room)
        self.hobb = self.make_player("Hobb", room=self.room)
        self.watch(self.hobb)
        charm = ConditionTemplateFactory(
            name="Honeyed Words",
            category=ConditionCategoryFactory(name="Charm", alters_behavior=True),
            break_free_mode=BreakFreeMode.SELF_INITIATED,
            break_free_check_type=CheckTypeFactory(name="Resolve"),
            break_free_difficulty_tenths=20,
        )
        self.charm = ConditionInstanceFactory(target=self.ysmay, condition=charm, severity=3)

    def test_she_pushes_back_and_the_hold_weakens(self) -> None:
        with ROLL_WELL:
            told = self.telnet(self.ysmay, "breakfree")
        self.assertIn("You push back against the effect, weakening its hold.", told)
        self.assertEqual(severity_of(self.charm), 2)
        self.assertNotTold(self.hobb, "weakening its hold")

    def test_a_second_try_at_once_is_refused(self) -> None:
        with ROLL_WELL:
            self.telnet(self.ysmay, "breakfree")
        told = self.telnet(self.ysmay, "breakfree")
        self.assertRegex(
            told, r"That cannot be done now\. Break Free is still on cooldown for (59|60) seconds\."
        )
        self.assertEqual(severity_of(self.charm), 2)

    def test_in_a_scene_round_a_second_try_waits_for_the_next_turn(self) -> None:
        """A turn has no clock to count, so the refusal says the try is spent this turn."""
        SceneFactory(
            room=self.room,
            participants=[self.account_of(self.ysmay), self.account_of(self.hobb)],
        )
        self.assertEqual(self.web(self.ysmay, "start_round").detail.message, "A round begins.")
        with ROLL_WELL:
            self.telnet(self.ysmay, "breakfree")
        told = self.telnet(self.ysmay, "breakfree")
        self.assertIn("That cannot be done now. Break Free has already been tried this turn.", told)
        self.assertEqual(severity_of(self.charm), 2)

    def test_with_nothing_to_fight_he_is_told_so(self) -> None:
        self.assertIn("You have nothing you can fight off.", self.telnet(self.hobb, "breakfree"))

    def test_a_friend_rallies_her_and_her_next_attempt_carries_it(self) -> None:
        with ROLL_WELL:
            told = self.telnet(self.hobb, "rally Ysmay")
        self.assertIn("You rally Ysmay. Ysmay is readier to break free.", told)
        self.assertEqual(severity_of(self.charm), 3)
        # A second rally waits a minute; her own try is counted apart and goes at once.
        told = self.telnet(self.hobb, "rally Ysmay")
        self.assertRegex(
            told, r"That cannot be done now\. Rally is still on cooldown for (59|60) seconds\."
        )
        with ROLL_WELL:
            told = self.telnet(self.ysmay, "breakfree")
        self.assertIn("You push back against the effect, weakening its hold.", told)
        self.assertEqual(severity_of(self.charm), 2)

    def test_rallying_someone_with_nothing_to_fight(self) -> None:
        told = self.telnet(self.ysmay, "rally Hobb")
        self.assertIn("They don't seem to be fighting anything.", told)


class ShakingOffAResonanceConflict(JourneyCase):
    """Ysmay carries a self-shakeable condition (Resonance Conflict's category).

    The category sets ``self_shakeable`` and not ``alters_behavior``: she can
    ``breakfree`` and be rallied, and she stays in control throughout.
    """

    def setUp(self) -> None:
        super().setUp()
        fresh_check_system()
        self.room = self.make_room("The Lantern")
        self.ysmay = self.make_player("Ysmay", room=self.room)
        self.hobb = self.make_player("Hobb", room=self.room)
        self.watch(self.hobb)
        self.conflict = ConditionTemplateFactory(
            name="Test Conflict",
            category=ConditionCategoryFactory(
                name="Conflict", alters_behavior=False, self_shakeable=True
            ),
            break_free_mode=BreakFreeMode.SELF_INITIATED,
            break_free_check_type=CheckTypeFactory(name="Focus"),
            break_free_difficulty_tenths=20,
        )
        self.held = ConditionInstanceFactory(target=self.ysmay, condition=self.conflict, severity=3)

    def test_she_shakes_it_off_and_never_leaves_control(self) -> None:
        self.assertTrue(self.ysmay.sheet_data.in_control)
        with ROLL_WELL:
            told = self.telnet(self.ysmay, "breakfree")
        self.assertIn("You push back against the effect, weakening its hold.", told)
        self.assertEqual(severity_of(self.held), 2)
        self.assertTrue(self.ysmay.sheet_data.in_control)

    def test_a_friend_rallies_her_and_her_next_attempt_carries_it(self) -> None:
        with ROLL_WELL:
            told = self.telnet(self.hobb, "rally Ysmay")
        self.assertIn("You rally Ysmay. Ysmay is readier to break free.", told)
        self.assertEqual(severity_of(self.held), 3)
        self.assertTrue(self.ysmay.sheet_data.in_control)
        # A second rally waits a minute; her own try is counted apart and goes at once.
        told = self.telnet(self.hobb, "rally Ysmay")
        self.assertRegex(
            told, r"That cannot be done now\. Rally is still on cooldown for (59|60) seconds\."
        )
        with ROLL_WELL:
            told = self.telnet(self.ysmay, "breakfree")
        self.assertIn("You push back against the effect, weakening its hold.", told)
        self.assertEqual(severity_of(self.held), 2)
        self.assertTrue(self.ysmay.sheet_data.in_control)


class StirringUpAResonanceConflict(JourneyCase):
    """An authored social action lays the condition on its target.

    Someone free of it gains it at the authored severity; someone already holding
    it keeps the higher of the two severities.

    No new code path: the Intimidate template's pool applies the condition to its
    target through the ordinary APPLY_CONDITION effect.
    """

    def setUp(self) -> None:
        super().setUp()
        content = SocialContent.create_all()
        self.seed_social_engagement()
        self.room = self.make_room("The Lantern")
        self.ysmay = self.make_player("Ysmay", room=self.room)
        self.hobb = self.make_player("Hobb", room=self.room)
        self.scene = SceneFactory(
            room=self.room,
            participants=[self.account_of(self.ysmay), self.account_of(self.hobb)],
        )
        self.conflict = ConditionTemplateFactory(
            name="Test Conflict",
            category=ConditionCategoryFactory(
                name="Conflict", alters_behavior=False, self_shakeable=True
            ),
            break_free_mode=BreakFreeMode.SELF_INITIATED,
            break_free_check_type=CheckTypeFactory(name="Focus"),
            break_free_difficulty_tenths=20,
        )
        # Staff point the Intimidate pool's condition effects at the conflict, at severity 2.
        pool = content.templates["intimidate"].consequence_pool
        self.repointed = 0
        for effect in ConsequenceEffect.objects.filter(
            consequence__pool_entries__pool=pool, condition_template__isnull=False
        ):
            effect.condition_template = self.conflict
            effect.condition_severity = 2
            effect.save()
            self.repointed += 1

    def stir(self) -> tuple[str, str]:
        """Ysmay intimidates Hobb and he accepts; what each of them was told."""
        intimidated = self.telnet(self.ysmay, "intimidate Hobb")
        with ROLL_WELL:
            accepted = self.telnet(self.hobb, "accept")
        return intimidated, accepted

    def held(self) -> ConditionInstance | None:
        return ConditionInstance.objects.filter(target=self.hobb, condition=self.conflict).first()

    def test_the_stir_lays_the_conflict_on_someone_free_of_it(self) -> None:
        self.assertGreater(self.repointed, 0)
        intimidated, accepted = self.stir()
        self.assertIn("You try to intimidate Hobb.", intimidated)
        self.assertIn("You accept the action against you.", accepted)
        held = self.held()
        self.assertIsNotNone(held)
        self.assertEqual(severity_of(held), 2)
        self.assertTrue(self.hobb.sheet_data.in_control)

    def test_being_stirred_never_lowers_the_hold_and_he_can_still_shake_it(self) -> None:
        held = ConditionInstanceFactory(target=self.hobb, condition=self.conflict, severity=3)
        self.stir()
        # The stir's authored severity is 2; the higher severity wins, so the hold stays 3.
        self.assertEqual(severity_of(held), 3)
        self.assertTrue(self.hobb.sheet_data.in_control)
        with ROLL_WELL:
            told = self.telnet(self.hobb, "breakfree")
        self.assertIn("You push back against the effect, weakening its hold.", told)
        self.assertEqual(severity_of(held), 2)


class TreatingAFeverAtTheClinic(JourneyCase):
    """Hobb offers Ysmay a poultice in a scene; she accepts; the fever recedes."""

    def setUp(self) -> None:
        super().setUp()
        fresh_check_system()
        self.room = self.make_room("The Clinic")
        self.hobb = self.make_player("Hobb", room=self.room)
        self.ysmay = self.make_player("Ysmay", room=self.room)
        self.scene = SceneFactory(
            room=self.room,
            participants=[self.account_of(self.hobb), self.account_of(self.ysmay)],
        )
        fever = ConditionTemplateFactory(name="Marsh Fever")
        self.poultice = TreatmentTemplateFactory(
            name="Willow Poultice",
            target_condition=fever,
            target_kind=TreatmentTargetKind.PRIMARY,
        )
        self.fever = ConditionInstanceFactory(target=self.ysmay, condition=fever, severity=5)
        self.watch(self.ysmay)

    def test_an_accepted_offer_treats_the_fever(self) -> None:
        listing = self.telnet(self.hobb, "treat Ysmay")
        self.assertIn("Treatable conditions on Ysmay:", listing)
        self.assertIn("1. Willow Poultice on", listing)
        self.assertIn("Marsh Fever", listing)

        offer = self.telnet(self.hobb, "treat Ysmay=1")
        self.assertIn("You offer to treat Ysmay for", offer)
        self.assertIn("with Willow Poultice. Awaiting their response", offer)

        with ROLL_WELL:
            accepted = self.telnet(self.ysmay, "accept")
        self.assertIn("You accept the action against you.", accepted)
        self.assertIn(
            "Hobb applies Willow Poultice to Ysmay. The treatment takes hold.", feed_of(self.scene)
        )
        self.assertEqual(severity_of(self.fever), 2)

    @tag("regression")
    def test_the_patient_on_telnet_is_told_of_the_offer(self) -> None:
        """Regression for #5777. The offer waited for Ysmay, and she read nothing of it."""
        self.connect_telnet(self.ysmay)

        self.telnet(self.hobb, "treat Ysmay=1")

        self.assertTold(self.ysmay, "Hobb wants to treat you. Type")

    def test_a_number_that_is_not_on_the_list_is_refused(self) -> None:
        self.assertIn("Invalid candidate number.", self.telnet(self.hobb, "treat Ysmay=4"))
        self.assertEqual(severity_of(self.fever), 5)

    def test_nothing_to_treat_says_so(self) -> None:
        self.assertIn(
            "There are no treatable conditions on that character in this scene.",
            self.telnet(self.ysmay, "treat Hobb"),
        )

    def test_the_sheet_and_the_treat_panel_read_the_same_rows(self) -> None:
        sheet = self.api(self.account_of(self.ysmay)).get(
            "/api/conditions/character/", HTTP_X_CHARACTER_ID=str(self.ysmay.pk)
        )
        self.assertEqual(sheet.status_code, 200, sheet.content)
        self.assertEqual([row["name"] for row in sheet.json()], ["Marsh Fever"])

        persona = self.ysmay.sheet_data.primary_persona
        panel = self.api(self.account_of(self.hobb)).get(
            "/api/conditions/treatments/",
            {"target_persona_id": persona.pk},
            HTTP_X_CHARACTER_ID=str(self.hobb.pk),
        )
        self.assertEqual(panel.status_code, 200, panel.content)
        self.assertIn("Willow Poultice", panel.content.decode())


class FirstAidOnAWound(JourneyCase):
    """Hobb tends Ysmay's 20-damage wound through a scene ``treat`` offer (#4600).

    Mundane first aid (a treatment that spends no anima or resonance and needs no
    bond) has its own share of a wound it may heal, 0.50 of the damage: it stops at
    10 of the 20 however much the bandage offers. A magical treatment offered the
    same way costs anima and keeps the never-to-full ceiling, 0.75: it stops at 15.

    First aid is a treatment, not a cast, so it carries no affinity edge: a wound that remembers
    an Abyssal source is tended for the same half (#5347, rule 30: only a healer's cast reads the
    wound's source, as power).
    """

    def setUp(self) -> None:
        super().setUp()
        fresh_check_system()
        self.room = self.make_room("The Roadside")
        self.hobb = self.make_player("Hobb", room=self.room)
        self.ysmay = self.make_player("Ysmay", room=self.room)
        self.scene = SceneFactory(
            room=self.room,
            participants=[self.account_of(self.hobb), self.account_of(self.ysmay)],
        )
        self.gash = ConditionTemplateFactory(name="Deep Gash")
        self.wound = ConditionInstanceFactory(target=self.ysmay, condition=self.gash, severity=1)
        Wound.objects.create(
            character_sheet=self.wound.target.sheet_data,
            kind=WoundKind.MAJOR,
            condition_instance=self.wound,
            damage_taken=20,
        )
        CharacterVitals.objects.create(
            character_sheet=self.ysmay.sheet_data, health=30, max_health=100, base_max_health=100
        )
        CharacterAnimaFactory(character=self.hobb.sheet_data, current=20, maximum=30)

    def tending(self, name: str, *, anima_cost: int) -> None:
        """A treatment for the gash that offers far more than any share allows."""
        TreatmentTemplateFactory(
            name=name,
            target_condition=self.gash,
            target_kind=TreatmentTargetKind.PRIMARY,
            anima_cost=anima_cost,
            reduction_on_crit=0,
            reduction_on_success=0,
            reduction_on_partial=0,
            mend_on_crit=50,
            mend_on_success=50,
            mend_on_partial=50,
        )

    def offer_and_accept(self, name: str) -> None:
        self.assertIn("You offer to treat Ysmay for", self.telnet(self.hobb, "treat Ysmay=1"))
        with ROLL_WELL:
            self.telnet(self.ysmay, "accept")
        self.assertIn(
            f"Hobb applies {name} to Ysmay. The treatment takes hold.", feed_of(self.scene)
        )

    def mended(self) -> int:
        details = Wound.objects.filter(condition_instance=self.wound)
        return details.values_list("health_mended_total", flat=True).get()

    def ysmays_health(self) -> int:
        vitals = CharacterVitals.objects.filter(character_sheet=self.ysmay.sheet_data)
        return vitals.values_list("health", flat=True).get()

    def test_first_aid_heals_half_the_wound_and_no_more(self) -> None:
        self.tending("Linen Bandage", anima_cost=0)
        self.offer_and_accept("Linen Bandage")
        self.assertEqual(self.mended(), 10)
        self.assertEqual(self.ysmays_health(), 40)

    def test_a_magical_tending_through_treat_keeps_the_ceiling(self) -> None:
        self.tending("Lifeward Laying On", anima_cost=5)
        self.offer_and_accept("Lifeward Laying On")
        self.assertEqual(self.mended(), 15)
        self.assertEqual(self.ysmays_health(), 45)

    def test_a_wound_that_remembers_its_source_is_tended_for_the_same_half(self) -> None:
        _celestial, _primal, abyssal = ensure_conversion_pairs()
        details = Wound.objects.get(condition_instance=self.wound)
        details.source_affinity = abyssal
        details.save(update_fields=["source_affinity"])
        self.tending("Linen Bandage", anima_cost=0)
        self.offer_and_accept("Linen Bandage")
        self.assertEqual(self.mended(), 10)
        self.assertEqual(self.ysmays_health(), 40)


@override_settings(SEED_SAMPLE_CONTENT=True)
class AWoundRemembersWhatDealtIt(SeededLevelLadderMixin, JourneyCase):
    """A creature's strike wounds Ysmay in a real round, and the wound is stamped with its source.

    "What I tend to think for healers is that their bonus comes from the affinity of the -wound-"
    (rule 30), so the wound must carry what caused it, stamped when it is dealt (demo Screen 4:
    "The wound's source is stamped when it is dealt"). A Hollow Stalker authored Abyssal leaves an
    Abyssal wound; a creature authored with no affinity is steel with no magical source, and
    leaves none ("A wound from steel carries no source and no edge"). The creature is level 5, so
    its blow reads at the middle of the seeded 51 to 76 range, 64 on 100 health. Her toughness
    is at most 1, so the gap of 4 or more mitigates none of it. That is past half, so the wound
    tier fires, and every roll lands at Failure, which the seeded wound pool answers with a
    Crippling Wound. What she is shown of it is that she carries it.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_damage_levels()

    def setUp(self) -> None:
        super().setUp()
        seed_survivability_content()
        _celestial, _primal, self.abyssal = ensure_conversion_pairs()
        self.room = self.make_room("The Low Gate")
        self.ysmay = self.make_player("Ysmay", room=self.room)
        self.sheet = self.ysmay.sheet_data
        CharacterVitals.objects.create(
            character_sheet=self.sheet, health=100, max_health=100, base_max_health=100
        )
        CharacterAnimaFactory(character=self.sheet, current=20, maximum=20)

    def struck_by(self, name: str, *, affinity) -> None:
        """A level 5 creature, authored with ``affinity``, lands one blow of 64 damage."""
        pool = ThreatPoolFactory(name=f"{name} moves")
        entry = ThreatPoolEntryFactory(pool=pool, name="Rend")
        encounter = LethalDuelFactory.create(
            pc_sheet=self.sheet,
            room=self.room,
            opponent_kwargs={"name": name, "max_health": 200, "threat_pool": pool},
        )
        participant = encounter.participants.get()
        opponent = encounter.opponents.get()
        opponent.affinity = affinity
        opponent.level = 5
        opponent.save(update_fields=["affinity", "level"])
        action = CombatOpponentAction.objects.create(
            opponent=opponent, round_number=1, threat_entry=entry
        )
        action.targets.add(participant)
        CombatRoundAction.objects.create(
            participant=participant, round_number=1, focused_action=None, focused_category=None
        )
        acknowledge_encounter_risk(encounter, self.sheet)
        with force_check_outcome(CheckOutcome.objects.get(name="Failure")):
            resolve_round(encounter)

    def the_wounds_she_carries(self) -> list[str]:
        """The conditions her player is shown, as the web client lists them."""
        response = self.api(self.account_of(self.ysmay)).get(
            "/api/conditions/character/", HTTP_X_CHARACTER_ID=str(self.ysmay.pk)
        )
        self.assertEqual(response.status_code, 200, response.content)
        return [row["name"] for row in response.json() if row["name"] == WOUND_CRIPPLING_NAME]

    def stamped_sources(self) -> list[str | None]:
        """What each of her wounds remembers of its source, as the database holds it."""
        rows = Wound.objects.filter(condition_instance__target=self.ysmay)
        return list(rows.values_list("source_affinity__name", flat=True))

    def test_an_abyssal_creatures_wound_remembers_the_abyss(self) -> None:
        self.struck_by("Hollow Stalker", affinity=self.abyssal)

        self.assertEqual(self.the_wounds_she_carries(), [WOUND_CRIPPLING_NAME])
        self.assertEqual(self.stamped_sources(), ["Abyssal"])

    def test_a_wound_from_steel_remembers_no_source(self) -> None:
        self.struck_by("Gate Warden", affinity=None)

        self.assertEqual(self.the_wounds_she_carries(), [WOUND_CRIPPLING_NAME])
        self.assertEqual(self.stamped_sources(), [None])


class TalkingABerserkerDown(JourneyCase):
    """Hobb has gone berserk in the scene; Ysmay talks him down, and he lets her try."""

    def setUp(self) -> None:
        super().setUp()
        fresh_check_system()
        self.room = self.make_room("The Yard")
        self.ysmay = self.make_player("Ysmay", room=self.room)
        self.hobb = self.make_player("Hobb", room=self.room)
        self.scene = SceneFactory(
            room=self.room,
            participants=[self.account_of(self.ysmay), self.account_of(self.hobb)],
        )
        self.berserk = BerserkConditionTemplateFactory()
        RestoreToSenseActionTemplateFactory(check_type=CheckTypeFactory(name="Willpower"))
        apply_condition(self.hobb, self.berserk)
        self.watch(self.hobb)

    def test_a_steady_voice_brings_him_back(self) -> None:
        # The word is the action's name, Calm, and the answer reads in the action's own
        # phrase (#5381; it was "You move to restore_sense Hobb.").
        told = self.telnet(self.ysmay, "calm Hobb")
        self.assertIn("You try to calm Hobb down. Awaiting their response", told)
        self.assertTrue(has_condition(self.hobb, self.berserk))
        with ROLL_WELL:
            accepted = self.telnet(self.hobb, "accept")
        self.assertIn("You accept the action against you.", accepted)
        self.assertFalse(has_condition(self.hobb, self.berserk))

    def test_a_faltering_voice_leaves_him_raging(self) -> None:
        self.telnet(self.ysmay, "calm Hobb")
        with ROLL_BADLY:
            accepted = self.telnet(self.hobb, "accept")
        self.assertIn("You accept the action against you.", accepted)
        self.assertTrue(has_condition(self.hobb, self.berserk))


class AGMAppliesAConditionAtTheTable(JourneyCase):
    """Ravenna runs the scene; from the GM panel she marks Ysmay feverish, then clears it."""

    def setUp(self) -> None:
        super().setUp()
        self.room = self.make_room("The Long Table")
        self.ravenna = self.make_player("Ravenna", room=self.room)
        self.ysmay = self.make_player("Ysmay", room=self.room)
        GMProfileFactory(account=self.account_of(self.ravenna), level=GMLevel.JUNIOR)
        self.scene = SceneFactory(room=self.room)
        SceneParticipationFactory(
            scene=self.scene, account=self.account_of(self.ravenna), is_gm=True
        )
        SceneParticipationFactory(scene=self.scene, account=self.account_of(self.ysmay))
        ConditionTemplateFactory(name="Marsh Fever")
        self.watch(self.ysmay)

    def test_the_player_hears_it_and_the_panel_lists_it(self) -> None:
        applied = self.web(
            self.ravenna,
            "gm_apply_condition",
            target=self.ysmay,
            condition_ref="Marsh Fever",
            severity=2,
            note="A chill from the marsh road.",
        )
        self.assertTrue(applied.detail.success, applied.detail.message)
        self.assertIn("Ysmay is now Marsh Fever.", applied.detail.message)
        self.assertIn("Ysmay is now Marsh Fever. A chill from the marsh road.", feed_of(self.scene))

        listed = self.web(self.ravenna, "gm_list_conditions", target=self.ysmay)
        self.assertTrue(listed.detail.success, listed.detail.message)
        self.assertIn("Marsh Fever (severity 2)", listed.detail.message)

        removed = self.web(
            self.ravenna,
            "gm_remove_condition",
            target=self.ysmay,
            condition="Marsh Fever",
            reason="the fever broke overnight",
        )
        self.assertTrue(removed.detail.success, removed.detail.message)
        self.assertIn(
            "Marsh Fever removed from Ysmay (the fever broke overnight).", removed.detail.message
        )
        self.assertFalse(
            ConditionInstance.objects.filter(target=self.ysmay, resolved_at__isnull=True).exists()
        )

    def test_a_player_who_is_not_the_gm_is_refused(self) -> None:
        refused = self.web(
            self.ysmay,
            "gm_apply_condition",
            target=self.ravenna,
            condition_ref="Marsh Fever",
            severity=1,
        )
        self.assertFalse(refused.detail.success)
        self.assertFalse(ConditionInstance.objects.filter(target=self.ravenna).exists())


@tag("postgres")
class WakingFromASleepSomeoneOfferedToTreat(JourneyCase):
    """A condition that a treat offer points at can still go away (#4475).

    The request kept the condition instance with PROTECT, so removing the condition
    (here Ysmay waking, which removes Sleeping) raised ProtectedError. The request now
    keeps what it treated by name and template; an offer still open when the condition
    goes is closed as expired.
    """

    def setUp(self) -> None:
        super().setUp()
        fresh_check_system()
        self.room = self.make_room("The Clinic")
        self.hobb = self.make_player("Hobb", room=self.room)
        self.ysmay = self.make_player("Ysmay", room=self.room)
        self.scene = SceneFactory(
            room=self.room,
            participants=[self.account_of(self.hobb), self.account_of(self.ysmay)],
        )
        sleeping = ConditionTemplateFactory(name=SLEEPING_CONDITION_NAME)
        TreatmentTemplateFactory(
            name="Smelling Salts",
            target_condition=sleeping,
            target_kind=TreatmentTargetKind.PRIMARY,
        )
        self.sleep = ConditionInstanceFactory(target=self.ysmay, condition=sleeping, severity=5)
        self.watch(self.ysmay)

    def _offer(self) -> SceneActionRequest:
        self.telnet(self.hobb, "treat Ysmay=1")
        return SceneActionRequest.objects.get(
            initiator_persona__character_sheet=self.hobb.sheet_data
        )

    def test_waking_closes_an_offer_still_open_and_keeps_what_it_treated(self) -> None:
        offer = self._offer()
        self.assertEqual(offer.status, ActionRequestStatus.PENDING)

        told = self.telnet(self.ysmay, "wake")

        self.assertIn("You wake from your dream.", told)
        self.assertFalse(ConditionInstance.objects.filter(pk=self.sleep.pk).exists())
        offer = SceneActionRequest.objects.get(pk=offer.pk)
        self.assertEqual(offer.status, ActionRequestStatus.EXPIRED)
        self.assertIsNone(offer.target_condition_instance_id)
        self.assertEqual(offer.target_condition_name, SLEEPING_CONDITION_NAME)
        self.assertEqual(offer.target_condition_template.name, SLEEPING_CONDITION_NAME)
        self.assertEqual(offer.treatment.name, "Smelling Salts")

    def test_waking_after_a_treatment_took_hold_keeps_the_resolved_record(self) -> None:
        offer = self._offer()
        with ROLL_WELL:
            self.telnet(self.ysmay, "accept")
        self.assertEqual(
            SceneActionRequest.objects.get(pk=offer.pk).status, ActionRequestStatus.RESOLVED
        )

        self.telnet(self.ysmay, "wake")

        offer = SceneActionRequest.objects.get(pk=offer.pk)
        self.assertEqual(offer.status, ActionRequestStatus.RESOLVED)
        self.assertIsNone(offer.target_condition_instance_id)
        self.assertEqual(offer.target_condition_name, SLEEPING_CONDITION_NAME)

    def test_an_offer_closed_by_the_wake_cannot_be_accepted_later(self) -> None:
        offer = self._offer()
        self.telnet(self.ysmay, "wake")

        late = self.telnet(self.ysmay, f"accept {offer.pk}")

        self.assertNotIn("Traceback", late)
        self.assertEqual(
            SceneActionRequest.objects.get(pk=offer.pk).status, ActionRequestStatus.EXPIRED
        )


class TakingABreath(JourneyCase):
    """Ysmay holds her breath in smoke form and lets it out (#4741)."""

    def setUp(self) -> None:
        super().setUp()
        self.room = self.make_room("The Chimney Loft")
        self.ysmay = self.make_player("Ysmay", room=self.room)
        self.hobb = self.make_player("Hobb", room=self.room)
        smoke = ConditionTemplateFactory(name="Smoke Form", holds_breath=True)
        self.smoke = ConditionInstanceFactory(target=self.ysmay, condition=smoke)

    def test_she_breathes_and_the_smoke_form_ends(self) -> None:
        told = self.telnet(self.ysmay, "breathe")
        self.assertIn("You take a breath; Smoke Form ends.", told)
        self.assertFalse(ConditionInstance.objects.filter(pk=self.smoke.pk).exists())

    def test_the_web_button_does_the_same(self) -> None:
        result = self.web(self.ysmay, "take_breath")
        self.assertTrue(result.detail.success, result.detail.message)
        self.assertFalse(ConditionInstance.objects.filter(pk=self.smoke.pk).exists())

    def test_her_status_panel_lists_the_held_breath_until_she_breathes(self) -> None:
        client = self.api(self.account_of(self.ysmay))
        url = f"/api/vitals/{self.ysmay.pk}/"
        before = client.get(url)
        self.assertEqual(before.status_code, 200, before.content)
        self.assertEqual([h["name"] for h in before.json()["held_breath"]], ["Smoke Form"])
        self.telnet(self.ysmay, "breathe")
        self.assertEqual(client.get(url).json()["held_breath"], [])

    def test_with_no_breath_held_he_is_told_so(self) -> None:
        self.assertIn("You aren't holding your breath.", self.telnet(self.hobb, "breathe"))


class BreathingUnderwater(SeededLevelLadderMixin, JourneyCase):
    """Ysmay holds her breath underwater and Hobb, with gills, does not have to (#5350).

    "Underwater" holds a breath for the rounds the breath roll buys (two on a Success) and
    drowns the bearer when they run out; it names water breathing as the capability that
    breathes it. Hobb's gills are a benefit condition giving a level of water breathing. "Choking
    Smoke" names no capability, so it costs both of them their breath.
    """

    def setUp(self) -> None:
        super().setUp()
        self.room = self.make_room("The Flooded Cellar")
        self.ysmay = self.make_player("Ysmay", room=self.room)
        self.hobb = self.make_player("Hobb", room=self.room)
        self.success = CheckOutcome.objects.get_or_create(
            name="Success", defaults={"success_level": 1}
        )[0]
        BreathHoldDurationAward.objects.create(outcome_tier=self.success, rounds=ROUNDS_HELD)
        config = get_breath_hold_config()
        config.check_type = CheckTypeFactory(name="Holding breath")
        config.target_difficulty_level = 1
        config.save()
        self.drowning = ConditionTemplateFactory(name="Drowning")
        water_breathing = CapabilityTypeFactory(name="Water Breathing", innate_level_tenths=0)
        self.underwater = ConditionTemplateFactory(
            name="Underwater",
            holds_breath=True,
            default_duration_type=DurationType.ROUNDS,
            default_duration_value=ROUNDS_HELD,
            breath_runs_out_condition=self.drowning,
            breathed_with=water_breathing,
        )
        self.smoke = ConditionTemplateFactory(
            name="Choking Smoke",
            holds_breath=True,
            default_duration_type=DurationType.ROUNDS,
            default_duration_value=ROUNDS_HELD,
            breath_runs_out_condition=self.drowning,
        )
        gills = ConditionTemplateFactory(name="Gills")
        ConditionCapabilityEffectFactory(
            condition=gills, capability=water_breathing, level_tenths=10
        )
        apply_condition(self.hobb, gills)

    def hold(self, character, template) -> int:
        """Put ``template`` on ``character``; the number of breath rolls it took."""
        with force_check_outcome(self.success) as rolled:
            apply_condition(character, template)
        return len(rolled.calls)

    def run_out_the_rounds(self, character) -> None:
        for _round in range(ROUNDS_HELD + 1):
            process_round_end(character)

    def test_a_water_breather_rolls_no_breath_and_never_drowns(self) -> None:
        self.assertEqual(self.hold(self.hobb, self.underwater), 0)

        self.run_out_the_rounds(self.hobb)

        self.assertFalse(has_condition(self.hobb, self.drowning))

    def test_without_water_breathing_the_roll_is_made_and_she_drowns(self) -> None:
        self.assertEqual(self.hold(self.ysmay, self.underwater), 1)

        self.run_out_the_rounds(self.ysmay)

        self.assertTrue(has_condition(self.ysmay, self.drowning))

    def test_a_condition_naming_no_capability_costs_everyone_their_breath(self) -> None:
        self.assertEqual(self.hold(self.hobb, self.smoke), 1)
        self.assertEqual(self.hold(self.ysmay, self.smoke), 1)

        self.run_out_the_rounds(self.hobb)
        self.run_out_the_rounds(self.ysmay)

        self.assertTrue(has_condition(self.hobb, self.drowning))
        self.assertTrue(has_condition(self.ysmay, self.drowning))


class OneCategoryHoldsAHelpAndAHarm(JourneyCase):
    """Ysmay is steadied by a draught and has an ague, both filed under one category (#5568).

    Helpful or harmful is each condition's own tick. Her conditions list shows the steadiness
    as helpful and the ague as harmful, and the ward she sets on her own room takes the
    ague as its reaction and refuses the steadiness.
    """

    def setUp(self) -> None:
        super().setUp()
        self.room = self.make_room("The Stillroom")
        self.ysmay = self.make_player("Ysmay", room=self.room)
        sheet = self.ysmay.sheet_data
        sheet.active_persona = PersonaFactory(character_sheet=sheet)
        sheet.save(update_fields=["active_persona"])
        room_profile, _ = RoomProfile.objects.get_or_create(objectdb=self.room)
        transfer_ownership(room_profile=room_profile, to_persona=sheet.active_persona)
        ResonanceFactory(name="Stillness")
        apothecary = ConditionCategoryFactory(name="Apothecary")
        draught = ConditionTemplateFactory(
            name="Steadiness", category=apothecary, is_negative=False
        )
        cough = ConditionTemplateFactory(name="Ague", category=apothecary, is_negative=True)
        ConditionInstanceFactory(target=self.ysmay, condition=draught)
        ConditionInstanceFactory(target=self.ysmay, condition=cough)

    def rows(self) -> dict[str, dict]:
        """Ysmay's own conditions as her conditions list sends them to the web, by name."""
        response = self.api(self.account_of(self.ysmay)).get(
            "/api/conditions/character/", HTTP_X_CHARACTER_ID=str(self.ysmay.pk)
        )
        self.assertEqual(response.status_code, 200, response.content)
        return {row["name"]: row for row in response.json()}

    def test_her_list_shows_one_helpful_and_one_harmful_in_the_same_category(self) -> None:
        rows = self.rows()

        self.assertEqual(rows["Steadiness"]["category_name"], "Apothecary")
        self.assertEqual(rows["Ague"]["category_name"], "Apothecary")
        self.assertIs(rows["Steadiness"]["is_negative"], False)
        self.assertIs(rows["Ague"]["is_negative"], True)

    def test_her_ward_refuses_the_helpful_one_as_its_reaction(self) -> None:
        told = self.telnet(
            self.ysmay,
            "defense install ward level=1 resonance=Stillness condition=Steadiness",
        )

        self.assertIn("That is not a valid target. Steadiness is not harmful.", told)
        self.assertFalse(DefenseProgressionDetails.objects.exists())

    def test_her_ward_takes_the_harmful_one_as_its_reaction(self) -> None:
        self.telnet(
            self.ysmay,
            "defense install ward level=1 resonance=Stillness condition=Ague",
        )

        details = DefenseProgressionDetails.objects.get()
        self.assertEqual(details.reaction_condition.name, "Ague")


class StaffMarkAConditionHelpful(AdminJourneyCase):
    """Staff clear the harmful tick on a condition's own page; its bearer's list follows (#5568).

    Ysmay has an ague, harmful as a new condition is. The tick is on the condition's page
    and no longer on its category's.
    """

    def setUp(self) -> None:
        super().setUp()
        self.room = self.make_room("The Stillroom")
        self.ysmay = self.make_player("Ysmay", room=self.room)
        self.apothecary = ConditionCategoryFactory(name="Apothecary")
        self.ague = ConditionTemplateFactory(name="Ague", category=self.apothecary)
        ConditionInstanceFactory(target=self.ysmay, condition=self.ague)

    def listed_as_harmful(self) -> bool:
        """Whether Ysmay's own conditions list sends the ague to the web as harmful."""
        response = self.api(self.account_of(self.ysmay)).get(
            "/api/conditions/character/", HTTP_X_CHARACTER_ID=str(self.ysmay.pk)
        )
        self.assertEqual(response.status_code, 200, response.content)
        (row,) = [row for row in response.json() if row["name"] == "Ague"]
        return row["is_negative"]

    def test_clearing_the_tick_on_the_condition_makes_her_ague_helpful(self) -> None:
        self.assertIs(self.listed_as_harmful(), True)
        url = reverse("admin:arxii_conditiontemplate_change", args=[self.ague.pk])
        data = self.change_post(url)
        self.assertIn("is_negative", data)
        del data["is_negative"]  # a browser sends nothing for a cleared tick

        saved = self.client.post(url, data)

        self.assertEqual(saved.status_code, 302, saved.context and saved.context.get("errors"))
        self.assertIs(self.listed_as_harmful(), False)

    def test_the_categorys_page_has_no_such_tick(self) -> None:
        url = reverse("admin:arxii_conditioncategory_change", args=[self.apothecary.pk])

        self.assertNotIn("is_negative", self.change_post(url))
