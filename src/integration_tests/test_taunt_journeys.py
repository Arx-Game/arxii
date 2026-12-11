"""Journeys for one Taunt action in a scene and in a fight, leaving Taunted (#5328).

Mira taunts. In a scene of talk, Taunt sits in the persona menu beside Intimidate and
``taunt <name>`` works on telnet: against another player character it is a request the target
accepts, resists or denies, against an NPC it lands at once. In a fight, Taunt is the round's
declared action: a foe draws attention, another fighter rolls Composure. Either way a taunt
that lands leaves the condition staff designated as Taunted on its target.

The expected numbers come from the spec, not from what the code printed:

- in a scene Taunted lands on the taunter's Success or better, at her success level (1 for a
  Success, 2 for a Critical Success); a Failure or a Partial Success leaves nothing;
- in a fight against a player character she rolls Composure and Taunted lands when the roll
  fails, at 1 for a Failure and 2 for a Critical Failure; a Partial Success gives the surge
  band and no Taunted;
- against an NPC opponent a Success draws threat and leaves Taunted, a Failure neither;
- Taunting is its own consent group under All Antagonism: closing it closes Taunt and leaves
  Intimidate open, and the shared refusal line reads "Tomas is not receptive.";
- a friend's Rally, a Break Free and a Calm all shake Taunted off, as they do Berserk;
- Intimidate leaves its own condition, never Taunted.

The seeds are the game's own (the social check, social combat, social action and consent
clusters in the order the cluster list runs them), so what a journey reads is what a fresh
database holds. The rolls are forced outcomes.

Each class is one situation built once, in ``setUpTestData`` (the shape the boss-fight
scenario uses): the class keeps primary keys only, the last line flushes the idmapper, and
each accessor below re-fetches by key. A test then changes one piece inside its own savepoint.
"""

from __future__ import annotations

from decimal import Decimal

from django.test import override_settings
from django.urls import reverse
from evennia.objects.models import ObjectDB
from evennia.utils.idmapper.models import flush_cache
from rest_framework import status as http_status

from commands import pending_actions
from integration_tests.harness import JourneyCase, untouched_post
from integration_tests.test_conditions_journeys import feed_of
from world.checks.factories import CheckTypeFactory, CheckTypeTraitFactory
from world.checks.models import CheckType
from world.checks.services import collect_check_modifiers
from world.checks.test_helpers import force_check_outcome, force_every_check_outcome
from world.combat.constants import (
    CombatManeuver,
    ParticipantStatus,
    SurgeTriggerKind,
    TargetingMode,
    TargetSelection,
)
from world.combat.factories import (
    CombatEncounterFactory,
    CombatOpponentActionFactory,
    CombatOpponentFactory,
    CombatParticipantFactory,
    EscalationCurveFactory,
    SocialManeuverConfigFactory,
    SurgeDegreeBandFactory,
    SurgeTuningFactory,
    ThreatPoolEntryFactory,
)
from world.combat.models import (
    CombatEncounter,
    CombatOpponent,
    CombatParticipant,
    CombatRoundAction,
    SocialManeuverConfig,
    SurgeTuning,
    ThreatRecord,
)
from world.combat.services import begin_declaration_phase, resolve_round
from world.combat.social_combat_content import (
    INTIMIDATED_SEED_TEMPLATE_NAME,
    TAUNTED_SEED_TEMPLATE_NAME,
    ensure_social_combat_content,
)
from world.conditions.constants import BreakFreeMode
from world.conditions.factories import (
    ConditionCategoryFactory,
    ConditionCheckModifierFactory,
    ConditionStageFactory,
    ConditionTemplateFactory,
)
from world.conditions.models import ConditionInstance, ConditionTemplate
from world.consent.models import SocialConsentBlacklist
from world.mechanics.constants import EngagementType
from world.mechanics.services import begin_engagement
from world.progression.seeds import seed_social_engagement_kudos_category
from world.roster.factories import RosterFactory
from world.roster.models.choices import RosterType
from world.scenes import action_services
from world.scenes.action_constants import ActionRequestStatus
from world.scenes.action_models import SceneActionRequest
from world.scenes.constants import RoundStatus
from world.scenes.factories import SceneFactory, SceneParticipationFactory
from world.scenes.models import Scene
from world.scenes.pending_actions import attempt_line
from world.seeds.consent import seed_social_consent_categories
from world.seeds.social_actions import seed_social_action_content
from world.seeds.social_checks import seed_social_check_content
from world.seeds.social_relationships import seed_social_relationship_content
from world.traits.factories import (
    CharacterTraitValueFactory,
    CheckOutcomeFactory,
    CheckSystemSetupFactory,
    StatTraitFactory,
)
from world.traits.models import CheckOutcome, PointConversionRange, TraitType
from world.vitals.models import CharacterVitals

NOT_RECEPTIVE_TOMAS = "Tomas is not receptive."
TAUNTED_PENALTY = -10
RATTLE_INTENSITY = 3
PRESENCE = 12


def held_severity(character, template: ConditionTemplate) -> int:
    """The severity the database holds for ``template`` on ``character``; 0 when not held.

    ``refresh_from_db`` is a no-op on idmapper rows, so this reads the table.
    """
    return (
        ConditionInstance.objects.filter(target=character, condition=template)
        .values_list("severity", flat=True)
        .first()
        or 0
    )


def outcome(name: str) -> CheckOutcome:
    return CheckOutcome.objects.get(name=name)


@override_settings(SEED_SAMPLE_CONTENT=True)  # the sample conditions and designation gate on #2698
class _TauntWorld(JourneyCase):
    """The game's own seeds, then Mira, Tomas and Hobb on The Road, built once per class.

    Staff have designated Taunted, which carries a real Composure penalty and is
    self-shakeable. The seeds run in the cluster list's order: the social checks, the
    relationships, social combat (the Taunt check, Taunted and Intimidate's condition), the
    social actions and the consent groups. A subclass adds its own situation in
    ``build_situation``, which runs before the identity map is flushed.
    """

    road_pk: int
    mira_pk: int
    tomas_pk: int
    hobb_pk: int
    taunted_pk: int
    intimidated_pk: int

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        CheckSystemSetupFactory.create()
        CheckTypeFactory(name="Composure")
        seed_social_check_content()
        seed_social_relationship_content()
        ensure_social_combat_content()
        seed_social_action_content()
        seed_social_consent_categories()
        # An accepted action awards the social-engagement kudos, which the SQLite tier lacks.
        seed_social_engagement_kudos_category()
        taunted = ConditionTemplate.objects.get(name=TAUNTED_SEED_TEMPLATE_NAME)
        ConditionCheckModifierFactory(
            condition=taunted,
            check_type=CheckType.objects.get(name="Composure"),
            modifier_value=TAUNTED_PENALTY,
        )
        road = cls.make_room("The Road")
        mira = cls.make_player("Mira", room=road)
        tomas = cls.make_player("Tomas", room=road)
        hobb = cls.make_player("Hobb", room=road)
        for player in (mira, tomas):
            CharacterVitals.objects.create(
                character_sheet=player.sheet_data, health=100, max_health=100, base_max_health=100
            )
        cls.road_pk, cls.mira_pk, cls.tomas_pk, cls.hobb_pk = road.pk, mira.pk, tomas.pk, hobb.pk
        cls.taunted_pk = taunted.pk
        cls.intimidated_pk = ConditionTemplate.objects.get(name=INTIMIDATED_SEED_TEMPLATE_NAME).pk
        cls.build_situation()
        # The class holds keys only; nothing built above may be handed to a test warm.
        flush_cache()

    @classmethod
    def build_situation(cls) -> None:
        """What a subclass adds to The Road: its scene or its fight."""

    def setUp(self) -> None:
        super().setUp()
        # The memo of the kudos row is module-level; a test must not inherit another's.
        action_services._SOCIAL_ENGAGEMENT_CATEGORY = None
        self.addCleanup(setattr, action_services, "_SOCIAL_ENGAGEMENT_CATEGORY", None)
        self.watch(self.mira, self.tomas, self.hobb)
        # One cooldown map serves every typed action; a journey acts several times in a row.
        pending_actions._LAST_ACTED.clear()

    # -- accessors: every one re-fetches by key -------------------------------------------

    @staticmethod
    def _object(pk: int) -> ObjectDB:
        return ObjectDB.objects.get(pk=pk)

    @property
    def road(self) -> ObjectDB:
        return self._object(self.road_pk)

    @property
    def mira(self) -> ObjectDB:
        return self._object(self.mira_pk)

    @property
    def tomas(self) -> ObjectDB:
        return self._object(self.tomas_pk)

    @property
    def hobb(self) -> ObjectDB:
        return self._object(self.hobb_pk)

    @property
    def taunted(self) -> ConditionTemplate:
        return ConditionTemplate.objects.get(pk=self.taunted_pk)

    @property
    def intimidated(self) -> ConditionTemplate:
        return ConditionTemplate.objects.get(pk=self.intimidated_pk)

    @property
    def composure(self) -> CheckType:
        return CheckType.objects.get(name="Composure")

    @property
    def failure(self) -> CheckOutcome:
        return outcome("Failure")

    @property
    def partial(self) -> CheckOutcome:
        return outcome("Partial Success")

    @property
    def success(self) -> CheckOutcome:
        return outcome("Success")

    @property
    def critical(self) -> CheckOutcome:
        return outcome("Critical Success")

    @classmethod
    def taunt_check_rating_for_mira(cls) -> None:
        """Mira's Taunt check is her presence stat alone, so her rating is ``PRESENCE``."""
        presence = StatTraitFactory(name="presence")
        PointConversionRange.objects.get_or_create(
            trait_type=TraitType.STAT,
            min_value=1,
            defaults={"max_value": 100, "points_per_level": 1},
        )
        taunt_check = SocialManeuverConfig.objects.get(pk=1).taunt_check_type
        CheckTypeTraitFactory(check_type=taunt_check, trait=presence, weight=Decimal("1.0"))
        mira = ObjectDB.objects.get(pk=cls.mira_pk)
        CharacterTraitValueFactory(character=mira.sheet_data, trait=presence, value=PRESENCE)

    def composure_modifier(self, character) -> int:
        """The modifier total the character's next Composure roll would carry."""
        return collect_check_modifiers(character.sheet_data, self.composure).extra_modifiers_total

    def taunted_on(self, character) -> int:
        return held_severity(character, self.taunted)


class TauntingInAScene(_TauntWorld):
    """The Road in a scene of talk: Mira, Tomas and Hobb are player characters, Tam an NPC."""

    tam_pk: int
    scene_pk: int

    @classmethod
    def build_situation(cls) -> None:
        road = ObjectDB.objects.get(pk=cls.road_pk)
        tam = cls.make_player("Tam", room=road)
        tam.sheet_data.roster_entry.move_to_roster(RosterFactory(roster_type=RosterType.NPC))
        scene = SceneFactory(room=road)
        for pk in (cls.mira_pk, cls.tomas_pk, cls.hobb_pk, tam.pk):
            SceneParticipationFactory(scene=scene, account=ObjectDB.objects.get(pk=pk).db_account)
        cls.tam_pk, cls.scene_pk = tam.pk, scene.pk

    @property
    def tam(self) -> ObjectDB:
        return self._object(self.tam_pk)

    @property
    def scene(self):
        return Scene.objects.get(pk=self.scene_pk)

    def listed(self, viewer, target) -> set[str]:
        """The names of the scene actions ``viewer``'s menu for ``target`` lists."""
        url = (
            f"/api/actions/characters/{viewer.pk}/personas/"
            f"{target.sheet_data.primary_persona.pk}/menu/"
        )
        response = self.api(self.account_of(viewer)).get(url)
        self.assertEqual(response.status_code, http_status.HTTP_200_OK)
        return {row["display_name"] for row in response.json()["scene_actions"]}

    def request_count(self) -> int:
        return SceneActionRequest.objects.count()

    def mira_taunts_tomas_and_he_accepts(self, roll: CheckOutcome) -> str:
        """Mira taunts Tomas; Tomas accepts with the main roll forced to ``roll``."""
        pending_actions._LAST_ACTED.clear()
        self.telnet(self.mira, "taunt Tomas")
        with force_check_outcome(roll):
            return self.telnet(self.tomas, "accept")

    # -- the request ---------------------------------------------------------------------

    def test_taunt_is_in_the_menu_and_a_typed_taunt_opens_a_request(self) -> None:
        self.assertIn("Taunt", self.listed(self.mira, self.tomas))
        self.assertIn("Intimidate", self.listed(self.mira, self.tomas))

        told = self.telnet(self.mira, "taunt Tomas")

        self.assertRegex(
            told, r"You try to taunt Tomas\. Awaiting their response \(request #\d+\)\."
        )
        request = SceneActionRequest.objects.get()
        self.assertEqual(request.status, ActionRequestStatus.PENDING)
        line = attempt_line(request, actor_name="Mira", target_name="Tomas", viewer_sheet=None)
        self.assertEqual(line, "Mira is trying to taunt Tomas.")

    # -- what a landed taunt leaves ------------------------------------------------------

    def test_a_success_leaves_taunted_at_one_and_it_lowers_his_composure(self) -> None:
        before = self.composure_modifier(self.tomas)

        told = self.mira_taunts_tomas_and_he_accepts(self.success)

        self.assertIn("You accept the action against you.", told)
        self.assertEqual(feed_of(self.scene), ["Mira attempts to taunt Tomas: Success"])
        self.assertEqual(self.taunted_on(self.tomas), 1)
        self.assertLess(self.composure_modifier(self.tomas), before)
        self.assertNotEqual(SceneActionRequest.objects.get().status, ActionRequestStatus.PENDING)
        # Taunted is laid on the target alone.
        self.assertEqual(self.taunted_on(self.mira), 0)

    def test_a_critical_success_leaves_taunted_at_two(self) -> None:
        self.mira_taunts_tomas_and_he_accepts(self.critical)

        self.assertEqual(self.taunted_on(self.tomas), 2)

    def test_a_partial_success_and_a_failure_leave_nothing(self) -> None:
        for roll in (self.partial, self.failure):
            with self.subTest(roll=roll.name):
                self.mira_taunts_tomas_and_he_accepts(roll)
                self.assertEqual(self.taunted_on(self.tomas), 0)

    def test_an_npc_takes_the_taunt_at_once(self) -> None:
        pending_actions._LAST_ACTED.clear()
        with force_check_outcome(self.success):
            told = self.telnet(self.mira, "taunt Tam")

        self.assertIn("You try to taunt Tam.", told)
        request = SceneActionRequest.objects.get()
        self.assertNotEqual(request.status, ActionRequestStatus.PENDING)
        self.assertEqual(feed_of(self.scene), ["Mira attempts to taunt Tam: Success"])
        self.assertEqual(self.taunted_on(self.tam), 1)

    # -- the consent group ---------------------------------------------------------------

    def test_closing_taunting_removes_taunt_and_refuses_it_but_not_intimidate(self) -> None:
        self.assertIn("Taunt", self.listed(self.mira, self.tomas))
        self.telnet(self.tomas, "consent category taunt=friends")

        listed = self.listed(self.mira, self.tomas)
        told = self.telnet(self.mira, "taunt Tomas")

        self.assertNotIn("Taunt", listed)
        self.assertIn("Intimidate", listed)
        self.assertIn(NOT_RECEPTIVE_TOMAS, told)
        self.assertEqual(self.request_count(), 0)
        intimidate = self.telnet(self.mira, "intimidate Tomas")
        self.assertIn("You try to intimidate Tomas.", intimidate)

    def test_a_posted_taunt_is_refused_with_the_same_line(self) -> None:
        self.telnet(self.tomas, "consent category taunt=friends")

        response = self.api(self.account_of(self.mira)).post(
            "/api/action-requests/",
            {
                "scene": self.scene.pk,
                "initiator_persona": self.mira.sheet_data.primary_persona.pk,
                "target_persona": self.tomas.sheet_data.primary_persona.pk,
                "action_key": "taunt",
            },
            format="json",
        )

        self.assertEqual(response.status_code, http_status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.json(), {"detail": [NOT_RECEPTIVE_TOMAS]})
        self.assertEqual(self.request_count(), 0)

    def test_closing_all_antagonism_closes_both_taunt_and_intimidate(self) -> None:
        self.telnet(self.tomas, "consent category antagonism=friends")

        for line in ("taunt Tomas", "intimidate Tomas"):
            with self.subTest(line=line):
                self.assertIn(NOT_RECEPTIVE_TOMAS, self.telnet(self.mira, line))
        self.assertEqual(self.request_count(), 0)

    def test_denying_with_blacklist_writes_a_row_in_taunting(self) -> None:
        self.telnet(self.mira, "taunt Tomas")

        told = self.telnet(self.tomas, "deny/blacklist")

        self.assertIn("They can no longer target you with actions of this kind.", told)
        row = SocialConsentBlacklist.objects.get()
        self.assertEqual(row.category.key, "taunt")
        self.assertIn(NOT_RECEPTIVE_TOMAS, self.telnet(self.mira, "taunt Tomas"))

    # -- Intimidate keeps its own condition ----------------------------------------------

    def test_intimidate_leaves_its_own_condition_and_never_taunted(self) -> None:
        pending_actions._LAST_ACTED.clear()
        self.telnet(self.mira, "intimidate Tomas")
        with force_check_outcome(self.success):
            self.telnet(self.tomas, "accept")

        self.assertEqual(held_severity(self.tomas, self.intimidated), 1)
        self.assertEqual(self.taunted_on(self.tomas), 0)

    def test_a_taunted_staff_renamed_still_lands(self) -> None:
        self.taunted.name = "Needled"
        self.taunted.save()

        self.mira_taunts_tomas_and_he_accepts(self.success)

        self.assertEqual(self.taunted_on(self.tomas), 1)

    # -- shaking Taunted off -------------------------------------------------------------

    def test_he_can_break_free_of_taunted_himself(self) -> None:
        self.mira_taunts_tomas_and_he_accepts(self.success)
        self.assertEqual(self.taunted_on(self.tomas), 1)

        with force_check_outcome(self.success):
            self.telnet(self.tomas, "breakfree")

        self.assertEqual(self.taunted_on(self.tomas), 0)

    def test_a_friend_s_rally_readies_him_to_break_free(self) -> None:
        self.mira_taunts_tomas_and_he_accepts(self.success)

        with force_check_outcome(self.success):
            told = self.telnet(self.hobb, "rally Tomas")

        self.assertIn("You rally Tomas. Tomas is readier to break free.", told)
        self.assertEqual(self.taunted_on(self.tomas), 1)

    def test_a_calm_lifts_taunted(self) -> None:
        self.mira_taunts_tomas_and_he_accepts(self.success)
        pending_actions._LAST_ACTED.clear()
        self.telnet(self.hobb, "calm Tomas")

        with force_every_check_outcome(self.success):
            self.telnet(self.tomas, "accept")

        self.assertEqual(self.taunted_on(self.tomas), 0)


class TauntingInAFight(_TauntWorld):
    """Mira and Tomas are played fighters in one escalating round-1 fight against a captain.

    Staff have authored the Composure surge tuning with a band per outcome, and designated
    Mira's Taunt check (her presence stat alone, so her rating is ``PRESENCE``).
    """

    # The curve starts pressure rounds after the ones these journeys play, so no pace roll
    # takes the forced outcome before the surge roll does.
    CURVE_START_ROUND = 50

    encounter_pk: int
    mira_seat_pk: int
    tomas_seat_pk: int
    captain_pk: int
    tuning_pk: int

    @classmethod
    def build_situation(cls) -> None:
        road = ObjectDB.objects.get(pk=cls.road_pk)
        mira = ObjectDB.objects.get(pk=cls.mira_pk)
        tomas = ObjectDB.objects.get(pk=cls.tomas_pk)
        curve = EscalationCurveFactory(
            start_round=cls.CURVE_START_ROUND, surge_narration="{character} surges."
        )
        encounter = CombatEncounterFactory(
            status=RoundStatus.DECLARING,
            round_number=1,
            room=road,
            escalation_curve=curve,
        )
        mira_seat = CombatParticipantFactory(
            encounter=encounter, character_sheet=mira.sheet_data, status=ParticipantStatus.ACTIVE
        )
        tomas_seat = CombatParticipantFactory(
            encounter=encounter, character_sheet=tomas.sheet_data, status=ParticipantStatus.ACTIVE
        )
        captain = CombatOpponentFactory(encounter=encounter, name="Bandit Captain")
        cls.taunt_check_rating_for_mira()
        begin_engagement(tomas, EngagementType.COMBAT, source=encounter)
        begin_engagement(mira, EngagementType.COMBAT, source=encounter)
        tuning = SurgeTuningFactory(
            trigger_kind=SurgeTriggerKind.TAUNT_RECEIVED,
            check_type=CheckType.objects.get(name="Composure"),
        )
        for name in ("Failure", "Partial Success", "Success", "Critical Success"):
            SurgeDegreeBandFactory(tuning=tuning, outcome=outcome(name), intensity=RATTLE_INTENSITY)
        cls.encounter_pk, cls.captain_pk, cls.tuning_pk = encounter.pk, captain.pk, tuning.pk
        cls.mira_seat_pk, cls.tomas_seat_pk = mira_seat.pk, tomas_seat.pk

    @property
    def encounter(self) -> CombatEncounter:
        return CombatEncounter.objects.get(pk=self.encounter_pk)

    @property
    def mira_seat(self) -> CombatParticipant:
        return CombatParticipant.objects.get(pk=self.mira_seat_pk)

    @property
    def tomas_seat(self) -> CombatParticipant:
        return CombatParticipant.objects.get(pk=self.tomas_seat_pk)

    @property
    def captain(self) -> CombatOpponent:
        return CombatOpponent.objects.get(pk=self.captain_pk)

    @property
    def tuning(self) -> SurgeTuning:
        return SurgeTuning.objects.get(pk=self.tuning_pk)

    def resolve(self, roll: CheckOutcome):
        """Resolve the round with the first roll the round makes coming up ``roll``."""
        # The roll line is sent once the round's transaction commits; a test's never does,
        # so run the commit callbacks the real round would have fired.
        with self.captureOnCommitCallbacks(execute=True), force_check_outcome(roll):
            return resolve_round(self.encounter)

    def next_round(self) -> None:
        with self.captureOnCommitCallbacks(execute=True):
            begin_declaration_phase(self.encounter)
        self.encounter.refresh_from_db()

    def mira_action(self) -> CombatRoundAction | None:
        return CombatRoundAction.objects.filter(
            participant=self.mira_seat,
            round_number=self.encounter.round_number,
            maneuver=CombatManeuver.TAUNT,
        ).first()

    def threat_on_captain(self) -> int:
        return (
            ThreatRecord.objects.filter(opponent=self.captain, participant=self.mira_seat)
            .values_list("threat_value", flat=True)
            .first()
            or 0
        )

    def captain_taunted(self) -> int:
        return self.taunted_on_object(self.captain.objectdb)

    def taunted_on_object(self, obj) -> int:
        return held_severity(obj, self.taunted)

    # -- at an opponent ------------------------------------------------------------------

    def test_a_success_at_the_captain_draws_threat_and_leaves_taunted(self) -> None:
        told = self.telnet(self.mira, "combat taunt Bandit Captain")
        self.assertIn("You taunt Bandit Captain.", told)

        self.resolve(self.success)

        self.assertGreater(self.threat_on_captain(), 0)
        self.assertEqual(self.captain_taunted(), 1)

    def test_the_plain_taunt_word_names_the_captain_in_a_fight_too(self) -> None:
        """A foe is no room object, so the typed `taunt` hands a fighter's word to the fight."""
        told = self.telnet(self.mira, "taunt Bandit Captain")
        self.assertIn("You taunt Bandit Captain.", told)

        self.assertEqual(self.mira_action().focused_opponent_target, self.captain)

    def test_a_failure_at_the_captain_gives_neither(self) -> None:
        self.telnet(self.mira, "combat taunt Bandit Captain")

        self.resolve(self.failure)

        self.assertEqual(self.threat_on_captain(), 0)
        self.assertEqual(self.captain_taunted(), 0)

    def test_the_web_taunt_declares_the_same_action(self) -> None:
        result = self.web(self.mira, "taunt", opponent_id=self.captain.pk)

        self.assertTrue(result.detail.success, result.detail.message)
        self.assertEqual(self.mira_action().focused_opponent_target, self.captain)

    def test_a_fighter_outside_the_fight_joins_it_and_declares_in_one_step(self) -> None:
        CharacterVitals.objects.create(
            character_sheet=self.hobb.sheet_data, health=100, max_health=100, base_max_health=100
        )

        told = self.telnet(self.hobb, "taunt Bandit Captain")

        self.assertIn("You join the fight. You taunt Bandit Captain.", told)
        self.assertTrue(
            CombatRoundAction.objects.filter(
                participant__character_sheet=self.hobb.sheet_data,
                maneuver=CombatManeuver.TAUNT,
            ).exists()
        )

    # -- at another fighter --------------------------------------------------------------

    def test_a_failed_composure_roll_leaves_taunted_at_one(self) -> None:
        told = self.telnet(self.mira, "combat taunt Tomas")
        self.assertIn("You taunt Tomas.", told)
        before = self.composure_modifier(self.tomas)

        self.resolve(self.failure)

        self.assertEqual(self.taunted_on(self.tomas), 1)
        self.assertLess(self.composure_modifier(self.tomas), before)
        self.assertTold(self.tomas, "[Composure")
        # The taunter rolls nothing and is not Taunted.
        self.assertEqual(self.taunted_on(self.mira), 0)

    def test_a_worse_roll_leaves_a_heavier_taunted(self) -> None:
        worst = CheckOutcomeFactory(name="Critical Failure", success_level=-2)
        SurgeDegreeBandFactory(tuning=self.tuning, outcome=worst, intensity=RATTLE_INTENSITY)
        self.telnet(self.mira, "combat taunt Tomas")

        self.resolve(worst)

        self.assertEqual(self.taunted_on(self.tomas), 2)

    def test_a_partial_success_gives_the_band_and_no_taunted(self) -> None:
        self.telnet(self.mira, "combat taunt Tomas")

        self.resolve(self.partial)

        self.assertEqual(self.taunted_on(self.tomas), 0)
        self.assertTold(self.tomas, f"Intensity +{RATTLE_INTENSITY}")

    def test_a_success_leaves_nothing(self) -> None:
        self.telnet(self.mira, "combat taunt Tomas")

        self.resolve(self.success)

        self.assertEqual(self.taunted_on(self.tomas), 0)

    def test_the_web_taunt_at_a_fighter_declares_too(self) -> None:
        result = self.web(self.mira, "taunt", ally_participant_id=self.tomas_seat.pk)

        self.assertTrue(result.detail.success, result.detail.message)
        self.assertEqual(self.mira_action().focused_ally_target, self.tomas_seat)

    def test_closed_taunting_refuses_the_declaration_with_the_consent_line(self) -> None:
        self.telnet(self.tomas, "consent category taunt=friends")

        told = self.telnet(self.mira, "combat taunt Tomas")

        self.assertIn(NOT_RECEPTIVE_TOMAS, told)
        self.assertIsNone(self.mira_action())

    def test_the_rest_endpoint_carries_the_consent_line_too(self) -> None:
        self.telnet(self.tomas, "consent category taunt=friends")

        response = self.api(self.account_of(self.mira)).post(
            f"/api/combat/{self.encounter.pk}/taunt/",
            {"participant_id": self.tomas_seat.pk},
            format="json",
        )

        self.assertEqual(response.status_code, http_status.HTTP_400_BAD_REQUEST)
        self.assertEqual(response.json(), {"detail": NOT_RECEPTIVE_TOMAS})
        self.assertIsNone(self.mira_action())

    def test_a_seat_sent_beside_another_fighter_s_face_is_still_read_as_the_seat(self) -> None:
        self.telnet(self.tomas, "consent category taunt=friends")
        hobb_face = self.hobb.sheet_data.primary_persona.pk

        result = self.web(
            self.mira, "taunt", ally_participant_id=self.tomas_seat.pk, target_persona_id=hobb_face
        )

        self.assertFalse(result.detail.success)
        self.assertIn(NOT_RECEPTIVE_TOMAS, result.detail.message)
        self.assertIsNone(self.mira_action())

    def test_closed_taunting_does_not_stop_a_taunt_at_an_opponent(self) -> None:
        self.telnet(self.mira, "consent category taunt=friends")

        told = self.telnet(self.mira, "combat taunt Bandit Captain")

        self.assertIn("You taunt Bandit Captain.", told)

    # -- the captain's own taunt ---------------------------------------------------------

    def test_the_captain_s_authored_taunt_leaves_taunted_on_a_failed_roll(self) -> None:
        entry = ThreatPoolEntryFactory(
            pool=self.captain.threat_pool,
            name="Sneering Jibe",
            taunt_potency=14,
            targeting_mode=TargetingMode.SINGLE,
            target_selection=TargetSelection.SPECIFIC_ROLE,
        )
        action = CombatOpponentActionFactory(
            opponent=self.captain, threat_entry=entry, round_number=self.encounter.round_number
        )
        action.targets.add(self.tomas_seat)

        self.resolve(self.failure)

        self.assertEqual(self.taunted_on(self.tomas), 1)

    # -- an encounter with no curve ------------------------------------------------------

    def test_a_fight_with_no_curve_leaves_a_taunted_fighter_alone(self) -> None:
        self.encounter.escalation_curve = None
        self.encounter.save()
        self.telnet(self.mira, "combat taunt Tomas")

        self.resolve(self.failure)

        self.assertEqual(self.taunted_on(self.tomas), 0)
        self.assertNotTold(self.tomas, "[Composure")


class StaffAuthorTaunted(_TauntWorld):
    """The configuration admin page saves Taunted and refuses a condition that cannot be one."""

    def setUp(self) -> None:
        super().setUp()
        self.sign_in_staff()
        self.url = reverse("admin:arxii_socialmaneuverconfig_change", args=[1])
        self.kept = SocialManeuverConfig.objects.get(pk=1).taunt_success_condition_id

    def post_designation(self, template: ConditionTemplate):
        data = untouched_post(self.client.get(self.url))
        data["taunt_success_condition"] = str(template.pk)
        return self.client.post(self.url, data)

    def designated(self) -> int | None:
        return (
            SocialManeuverConfig.objects.filter(pk=1)
            .values_list("taunt_success_condition_id", flat=True)
            .first()
        )

    def shakeable(self, name: str, **category: object) -> ConditionTemplate:
        return ConditionTemplateFactory(
            name=name,
            category=ConditionCategoryFactory(name=f"{name} category", **category),
            break_free_mode=BreakFreeMode.SELF_INITIATED,
            break_free_check_type=self.composure,
            break_free_difficulty_tenths=20,
        )

    def test_the_page_saves_a_condition_staff_authored_as_taunted(self) -> None:
        theirs = self.shakeable("Needled", alters_behavior=False, self_shakeable=True)

        saved = self.post_designation(theirs)

        self.assertEqual(saved.status_code, http_status.HTTP_302_FOUND)
        self.assertEqual(self.designated(), theirs.pk)

    def test_the_page_refuses_a_condition_that_alters_behaviour(self) -> None:
        charm = self.shakeable("Held Charm", alters_behavior=True, self_shakeable=True)

        refused = self.post_designation(charm)

        self.assertEqual(refused.status_code, http_status.HTTP_200_OK)
        self.assertIn("taunt_success_condition", refused.context["adminform"].form.errors)
        self.assertEqual(self.designated(), self.kept)

    def test_the_page_refuses_a_condition_with_a_stage_that_feeds_intensity(self) -> None:
        feeding = self.shakeable("Fed Rage", alters_behavior=False, self_shakeable=True)
        ConditionStageFactory(condition=feeding, intensity_per_round=2)

        refused = self.post_designation(feeding)

        self.assertEqual(refused.status_code, http_status.HTTP_200_OK)
        self.assertIn("taunt_success_condition", refused.context["adminform"].form.errors)
        self.assertEqual(self.designated(), self.kept)

    def test_the_stage_page_refuses_a_feeding_stage_on_the_designated_condition(self) -> None:
        stage = ConditionStageFactory(condition=self.taunted, intensity_per_round=0)
        url = reverse("admin:arxii_conditionstage_change", args=[stage.pk])
        data = untouched_post(self.client.get(url))
        data["intensity_per_round"] = "2"

        refused = self.client.post(url, data)

        self.assertEqual(refused.status_code, http_status.HTTP_200_OK)
        self.assertIn("intensity_per_round", refused.context["adminform"].form.errors)

    def test_the_dashboard_lists_an_unset_designation(self) -> None:
        SocialManeuverConfigFactory(taunt_success_condition=None)

        page = self.client.get(reverse("admin_ops_required_content"))

        self.assertEqual(page.status_code, http_status.HTTP_200_OK)
        self.assertIn(
            "Taunt success condition set on the social maneuver configuration",
            page.content.decode(),
        )
