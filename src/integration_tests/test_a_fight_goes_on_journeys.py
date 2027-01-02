"""Journeys for a fight that goes on from round to round until it ends (#5753).

The rules, from the issue and ADR-0004 (nobody is hurt because they stepped away):

- A fight that opens in a declaring round has a round number and a start time.
- A duel between two players goes on by itself, and so does a fight in a scene with no GM.
  It is on Ready pace: a round resolves when everyone who can act is ready, and the next
  round opens at once. No clock runs, so the round waits for a fighter who is away.
- With a GM, the GM opens each round.
- On Ready pace every action that makes a fighter ready asks whether the round can resolve.
  A fighter who cannot act, or who is busy with a longer technique, is not waited for.
- A flight that succeeds ends a duel.
- A new scene is announced to the room, whoever creates it.

``commits()`` runs what the game does after each command's transaction commits, which is
when the next round opens; a test's own transaction never commits.
"""

from __future__ import annotations

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import AbstractContextManager
from datetime import timedelta
from decimal import Decimal
import logging
import threading
import time
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

from django.apps import apps
from django.db import connection
from django.test import TransactionTestCase, override_settings, tag
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from evennia.objects.models import ObjectDB
from evennia.utils.create import create_script
from evennia.utils.idmapper.models import SharedMemoryModel, flush_cache
from rest_framework.test import APIClient

from actions.factories import (
    ActionTemplateFactory,
    ConsequencePoolEntryFactory,
    ConsequencePoolFactory,
)
from commands import pending_actions
from evennia_extensions.factories import ObjectDBFactory, RoomProfileFactory
from flows.constants import EventName
from flows.consts import FlowActionChoices
from flows.factories import (
    FlowDefinitionFactory,
    FlowStepDefinitionFactory,
    TriggerDefinitionFactory,
)
from flows.models.triggers import TriggerDefinition
from integration_tests.harness import ComesAndGoes, JourneyCase, Mailbox
from integration_tests.test_soul_tether_consent_journeys import _TwoWillingSouls
from server.conf.at_server_startstop import at_server_start
from world.areas.positioning.factories import (
    PositionEdgeFactory,
    PositionFactory,
    RampartFactory,
)
from world.areas.positioning.models import PositionEdge, Rampart
from world.areas.positioning.services import damage_barrier, damage_rampart
from world.battles.constants import BattleOutcome, BattleParticipantStatus
from world.battles.factories import (
    BattleFactory,
    BattleParticipantFactory,
    BattlePlaceFactory,
    BattleSideFactory,
)
from world.battles.services import conclude_battle, open_place_encounter
from world.checks.constants import EffectType
from world.checks.factories import (
    CheckTypeFactory,
    ConsequenceEffectFactory,
    ConsequenceFactory,
)
from world.checks.test_helpers import force_check_outcome, force_every_check_outcome
from world.combat.beat_wiring import wire_encounter_beat_triggers
from world.combat.constants import (
    CONCENTRATION_CHECK_TYPE_NAME,
    ActionCategory,
    ClashActionSlot,
    CombatAllegiance,
    CombatManeuver,
    EncounterOutcome,
    EncounterType,
    OpponentStatus,
    OpponentTier,
    PaceMode,
    ParticipantStatus,
    RiskLevel,
    SustainedKind,
    TargetingMode,
    TargetSelection,
)
from world.combat.duels import create_lethal_duel
from world.combat.factories import (
    ClashFactory,
    CombatEncounterFactory,
    CombatOpponentActionFactory,
    CombatOpponentFactory,
    CombatParticipantFactory,
    CombatRoundActionFactory,
    ComboDefinitionFactory,
    ComboSlotFactory,
    CreatureTemplateFactory,
    SustainedActionFactory,
    ThreatPoolEntryFactory,
    ThreatPoolFactory,
    ThreatRecordFactory,
    seed_scaling_defaults,
    wire_flee_config,
)
from world.combat.models import (
    ClashContribution,
    CombatEncounter,
    CombatOpponent,
    CombatParticipant,
    CombatRoundAction,
    FleeConfig,
    SustainedAction,
)
from world.combat.services import (
    add_participant,
    begin_declaration_phase,
    declare_clash_contribution,
    maybe_resolve_on_ready,
    resolve_round,
)
from world.combat.services.combos.combo_detection import detect_available_combos
from world.combat.services.damage_level import npc_blow_damage
from world.combat.services.encounter.failed_try import FightInMemory
from world.combat.services.thing_damage import damage_thing
from world.combat.tasks import check_and_resolve_timed_encounters
from world.combat.test_helpers import make_fight
from world.conditions.constants import (
    UNCONSCIOUS_CONDITION_NAME,
    CompulsionResult,
    DurationType,
    StackBehavior,
)
from world.conditions.factories import (
    CompulsionFactory,
    CompulsionForbiddenActionFactory,
    CompulsionResistBandFactory,
    ConditionCategoryFactory,
    ConditionCheckModifierFactory,
    ConditionStageFactory,
    ConditionTemplateFactory,
)
from world.conditions.models import ConditionInstance, ConditionTemplate
from world.conditions.services import (
    advance_condition_stage,
    apply_condition,
    decay_condition_severity,
    passes_concealment_check,
    register_detection,
    remove_condition,
)
from world.covenants.constants import DefenseStyle
from world.covenants.factories import CombatStyleFactory, CovenantRoleFactory
from world.events.factories import EventFactory
from world.events.services import complete_event, start_event
from world.fatigue.services import get_or_create_fatigue_pool
from world.game_clock.scripts import SCRIPT_KEY, GameTickScript
from world.game_clock.tasks import batch_condition_expiration_cleanup
from world.gm.constants import GMLevel
from world.gm.factories import GMProfileFactory
from world.items.factories import ItemInstanceFactory, ItemTemplateFactory
from world.magic.audere_majora import PendingAudereMajoraOffer, resolve_audere_majora_offer
from world.magic.constants import RitualExecutionKind
from world.magic.factories import (
    AudereMajoraThresholdFactory,
    CharacterAnimaFactory,
    CharacterTechniqueFactory,
    RitualCheckConfigFactory,
    RitualFactory,
    TechniqueFactory,
)
from world.magic.models import CharacterAnima
from world.mechanics.constants import PropertyHolder
from world.mechanics.factories import AerialPropertyFactory, PrerequisiteFactory, PropertyFactory
from world.mechanics.maneuver_effects import ensure_maneuver_effects
from world.mechanics.models import ObjectDamage
from world.missions.constants import OptionKind, OptionSource
from world.missions.factories import (
    MissionNodeFactory,
    MissionOptionFactory,
    MissionOptionOpponentLineFactory,
    MissionOptionRouteFactory,
    MissionTemplateFactory,
)
from world.missions.services.run import staff_assign_mission
from world.roster.factories import (
    PlayerDataFactory,
    RosterEntryFactory,
    RosterFactory,
    RosterTenureFactory,
)
from world.roster.models.choices import RosterType
from world.roster.services.selection import set_selected_entry
from world.scenes.action_constants import ActionRequestStatus
from world.scenes.constants import RoundStatus, SceneAction
from world.scenes.factories import (
    SceneActionRequestFactory,
    SceneFactory,
    SceneParticipationFactory,
)
from world.scenes.level_services import level_for_character_scene
from world.scenes.models import Scene, SceneActionRequest
from world.scenes.tests.cast_test_helpers import (
    attach_behavior_altering_condition,
    make_benign_castable_technique,
    make_hostile_castable_technique,
)
from world.seeds.modifier_values import seed_modifier_value_tables
from world.species.factories import SpeciesFactory
from world.traits.factories import CheckOutcomeFactory, CheckSystemSetupFactory
from world.traits.models import CheckOutcome
from world.traits.services import ensure_canonical_check_outcome
from world.vitals.aging import AGING_CHECK_TYPE_NAME, FRAILTY_CONDITION_NAME, run_decline_checks
from world.vitals.constants import CharacterLifeState
from world.vitals.harm.services import deal_harm
from world.vitals.harm.types import Harm
from world.vitals.models import CharacterVitals
from world.vitals.seeds import ensure_unconscious_condition
from world.vitals.services import (
    calculate_wake_difficulty,
    get_vitals_consequence_config,
)

FULL_HEALTH = 100
# The sentence a cast outside a fight is refused with (`validate_cast_target`, #1793).
NOT_THIS_TARGET = "Target does not meet this technique's targeting requirement."


def scene_frames(page: Mailbox) -> list[dict[str, Any]]:
    """The ``scene`` messages sent to the pages that play one character (#5774)."""
    return [kwargs["scene"][1] for _args, kwargs in page.calls if "scene" in kwargs]


def memory_that_differs() -> list[tuple[Any, ...]]:
    """Each value that a row held in memory has and its table does not."""
    differing = []
    for model in apps.get_app_config("arxii").get_models():
        if model._meta.proxy or not issubclass(model, SharedMemoryModel):
            continue
        held = {row.pk: row for row in model.get_all_cached_instances()}
        stored = {
            values["pk"]: values
            for values in model.objects.filter(pk__in=held).values(
                "pk", *(field.attname for field in model._meta.concrete_fields)
            )
        }
        for pk, row in held.items():
            differing += [
                (model.__name__, pk, name, row.__dict__.get(name), value)
                for name, value in stored.get(pk, {"pk": None}).items()
                if row.__dict__.get(name, value) != value or pk not in stored
            ]
    return differing


class _TheYard(JourneyCase):
    """The Yard, with no scene in it, where Wynn, Tobias and Orla stand unhurt."""

    def setUp(self) -> None:
        super().setUp()
        # The cast cooldown is process-wide and keyed by sheet pk, which a class's tests share.
        pending_actions._LAST_ACTED.clear()
        self.addCleanup(pending_actions._LAST_ACTED.clear)

    yard_pk: int
    wynn_pk: int
    tobias_pk: int
    orla_pk: int

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        CheckSystemSetupFactory.create()
        ensure_maneuver_effects()
        seed_scaling_defaults()
        for check_type in ("Unarmed Attack", "Melee Attack"):
            CheckTypeFactory(name=check_type)
        with override_settings(SEED_SAMPLE_CONTENT=True):
            wire_flee_config()
        yard = cls.make_room("The Yard")
        for name in ("Wynn", "Tobias", "Orla"):
            character = cls.make_player(name, room=yard)
            CharacterVitals.objects.create(
                character_sheet=character.sheet_data,
                health=FULL_HEALTH,
                max_health=FULL_HEALTH,
                base_max_health=FULL_HEALTH,
            )
            setattr(cls, f"{name.lower()}_pk", character.pk)
        cls.yard_pk = yard.pk
        flush_cache()

    @property
    def yard(self) -> ObjectDB:
        return ObjectDB.objects.get(pk=self.yard_pk)

    @property
    def wynn(self) -> ObjectDB:
        return self._played(self.wynn_pk)

    @property
    def tobias(self) -> ObjectDB:
        return self._played(self.tobias_pk)

    @property
    def orla(self) -> ObjectDB:
        return self._played(self.orla_pk)

    @staticmethod
    def _played(pk: int) -> ObjectDB:
        return ObjectDB.objects.get(pk=pk)

    def commits(self) -> AbstractContextManager:
        return self.captureOnCommitCallbacks(execute=True)

    def guard(self, character: ObjectDB) -> None:
        """Guard: a maneuver that needs no target and makes the fighter ready."""
        with self.commits():
            result = self.web(character, "combat_interpose")
        self.assertTrue(result.detail.success, result.detail.message)

    def fight_now(self) -> CombatEncounter:
        """The newest fight, as the database holds it."""
        encounter = CombatEncounter.objects.order_by("-pk").first()
        self.assertIsNotNone(encounter)
        encounter.refresh_from_db()
        return encounter

    def seat(self, character: ObjectDB) -> CombatParticipant:
        return CombatParticipant.objects.get(
            encounter=self.fight_now(), character_sheet=character.sheet_data
        )

    def assertDeclaring(self, round_number: int) -> None:  # noqa: N802 - unittest style
        fight = self.fight_now()
        self.assertEqual((fight.status, fight.round_number), (RoundStatus.DECLARING, round_number))
        self.assertIsNotNone(fight.round_started_at)

    def flees(self, character: ObjectDB, outcome: str) -> None:
        with (
            force_every_check_outcome(ensure_canonical_check_outcome(outcome)),
            self.commits(),
        ):
            told = self.telnet(character, "combat flee")
        self.assertIn("You declare a desperate flee.", told)


class _ADuel(_TheYard):
    """Wynn challenges Tobias and Tobias accepts, in a room with no scene."""

    def accept_a_duel(self) -> CombatEncounter:
        self.assertFalse(Scene.objects.active_for_room(self.yard).exists())
        self.telnet(self.wynn, "duel challenge Tobias")
        with self.commits():
            told = self.telnet(self.tobias, "duel accept")
        self.assertIn("You accept the duel challenge.", told)
        return self.fight_now()

    def body_of(self, character: ObjectDB) -> CombatOpponent:
        """The surface the other duelist hits."""
        return CombatOpponent.objects.get(mirrors_participant=self.seat(character))

    def strikes_down(self, striker: ObjectDB, struck: ObjectDB) -> None:
        """``striker`` lands a blow on ``struck``, who has 1 health left, and both are ready."""
        body = self.body_of(struck)
        body.health = 1
        body.save(update_fields=["health"])
        declared = self.web(striker, "combat_strike", opponent_id=body.pk)
        self.assertTrue(declared.detail.success, declared.detail.message)
        self.guard(struck)
        with (
            force_every_check_outcome(ensure_canonical_check_outcome("Critical Success")),
            self.commits(),
        ):
            told = self.telnet(striker, "combat ready")
        self.assertIn("You are ready.", told)


class ADuelBetweenPlayersGoesOn(_ADuel):
    @tag("regression")
    def test_an_accepted_duel_opens_round_one_with_a_start_time(self) -> None:
        """Regression for #5753. The declaring round had number 0 and no start time."""
        fight = self.accept_a_duel()

        self.assertDeclaring(1)
        self.assertEqual(fight.pace_mode, PaceMode.READY)

    @tag("regression")
    def test_the_duel_runs_three_rounds_and_one_of_them_wins(self) -> None:
        """Regression for #5753. No round resolved, and nobody could open the next."""
        self.accept_a_duel()

        for round_number in (1, 2, 3):
            self.assertDeclaring(round_number)
            self.guard(self.wynn)
            self.assertDeclaring(round_number)
            self.guard(self.tobias)
        self.assertDeclaring(4)
        self.strikes_down(self.wynn, self.tobias)

        fight = self.fight_now()
        self.assertEqual(
            (fight.status, fight.outcome), (RoundStatus.COMPLETED, EncounterOutcome.VICTORY)
        )
        self.assertEqual(fight.duel_winner, self.wynn.sheet_data)
        self.assertEqual(fight.round_number, 4)

    @tag("regression")
    def test_a_duel_with_a_gm_in_the_scene_goes_on_by_itself_too(self) -> None:
        """Regression for #5753."""
        scene = SceneFactory(room=self.yard, is_active=True)
        SceneParticipationFactory(scene=scene, account=self.account_of(self.orla), is_gm=True)
        self.telnet(self.wynn, "duel challenge Tobias")
        with self.commits():
            self.telnet(self.tobias, "duel accept")

        self.guard(self.wynn)
        self.guard(self.tobias)

        self.assertDeclaring(2)

    @tag("regression")
    def test_a_gm_who_takes_the_pace_opens_the_next_round(self) -> None:
        """Regression for #5753. A pace the GM set stays, and no round opens on a clock."""
        scene = SceneFactory(room=self.yard, is_active=True)
        SceneParticipationFactory(scene=scene, account=self.account_of(self.orla), is_gm=True)
        self.telnet(self.wynn, "duel challenge Tobias")
        with self.commits():
            self.telnet(self.tobias, "duel accept")
        self.assertDeclaring(1)
        self.telnet(self.orla, "encounter pace manual")
        with self.commits():
            self.telnet(self.orla, "encounter resolve")
        self.assertEqual(self.fight_now().status, RoundStatus.BETWEEN_ROUNDS)

        with self.commits():
            self.telnet(self.orla, "encounter begin")

        self.assertDeclaring(2)
        self.assertEqual(self.fight_now().pace_mode, PaceMode.MANUAL)

    @tag("regression")
    def test_the_round_waits_for_a_duelist_who_is_away(self) -> None:
        """Regression for #5753. No clock resolves the round, however long it has been open."""
        fight = self.accept_a_duel()
        self.guard(self.wynn)
        fight.round_started_at = timezone.now() - timedelta(days=3)
        fight.save(update_fields=["round_started_at"])

        with self.commits():
            resolved = check_and_resolve_timed_encounters()

        self.assertEqual(resolved, [])
        self.assertDeclaring(1)
        vitals = CharacterVitals.objects.get(character_sheet=self.tobias.sheet_data)
        self.assertEqual(vitals.health, FULL_HEALTH)

    @tag("regression")
    def test_a_round_that_has_resolved_does_not_resolve_twice(self) -> None:
        """Regression for #5753. Two players ready together ask twice; one round resolves."""
        self.accept_a_duel()
        self.guard(self.wynn)
        self.guard(self.tobias)
        self.assertDeclaring(2)

        with self.commits():
            self.assertIsNone(maybe_resolve_on_ready(self.fight_now()))

        self.assertDeclaring(2)

    @tag("regression")
    def test_a_flight_ends_the_duel_and_the_one_who_stayed_wins(self) -> None:
        """Regression for #5753. The duel stayed open after a duelist fled."""
        self.accept_a_duel()
        self.guard(self.wynn)

        self.flees(self.tobias, "Success")

        self.assertEqual(self.seat(self.tobias).status, ParticipantStatus.FLED)
        fight = self.fight_now()
        self.assertEqual(
            (fight.status, fight.outcome), (RoundStatus.COMPLETED, EncounterOutcome.VICTORY)
        )
        self.assertEqual(fight.duel_winner, self.wynn.sheet_data)

    @tag("regression")
    def test_a_duel_takes_no_third_seat(self) -> None:
        """Regression for #5753. Anybody in the room could join a duel between two others."""
        self.accept_a_duel()

        told = self.telnet(self.orla, "combat join")

        self.assertIn("Only the two duelists can fight in this duel.", told)
        self.assertFalse(
            CombatParticipant.objects.filter(character_sheet=self.orla.sheet_data).exists()
        )

    @tag("regression")
    def test_a_gm_reads_why_nobody_can_be_added_to_a_duel(self) -> None:
        """Regression for #5753. The website said "Failed to add participant."."""
        fight = self.accept_a_duel()
        SceneParticipationFactory(scene=fight.scene, account=self.account_of(self.orla), is_gm=True)

        for added, reason in (
            (self.orla, "Only the two duelists can fight in this duel."),
            (self.wynn, "Already participating in this encounter."),
        ):
            refused = self.api(self.account_of(self.orla)).post(
                f"/api/combat/{fight.pk}/add_participant/",
                {"character_sheet_id": added.sheet_data.pk},
                format="json",
            )
            self.assertEqual((refused.status_code, refused.json()["detail"]), (400, reason))

    @tag("regression")
    def test_magic_brings_nobody_else_into_a_duel(self) -> None:
        """Regression for #5753. A cast seated its caster, or put a third body in the duel."""
        self.accept_a_duel()
        technique = make_hostile_castable_technique()
        for caster in (self.orla, self.wynn):
            CharacterTechniqueFactory(character=caster.sheet_data, technique=technique)
            CharacterAnimaFactory(character=caster.sheet_data, current=20, maximum=20)
        for speaker in (self.wynn, self.tobias, self.orla):
            self.telnet(speaker, "say Good evening.")

        told = self.telnet(self.orla, f"cast {technique.name} at Tobias")

        self.assertIn("Only the two duelists can fight in this duel.", told)
        fight = self.fight_now()
        self.assertEqual((fight.participants.count(), fight.opponents.count()), (2, 2))

    @tag("regression")
    def test_only_the_two_duelists_decide_a_duel(self) -> None:
        """Regression for #5753. The flight of a third player, who joined before the duel was
        closed to others, ended it with a winner."""
        fight = self.accept_a_duel()
        CombatParticipantFactory(encounter=fight, character_sheet=self.orla.sheet_data)
        self.guard(self.wynn)
        self.guard(self.tobias)

        self.flees(self.orla, "Success")

        self.assertEqual(self.seat(self.orla).status, ParticipantStatus.FLED)
        self.assertDeclaring(2)
        self.assertIsNone(self.fight_now().duel_winner)

        self.guard(self.wynn)
        self.flees(self.tobias, "Success")

        fight = self.fight_now()
        self.assertEqual(
            (fight.status, fight.outcome), (RoundStatus.COMPLETED, EncounterOutcome.VICTORY)
        )
        self.assertEqual(fight.duel_winner, self.wynn.sheet_data)

    @tag("regression")
    def test_a_flight_that_fails_leaves_the_duel_open(self) -> None:
        """Regression for #5753."""
        self.accept_a_duel()
        self.guard(self.wynn)

        self.flees(self.tobias, "Failure")

        self.assertDeclaring(2)
        self.assertEqual(self.seat(self.tobias).status, ParticipantStatus.ACTIVE)

    @tag("regression")
    def test_when_both_flee_at_once_nobody_wins(self) -> None:
        """Regression for #5753."""
        self.accept_a_duel()

        self.flees(self.wynn, "Success")
        self.flees(self.tobias, "Success")

        fight = self.fight_now()
        self.assertEqual(
            (fight.status, fight.outcome), (RoundStatus.COMPLETED, EncounterOutcome.FLED)
        )
        self.assertIsNone(fight.duel_winner)

    @tag("regression")
    def test_a_round_nobody_can_act_in_waits(self) -> None:
        """Regression for #5753. It opens once and does not spin."""
        self.accept_a_duel()
        self.guard(self.wynn)
        # Both are ready, and both fall before the fight asks whether the round can resolve.
        with self.captureOnCommitCallbacks() as asked:
            declared = self.web(self.tobias, "combat_interpose")
        self.assertTrue(declared.detail.success, declared.detail.message)
        with patch("world.vitals.services.can_act", return_value=False), self.commits():
            for ask in asked:
                ask()
            self.assertIsNone(maybe_resolve_on_ready(self.fight_now()))

        self.assertDeclaring(1)

    @tag("regression")
    def test_rounds_run_through_while_both_are_busy_with_a_longer_technique(self) -> None:
        """Regression for #5753. Nobody has a choice to make until the techniques are done."""
        CheckTypeFactory(name=CONCENTRATION_CHECK_TYPE_NAME)
        technique = make_hostile_castable_technique()
        technique.windup_rounds = 2
        technique.save(update_fields=["windup_rounds"])
        self.accept_a_duel()
        for caster, target in ((self.wynn, "Tobias"), (self.tobias, "Wynn")):
            CharacterTechniqueFactory(character=caster.sheet_data, technique=technique)
            CharacterAnimaFactory(character=caster.sheet_data, current=20, maximum=20)
            self.assertDeclaring(1)
            with self.commits():
                told = self.telnet(caster, f"cast {technique.name} at {target}")
                told += self.telnet(caster, "combat ready")
            self.assertIn("You are ready.", told)

        self.assertFalse(SustainedAction.objects.exists())
        self.assertDeclaring(4)

    @tag("regression")
    def test_the_new_scene_is_announced_to_both_pages(self) -> None:
        """Regression for #5753. The room's pages were never told a scene had begun."""
        pages = [self.mailbox(who) for who in (self.wynn, self.tobias)]

        self.accept_a_duel()

        scene = Scene.objects.active_for_room(self.yard).get()
        for page in pages:
            self.assertEqual(
                [(frame["action"], frame["scene"]["id"]) for frame in scene_frames(page)],
                [(SceneAction.START, scene.pk)],
            )


class ALethalDuelGoesOn(_TheYard):
    """Wynn faces a named foe alone, in a room with no scene."""

    def setUp(self) -> None:
        super().setUp()
        with self.commits():
            create_lethal_duel(
                self.wynn.sheet_data,
                {"name": "The Ogre", "max_health": 60, "threat_pool": ThreatPoolFactory()},
                self.yard,
            )

    @tag("regression")
    def test_it_opens_round_one_and_goes_on(self) -> None:
        """Regression for #5753."""
        self.assertDeclaring(1)
        self.assertEqual(self.fight_now().pace_mode, PaceMode.READY)

        self.guard(self.wynn)

        self.assertDeclaring(2)

    @tag("regression")
    def test_a_flight_ends_it_as_fled(self) -> None:
        """Regression for #5753."""
        self.flees(self.wynn, "Success")

        fight = self.fight_now()
        self.assertEqual(
            (fight.status, fight.outcome), (RoundStatus.COMPLETED, EncounterOutcome.FLED)
        )
        self.assertIsNone(fight.duel_winner)

    @tag("regression")
    def test_a_foe_who_flees_leaves_the_victory_to_the_one_who_stayed(self) -> None:
        """Regression for #5753."""
        ogre = CombatOpponent.objects.get(encounter=self.fight_now())
        ogre.status = OpponentStatus.FLED
        ogre.save(update_fields=["status"])

        self.guard(self.wynn)

        fight = self.fight_now()
        self.assertEqual(
            (fight.status, fight.outcome), (RoundStatus.COMPLETED, EncounterOutcome.VICTORY)
        )
        self.assertEqual(fight.duel_winner, self.wynn.sheet_data)

    @tag("regression")
    def test_when_the_foe_leaves_in_the_same_round_nobody_wins(self) -> None:
        """Regression for #5753. The player who fled was recorded as the winner."""
        ogre = CombatOpponent.objects.get(encounter=self.fight_now())
        ogre.status = OpponentStatus.FLED
        ogre.save(update_fields=["status"])

        self.flees(self.wynn, "Success")

        fight = self.fight_now()
        self.assertEqual(
            (fight.status, fight.outcome), (RoundStatus.COMPLETED, EncounterOutcome.FLED)
        )
        self.assertIsNone(fight.duel_winner)


class _AFightWithAGm(_TheYard):
    """Orla runs the Yard's scene; Wynn and Tobias face a brute she put there."""

    def setUp(self) -> None:
        super().setUp()
        self.scene = SceneFactory(room=self.yard, is_active=True)
        SceneParticipationFactory(scene=self.scene, account=self.account_of(self.orla), is_gm=True)
        self.gm = self.api(self.account_of(self.orla))
        created = self.gm.post("/api/combat/", {"scene": self.scene.pk}, format="json")
        self.assertEqual(created.status_code, 201, created.content)
        self.fight_pk = created.json()["id"]
        fight = self.fight_now()
        for character in (self.wynn, self.tobias):
            add_participant(fight, character.sheet_data)
        self.brute = CombatOpponentFactory(
            encounter=fight,
            name="Brute",
            tier=OpponentTier.MOOK,
            health=200,
            max_health=200,
            threat_pool=None,
        )

    def begin(self) -> None:
        with self.commits():
            response = self.gm.post(f"/api/combat/{self.fight_pk}/begin_round/")
        self.assertEqual(response.status_code, 200, response.content)

    def the_timer_runs_out(self) -> list[int]:
        fight = CombatEncounter.objects.get(pk=self.fight_pk)
        fight.round_started_at = timezone.now() - timedelta(days=1)
        fight.save(update_fields=["round_started_at"])
        with self.commits():
            return check_and_resolve_timed_encounters()

    def on_ready_pace(self) -> None:
        self.telnet(self.orla, "encounter pace ready")


class AFightWithAGmStaysWithTheGm(_AFightWithAGm):
    def test_the_gm_opens_round_one_and_round_two_on_the_default_pace(self) -> None:
        self.assertEqual(self.fight_now().pace_mode, PaceMode.TIMED)
        self.begin()
        self.assertDeclaring(1)
        self.assertEqual(self.fight_now().pace_mode, PaceMode.TIMED)

        with self.commits():
            self.assertIn("The round resolves.", self.telnet(self.orla, "encounter resolve"))
        self.assertEqual(self.fight_now().status, RoundStatus.BETWEEN_ROUNDS)

        self.begin()
        self.assertDeclaring(2)

    @tag("regression")
    def test_every_choice_that_makes_a_fighter_ready_can_be_the_last_one(self) -> None:
        """Regression for #5753. Eight choices never asked whether the round could resolve."""
        self.on_ready_pace()
        seat = self.seat(self.wynn)
        tonic = ItemInstanceFactory(
            template=ItemTemplateFactory(name="Tonic"),
            game_object=ObjectDBFactory(db_key="Tonic", location=self.tobias),
        )
        CheckTypeFactory(name="Taunt")
        with patch("world.combat.services.declarations.parley._parley_gate_met", return_value=True):
            choices = (
                ("combat_flee", {}),
                ("combat_cover", {"ally_participant_id": seat.pk}),
                ("combat_interpose", {}),
                ("taunt", {"opponent_id": self.brute.pk}),
                ("combat_parley", {"opponent_id": self.brute.pk}),
                ("combat_use", {"item_instance_id": tonic.pk}),
                ("combat_succor", {"ally_participant_id": seat.pk}),
                ("combat_demoralize", {"opponent_id": self.brute.pk}),
            )
            failure = ensure_canonical_check_outcome("Failure")
            for round_number, (key, kwargs) in enumerate(choices, start=1):
                with self.subTest(choice=key), force_every_check_outcome(failure):
                    self.begin()
                    self.assertDeclaring(round_number)
                    self.guard(self.wynn)
                    self.assertDeclaring(round_number)
                    with self.commits():
                        result = self.web(self.tobias, key, **kwargs)
                    self.assertTrue(result.detail.success, result.detail.message)
                    self.assertEqual(self.fight_now().status, RoundStatus.BETWEEN_ROUNDS)
                if self.fight_now().status == RoundStatus.DECLARING:
                    # Not reached once the choice resolves the round: this only lets each
                    # later choice be tried on its own when an earlier one fails.
                    with force_every_check_outcome(failure):
                        resolve_round(self.fight_now())

    @tag("regression")
    def test_a_taunt_does_not_bring_back_a_fighter_who_still_holds_a_cast(self) -> None:
        """Regression for a refused Taunt that put the fighter who had left back in the fight."""
        CheckTypeFactory(name="Taunt")
        fight = self.fight_now()
        fight.encounter_type = EncounterType.OPEN_ENCOUNTER  # one may leave it between rounds
        fight.save(update_fields=["encounter_type"])
        self.begin()
        SustainedActionFactory(
            encounter=self.fight_now(),
            participant=self.seat(self.tobias),
            sustained_kind=SustainedKind.TECHNIQUE,
            technique=TechniqueFactory(windup_rounds=2),
            declared_round=1,
            resolves_round=3,
        )
        with self.commits():
            self.telnet(self.orla, "encounter resolve")
        self.telnet(self.tobias, "combat leave")
        self.assertEqual(self.seat(self.tobias).status, ParticipantStatus.REMOVED)
        self.begin()
        self.assertDeclaring(2)

        self.assertIn("you are still holding", self.telnet(self.tobias, "taunt Wynn"))
        self.assertEqual(self.seat(self.tobias).status, ParticipantStatus.REMOVED)

    @tag("regression")
    def test_a_round_does_not_wait_for_the_dead_or_the_busy(self) -> None:
        """Regression for #5753. One fighter who could not act blocked everybody else."""
        self.on_ready_pace()
        self.begin()
        SustainedActionFactory(
            encounter=self.fight_now(),
            participant=self.seat(self.tobias),
            sustained_kind=SustainedKind.TECHNIQUE,
            technique=TechniqueFactory(windup_rounds=2),
            declared_round=0,
            resolves_round=2,
            absorption_budget=50,
        )

        self.guard(self.wynn)
        self.assertEqual(self.fight_now().status, RoundStatus.BETWEEN_ROUNDS)

        self.fight_now().sustained_actions.all().delete()
        vitals = CharacterVitals.objects.get(character_sheet=self.tobias.sheet_data)
        vitals.life_state = CharacterLifeState.DEAD
        vitals.save(update_fields=["life_state"])
        self.begin()
        self.assertDeclaring(2)

        self.guard(self.wynn)
        self.assertEqual(self.fight_now().status, RoundStatus.BETWEEN_ROUNDS)

    def test_the_round_goes_on_when_the_gm_removes_the_one_it_waited_for(self) -> None:
        self.on_ready_pace()
        self.begin()
        self.guard(self.wynn)

        with self.commits():
            removed = self.gm.post(
                f"/api/combat/{self.fight_pk}/remove_participant/",
                {"participant_id": self.seat(self.tobias).pk},
                format="json",
            )

        self.assertEqual(removed.status_code, 200, removed.content)
        self.assertEqual(self.fight_now().status, RoundStatus.BETWEEN_ROUNDS)

    @tag("regression")
    def test_a_round_that_fails_to_resolve_spoils_no_choice_and_can_be_tried_again(self) -> None:
        """Regression for #5753. The choice is saved, so no fault of the round may make it look
        refused. Here no flee rules are authored, which only a resolving flight finds out."""
        FleeConfig.objects.all().delete()
        flush_cache()
        self.on_ready_pace()
        self.begin()
        self.guard(self.wynn)

        with (
            self.assertLogs("django.test", "ERROR") as logged,
            self.commits(),
        ):
            told = self.telnet(self.tobias, "combat flee")

        self.assertIn("You declare a desperate flee.", told)
        self.assertIn("ask_after_a_choice", logged.output[0])
        self.assertDeclaring(1)

        # A fighter who chooses anew tries again; the round goes on once it can.
        with override_settings(SEED_SAMPLE_CONTENT=True):
            wire_flee_config()
        flush_cache()
        self.guard(self.tobias)

        self.assertEqual(self.fight_now().status, RoundStatus.BETWEEN_ROUNDS)

    def declare_a_round_that_fails(self, pace: str = "ready") -> None:
        """Wynn casts at the brute, and no flee rules are authored: once Tobias has chosen to
        flee, the round fails after Wynn's cast."""
        FleeConfig.objects.all().delete()
        technique = make_hostile_castable_technique()
        CharacterTechniqueFactory(character=self.wynn.sheet_data, technique=technique)
        CharacterAnimaFactory(character=self.wynn.sheet_data, current=20, maximum=20)
        flush_cache()
        self.telnet(self.orla, f"encounter pace {pace}")
        self.begin()
        told = self.telnet(self.wynn, f"cast {technique.name} at Brute")
        self.assertIn("You are ready.", self.telnet(self.wynn, "combat ready"), told)

    def rows_sent_by(self, does: Callable[[], object]) -> list[str]:
        """The rows of the fight that the room's pages are sent while ``does`` runs."""
        with patch("evennia.objects.objects.DefaultObject.msg", autospec=True) as sent:
            does()
        return [
            call.kwargs["interaction"][1]["content"]
            for call in sent.call_args_list
            if "interaction" in call.kwargs
        ]

    def fail_a_round_in_which_wynn_casts(self) -> list[str]:
        """Tobias's flight is the last choice. Returns the rows the pages were sent."""
        self.declare_a_round_that_fails()
        return self.tobias_flees_and_the_round_fails()

    def tobias_flees_and_the_round_fails(self) -> list[str]:
        def flees() -> None:
            with self.assertLogs("django.test", "ERROR"), self.commits():
                self.telnet(self.tobias, "combat flee")

        sent = self.rows_sent_by(flees)
        self.assertDeclaring(1)
        return sent

    def assertLeavesNothing(self, tries: Callable[[], object]) -> None:  # noqa: N802 - unittest style
        """``tries`` a round on the default pace, which fails after Wynn's cast."""
        self.declare_a_round_that_fails("timed")
        self.telnet(self.tobias, "combat flee")

        self.assertEqual(self.rows_sent_by(tries), [])

        self.assertDeclaring(1)
        self.assertEqual(memory_that_differs(), [])
        anima = CharacterAnima.objects.get(character=self.wynn.sheet_data)
        self.assertEqual(anima.current, 20)

    @tag("regression")
    def test_a_round_that_the_timer_fails_to_resolve_leaves_nothing(self) -> None:
        """Regression for #5753. Only a round on Ready pace put memory back and kept its blows
        out of the feed."""

        def by_the_timer() -> None:
            with self.assertLogs("world.combat.tasks", "ERROR"):
                self.the_timer_runs_out()

        self.assertLeavesNothing(by_the_timer)

    @tag("regression")
    def test_a_round_that_a_gm_fails_to_resolve_on_the_web_leaves_nothing(self) -> None:
        """Regression for #5753."""

        def by_the_web() -> None:
            with self.commits():
                refused = self.gm.post(f"/api/combat/{self.fight_pk}/resolve_round/")
            self.assertGreaterEqual(refused.status_code, 400)

        self.assertLeavesNothing(by_the_web)

    @tag("regression")
    def test_a_round_that_a_gm_fails_to_resolve_on_telnet_leaves_nothing(self) -> None:
        """Regression for #5753."""

        def by_telnet() -> None:
            with self.assertRaises(FleeConfig.DoesNotExist), self.commits():
                self.telnet(self.orla, "encounter resolve")

        self.assertLeavesNothing(by_telnet)

    @tag("regression")
    def test_the_timer_tries_a_failed_round_again_only_when_a_declaration_changes(self) -> None:
        """Regression for #5753. It tried again at every tick."""
        self.declare_a_round_that_fails("timed")
        self.telnet(self.tobias, "combat flee")
        with self.assertLogs("world.combat.tasks", "ERROR"):
            self.the_timer_runs_out()

        with self.assertNoLogs("world.combat.tasks", "ERROR"):
            self.assertEqual(self.the_timer_runs_out(), [])
        self.assertDeclaring(1)

        self.guard(self.tobias)
        self.assertEqual(self.the_timer_runs_out(), [self.fight_pk])
        self.assertEqual(self.fight_now().status, RoundStatus.BETWEEN_ROUNDS)

    def test_the_timer_goes_on_once_a_crossing_is_decided(self) -> None:
        """The crossing held the round, so its end counts as a change (#5753)."""
        self.begin()
        offer = PendingAudereMajoraOffer.objects.create(
            character_sheet=self.wynn.sheet_data,
            threshold=AudereMajoraThresholdFactory(),
            fired_intensity=30,
            soulfray_stage_order=3,
        )
        with self.assertLogs("world.combat.tasks", "ERROR"):
            self.the_timer_runs_out()
        with self.commits():
            resolve_audere_majora_offer(offer.pk, accept=False)

        self.assertEqual(self.the_timer_runs_out(), [self.fight_pk])

    @tag("regression")
    def test_a_round_that_fails_to_resolve_mends_what_it_struck_in_the_room(self) -> None:
        """Regression for #5753. A thing, a wall and a rampart kept the failed round's damage in
        memory, and the next blow was counted from there."""
        crate = ObjectDBFactory(db_key="Crate", location=self.yard)
        damage_thing(crate, 1, level=Decimal(5))
        places = [PositionFactory(room=self.yard, name=name) for name in ("Gate", "Well")]
        PositionEdgeFactory(
            position_a=places[0],
            position_b=places[1],
            is_passable=False,
            integrity=9,
            max_integrity=9,
        )
        RampartFactory(position=places[1])
        self.declare_a_round_that_fails()
        # Held in memory from here on, as a room in play has them.
        crate = ObjectDB.objects.get(pk=crate.pk)
        damage = ObjectDamage.objects.get(objectdb=crate)
        wall, rampart = PositionEdge.objects.get(), Rampart.objects.get()

        def strikes_all_and_fails() -> None:
            damage_thing(crate, 2, level=Decimal(5))
            damage_barrier(wall, 3)
            damage_rampart(rampart, 4)
            raise FleeConfig.DoesNotExist

        with patch(
            "world.combat.services.declarations.flee.get_flee_config",
            side_effect=strikes_all_and_fails,
        ):
            self.tobias_flees_and_the_round_fails()

        self.assertEqual(damage.damage_taken, 1)
        self.assertEqual((wall.integrity, rampart.integrity), (9, 24))
        self.assertEqual(memory_that_differs(), [])

    @tag("regression")
    def test_a_round_that_fails_to_resolve_leaves_no_blow_in_the_feed(self) -> None:
        """Regression for #5753. The room read blows that were rolled back."""
        self.assertEqual(self.fail_a_round_in_which_wynn_casts(), [])

    @tag("regression")
    def test_a_round_that_fails_to_resolve_costs_nobody_anima(self) -> None:
        """Regression for #5753. The row the server holds in memory kept the spend."""
        self.fail_a_round_in_which_wynn_casts()

        anima = CharacterAnima.objects.get(character=self.wynn.sheet_data)
        self.assertEqual(anima.current, 20)

    @tag("regression")
    def test_a_round_that_fails_to_resolve_leaves_memory_as_the_database(self) -> None:
        """Regression for #5753. Every row that the server holds in memory after the failed try
        has the values its table has, and none is of the try's own making."""
        self.fail_a_round_in_which_wynn_casts()

        self.assertEqual(memory_that_differs(), [])

    @tag("regression")
    def test_only_a_changed_declaration_tries_a_failed_round_again(self) -> None:
        """Regression for #5753. Every action tried again, even a line of talk."""
        self.fail_a_round_in_which_wynn_casts()

        with (
            patch(
                "world.combat.services.encounter.readiness.resolve_round", wraps=resolve_round
            ) as tried,
            self.commits(),
        ):
            self.telnet(self.wynn, "say Again.")
            self.telnet(self.tobias, "say Again.")
        self.assertEqual(tried.call_count, 0)

        self.guard(self.tobias)
        self.assertEqual(self.fight_now().status, RoundStatus.BETWEEN_ROUNDS)

    def wynn_casts_at_a_brute_that_does_not_qualify(self, pace: str) -> str:
        """Wynn's technique reaches only a target in the air, and the Brute stands on the
        ground. Nothing refuses the choice. Returns the name of the technique."""
        technique = make_hostile_castable_technique()
        technique.target_prerequisites.add(
            PrerequisiteFactory(
                property=AerialPropertyFactory(),
                property_holder=PropertyHolder.TARGET,
                minimum_value=1,
            )
        )
        CharacterTechniqueFactory(character=self.wynn.sheet_data, technique=technique)
        CharacterAnimaFactory(character=self.wynn.sheet_data, current=20, maximum=20)
        flush_cache()
        self.telnet(self.orla, f"encounter pace {pace}")
        self.begin()
        told = self.telnet(self.wynn, f"cast {technique.name} at Brute")
        self.assertIn("You are ready.", self.telnet(self.wynn, "combat ready"), told)
        return technique.name

    def assertTheCastFalteredForFree(self, technique_name: str) -> None:  # noqa: N802
        """The round is over, the room read that the cast faltered, Wynn read why, and the
        cast cost her nothing and touched nobody."""
        self.assertEqual(self.fight_now().status, RoundStatus.BETWEEN_ROUNDS)
        self.assertShownRow(self.tobias, f"Wynn’s {technique_name} falters before it can be cast.")
        self.assertTold(self.wynn, NOT_THIS_TARGET)
        anima = CharacterAnima.objects.get(character=self.wynn.sheet_data)
        self.assertEqual(anima.current, 20)
        fatigue = get_or_create_fatigue_pool(self.wynn.sheet_data)
        self.assertEqual(
            (fatigue.physical_current, fatigue.social_current, fatigue.mental_current), (0, 0, 0)
        )
        self.assertEqual(CombatOpponent.objects.get(pk=self.brute.pk).health, 200)

    @tag("regression")
    def test_a_cast_at_a_target_that_does_not_qualify_falters_and_the_round_goes_on(self) -> None:
        """Regression for #6227. The whole round failed, nobody was told, and the fight
        stood still until somebody chose again."""
        technique_name = self.wynn_casts_at_a_brute_that_does_not_qualify("ready")
        self.watch(self.tobias)

        self.guard(self.tobias)

        self.assertTheCastFalteredForFree(technique_name)

    @tag("regression")
    def test_a_gm_resolves_a_round_with_a_cast_at_a_target_that_does_not_qualify(self) -> None:
        """Regression for #6227. The GM read "An unexpected error occurred" (HTTP 500)."""
        technique_name = self.wynn_casts_at_a_brute_that_does_not_qualify("timed")
        self.guard(self.tobias)
        self.watch(self.tobias)

        with self.commits():
            resolved = self.gm.post(f"/api/combat/{self.fight_pk}/resolve_round/")

        self.assertEqual(resolved.status_code, 200, resolved.content)
        self.assertTheCastFalteredForFree(technique_name)

    @tag("regression")
    def test_a_party_does_not_wait_for_a_bystander_somebody_cast_at(self) -> None:
        """Regression for #5753. The whole party's fight stopped until the bystander joined."""
        self.make_player("Ysmay", room=self.yard)
        newcomer = self.make_player("Corin", room=self.yard)
        technique = make_hostile_castable_technique()
        CharacterTechniqueFactory(character=newcomer.sheet_data, technique=technique)
        CharacterAnimaFactory(character=newcomer.sheet_data, current=20, maximum=20)
        self.on_ready_pace()
        self.begin()
        for name in ("Ysmay", "Corin"):
            self.telnet(ObjectDB.objects.get(db_key=name), "say Good evening.")
        told = self.telnet(newcomer, f"cast {technique.name} at Ysmay")
        self.assertEqual(self.fight_now().opponents.count(), 2, told)
        self.guard(newcomer)

        self.guard(self.wynn)
        self.guard(self.tobias)

        self.assertEqual(self.fight_now().status, RoundStatus.BETWEEN_ROUNDS)

    @tag("regression")
    def test_a_cast_accepted_after_a_flight_is_refused_in_words(self) -> None:
        """Regression for #5753. In a fight this dangerous a cast at a bystander waits for her
        answer. The one she gave after she had fled got a server error."""
        fight = self.fight_now()
        fight.risk_level = RiskLevel.LETHAL
        fight.save(update_fields=["risk_level"])
        flush_cache()
        ysmay_pk = self.make_player("Ysmay", room=self.yard).pk
        corin_pk = self.make_player("Corin", room=self.yard).pk
        technique = make_hostile_castable_technique()
        self.begin()
        self.telnet(self._played(ysmay_pk), "say Good evening.")
        for pk in (corin_pk, self.orla_pk):
            caster = self._played(pk)
            CharacterTechniqueFactory(character=caster.sheet_data, technique=technique)
            CharacterAnimaFactory(character=caster.sheet_data, current=20, maximum=20)
            self.telnet(caster, "say Good evening.")
            self.telnet(caster, f"cast {technique.name} at Ysmay")
        ysmay = self._played(ysmay_pk)
        self.assertIn("You accept the action against you.", self.telnet(ysmay, "accept"))
        self.assertIn("You join the fight.", self.telnet(ysmay, "combat join"))
        self.telnet(ysmay, "combat flee")
        with (
            force_every_check_outcome(ensure_canonical_check_outcome("Success")),
            self.commits(),
        ):
            self.telnet(self.orla, "encounter resolve")
        self.assertEqual(self.seat(ysmay).status, ParticipantStatus.FLED)

        self.assertIn("That fighter is already out of this fight.", self.telnet(ysmay, "accept"))

    @tag("regression")
    def test_a_ritual_can_be_the_last_choice(self) -> None:
        """Regression for #5753. The web performs a ritual without the dispatcher, which would
        ask whether the round can resolve."""
        CheckTypeFactory(name=CONCENTRATION_CHECK_TYPE_NAME)
        ritual = RitualFactory(
            execution_kind=RitualExecutionKind.SERVICE,
            service_function_path="world.magic.services.placeholder_ritual",
            hedge_accessible=True,
        )
        RitualCheckConfigFactory(ritual=ritual, sustained_rounds=2)
        self.on_ready_pace()
        self.begin()
        self.guard(self.wynn)
        self.assertDeclaring(1)

        with self.commits():
            performed = self.api(self.account_of(self.tobias)).post(
                f"/api/magic/rituals/perform/?character_sheet={self.tobias_pk}",
                {"ritual_id": ritual.pk, "kwargs": {}, "components": []},
                format="json",
            )

        self.assertEqual(performed.status_code, 200, performed.content)
        self.assertEqual(self.fight_now().status, RoundStatus.BETWEEN_ROUNDS)

    @tag("regression")
    def test_a_fighter_committed_to_a_clash_can_say_ready(self) -> None:
        """Regression for #5753. A clash counted as no action, so the round waited forever."""
        self.on_ready_pace()
        self.begin()
        CharacterAnimaFactory(character=self.tobias.sheet_data, current=20, maximum=20)
        clash = ClashFactory(encounter=self.fight_now(), npc_opponent=self.brute)
        declare_clash_contribution(
            participant=self.seat(self.tobias),
            clash=clash,
            action_slot=ClashActionSlot.FOCUSED,
            technique=TechniqueFactory(action_template=ActionTemplateFactory()),
        )
        self.guard(self.wynn)

        with self.commits():
            told = self.telnet(self.tobias, "combat ready")

        self.assertIn("You are ready.", told)
        self.assertEqual(self.fight_now().status, RoundStatus.BETWEEN_ROUNDS)

    @tag("regression")
    def test_a_round_waits_for_a_crossing_and_goes_on_when_it_is_decided(self) -> None:
        """Regression for #5753. The last fighter to be ready was refused, and nothing asked
        again after the decision."""
        self.on_ready_pace()
        self.begin()
        threshold = AudereMajoraThresholdFactory()
        offer = PendingAudereMajoraOffer.objects.create(
            character_sheet=self.wynn.sheet_data,
            threshold=threshold,
            fired_intensity=30,
            soulfray_stage_order=3,
        )
        self.guard(self.wynn)
        self.guard(self.tobias)
        self.assertDeclaring(1)

        with self.commits():
            resolve_audere_majora_offer(offer.pk, accept=False)

        self.assertEqual(self.fight_now().status, RoundStatus.BETWEEN_ROUNDS)


class AFightACastBegan(_TheYard):
    """Wynn casts a hostile technique at Tobias in a scene nobody runs."""

    def begin_with_a_cast(self, windup_rounds: int = 0) -> None:
        SceneFactory(room=self.yard, is_active=True)
        technique = make_hostile_castable_technique()
        technique.windup_rounds = windup_rounds
        technique.save(update_fields=["windup_rounds"])
        CharacterTechniqueFactory(character=self.wynn.sheet_data, technique=technique)
        CharacterAnimaFactory(character=self.wynn.sheet_data, current=20, maximum=20)
        # A scene cast is aimed at somebody who has taken part in the scene.
        for speaker in (self.wynn, self.tobias):
            self.telnet(speaker, "say Good evening.")
        with self.commits():
            told = self.telnet(self.wynn, f"cast {technique.name} at Tobias")
        self.assertTrue(CombatEncounter.objects.exists(), told)
        self.assertDeclaring(1)
        self.assertEqual(self.fight_now().pace_mode, PaceMode.READY)

    @tag("regression")
    def test_it_goes_on_and_never_strikes_a_player_who_has_not_joined(self) -> None:
        """Regression for #5753. Only a GM could open round two, and there was none."""
        self.begin_with_a_cast()

        # Tobias is the target, with no seat to answer from: the blow waits for him.
        with self.commits():
            self.assertIn("You are ready.", self.telnet(self.wynn, "combat ready"))
        self.assertDeclaring(1)
        struck = CombatOpponent.objects.get(encounter=self.fight_now(), objectdb=self.tobias)
        self.assertEqual(struck.health, struck.max_health)

        self.assertIn("You join the fight.", self.telnet(self.tobias, "combat join"))
        self.guard(self.tobias)
        self.assertDeclaring(2)

    @tag("regression")
    def test_a_caster_can_flee_when_the_target_never_joins(self) -> None:
        """Regression for a fight the caster could not get out of. A flight waited for the
        target too, who may never join, and nothing else ends such a fight."""
        self.begin_with_a_cast()

        self.flees(self.wynn, "Failure")
        self.assertDeclaring(2)
        struck = CombatOpponent.objects.get(encounter=self.fight_now(), objectdb=self.tobias)
        self.assertEqual(struck.health, struck.max_health)

        self.flees(self.wynn, "Success")

        self.assertEqual(self.fight_now().status, RoundStatus.COMPLETED)
        self.assertEqual(self.seat(self.wynn).status, ParticipantStatus.FLED)

    @tag("regression")
    def test_a_caster_who_began_a_ritual_can_flee_when_the_target_never_joins(self) -> None:
        """Regression for a ritual that kept its performer in such a fight for good. It ends
        when a later round resolves, and no round resolved without a flight, which a fighter
        who holds a ritual cannot declare."""
        CheckTypeFactory(name=CONCENTRATION_CHECK_TYPE_NAME)
        ritual = RitualFactory(
            execution_kind=RitualExecutionKind.SERVICE,
            service_function_path="behaviors.tests.test_packages.dummy_hook",
            hedge_accessible=True,
        )
        RitualCheckConfigFactory(ritual=ritual, sustained_rounds=1)
        self.begin_with_a_cast()

        with self.commits():
            performed = self.api(self.account_of(self.wynn)).post(
                f"/api/magic/rituals/perform/?character_sheet={self.wynn_pk}",
                {"ritual_id": ritual.pk, "kwargs": {}, "components": []},
                format="json",
            )
        self.assertEqual(performed.status_code, 200, performed.content)

        self.assertFalse(SustainedAction.objects.exists())
        struck = CombatOpponent.objects.get(encounter=self.fight_now(), objectdb=self.tobias)
        self.assertEqual(struck.health, struck.max_health)
        self.flees(self.wynn, "Success")
        self.assertEqual(self.seat(self.wynn).status, ParticipantStatus.FLED)

    @tag("regression")
    def test_a_compulsion_never_strikes_a_player_who_has_not_joined(self) -> None:
        """Regression for a flight that a compulsion replaced with an attack on the target,
        who had not joined the fight."""
        self.begin_with_a_cast()
        struck = CombatOpponent.objects.get(encounter=self.fight_now(), objectdb=self.tobias)
        self.assert_a_compelled_flight_strikes_nobody(struck)

    @tag("regression")
    def test_a_compulsion_never_strikes_her_own_companion(self) -> None:
        """Regression for a flight that a compulsion replaced with an attack on the companion
        at the caster's side, once the target who had not joined was left out."""
        self.begin_with_a_cast()
        grey = CombatOpponentFactory(
            encounter=self.fight_now(),
            name="Grey",
            threat_pool=None,
            allegiance=CombatAllegiance.ALLY,
            summoned_by=self.wynn.sheet_data,
        )
        self.assert_a_compelled_flight_strikes_nobody(grey)

    def assert_a_compelled_flight_strikes_nobody(self, spared: CombatOpponent) -> None:
        compulsion = CompulsionFactory()
        CompulsionForbiddenActionFactory(compulsion=compulsion)
        CompulsionResistBandFactory(
            compulsion=compulsion,
            outcome=ensure_canonical_check_outcome("Failure"),
            result=CompulsionResult.COMPULSION_ACTS,
        )
        apply_condition(self.wynn, compulsion.condition)

        self.flees(self.wynn, "Failure")

        self.assertDeclaring(2)
        self.assertFalse(CombatRoundAction.objects.filter(focused_opponent_target=spared).exists())
        spared.refresh_from_db()
        self.assertEqual(spared.health, spared.max_health)

    @tag("regression")
    def test_a_caster_can_flee_while_the_opening_cast_winds_up(self) -> None:
        """Regression for a flight that left the wind-up it replaced in place. The flight was
        never rolled, and each later one made the round fail."""
        CheckTypeFactory(name=CONCENTRATION_CHECK_TYPE_NAME)
        self.begin_with_a_cast(windup_rounds=1)
        self.assertTrue(SustainedAction.objects.exists())

        self.flees(self.wynn, "Failure")
        self.assertDeclaring(2)
        self.assertFalse(SustainedAction.objects.exists())

        self.flees(self.wynn, "Success")

        self.assertEqual(self.fight_now().status, RoundStatus.COMPLETED)
        self.assertEqual(self.seat(self.wynn).status, ParticipantStatus.FLED)

    @tag("regression")
    def test_a_guard_replaces_the_opening_cast_as_it_winds_up(self) -> None:
        """Regression for a maneuver that left the wind-up it replaced in place. The guard
        never happened, and the one of the next round made that round fail."""
        CheckTypeFactory(name=CONCENTRATION_CHECK_TYPE_NAME)
        self.begin_with_a_cast(windup_rounds=1)
        self.assertIn("You join the fight.", self.telnet(self.tobias, "combat join"))

        self.guard(self.wynn)
        self.assertFalse(SustainedAction.objects.exists())
        self.guard(self.tobias)
        self.assertDeclaring(2)
        self.guard(self.wynn)
        self.guard(self.tobias)
        self.assertDeclaring(3)

    @tag("regression")
    def test_a_guard_waits_until_the_opening_cast_has_landed(self) -> None:
        """Regression for a round that failed for everybody. A maneuver was accepted while the
        cast of the round before was still held, and the two broke the round together."""
        CheckTypeFactory(name=CONCENTRATION_CHECK_TYPE_NAME)
        self.begin_with_a_cast(windup_rounds=1)
        self.assertIn("You join the fight.", self.telnet(self.tobias, "combat join"))
        with self.commits():
            self.telnet(self.wynn, "combat ready")
        self.guard(self.tobias)
        self.assertDeclaring(2)

        for tries in ("combat_interpose", "combat_flee"):
            with self.subTest(tries=tries):
                refused = self.web(self.wynn, tries).detail
                self.assertFalse(refused.success)
                self.assertIn("you are still holding", refused.message)
        self.guard(self.tobias)
        self.assertDeclaring(3)
        self.guard(self.wynn)

    @tag("regression")
    def test_a_player_who_fled_it_can_no_longer_be_struck(self) -> None:
        """Regression for #5753. The row the cast made of him stayed in the fight."""
        self.begin_with_a_cast()
        self.assertIn("You join the fight.", self.telnet(self.tobias, "combat join"))
        with self.commits():
            self.telnet(self.wynn, "combat ready")

        self.flees(self.tobias, "Success")

        body = CombatOpponent.objects.get(encounter=self.fight_now(), objectdb=self.tobias)
        self.assertEqual(body.status, OpponentStatus.FLED)
        fight = self.fight_now()
        self.assertEqual(
            (fight.status, fight.outcome), (RoundStatus.COMPLETED, EncounterOutcome.VICTORY)
        )

    def tobias_joins_and_the_fight_has_a_brute(self) -> CombatOpponent:
        """Returns the body that Wynn's cast made of Tobias. The brute keeps the fight open
        whatever becomes of him."""
        self.begin_with_a_cast()
        CombatOpponentFactory(encounter=self.fight_now(), name="Brute", threat_pool=None)
        self.assertIn("You join the fight.", self.telnet(self.tobias, "combat join"))
        return CombatOpponent.objects.get(encounter=self.fight_now(), objectdb=self.tobias)

    def fight_page(self, character: ObjectDB) -> dict[str, Any]:
        fight = self.api(self.account_of(character)).get(
            f"/api/combat/{self.fight_now().pk}/", HTTP_X_CHARACTER_ID=str(character.pk)
        )
        self.assertEqual(fight.status_code, 200, fight.content)
        return fight.json()

    def told_of_an_attack(self, character: ObjectDB) -> bool:
        """Whether the character's page says "You were attacked." and offers Join Encounter."""
        return self.fight_page(character)["may_join_after_attack"]

    @tag("regression")
    def test_who_joins_after_a_cast_at_them_is_marked_as_themself(self) -> None:
        """Regression for #5987. His page offered Tobias his own body as a target."""
        body = self.tobias_joins_and_the_fight_has_a_brute()
        for viewer, own in ((self.tobias, [body.pk]), (self.wynn, [])):
            opponents = self.fight_page(viewer)["opponents"]
            self.assertEqual([o["id"] for o in opponents if o["is_viewer"]], own)

    def test_a_struck_player_who_changes_face_still_finds_their_own_body(self) -> None:
        """His page knows the body by the server's mark, and hers no longer ties it to his seat."""
        body = self.tobias_joins_and_the_fight_has_a_brute()
        vitals = CharacterVitals.objects.get(character_sheet=self.tobias.sheet_data)
        for row, health in ((body, 15), (vitals, 40)):
            row.health = health
            row.save(update_fields=["health"])
        self.telnet(self.tobias, "persona mask Grey Fox")

        rows = {}
        for viewer in (self.tobias, self.wynn):
            page = self.fight_page(viewer)
            [row] = [o for o in page["opponents"] if o["id"] == body.pk]
            seats = [p for p in page["participants"] if p["character_name"] != "Wynn"]
            rows[viewer.key] = (row, seats[0])

        own_body, own_seat = rows["Tobias"]
        self.assertTrue(own_body["is_viewer"])
        self.assertEqual((own_body["health"], own_seat["health"]), (15, 40))
        her_body, her_seat = rows["Wynn"]
        self.assertFalse(her_body["is_viewer"])
        self.assertIsNone(her_body["persona_id"])
        self.assertIsNotNone(her_seat["persona_id"])

    def test_the_seat_and_the_struck_body_show_the_same_face(self) -> None:
        """The panel knows that the two rows are one player by the face on both."""
        body = self.tobias_joins_and_the_fight_has_a_brute()
        page = self.fight_page(self.wynn)
        seat = next(p for p in page["participants"] if p["character_name"] == "Tobias")
        row = next(o for o in page["opponents"] if o["id"] == body.pk)
        self.assertIsNotNone(seat["persona_id"])
        self.assertEqual(row["persona_id"], seat["persona_id"])

    @tag("regression")
    def test_only_a_player_who_was_struck_and_may_join_is_told_of_an_attack(self) -> None:
        """Regression for #5924. The page worked it out by itself, from the faces of every
        character of the player, and told Orla that the fight waited for her."""
        self.begin_with_a_cast()
        CombatOpponentFactory(encounter=self.fight_now(), name="Brute", threat_pool=None)
        self.assertTrue(self.told_of_an_attack(self.tobias))
        self.assertFalse(self.told_of_an_attack(self.wynn))
        self.assertFalse(self.told_of_an_attack(self.orla))

        self.assertIn("You join the fight.", self.telnet(self.tobias, "combat join"))
        self.assertFalse(self.told_of_an_attack(self.tobias))

        with self.commits():
            self.telnet(self.wynn, "combat ready")
        self.flees(self.tobias, "Success")
        self.assertFalse(self.told_of_an_attack(self.tobias))

        # A cast in a fight that already runs: nobody waits for Orla, and she may still join.
        ysmay = self.make_player("Ysmay", room=self.yard)
        technique = make_hostile_castable_technique()
        CharacterTechniqueFactory(character=ysmay.sheet_data, technique=technique)
        CharacterAnimaFactory(character=ysmay.sheet_data, current=20, maximum=20)
        for speaker in (ysmay, self.orla):
            self.telnet(speaker, "say Good evening.")
        with self.commits():
            told = self.telnet(ysmay, f"cast {technique.name} at Orla")
        self.assertTrue(self.fight_now().opponents.filter(objectdb=self.orla).exists(), told)
        self.assertTrue(self.told_of_an_attack(self.orla))

    @tag("regression")
    def test_a_cast_at_a_player_who_fled_is_refused_in_words(self) -> None:
        """Regression for #5753. The caster got a server error."""
        self.tobias_joins_and_the_fight_has_a_brute()
        with self.commits():
            self.telnet(self.wynn, "combat ready")
        self.flees(self.tobias, "Success")
        technique = make_hostile_castable_technique()
        CharacterTechniqueFactory(character=self.orla.sheet_data, technique=technique)
        CharacterAnimaFactory(character=self.orla.sheet_data, current=20, maximum=20)
        self.telnet(self.orla, "say Good evening.")

        told = self.telnet(self.orla, f"cast {technique.name} at Tobias")

        self.assertIn("That fighter is already out of this fight.", told)
        self.assertFalse(
            CombatParticipant.objects.filter(character_sheet=self.orla.sheet_data).exists()
        )
        anima = CharacterAnima.objects.get(character=self.orla.sheet_data)
        self.assertEqual(anima.current, 20)

    @tag("regression")
    def test_a_player_whom_a_gm_removes_can_no_longer_be_struck(self) -> None:
        """Regression for #5753. The row the cast made of him stayed in the fight."""
        body = self.tobias_joins_and_the_fight_has_a_brute()
        fight = self.fight_now()
        SceneParticipationFactory(scene=fight.scene, account=self.account_of(self.orla), is_gm=True)

        with self.commits():
            removed = self.api(self.account_of(self.orla)).post(
                f"/api/combat/{fight.pk}/remove_participant/",
                {"participant_id": self.seat(self.tobias).pk},
                format="json",
            )

        self.assertEqual(removed.status_code, 200, removed.content)
        body.refresh_from_db()
        self.assertEqual(body.status, OpponentStatus.FLED)

    @tag("regression")
    def test_the_round_goes_on_when_a_gm_takes_out_the_one_it_waited_for(self) -> None:
        """Regression for #5770. Tobias never joined, and the round waited for him until
        Wynn did something more."""
        self.begin_with_a_cast()
        fight = self.fight_now()
        CombatOpponentFactory(encounter=fight, name="Brute", threat_pool=None)
        SceneParticipationFactory(scene=fight.scene, account=self.account_of(self.orla), is_gm=True)
        with self.commits():
            self.telnet(self.wynn, "combat ready")
        self.assertDeclaring(1)
        struck = fight.opponents.get(objectdb=self.tobias)

        with self.commits():
            removed = self.api(self.account_of(self.orla)).post(
                f"/api/combat/{fight.pk}/remove_opponent/",
                {"opponent_id": struck.pk},
                format="json",
            )

        self.assertEqual(removed.status_code, 200, removed.content)
        self.assertEqual(self.fight_now().status, RoundStatus.BETWEEN_ROUNDS)

    @tag("regression")
    def test_a_player_who_fled_and_came_back_can_be_struck(self) -> None:
        """Regression for #5753. The seat was his again and the row the cast made was not."""
        body = self.tobias_joins_and_the_fight_has_a_brute()
        with self.commits():
            self.telnet(self.wynn, "combat ready")
        self.flees(self.tobias, "Success")
        self.assertEqual(body.status, OpponentStatus.FLED)

        self.assertIn("You join the fight.", self.telnet(self.tobias, "combat join"))

        body.refresh_from_db()
        self.assertEqual(body.status, OpponentStatus.ACTIVE)


class AMissionsFightWithNoGm(_TheYard):
    """Wynn's mission puts a fight in the Yard's scene, which nobody runs."""

    def setUp(self) -> None:
        super().setUp()
        with override_settings(SEED_SAMPLE_CONTENT=True):
            wire_encounter_beat_triggers()
        SceneFactory(room=self.yard, is_active=True)
        self.template = MissionTemplateFactory(name="The Toll Road")
        entry = MissionNodeFactory(template=self.template, key="entry", is_entry=True)
        self.after = MissionNodeFactory(template=self.template, key="after")
        MissionOptionFactory(
            node=self.after,
            order=0,
            option_kind=OptionKind.BRANCH,
            source_kind=OptionSource.AUTHORED,
            authored_ic_framing="[Walk on]",
        )
        self.option = MissionOptionFactory(
            node=entry,
            order=0,
            option_kind=OptionKind.ENCOUNTER,
            source_kind=OptionSource.AUTHORED,
            authored_ic_framing="[Fight the toll men]",
            encounter_risk_level=RiskLevel.MODERATE,
        )
        MissionOptionOpponentLineFactory(
            option=self.option, creature_template=CreatureTemplateFactory(), count=1, order=0
        )

    def pick_the_fight(self) -> None:
        self.run_of_it = staff_assign_mission(self.template, self.wynn)
        with self.commits():
            response = self.api(self.account_of(self.wynn)).post(
                f"/api/missions/journal/{self.run_of_it.pk}/resolve/",
                {"option_id": self.option.pk},
                format="json",
            )
        self.assertEqual(response.status_code, 200, response.content)

    @tag("regression")
    def test_it_starts_runs_and_gives_the_mission_its_result(self) -> None:
        """Regression for #5753. Nobody could open round one, and the mission stayed paused."""
        from world.combat.models import EncounterOutcomeMapping

        won = CheckOutcome.objects.get(name="Success")
        EncounterOutcomeMapping.objects.create(
            outcome=EncounterOutcome.VICTORY,
            risk_level=self.option.encounter_risk_level,
            check_outcome=won,
        )
        MissionOptionRouteFactory(option=self.option, outcome_tier=won, target_node=self.after)
        self.pick_the_fight()
        self.assertDeclaring(1)
        self.assertEqual(self.fight_now().pace_mode, PaceMode.READY)

        self.guard(self.wynn)
        self.assertDeclaring(2)
        foe = CombatOpponent.objects.get(encounter=self.fight_now())
        foe.health = 1
        foe.save(update_fields=["health"])
        declared = self.web(self.wynn, "combat_strike", opponent_id=foe.pk)
        self.assertTrue(declared.detail.success, declared.detail.message)
        with (
            force_every_check_outcome(ensure_canonical_check_outcome("Critical Success")),
            self.commits(),
        ):
            self.telnet(self.wynn, "combat ready")

        fight = self.fight_now()
        self.assertEqual(
            (fight.status, fight.outcome), (RoundStatus.COMPLETED, EncounterOutcome.VICTORY)
        )
        self.run_of_it.refresh_from_db()
        self.assertFalse(self.run_of_it.is_paused)
        self.assertEqual(self.run_of_it.current_node, self.after)

    def test_a_standoff_still_comes_first(self) -> None:
        self.option.opens_as_standoff = True
        self.option.save(update_fields=["opens_as_standoff"])

        self.pick_the_fight()

        fight = self.fight_now()
        self.assertEqual((fight.status, fight.round_number), (RoundStatus.BETWEEN_ROUNDS, 0))

    def test_with_a_gm_the_gm_opens_round_one(self) -> None:
        scene = Scene.objects.active_for_room(self.yard).get()
        SceneParticipationFactory(scene=scene, account=self.account_of(self.orla), is_gm=True)

        self.pick_the_fight()

        fight = self.fight_now()
        self.assertEqual((fight.status, fight.round_number), (RoundStatus.BETWEEN_ROUNDS, 0))
        self.assertEqual(fight.pace_mode, PaceMode.TIMED)

    def test_a_fighter_who_falls_as_a_round_opens_loses_the_fight(self) -> None:
        """Nobody can act any more, so the fight ends instead of waiting forever."""
        self.pick_the_fight()

        def falls(targets, *, timing, **kwargs) -> None:
            if timing == "start":
                vitals = CharacterVitals.objects.get(character_sheet=self.wynn.sheet_data)
                vitals.life_state = CharacterLifeState.DEAD
                vitals.save(update_fields=["life_state"])

        with patch("world.vitals.services.tick_round_for_targets", side_effect=falls):
            self.guard(self.wynn)

        fight = self.fight_now()
        self.assertEqual(
            (fight.status, fight.outcome), (RoundStatus.COMPLETED, EncounterOutcome.DEFEAT)
        )

    def test_a_fight_nobody_spawned_in_is_still_picked(self) -> None:
        self.option.opponent_lines.all().delete()

        self.pick_the_fight()

        self.assertEqual(self.fight_now().status, RoundStatus.BETWEEN_ROUNDS)


class AFightAtABattlesFrontOpensBetweenRounds(_TheYard):
    @tag("regression")
    def test_the_gm_fills_it_and_opens_round_one(self) -> None:
        """Regression for #5753. It opened in a declaring round 0 no timer ever read."""
        scene = SceneFactory(room=self.yard, is_active=True)
        SceneParticipationFactory(scene=scene, account=self.account_of(self.orla), is_gm=True)
        place = BattlePlaceFactory(battle=BattleFactory(scene=scene))
        fight = open_place_encounter(battle_place=place)
        self.assertEqual(fight.encounter_type, EncounterType.PARTY_COMBAT)
        self.assertEqual((fight.status, fight.round_number), (RoundStatus.BETWEEN_ROUNDS, 0))
        CombatOpponentFactory(encounter=fight, name="Brute")
        add_participant(fight, self.wynn.sheet_data)

        with self.commits():
            told = self.telnet(self.orla, "encounter begin")

        self.assertIn("Round begins.", told)
        self.assertDeclaring(1)


class ANewSceneIsAnnounced(_TheYard):
    """A page in the room hears of a new scene, whoever creates it."""

    def announced(self, page) -> list[tuple[str, str, bool]]:
        return [
            (frame["action"], frame["scene"]["name"], frame["scene"]["viewer_can_gm"])
            for frame in scene_frames(page)
        ]

    @tag("regression")
    def test_an_event_that_starts_announces_its_scene(self) -> None:
        """Regression for #5753."""
        page = self.mailbox(self.wynn)
        event = EventFactory(name="The Harvest Ball", location=self.yard.room_profile)

        with self.commits():
            start_event(event)

        # Wynn is in the room, so a co-owner, as with Start Scene (#5795).
        self.assertEqual(self.announced(page), [(SceneAction.START, "The Harvest Ball", True)])

    @tag("regression")
    def test_an_event_that_ends_announces_the_end_of_its_scene(self) -> None:
        """Regression for #5753. The pages were told of the start and never of the end."""
        event = EventFactory(name="The Harvest Ball", location=self.yard.room_profile)
        with self.commits():
            start_event(event)
        page = self.mailbox(self.wynn)

        with self.commits():
            complete_event(event)

        # Wynn is in the room, so a co-owner, as with Start Scene (#5795).
        self.assertEqual(self.announced(page), [(SceneAction.END, "The Harvest Ball", True)])

    def test_scene_start_announces_it_once_and_names_the_owners(self) -> None:
        page = self.mailbox(self.tobias)

        with self.commits():
            self.telnet(self.wynn, "scene start The Lesson")

        self.assertEqual(self.announced(page), [(SceneAction.START, "The Lesson", True)])


class RoundsOpenByOneFunction(_TheYard):
    def fight_between_rounds(self, **fields: Any) -> CombatEncounter:
        fight = CombatEncounterFactory(
            scene=SceneFactory(room=self.yard, is_active=True),
            room=self.yard,
            status=RoundStatus.BETWEEN_ROUNDS,
            round_number=0,
            **fields,
        )
        CombatOpponentFactory(encounter=fight, name="Brute", threat_pool=None, health=200)
        add_participant(fight, self.wynn.sheet_data)
        return fight

    @tag("regression")
    def test_a_fight_that_goes_on_opens_on_ready_pace(self) -> None:
        """Regression for #5753. A fight a hostile cast began had no one to open round two."""
        with self.commits():
            begin_declaration_phase(self.fight_between_rounds())
        self.assertEqual(self.fight_now().pace_mode, PaceMode.READY)

        self.guard(self.wynn)
        self.assertDeclaring(2)

    def test_staff_who_chose_manual_pace_keep_it(self) -> None:
        with self.commits():
            begin_declaration_phase(self.fight_between_rounds(pace_mode=PaceMode.MANUAL))

        self.guard(self.wynn)

        self.assertDeclaring(1)
        self.assertEqual(self.fight_now().pace_mode, PaceMode.MANUAL)

    @tag("regression")
    def test_staff_who_chose_timed_pace_keep_it(self) -> None:
        """Regression for #5753. Begin Round turned the pace to Ready and told nobody."""
        self.fight_between_rounds()
        staff = self.account_of(self.orla)
        staff.is_staff = staff.is_superuser = True
        staff.save()

        with self.commits():
            began = self.api(staff).post(f"/api/combat/{self.fight_now().pk}/begin_round/")
        self.assertEqual(began.status_code, 200, began.content)

        self.assertDeclaring(1)
        self.assertEqual(self.fight_now().pace_mode, PaceMode.TIMED)

    def test_a_next_round_that_never_opened_opens_on_the_next_choice(self) -> None:
        """A restart between the two commits must not strand the fight."""
        with self.commits():
            begin_declaration_phase(self.fight_between_rounds())
        with self.captureOnCommitCallbacks() as after_the_choice:
            self.web(self.wynn, "combat_interpose")
        for resolves in after_the_choice:
            resolves()  # the round resolves, and what follows its own commit never runs
        self.assertEqual(self.fight_now().status, RoundStatus.BETWEEN_ROUNDS)

        with self.commits():
            self.telnet(self.wynn, "say Come on, then.")

        self.assertDeclaring(2)


ROUND = timedelta(minutes=10)


@tag("regression")
class AFightWaitsForAPlayerWhoLostTheConnection(ComesAndGoes, _AFightWithAGm):
    """A timed fight, run by Orla, in which Wynn and Tobias are both here."""

    def setUp(self) -> None:
        super().setUp()
        for character in (self.wynn, self.tobias):
            self.arrive(character)
        self.begin()

    def shown(self) -> dict[str, Any]:
        """The fight as Wynn's page reads it."""
        response = self.api(self.account_of(self.wynn)).get(f"/api/combat/{self.fight_pk}/")
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def assertPausedFor(self, *names: str) -> None:  # noqa: N802 - unittest style
        shown = self.shown()
        self.assertTrue(shown["is_paused"])
        self.assertEqual(shown["waiting_for"], list(names))

    def assertGoesOn(self) -> None:  # noqa: N802 - unittest style
        shown = self.shown()
        self.assertFalse(shown["is_paused"])
        self.assertEqual(shown["waiting_for"], [])

    def test_the_fight_goes_on_when_the_player_is_back(self) -> None:
        """Regression for #5770. It stayed paused until staff resumed it."""
        self.leave(self.tobias)
        self.assertTrue(self.shown()["is_paused"])
        self.arrive(self.tobias)
        self.assertGoesOn()

        self.leave(self.tobias)
        self.assertPausedFor("Tobias")

    def test_the_timer_of_the_round_starts_again(self) -> None:
        """Regression for #5770. Nobody loses the round to the pause."""
        self.leave(self.tobias)
        an_hour_on = timezone.now() + timedelta(hours=1)
        with patch("django.utils.timezone.now", return_value=an_hour_on):
            self.arrive(self.tobias)
            self.assertEqual(check_and_resolve_timed_encounters(), [])
        self.assertDeclaring(1)
        self.assertLess(self.fight_now().round_started_at, an_hour_on)

        with patch("django.utils.timezone.now", return_value=an_hour_on + ROUND):
            self.assertEqual(check_and_resolve_timed_encounters(), [self.fight_pk])

    def test_it_waits_for_everybody_who_is_away(self) -> None:
        """Regression for #5770."""
        self.leave(self.tobias)
        self.leave(self.wynn)
        self.arrive(self.wynn)
        self.assertPausedFor("Tobias")

        self.arrive(self.tobias)

        self.assertGoesOn()

    def test_an_open_page_is_told_when_the_fight_pauses_and_goes_on(self) -> None:
        """Regression for #5770. Wynn's page is sent the frame that makes it read the fight
        again, and by then the fight reads as it now is."""
        frame = {"encounter_id": self.fight_pk, "round_number": 1}
        read_on_the_frame: list[tuple[bool, list[str]]] = []

        def page(*_args: Any, combat_encounter_state: Any = None, **_kwargs: Any) -> None:
            if combat_encounter_state is not None:
                self.assertEqual(combat_encounter_state, ((), frame))
                shown = self.shown()
                read_on_the_frame.append((shown["is_paused"], shown["waiting_for"]))

        with patch.object(self.wynn, "msg", side_effect=page):
            self.leave(self.tobias)
            self.arrive(self.tobias)

        self.assertEqual(read_on_the_frame, [(True, ["Tobias"]), (False, [])])

    def test_a_gms_own_pause_stays_when_a_player_drops_and_returns(self) -> None:
        """Regression for #5770. The two pauses looked the same."""
        self.assertIn("Encounter paused.", self.telnet(self.orla, "encounter pause"))

        self.leave(self.tobias)
        self.assertPausedFor()
        self.arrive(self.tobias)

        self.assertPausedFor()
        self.assertIn("Encounter resumed.", self.telnet(self.orla, "encounter pause"))
        self.assertGoesOn()

    def test_a_paused_fight_resolves_no_round_on_any_pace(self) -> None:
        """Regression for #5770. On Ready pace the rounds went on under "The fight is
        paused.", and a GM could resolve one."""
        self.on_ready_pace()
        self.telnet(self.orla, "encounter pause")
        self.guard(self.wynn)
        self.guard(self.tobias)
        self.assertDeclaring(1)
        self.assertIn("The fight is paused.", self.telnet(self.orla, "encounter resolve"))
        self.assertDeclaring(1)

        with self.commits():
            self.assertIn("Encounter resumed.", self.telnet(self.orla, "encounter pause"))

        self.assertEqual(self.fight_now().status, RoundStatus.BETWEEN_ROUNDS)

    def test_a_gm_reads_on_the_web_that_the_fight_is_paused(self) -> None:
        """Regression for #5770. The answer named no pause."""
        self.telnet(self.orla, "encounter pause")

        refused = self.gm.post(f"/api/combat/{self.fight_pk}/resolve_round/")

        self.assertEqual(
            (refused.status_code, refused.json()["detail"]), (400, "The fight is paused.")
        )

    def test_the_timer_resolves_a_round_that_a_gm_tried_during_the_pause(self) -> None:
        """The pause held the round, so its end counts as a change (#5770)."""
        self.telnet(self.orla, "encounter pause")
        self.telnet(self.orla, "encounter resolve")
        self.telnet(self.orla, "encounter pause")

        self.assertEqual(self.the_timer_runs_out(), [self.fight_pk])

    def test_an_error_in_one_paused_fight_does_not_stop_the_timer_for_another(self) -> None:
        """Regression for #5770."""
        CombatEncounterFactory(is_paused=True, paused_for_absence=True)

        with (
            patch("world.combat.services.encounter.pause._away_from", side_effect=RuntimeError),
            self.assertLogs("world.combat.tasks", "ERROR"),
        ):
            resolved = self.the_timer_runs_out()

        self.assertEqual(resolved, [self.fight_pk])

    def test_the_line_lists_three_names_with_a_comma_before_the_last(self) -> None:
        """Regression for #5770."""
        ysmay = self.make_player("Ysmay", room=self.yard)
        add_participant(self.fight_now(), ysmay.sheet_data)
        self.arrive(ysmay)
        self.connect_telnet(self.orla)
        self.watch(self.orla)

        for character in (self.wynn, self.tobias, ysmay):
            self.leave(character)

        self.assertTold(self.orla, "The fight waits for Wynn, Tobias, and Ysmay.")

    def test_a_gm_who_resumes_it_is_not_overruled_by_another_arrival(self) -> None:
        """Regression for #5770. Staff could always go on without the absent player."""
        self.leave(self.tobias)
        self.assertIn("Encounter resumed.", self.telnet(self.orla, "encounter pause"))
        self.leave(self.wynn)
        self.telnet(self.orla, "encounter pause")

        self.arrive(self.wynn)

        self.assertGoesOn()

    def as_a_story_npc(self, character: ObjectDB) -> ObjectDB:
        shelf = RosterFactory(roster_type=RosterType.NPC)
        character.sheet_data.roster_entry.move_to_roster(shelf)
        return character

    def test_it_waits_for_a_story_npc_that_left_with_its_player(self) -> None:
        """The NPC is off the grid (#6006), so no round may strike it there."""
        self.leave(self.as_a_story_npc(self.tobias))
        self.assertIsNone(self.tobias.location)
        self.assertPausedFor("Tobias")
        self.assertEqual(self.the_timer_runs_out(), [])

        self.arrive(self.tobias)
        self.assertEqual(self.tobias.location, self.yard)
        self.assertGoesOn()

    def test_it_waits_for_a_story_npc_they_fight_against(self) -> None:
        """#6006. A foe whose player is gone neither strikes nor is struck."""
        vael = self.as_a_story_npc(self.make_player("Vael", room=self.yard))
        CombatOpponentFactory(
            encounter=self.fight_now(),
            name="Vael",
            persona=vael.sheet_data.primary_persona,
            objectdb=vael,
            objectdb_is_ephemeral=False,
            threat_pool=None,
        )
        self.arrive(vael)
        self.leave(vael)
        self.assertPausedFor("Vael")

        self.arrive(vael)
        self.assertGoesOn()

    def test_a_story_npc_nobody_was_playing_does_not_hold_the_fight(self) -> None:
        """#6006. A GM placed it, so it stands in the fight with no player to wait for."""
        vael = self.as_a_story_npc(self.make_player("Vael", room=self.yard))
        add_participant(self.fight_now(), vael.sheet_data)
        self.leave(self.tobias)
        self.assertPausedFor("Tobias")

        self.arrive(self.tobias)
        self.assertGoesOn()

    def test_a_second_window_keeps_the_player_here(self) -> None:
        """Regression for #5770. Closing one of two connections is not leaving."""
        self.arrive(self.tobias)
        self.leave(self.tobias)
        self.assertGoesOn()

        self.leave(self.tobias)
        self.assertPausedFor("Tobias")

    def test_a_fighter_who_is_down_does_not_hold_the_fight(self) -> None:
        """Regression for #5770."""
        vitals = CharacterVitals.objects.get(character_sheet=self.tobias.sheet_data)
        vitals.life_state = CharacterLifeState.DEAD
        vitals.save(update_fields=["life_state"])

        self.leave(self.tobias)

        self.assertGoesOn()

    def test_the_fight_goes_on_when_the_gm_removes_the_one_it_waits_for(self) -> None:
        """Regression for #5770. Nobody who is still in the fight was away any more."""
        self.leave(self.tobias)

        with self.commits():
            self.gm.post(
                f"/api/combat/{self.fight_pk}/remove_participant/",
                {"participant_id": self.seat(self.tobias).pk},
                format="json",
            )

        self.assertGoesOn()

    def test_it_goes_on_when_the_absent_player_gives_the_character_up(self) -> None:
        """Regression for #5770. No hook runs then, so the timer sweep asks."""
        self.leave(self.tobias)
        tenure = self.tobias.sheet_data.roster_entry.current_tenure
        tenure.end_date = timezone.now()
        tenure.save()

        check_and_resolve_timed_encounters()

        self.assertGoesOn()

    def test_a_character_nobody_plays_never_pauses_a_fight(self) -> None:
        """Regression for #5770."""
        tenure = self.tobias.sheet_data.roster_entry.current_tenure
        tenure.end_date = timezone.now()
        tenure.save()

        self.leave(self.tobias)

        self.assertGoesOn()

    def test_telnet_says_that_it_is_paused_and_for_whom(self) -> None:
        """Regression for #5770. Nobody was told."""
        self.connect_telnet(self.wynn)
        self.watch(self.wynn)

        self.leave(self.tobias)

        self.assertTold(self.wynn, "The fight is paused. The fight waits for Tobias.")
        self.assertIn(
            "The fight is paused. The fight waits for Tobias.", self.telnet(self.wynn, "combat")
        )

        self.arrive(self.tobias)

        self.assertTold(self.wynn, "The fight goes on.")
        self.assertNotIn("paused", self.telnet(self.wynn, "combat"))


@tag("regression")
class AFightThatTheReleaseBeforePaused(ComesAndGoes, _AFightWithAGm):
    """The first start of the server after a deploy, with the rows the old server left.

    That server paused every open fight whose player was connected when it stopped, and kept
    no reason for a pause. The stored tick of five minutes shows that it ran last.
    """

    def setUp(self) -> None:
        super().setUp()
        self.begin()
        self.on_ready_pace()
        fight = self.fight_now()
        fight.is_paused = True
        fight.save(update_fields=["is_paused"])
        self.tick = create_script(
            GameTickScript, key=SCRIPT_KEY, persistent=True, interval=300, autostart=False
        )
        self.addCleanup(self.tick.stop)

    def the_server_starts(self) -> None:
        with patch("world.game_clock.tasks.register_all_tasks"):
            at_server_start()

    def test_it_goes_on_when_the_players_are_back(self) -> None:
        """Regression for fights that stayed paused after a deploy. The pause read as a GM's
        own, so the players came back, were ready, and no round could resolve."""
        self.the_server_starts()

        self.arrive(self.wynn)
        self.assertTrue(self.fight_now().is_paused)
        self.arrive(self.tobias)
        self.assertFalse(self.fight_now().is_paused)

        self.guard(self.wynn)
        self.guard(self.tobias)
        self.assertEqual(self.fight_now().status, RoundStatus.BETWEEN_ROUNDS)

    def test_a_later_start_leaves_a_gms_own_pause_alone(self) -> None:
        """Regression for the same repair: it reads old rows once, and a GM's pause stays."""
        self.the_server_starts()
        self.arrive(self.wynn)
        self.arrive(self.tobias)
        self.telnet(self.orla, "encounter pause")

        self.the_server_starts()
        self.leave(self.tobias)
        self.arrive(self.tobias)

        self.assertTrue(self.fight_now().is_paused)


@tag("regression")
class ABattleWaitsForAPlayerWhoLostTheConnection(ComesAndGoes, _TheYard):
    """Wynn and Tobias are enlisted in a small battle."""

    def setUp(self) -> None:
        super().setUp()
        self.battle = BattleFactory()
        side = BattleSideFactory(battle=self.battle)
        for character in (self.wynn, self.tobias):
            BattleParticipantFactory(
                battle=self.battle, side=side, character_sheet=character.sheet_data
            )
            self.arrive(character)

    def assertShows(self, *, paused: bool, waiting_for: list[str]) -> None:  # noqa: N802
        response = self.api(self.account_of(self.wynn)).get(f"/api/battles/{self.battle.pk}/")
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["is_paused"], paused)
        self.assertEqual(response.json()["waiting_for"], waiting_for)

    def test_it_goes_on_when_the_player_is_back(self) -> None:
        """Regression for #5770. Nothing ever took the pause away."""
        self.leave(self.tobias)
        self.arrive(self.tobias)
        self.assertShows(paused=False, waiting_for=[])

        self.leave(self.tobias)
        self.assertShows(paused=True, waiting_for=["Tobias"])
        self.assertIn(
            "The battle is paused. The battle waits for Tobias.", self.telnet(self.wynn, "battle")
        )

    def test_a_battle_that_ends_is_paused_no_more(self) -> None:
        """Regression for #5770. Its page would have gone on waiting for Tobias."""
        self.leave(self.tobias)

        conclude_battle(battle=self.battle, outcome=BattleOutcome.DEFENDER_MARGINAL)

        self.assertShows(paused=False, waiting_for=[])

    def test_a_fighter_who_is_out_of_it_does_not_hold_the_battle(self) -> None:
        """Regression for #5770."""
        seat = self.battle.participants.get(character_sheet=self.tobias.sheet_data)
        self.leave(self.tobias)
        self.leave(self.wynn)
        seat.status = BattleParticipantStatus.INCAPACITATED
        seat.save(update_fields=["status"])

        self.arrive(self.wynn)

        self.assertShows(paused=False, waiting_for=[])


class TwoCharactersOfOnePlayerInOneFight(_AFightWithAGm):
    """Wynn's player also plays Tobias, each in a browser tab of its own."""

    def setUp(self) -> None:
        super().setUp()
        self.player = self.account_of(self.wynn)
        entry = self.tobias.sheet_data.roster_entry
        tenure = entry.tenures.get(end_date__isnull=True)
        tenure.end_date = timezone.now()
        tenure.save(update_fields=["end_date"])
        RosterTenureFactory(roster_entry=entry, player_data=self.player.player_data, end_date=None)
        self.begin()

    def tab_of(self, character: ObjectDB) -> APIClient:
        client = self.api(self.player)
        client.credentials(HTTP_X_CHARACTER_ID=str(character.pk))
        return client

    @tag("regression")
    def test_each_tab_acts_as_its_own_character(self) -> None:
        """Regression for a fight page that acted for the player's other character. The
        buttons of the second tab took whichever of the two was seated first."""
        for actor in (self.tobias, self.wynn):
            with self.commits():
                answer = self.tab_of(actor).post(f"/api/combat/{self.fight_pk}/flee/")
            self.assertEqual(answer.status_code, 200, answer.content)
            declared = CombatRoundAction.objects.filter(maneuver=CombatManeuver.FLEE)
            self.assertEqual(
                [action.participant.character_sheet_id for action in declared], [actor.pk]
            )
            for action in declared:
                action.delete()

    @tag("regression")
    def test_a_tab_whose_character_is_not_in_the_fight_acts_for_nobody(self) -> None:
        """Regression for a fight page that acted for the player's other character."""
        seat = self.seat(self.tobias)
        with self.commits():
            self.gm.post(
                f"/api/combat/{self.fight_pk}/remove_participant/",
                {"participant_id": seat.pk},
                format="json",
            )

        answer = self.tab_of(self.tobias).post(f"/api/combat/{self.fight_pk}/flee/")

        self.assertEqual(answer.status_code, 403)
        self.assertFalse(CombatRoundAction.objects.filter(maneuver=CombatManeuver.FLEE).exists())

    def test_a_request_that_names_nobody_acts_for_nobody(self) -> None:
        """With no tab identity and no saved selection, none of the player's own is taken."""
        set_selected_entry(self.player.player_data, None)

        answer = self.api(self.player).post(f"/api/combat/{self.fight_pk}/flee/")

        self.assertEqual(answer.status_code, 403, answer.content)
        self.assertFalse(CombatRoundAction.objects.filter(maneuver=CombatManeuver.FLEE).exists())


class _ABrawl(_AFightWithAGm):
    """The brute hits back: one swing at Tobias each round, for as much as ``blow`` says.

    Wynn holds a role that acts before every NPC, Tobias one that acts after them.
    """

    def setUp(self) -> None:
        super().setUp()
        for character, speed in ((self.wynn, 1), (self.tobias, 20)):
            seat = self.seat(character)
            seat.covenant_role = CovenantRoleFactory(speed_rank=speed)
            seat.save(update_fields=["covenant_role"])
        self.pool = ThreatPoolFactory()
        self.swing = ThreatPoolEntryFactory(
            pool=self.pool,
            name="Swing",
            targeting_mode=TargetingMode.SINGLE,
            target_selection=TargetSelection.HIGHEST_THREAT,
        )
        self.brute.threat_pool = self.pool
        self.brute.save(update_fields=["threat_pool"])
        ThreatRecordFactory(
            encounter=self.fight_now(),
            opponent=self.brute,
            participant=self.seat(self.tobias),
            threat_value=500,
        )

    def health(self, character: ObjectDB) -> int:
        return CharacterVitals.objects.get(character_sheet=character.sheet_data).health

    def strikes(self, character: ObjectDB, foe: CombatOpponent) -> None:
        declared = self.web(character, "combat_strike", opponent_id=foe.pk)
        self.assertTrue(declared.detail.success, declared.detail.message)

    def one_health_left(self, foe: CombatOpponent) -> None:
        foe.health = 1
        foe.save(update_fields=["health"])

    def resolve(self, outcome: str = "Critical Success") -> Any:
        """The GM resolves the round, and every roll in it lands on ``outcome``."""
        with (
            force_every_check_outcome(ensure_canonical_check_outcome(outcome)) as rolls,
            self.commits(),
        ):
            self.assertIn("The round resolves.", self.telnet(self.orla, "encounter resolve"))
        return rolls

    def knock_out_pool(self) -> None:
        """A failed knockout roll leaves a character unconscious, as the authored pool does."""
        failure = ensure_canonical_check_outcome("Failure")
        consequence = ConsequenceFactory(outcome_tier=failure, character_loss=False)
        ConsequenceEffectFactory(
            consequence=consequence,
            effect_type=EffectType.APPLY_CONDITION,
            condition_template=ensure_unconscious_condition(),
            target="self",
        )
        pool = ConsequencePoolFactory()
        ConsequencePoolEntryFactory(pool=pool, consequence=consequence)
        config = get_vitals_consequence_config()
        config.knockout_pool = pool
        config.save(update_fields=["knockout_pool"])

    def about_to_drop(self, character: ObjectDB) -> None:
        """One swing leaves the character standing at 13 of 100: a knockout roll, no death."""
        blow = npc_blow_damage(self.brute, self.swing, character.sheet_data)
        vitals = CharacterVitals.objects.get(character_sheet=character.sheet_data)
        vitals.health = 13 + blow
        vitals.save(update_fields=["health"])

    def is_out(self, character: ObjectDB) -> bool:
        return ConditionInstance.objects.filter(
            target=character, condition__name=UNCONSCIOUS_CONDITION_NAME
        ).exists()


@override_settings(SEED_SAMPLE_CONTENT=True)  # the Endurance check type gates on #2698
@tag("regression")
class ABeatenFighterTakesNoFurtherTurn(_ABrawl):
    """ "Fast PCs can kill minions before they act" (docs/roadmap/combat-build-history.md)."""

    def test_an_opponent_beaten_before_its_turn_does_not_strike(self) -> None:
        """Regression for #5770. The dead brute still hit Tobias."""
        self.begin()
        self.one_health_left(self.brute)
        self.strikes(self.wynn, self.brute)
        self.watch(self.tobias)

        self.resolve()

        self.assertEqual(self.health(self.tobias), FULL_HEALTH)
        self.assertShownRow(self.tobias, "Brute is stopped before striking.")

    def test_a_fighter_knocked_out_before_their_turn_does_nothing_and_pays_nothing(self) -> None:
        """Regression for #5770. Tobias, out cold, still swung at the brute."""
        self.knock_out_pool()
        self.begin()
        self.about_to_drop(self.tobias)
        self.strikes(self.tobias, self.brute)
        self.watch(self.wynn)

        self.resolve("Failure")

        self.assertTrue(self.is_out(self.tobias))
        self.assertShownRow(self.wynn, "Tobias is stopped before striking.")
        struck = [row for row in self.shown_rows(self.wynn, "Tobias") if "Brute" in row]
        self.assertFalse([row for row in struck if row.startswith("Tobias")], struck)
        fatigue = get_or_create_fatigue_pool(self.tobias.sheet_data)
        self.assertEqual(fatigue.get_current(ActionCategory.PHYSICAL), 0)

    def test_an_opponent_beaten_by_its_first_attack_makes_no_second(self) -> None:
        """Regression for #5770. A ward on Tobias kills the brute as its first swing lands."""
        self.brute.actions_per_round = 2
        self.brute.save(update_fields=["actions_per_round"])
        ThreatPoolEntryFactory(
            pool=self.pool,
            name="Backswing",
            targeting_mode=TargetingMode.SINGLE,
            target_selection=TargetSelection.HIGHEST_THREAT,
        )
        apply_condition(
            self.tobias,
            ConditionTemplateFactory(name="Thorn Ward", retaliation_damage=50),
            source_character=self.tobias,
        )
        self.begin()
        self.one_health_left(self.brute)
        blow = npc_blow_damage(self.brute, self.swing, self.tobias.sheet_data)
        self.assertGreater(blow, 0)

        self.resolve()

        self.brute.refresh_from_db()
        self.assertEqual(self.brute.status, OpponentStatus.DEFEATED)
        self.assertEqual(self.health(self.tobias), FULL_HEALTH - blow)

    def test_a_beaten_summon_does_not_strike(self) -> None:
        """Regression for #5770. A companion's turn is asked the same question."""
        hound = CombatOpponentFactory(
            encounter=self.fight_now(),
            name="Hound",
            health=1,
            max_health=1,
            threat_pool=ThreatPoolFactory(),
            allegiance=CombatAllegiance.ALLY,
            summoned_by=self.wynn.sheet_data,
        )
        ThreatPoolEntryFactory(pool=hound.threat_pool, name="Bite")
        self.begin()
        fight = self.fight_now()
        swing = CombatOpponentActionFactory(
            opponent=self.brute, round_number=1, threat_entry=self.swing
        )
        swing.opponent_targets.set([hound])
        bite = CombatOpponentActionFactory(
            opponent=hound, round_number=1, threat_entry=hound.threat_pool.entries.get()
        )
        bite.opponent_targets.set([self.brute])
        self.assertEqual(fight.status, RoundStatus.DECLARING)

        self.resolve()

        hound.refresh_from_db()
        self.brute.refresh_from_db()
        self.assertEqual(hound.status, OpponentStatus.DEFEATED)
        self.assertEqual(self.brute.health, 200)

    def test_a_player_beaten_in_a_fight_that_casts_began_does_not_strike(self) -> None:
        """Regression for #5770. There the blows land on a row of the player's own too, as in
        a duel, and nothing marks it as a mirror."""
        for character in (self.wynn, self.tobias):
            CombatOpponentFactory(
                encounter=self.fight_now(),
                name=character.key,
                health=1,
                max_health=100,
                threat_pool=None,
                persona=character.sheet_data.primary_persona,
            )
        self.begin()
        bodies = {row.name: row for row in self.fight_now().opponents.exclude(name="Brute")}
        self.strikes(self.wynn, bodies["Tobias"])
        self.strikes(self.tobias, bodies["Wynn"])

        self.resolve()

        for row in bodies.values():
            row.refresh_from_db()
        self.assertEqual(bodies["Tobias"].status, OpponentStatus.DEFEATED)
        self.assertEqual(bodies["Wynn"].status, OpponentStatus.ACTIVE)

    def test_a_player_beaten_in_a_fight_that_casts_began_is_out_of_it(self) -> None:
        """Regression for #5770. The beaten player could do nothing more, not even flee, and
        the fight went on waiting for their choice."""
        body = CombatOpponentFactory(
            encounter=self.fight_now(),
            name="Tobias",
            health=1,
            max_health=100,
            threat_pool=None,
            persona=self.tobias.sheet_data.primary_persona,
        )
        self.brute.threat_pool = None
        self.brute.save(update_fields=["threat_pool"])
        self.begin()
        self.strikes(self.wynn, body)
        self.resolve()
        self.on_ready_pace()
        self.begin()
        self.assertDeclaring(2)

        self.guard(self.wynn)

        self.assertEqual(self.fight_now().status, RoundStatus.BETWEEN_ROUNDS)
        self.assertNotIn("You declare", self.telnet(self.tobias, "combat flee"))
        self.assertIn(
            "You have been beaten in this fight.", self.telnet(self.tobias, "combat join")
        )

    def tobias_is_beaten(self) -> None:
        """In round one Wynn beats the body that a cast made of him. Then round two opens."""
        body = CombatOpponentFactory(
            encounter=self.fight_now(),
            name="Tobias",
            health=1,
            max_health=100,
            threat_pool=None,
            persona=self.tobias.sheet_data.primary_persona,
        )
        self.brute.threat_pool = None
        self.brute.save(update_fields=["threat_pool"])
        self.begin()
        self.strikes(self.wynn, body)
        self.resolve()
        self.begin()

    def casts(self, caster: ObjectDB, technique: Any, target: str) -> str:
        """``caster`` learns ``technique`` and casts it at ``target``, both part of the scene."""
        CharacterTechniqueFactory(character=caster.sheet_data, technique=technique)
        CharacterAnimaFactory(character=caster.sheet_data, current=20, maximum=20)
        self.telnet(ObjectDB.objects.get(db_key=target), "say Good evening.")
        self.telnet(caster, "say Good evening.")
        with force_every_check_outcome(ensure_canonical_check_outcome("Success")):
            return self.telnet(caster, f"cast {technique.name} at {target}")

    def test_a_hostile_cast_by_a_beaten_player_is_refused_in_words(self) -> None:
        """Regression for #5770. The caster got a server error."""
        self.tobias_is_beaten()

        told = self.casts(self.tobias, make_hostile_castable_technique(), "Wynn")

        self.assertIn("You have been beaten in this fight.", told)
        self.assertEqual(self.fight_now().opponents.count(), 2)

    def test_a_heal_by_a_beaten_player_lands_and_seats_nobody(self) -> None:
        """Regression for #5770. The caster got a server error after paying for it."""
        self.tobias_is_beaten()

        technique = make_benign_castable_technique()
        attach_behavior_altering_condition(technique)
        self.casts(self.tobias, technique, "Wynn")

        cast = SceneActionRequest.objects.get()
        self.assertEqual(cast.status, ActionRequestStatus.RESOLVED)
        self.assertNotEqual(self.seat(self.tobias).status, ParticipantStatus.ACTIVE)

    def test_a_bystander_who_was_beaten_cannot_join(self) -> None:
        """Regression for #5770. She took a seat, could do nothing, and the round waited."""
        ysmay = self.make_player("Ysmay", room=self.yard)
        body = CombatOpponentFactory(
            encounter=self.fight_now(),
            name="Ysmay",
            health=1,
            max_health=100,
            threat_pool=None,
            persona=ysmay.sheet_data.primary_persona,
        )
        self.begin()
        self.strikes(self.wynn, body)
        self.resolve()

        self.assertIn("You have been beaten in this fight.", self.telnet(ysmay, "combat join"))
        added = self.gm.post(
            f"/api/combat/{self.fight_pk}/add_participant/",
            {"character_sheet_id": ysmay.sheet_data.pk},
            format="json",
        )
        self.assertEqual(
            (added.status_code, added.json()["detail"]),
            (400, "You have been beaten in this fight."),
        )

    def test_a_beaten_player_reads_how_the_fight_ended(self) -> None:
        """Regression for #5770. The summary went to those still in it and those who fled."""
        self.tobias_is_beaten()
        self.watch(self.tobias)
        self.one_health_left(self.brute)
        self.strikes(self.wynn, self.brute)

        self.resolve()

        self.assertEqual(self.fight_now().status, RoundStatus.COMPLETED)
        self.assertShownRow(self.tobias, "Aftermath: Victory.")

    def test_a_beaten_player_sees_the_summary_on_the_page(self) -> None:
        """Regression for #5770. The panel of a finished fight had one for a player who fled
        and none for him. A player whom the GM removed has none on purpose."""
        ysmay = self.make_player("Ysmay", room=self.yard)
        add_participant(self.fight_now(), ysmay.sheet_data)
        self.tobias_is_beaten()
        removed = self.gm.post(
            f"/api/combat/{self.fight_pk}/remove_participant/",
            {"participant_id": self.seat(ysmay).pk},
            format="json",
        )
        self.assertEqual(removed.status_code, 200, removed.content)
        self.one_health_left(self.brute)
        self.strikes(self.wynn, self.brute)
        self.resolve()

        self.assertEqual(self.summaries_shown_to(self.tobias), {"Tobias": "victory"})
        self.assertEqual(self.summaries_shown_to(ysmay), {})

    def summaries_shown_to(self, character: ObjectDB) -> dict[str, str]:
        """Whose summary the panel of the fight shows ``character``, and how it says it ended."""
        page = self.api(self.account_of(character)).get(f"/api/combat/{self.fight_pk}/")
        self.assertEqual(page.status_code, 200, page.content)
        return {
            seat["character_name"]: seat["aftermath"]["outcome"]
            for seat in page.json()["participants"]
            if seat["aftermath"] is not None
        }

    def test_a_fight_that_casts_began_ends_when_one_player_is_left(self) -> None:
        """Regression for #5770. Each player had cast at the other, so the winner's own body
        still stood in the fight as if it were a foe."""
        self.brute.delete()
        bodies = {}
        for character in (self.wynn, self.tobias):
            bodies[character.key] = CombatOpponentFactory(
                encounter=self.fight_now(),
                name=character.key,
                health=1,
                max_health=100,
                threat_pool=None,
                persona=character.sheet_data.primary_persona,
            )
        self.begin()
        self.strikes(self.wynn, bodies["Tobias"])
        self.watch(self.wynn, self.tobias)

        self.resolve()

        fight = self.fight_now()
        self.assertEqual(
            (fight.status, fight.outcome), (RoundStatus.COMPLETED, EncounterOutcome.VICTORY)
        )
        self.assertShownRow(self.wynn, "Aftermath: Victory.")
        self.assertShownRow(self.tobias, "Aftermath: Defeat.")
        self.assertEqual(self.summaries_shown_to(self.tobias), {"Tobias": "defeat"})

    def test_a_combo_loses_its_bonus_when_a_partner_falls_before_their_turn(self) -> None:
        """Regression for #5770. The one who acts after the blow still had the bonus, for a
        combo whose other half never happened."""
        self.knock_out_pool()
        sheets = [self.wynn.sheet_data, self.tobias.sheet_data]
        combo = ComboDefinitionFactory(name="Pincer", bonus_damage=30)
        techniques = []
        for number, sheet in enumerate(sheets, start=1):
            technique = TechniqueFactory(action_template=ActionTemplateFactory())
            techniques.append(technique)
            ComboSlotFactory(
                combo=combo, slot_number=number, required_action_type=technique.effect_type
            )
            CharacterAnimaFactory(character=sheet, current=50, maximum=50)
        wynn = self.seat(self.wynn)
        wynn.covenant_role = CovenantRoleFactory(speed_rank=19)
        wynn.save(update_fields=["covenant_role"])
        self.begin()
        self.about_to_drop(self.tobias)
        rows = [
            CombatRoundActionFactory(
                participant=self.seat(character),
                round_number=1,
                focused_action=technique,
                focused_opponent_target=self.brute,
                combo_upgrade=combo,
            )
            for character, technique in zip((self.wynn, self.tobias), techniques, strict=True)
        ]
        self.assertEqual(
            [each.combo for each in detect_available_combos(self.fight_now(), 1)], [combo]
        )

        self.resolve("Failure")

        self.assertTrue(self.is_out(self.tobias))
        rows[0].refresh_from_db()
        self.assertIsNone(rows[0].combo_upgrade)

    def test_a_fighter_knocked_out_adds_nothing_to_a_clash(self) -> None:
        """Regression for #5770. The clash runs after the turns, and took Tobias's anima."""
        self.knock_out_pool()
        self.begin()
        CharacterAnimaFactory(character=self.tobias.sheet_data, current=20, maximum=20)
        self.about_to_drop(self.tobias)
        clash = ClashFactory(encounter=self.fight_now(), npc_opponent=self.brute)
        declare_clash_contribution(
            participant=self.seat(self.tobias),
            clash=clash,
            action_slot=ClashActionSlot.FOCUSED,
            technique=TechniqueFactory(anima_cost=5, action_template=ActionTemplateFactory()),
        )

        self.resolve("Failure")

        self.assertTrue(self.is_out(self.tobias))
        self.assertFalse(ClashContribution.objects.filter(clash_round__clash=clash).exists())
        self.assertEqual(CharacterAnima.objects.get(character=self.tobias.sheet_data).current, 20)


@tag("regression")
class ABeatenDuelistTakesNoFurtherTurn(_ADuel):
    def test_a_duelist_beaten_first_does_not_strike_back(self) -> None:
        """Regression for #5770. The blow lands on the duelist's body, which is a row of its
        own, so the seat still said that the beaten duelist could go on."""
        self.accept_a_duel()
        for character, speed in ((self.wynn, 1), (self.tobias, 20)):
            seat = self.seat(character)
            seat.covenant_role = CovenantRoleFactory(speed_rank=speed)
            seat.save(update_fields=["covenant_role"])
        for striker, struck in ((self.wynn, self.tobias), (self.tobias, self.wynn)):
            body = self.body_of(struck)
            body.health = 1
            body.save(update_fields=["health"])
            self.web(striker, "combat_strike", opponent_id=body.pk)
        self.telnet(self.wynn, "combat ready")
        self.watch(self.wynn, self.tobias)
        with (
            force_every_check_outcome(ensure_canonical_check_outcome("Critical Success")),
            self.commits(),
        ):
            self.telnet(self.tobias, "combat ready")

        fight = self.fight_now()
        self.assertEqual(fight.status, RoundStatus.COMPLETED)
        self.assertEqual(self.body_of(self.wynn).status, OpponentStatus.ACTIVE)
        self.assertEqual(fight.duel_winner, self.wynn.sheet_data)
        self.assertShownRow(self.wynn, "Aftermath: Victory.")
        self.assertShownRow(self.tobias, "Aftermath: Defeat.")


@override_settings(SEED_SAMPLE_CONTENT=True)  # the Endurance check type gates on #2698
@tag("regression")
class AKnockoutLastsRoundsOfTheFight(_ABrawl):
    """Tobias is knocked out in round 1. A round on the default pace is ten minutes long."""

    GUARANTEED = 4

    def setUp(self) -> None:
        super().setUp()
        self.knock_out_pool()
        config = get_vitals_consequence_config()
        config.wake_guaranteed_rounds = self.GUARANTEED
        config.save(update_fields=["wake_guaranteed_rounds"])
        self.now = timezone.now()
        patcher = patch("django.utils.timezone.now", side_effect=lambda: self.now)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.begin()
        self.about_to_drop(self.tobias)
        self.resolve("Failure")
        self.assertTrue(self.is_out(self.tobias))
        # From here on nobody hits him again.
        self.brute.threat_pool = None
        self.brute.save(update_fields=["threat_pool"])

    def wake_difficulties(self, rolls: Any) -> list[int]:
        """The difficulty of each wake roll. While nobody strikes, a round holds no other."""
        return [call.target_difficulty for call in rolls.calls]

    def next_round(self, outcome: str = "Failure") -> list[int]:
        self.now += ROUND
        self.begin()
        return self.wake_difficulties(self.resolve(outcome))

    def test_one_roll_a_round_each_easier_by_one_round(self) -> None:
        """Regression for #5770. He woke after one round without a roll, because ten minutes
        counted as a hundred rounds."""
        health = CharacterVitals.objects.get(character_sheet=self.tobias.sheet_data)
        level = level_for_character_scene(self.tobias)
        eased = [
            calculate_wake_difficulty(
                health_pct=health.health_percentage, rounds_elapsed=rounds, level=level
            )
            for rounds in (1, 2)
        ]
        self.assertGreater(eased[0], eased[1])

        self.assertEqual(self.next_round(), [eased[0]])
        self.assertTrue(self.is_out(self.tobias))
        self.assertEqual(self.next_round(), [eased[1]])
        self.assertTrue(self.is_out(self.tobias))

        self.next_round("Success")
        self.assertFalse(self.is_out(self.tobias))

    def test_a_fighter_with_a_body_in_the_fight_rolls_once_too(self) -> None:
        """Regression for #5770. One whom a player struck is also a row to hit, so the end of
        the round reached him twice."""
        CombatOpponentFactory(
            encounter=self.fight_now(),
            name="Tobias",
            threat_pool=None,
            persona=self.tobias.sheet_data.primary_persona,
        )

        self.assertEqual(len(self.next_round()), 1)

    def test_he_surely_wakes_after_the_authored_number_of_rounds(self) -> None:
        """Regression for #5770."""
        for _round in range(self.GUARANTEED - 1):
            self.next_round()
            self.assertTrue(self.is_out(self.tobias))

        self.assertEqual(self.next_round(), [])

        self.assertFalse(self.is_out(self.tobias))

    def test_a_fight_that_stands_still_does_not_hold_him_for_ever(self) -> None:
        """Regression for #5770. The sweep once ended the knockout by the clock at once. Then
        nothing ended it while no round resolved, because the fight waits for a player who
        left or because everybody in it is down. Four rounds and one more at ten minutes."""
        self.now += ROUND * 4
        batch_condition_expiration_cleanup()
        self.assertTrue(self.is_out(self.tobias))

        self.now += ROUND + timedelta(seconds=1)
        batch_condition_expiration_cleanup()

        self.assertFalse(self.is_out(self.tobias))

    def test_he_can_wake_himself_once_the_time_limit_is_over(self) -> None:
        """Regression for #5770. The sweep comes only once an hour."""
        self.now += ROUND * 5

        self.assertIn("You claw your way back", self.telnet(self.tobias, "wake"))

    def test_typing_wake_gives_no_second_roll_in_a_round(self) -> None:
        """Regression for #5770. A roll a minute is ten rolls a round."""
        self.now += ROUND

        with force_every_check_outcome(ensure_canonical_check_outcome("Success")) as rolls:
            told = self.telnet(self.tobias, "wake")

        self.assertIn("Your next chance comes with the end of the round.", told)
        self.assertEqual(rolls.calls, [])
        self.assertTrue(self.is_out(self.tobias))

    def test_when_the_fight_ends_the_clock_takes_over(self) -> None:
        """Regression for #5770. Outside a fight a round is six seconds: he has three left."""
        self.next_round()
        with self.commits():
            self.gm.post(f"/api/combat/{self.fight_pk}/end/")
        self.assertTrue(self.is_out(self.tobias))

        self.now += timedelta(seconds=17)
        batch_condition_expiration_cleanup()
        self.assertTrue(self.is_out(self.tobias))

        self.now += timedelta(seconds=2)
        batch_condition_expiration_cleanup()
        self.assertFalse(self.is_out(self.tobias))

    def test_an_older_fight_left_open_does_not_hold_him(self) -> None:
        """Regression for #5770. A seat in it would have stopped the count for good."""
        stale = CombatEncounterFactory(status=RoundStatus.BETWEEN_ROUNDS, round_number=1)
        add_participant(stale, self.tobias.sheet_data)
        with self.commits():
            self.gm.post(f"/api/combat/{self.fight_pk}/end/")
        self.now += timedelta(seconds=6 * self.GUARANTEED + 1)

        batch_condition_expiration_cleanup()

        self.assertFalse(self.is_out(self.tobias))

    def test_a_blow_from_elsewhere_counts_by_the_clock(self) -> None:
        """Regression for #5770. A seat in a fight that somebody left open, in which no more
        rounds come, held a knockout that the fight had not dealt."""
        self.assertEqual(self.fight_now().status, RoundStatus.BETWEEN_ROUNDS)
        remove_condition(self.tobias, ensure_unconscious_condition())
        self.assertFalse(self.is_out(self.tobias))

        with force_every_check_outcome(ensure_canonical_check_outcome("Failure")):
            deal_harm(self.tobias.sheet_data, Harm(amount=1, damage_type=None, cause=None))
        self.assertTrue(self.is_out(self.tobias))
        self.now += timedelta(seconds=6 * self.GUARANTEED + 1)
        batch_condition_expiration_cleanup()

        self.assertFalse(self.is_out(self.tobias))

    def test_he_can_wake_by_the_clock_when_the_gm_takes_him_out(self) -> None:
        """Regression for #5770. The fight goes on, and he is no longer in it."""
        with self.commits():
            self.gm.post(
                f"/api/combat/{self.fight_pk}/remove_participant/",
                {"participant_id": self.seat(self.tobias).pk},
                format="json",
            )
        self.now += timedelta(seconds=6 * self.GUARANTEED + 1)

        batch_condition_expiration_cleanup()

        self.assertFalse(self.is_out(self.tobias))


class AFailedRoundAndAChoiceAtTheSameMoment(TransactionTestCase):
    """A second player acts while a failed round is still being put back.

    ``JourneyCase`` keeps a test inside one transaction, which a second connection cannot
    see, so this class holds the Yard and its fight as ``self.yard`` and commits them.
    """

    def setUp(self) -> None:
        super().setUp()
        # A TransactionTestCase that ran before this one has emptied every table.
        seed_modifier_value_tables()
        AFightWithAGmStaysWithTheGm.setUpTestData()
        self.yard = AFightWithAGmStaysWithTheGm()
        self.yard.setUp()
        self.addCleanup(self.yard.doCleanups)

    @tag("postgres", "regression")
    def test_the_second_player_never_meets_what_the_failed_round_left(self) -> None:
        """Regression for #5753. Memory was put back after the lock was released, so the other
        player's action tried the round again and kept Wynn's spent anima as the state to go
        back to."""
        yard = self.yard
        yard.declare_a_round_that_fails()
        trying, second_try, put_back = threading.Event(), threading.Event(), threading.Event()
        keep, restore = FightInMemory.__init__, FightInMemory.put_back

        def kept(memory: FightInMemory, *args: Any) -> None:
            keep(memory, *args)
            if trying.is_set():
                second_try.set()
                return
            trying.set()
            self.wait_until_somebody_waits_for_this_connection()

        def restored(memory: FightInMemory) -> None:
            if second_try.is_set():
                put_back.wait(timeout=10)
            # On repaired code the second player still waits for the lock, and nobody comes.
            second_try.wait(timeout=2)
            restore(memory)
            put_back.set()

        def send(who: str, line: str, *, after: threading.Event | None = None) -> None:
            try:
                if after is not None:
                    after.wait(timeout=30)
                yard.telnet(getattr(yard, who), line)
            finally:
                connection.close()

        with (
            patch.object(FightInMemory, "__init__", kept),
            patch.object(FightInMemory, "put_back", restored),
            ThreadPoolExecutor(2) as players,
        ):
            for done in [
                players.submit(send, "tobias", "combat flee"),
                players.submit(send, "wynn", "say Hold on.", after=trying),
            ]:
                done.result()

        self.assertTrue(put_back.is_set())
        anima = CharacterAnima.objects.get(character=yard.wynn.sheet_data)
        self.assertEqual(anima.current, 20)
        self.assertFalse(second_try.is_set(), "the failed round was tried a second time")

    @staticmethod
    def wait_until_somebody_waits_for_this_connection() -> None:
        with connection.cursor() as cursor:
            for _ in range(500):
                cursor.execute(
                    "SELECT 1 FROM pg_locks WHERE NOT granted "
                    "AND pg_backend_pid() = ANY(pg_blocking_pids(pid))"
                )
                if cursor.fetchone():
                    return
                time.sleep(0.02)


class AConditionThatEndsOfItsOwnInAFight(_ABrawl):
    """Tobias's death is certain and only what he carries holds it back.

    A condition that holds a death back is staff-authored: it lists ``death_deferred``. When it
    ends, however it ends, the death comes due, as it does when somebody takes it off.
    """

    def setUp(self) -> None:
        super().setUp()
        # Nobody strikes him unless a test asks for it.
        self.brute.threat_pool = None
        self.brute.save(update_fields=["threat_pool"])
        vitals = CharacterVitals.objects.get(character_sheet=self.tobias.sheet_data)
        vitals.death_certain_pending = True
        vitals.save(update_fields=["death_certain_pending"])

    def holding_on(self, name: str = "Last Stand", **authored: Any) -> ConditionInstance:
        template = ConditionTemplateFactory(name=name, **authored)
        template.properties.add(PropertyFactory(name="death_deferred"))
        result = apply_condition(self.tobias, template)
        self.assertTrue(result.success, result.message)
        return result.instance

    def assertDead(self) -> None:  # noqa: N802 - unittest style
        vitals = CharacterVitals.objects.get(character_sheet=self.tobias.sheet_data)
        self.assertEqual(vitals.life_state, CharacterLifeState.DEAD)

    def assertAlive(self) -> None:  # noqa: N802 - unittest style
        vitals = CharacterVitals.objects.get(character_sheet=self.tobias.sheet_data)
        self.assertEqual(vitals.life_state, CharacterLifeState.ALIVE)

    def carried(self) -> list[str]:
        response = self.api(self.account_of(self.tobias)).get("/api/conditions/character/")
        self.assertEqual(response.status_code, 200)
        return sorted(row["name"] for row in response.data)

    @tag("regression")
    def test_its_rounds_run_out(self) -> None:
        """Regression for a condition that ran out of rounds: the death it held back never
        came due."""
        self.holding_on(default_duration_type=DurationType.ROUNDS, default_duration_value=1)
        self.begin()
        self.assertAlive()

        self.resolve("Failure")

        self.assertEqual(self.carried(), [])
        self.assertDead()

    @tag("regression")
    def test_two_that_run_out_together_bring_the_death_once(self) -> None:
        """Regression for two conditions that ran out in the same round: neither brought the
        death due."""
        for name in ("Last Stand", "Borrowed Time"):
            self.holding_on(
                name, default_duration_type=DurationType.ROUNDS, default_duration_value=1
            )
        self.begin()

        self.resolve("Failure")

        self.assertEqual(self.carried(), [])
        self.assertDead()

    @tag("regression")
    def test_its_anima_cannot_be_paid(self) -> None:
        """Regression for a condition that lapsed because its anima was not paid: the death it
        held back never came due."""
        CharacterAnimaFactory(character=self.tobias.sheet_data, current=0, maximum=10)
        self.holding_on(upkeep_anima_per_round=5)
        self.begin()

        self.resolve("Failure")

        self.assertEqual(self.carried(), [])
        self.assertDead()

    @tag("regression")
    def test_a_blow_uses_up_the_barrier(self) -> None:
        """Regression for a barrier that a blow used up: the death it held back never came
        due."""
        sheet = self.tobias.sheet_data
        sheet.combat_style = CombatStyleFactory(defense_style=DefenseStyle.BARRIER)
        sheet.save(update_fields=["combat_style"])
        barrier = self.holding_on(barrier_refill_percent=0, reactive_anima_cost=0)
        barrier.absorb_remaining = 1
        barrier.save(update_fields=["absorb_remaining"])
        self.brute.threat_pool = self.pool
        self.brute.save(update_fields=["threat_pool"])
        self.begin()

        self.resolve("Success")

        self.assertNotIn("Last Stand", self.carried())
        self.assertDead()

    @tag("regression")
    def test_the_hourly_cleanup_ends_it(self) -> None:
        """Regression for a timed condition ended by the hourly cleanup: the death it held
        back never came due."""
        held = self.holding_on(default_duration_type=DurationType.INGAME_TIME)
        held.expires_at = timezone.now() - timedelta(minutes=1)
        held.save(update_fields=["expires_at"])

        batch_condition_expiration_cleanup()

        self.assertFalse(ConditionInstance.objects.filter(target=self.tobias).exists())
        self.assertDead()

    @tag("regression")
    def test_the_hourly_cleanup_ends_an_offer_to_treat_what_it_removes(self) -> None:
        """Regression for the hourly cleanup removing a condition: an unanswered offer to
        treat it stayed open and its healer was never told."""
        aching = self.holding_on(default_duration_type=DurationType.INGAME_TIME)
        aching.expires_at = timezone.now() - timedelta(minutes=1)
        aching.save(update_fields=["expires_at"])
        offer = SceneActionRequestFactory(
            scene=self.scene,
            initiator_persona=self.wynn.sheet_data.primary_persona,
            target_persona=self.tobias.sheet_data.primary_persona,
            target_condition_instance=aching,
            status=ActionRequestStatus.PENDING,
        )
        self.watch(self.wynn)

        with self.commits():
            batch_condition_expiration_cleanup()

        offer.refresh_from_db()
        self.assertEqual(offer.status, ActionRequestStatus.EXPIRED)
        self.assertTold(self.wynn, "so your offer to treat it has ended.")

    def removal_flow(self) -> TriggerDefinition:
        """An authored flow on ``CONDITION_REMOVED`` that raises when it runs."""
        flow = FlowDefinitionFactory()
        FlowStepDefinitionFactory(
            flow=flow, action=FlowActionChoices.SET_CONTEXT_VALUE, variable_name="nobody"
        )
        return TriggerDefinitionFactory(
            flow_definition=flow, event_name=EventName.CONDITION_REMOVED
        )

    def lapsed(self, character: ObjectDB, **authored: Any) -> int:
        """A timed condition on ``character`` that is already past its end."""
        template = ConditionTemplateFactory(
            default_duration_type=DurationType.INGAME_TIME, **authored
        )
        with self.commits():
            held = apply_condition(character, template).instance
        held.expires_at = timezone.now() - timedelta(minutes=1)
        held.save(update_fields=["expires_at"])
        return held.pk

    def left_of(self, rows: list[int]) -> list[int]:
        return list(ConditionInstance.objects.filter(pk__in=rows).values_list("pk", flat=True))

    @tag("regression")
    def test_one_broken_flow_does_not_stop_the_hourly_cleanup(self) -> None:
        """Regression for an authored flow that failed on one removal: the hourly cleanup
        then ended no timed condition for anybody."""
        snag = ConditionTemplateFactory(name="Snagged")
        snag.reactive_triggers.add(self.removal_flow())
        elsewhere = self.make_player("Ilse", room=self.make_room("The Loft"))
        with self.commits():
            apply_condition(elsewhere, snag)
        rows = [self.lapsed(elsewhere), self.lapsed(self.wynn)]

        with self.assertLogs("world.game_clock.tasks", level="ERROR"), self.commits():
            batch_condition_expiration_cleanup()

        self.assertEqual(self.left_of(rows), rows[:1])

    @tag("regression")
    def test_a_condition_applied_again_during_the_cleanup_is_kept(self) -> None:
        """Regression for the hourly cleanup deleting a condition that was applied again
        after the run had read it as expired and before its bearer's turn."""
        elsewhere = self.make_player("Ilse", room=self.make_room("The Loft"))
        bearers = {self.lapsed(elsewhere): elsewhere, self.lapsed(self.wynn): self.wynn}
        renewed: list[int] = []

        def apply_the_other_again(record: logging.LogRecord) -> None:
            # Runs as the first bearer's turn finishes, as another request might.
            if renewed or not record.getMessage().endswith("complete"):
                return
            [row] = self.left_of(list(bearers))
            template = ConditionInstance.objects.get(pk=row).condition
            apply_condition(bearers[row], template)
            renewed.append(row)

        meanwhile = logging.Handler()
        meanwhile.emit = apply_the_other_again
        log = logging.getLogger("world.game_clock.tasks")
        with self.assertLogs(log, level="INFO") as logged, self.commits():
            log.addHandler(meanwhile)
            batch_condition_expiration_cleanup()

        self.assertEqual(self.left_of(list(bearers)), renewed)
        self.assertIn("1 expired conditions deleted", logged.output[-1])

    @tag("regression")
    def test_a_removed_condition_with_its_own_removal_flow_still_ends(self) -> None:
        """Regression for a condition that carries its own flow on removal: the flow's row
        went with the condition and running it raised, so the condition never ended."""
        template_flow = self.removal_flow()
        template = ConditionTemplateFactory(default_duration_type=DurationType.INGAME_TIME)
        template.reactive_triggers.add(template_flow)
        with self.commits():
            held = apply_condition(self.wynn, template).instance
        held.expires_at = timezone.now() - timedelta(minutes=1)
        held.save(update_fields=["expires_at"])
        row = held.pk
        # Something else happens to him, so his flows are read and held in memory.
        apply_condition(self.wynn, ConditionTemplateFactory())

        with self.commits():
            batch_condition_expiration_cleanup()

        self.assertEqual(self.left_of([row]), [])

    @tag("regression")
    def test_a_faded_condition_runs_none_of_its_flows(self) -> None:
        """Regression for a condition worn down to nothing whose authored flow still ran."""
        snag = ConditionTemplateFactory(name="Snagged")
        snag.reactive_triggers.add(self.removal_flow())
        with self.commits():
            held = apply_condition(self.wynn, snag).instance
        decay_condition_severity(held, held.severity)
        plain = ConditionTemplateFactory()
        with self.commits():
            apply_condition(self.wynn, plain)

        with self.commits():
            self.assertTrue(remove_condition(self.wynn, plain))

    @tag("regression")
    def test_a_condition_applied_again_runs_each_of_its_flows_once(self) -> None:
        """Regression for a condition that got its authored flows once more each time it was
        applied: again while it held, or after it had faded to nothing."""
        flow = FlowDefinitionFactory()
        FlowStepDefinitionFactory(
            flow=flow,
            action=FlowActionChoices.CALL_SERVICE_FUNCTION,
            variable_name="send_message",
            parameters={"recipient": "@payload.target", "text": "The hook tugs."},
        )
        hooked = ConditionTemplateFactory(name="Hooked")
        hooked.reactive_triggers.add(
            TriggerDefinitionFactory(flow_definition=flow, event_name=EventName.CONDITION_APPLIED)
        )
        self.watch(self.wynn)
        for faded in (False, True):
            with self.commits():
                held = apply_condition(self.wynn, hooked).instance
                if faded:
                    decay_condition_severity(held, held.severity)
                apply_condition(self.wynn, hooked)
            before = len(self.mailbox(self.wynn).lines)

            with self.subTest(faded=faded), self.commits():
                apply_condition(self.wynn, ConditionTemplateFactory())
                tugs = self.mailbox(self.wynn).lines[before:].count("The hook tugs.")
                self.assertEqual(tugs, 1)

    @tag("regression")
    def test_it_fades_to_nothing(self) -> None:
        """Regression for a condition worn down to nothing: the death it held back was
        never settled, and it must wait for the last condition that holds it."""
        held = [self.holding_on(name) for name in ("Last Stand", "Borrowed Time")]

        decay_condition_severity(held[0], held[0].severity)
        self.assertAlive()
        decay_condition_severity(held[1], held[1].severity)

        self.assertDead()

    @tag("regression")
    def test_the_hourly_cleanup_asks_no_more_for_five_than_for_one(self) -> None:
        """Regression for the shared step the hourly cleanup now takes: its cost must not grow
        with the number of conditions one bearer has when nothing follows."""
        templates = [
            ConditionTemplateFactory(default_duration_type=DurationType.INGAME_TIME)
            for _ in range(5)
        ]

        def cost_of(character: ObjectDB, count: int) -> int:
            for template in templates[:count]:
                held = apply_condition(character, template).instance
                held.expires_at = timezone.now() - timedelta(minutes=1)
                held.save(update_fields=["expires_at"])
            with CaptureQueriesContext(connection) as queries:
                batch_condition_expiration_cleanup()
            return len(queries)

        cost_of(self.wynn, 5)  # Warm what is read once for good.

        self.assertEqual(cost_of(self.wynn, 5), cost_of(self.wynn, 1))


class AConditionThatFadesToNothing(_AFightWithAGm):
    """A condition worn down to severity 0 keeps its row, marked as over."""

    def setUp(self) -> None:
        super().setUp()
        GMProfileFactory(account=self.account_of(self.orla), level=GMLevel.JUNIOR)
        self.weary = ConditionTemplateFactory(
            name="Weary",
            max_stacks=3,
            stack_behavior=StackBehavior.DURATION,
        )
        self.dazed = ConditionTemplateFactory(name="Dazed", player_description="Your head swims.")
        self.stunned = ConditionStageFactory(condition=self.dazed, stage_order=1)

    def mark(self, name: str, severity: int = 1) -> None:
        with self.commits():
            self.telnet(self.orla, f"gm condition Tobias condition={name} severity={severity}")

    def fade(self, template: ConditionTemplate) -> None:
        held = ConditionInstance.objects.get(target=self.tobias, condition=template)
        decay_condition_severity(held, held.severity)

    def he_reads(self) -> dict[str, int]:
        response = self.api(self.account_of(self.tobias)).get("/api/conditions/character/")
        self.assertEqual(response.status_code, 200)
        return {row["name"]: row["severity"] for row in response.data}

    @tag("regression")
    def test_it_leaves_his_lists_and_what_others_see(self) -> None:
        """Regression for a condition worn down to nothing that stayed on its bearer's list."""
        self.mark("Dazed")
        self.fade(self.dazed)

        self.assertEqual(self.he_reads(), {})
        web = self.api(self.account_of(self.tobias))
        summary = web.get("/api/conditions/character/summary/").data
        self.assertEqual((summary["total_conditions"], summary["conditions"]), (0, []))
        seen = self.gm.get(f"/api/conditions/character/observed/?target_id={self.tobias.pk}")
        self.assertEqual(seen.data, [])

    @tag("regression")
    def test_look_does_not_show_it(self) -> None:
        """Regression for a condition worn down to nothing that ``look`` still showed."""
        self.dazed.observer_description = "He sways on his feet."
        self.dazed.save(update_fields=["observer_description"])
        self.mark("Dazed")
        self.assertIn("He sways on his feet.", self.telnet(self.orla, "look Tobias"))

        self.fade(self.dazed)

        for looker in (self.orla, self.tobias):
            self.assertNotIn("He sways on his feet.", self.telnet(looker, "look Tobias"))

    @tag("regression")
    def test_his_roll_does_not_count_it(self) -> None:
        """Regression for a condition worn down to nothing whose flat penalty still counted
        on a roll that no screen of his showed."""
        flee = FleeConfig.objects.get(pk=1).check_type
        ConditionCheckModifierFactory(
            condition=self.dazed,
            check_type=flee,
            modifier_value=-5,
            scales_with_severity=False,
        )
        self.mark("Dazed")
        self.fade(self.dazed)
        self.begin()
        self.flees(self.tobias, "Success")

        with (
            force_every_check_outcome(ensure_canonical_check_outcome("Success")) as rolls,
            self.commits(),
        ):
            self.telnet(self.orla, "encounter resolve")

        self.assertEqual([c.extra_modifiers for c in rolls.calls if c.check_type == flee], [0])

    @tag("regression")
    def test_a_concealment_that_starts_again_is_pierced_by_nobody(self) -> None:
        """Regression for a faded concealment that came back already seen through by
        whoever had pierced it the last time."""
        hidden = ConditionTemplateFactory(
            name="Shrouded",
            category=ConditionCategoryFactory(conceals_from_perception=True),
        )
        self.mark(hidden.name)
        register_detection(self.wynn.sheet_data, self.tobias)
        self.assertTrue(passes_concealment_check(self.wynn, self.tobias))
        self.fade(hidden)

        self.mark(hidden.name)

        self.assertFalse(passes_concealment_check(self.wynn, self.tobias))

    @tag("regression")
    def test_applied_again_it_is_back(self) -> None:
        """Regression for a condition that had faded to nothing and, applied again, was still
        marked as over. One that adds stacks and one that refreshes are both checked."""
        for template in (self.weary, self.weary, self.dazed):
            self.mark(template.name)
        for template in (self.weary, self.dazed):
            self.fade(template)
        self.assertEqual(self.he_reads(), {})
        self.watch(self.tobias)

        self.mark("Weary", severity=2)
        self.mark("Dazed", severity=2)

        self.assertEqual(self.he_reads(), {"Weary": 2, "Dazed": 2})
        again = ConditionInstance.objects.filter(target=self.tobias).order_by("condition__name")
        self.assertEqual(
            [(held.condition.name, held.stacks, held.current_stage) for held in again],
            [("Dazed", 1, self.stunned), ("Weary", 1, None)],
        )
        self.assertTold(self.tobias, "Your head swims.")

    @tag("regression")
    def test_applied_again_it_keeps_nothing_from_before(self) -> None:
        """Regression for a faded condition that came back still marked as rallied against,
        already tried this round, and tied to the room that had first laid it."""
        self.mark("Dazed")
        held = ConditionInstance.objects.get(target=self.tobias, condition=self.dazed)
        held.rallied = True
        held.pending_rally_bonus = 2
        held.last_resist_attempt_at = held.last_rally_attempt_at = timezone.now()
        held.place_room = RoomProfileFactory()
        held.save()
        self.fade(self.dazed)

        self.mark("Dazed")

        back = ConditionInstance.objects.get(target=self.tobias, condition=self.dazed)
        self.assertEqual(
            (
                back.rallied,
                back.pending_rally_bonus,
                back.last_resist_attempt_at,
                back.last_rally_attempt_at,
                back.place_room,
            ),
            (False, 0, None, None, None),
        )

    @tag("regression")
    def test_old_age_brings_frailty_back(self) -> None:
        """Regression for a faded Frailty that a failed aging check deepened without bringing
        it back, so it stayed off its bearer's list."""
        sheet = self.tobias.sheet_data
        sheet.species = SpeciesFactory()
        sheet.matured_years = 70
        sheet.save()
        CheckTypeFactory(name=AGING_CHECK_TYPE_NAME)
        frailty = ConditionTemplateFactory(name=FRAILTY_CONDITION_NAME)
        self.mark(frailty.name)
        self.fade(frailty)

        failure = CheckOutcomeFactory(name="Failure", success_level=-1)
        with force_check_outcome(failure):
            run_decline_checks(ic_now=timezone.now())

        severity = get_vitals_consequence_config().frailty_fail_severity
        self.assertEqual(self.he_reads(), {frailty.name: severity})

    @tag("regression")
    def test_an_authored_step_brings_it_back(self) -> None:
        """Regression for a faded condition that an authored flow moved on a stage without
        bringing it back, so it stayed off its bearer's list."""
        ConditionStageFactory(condition=self.dazed, stage_order=2)
        self.mark("Dazed")
        self.fade(self.dazed)

        with self.commits():
            step = advance_condition_stage(
                payload=SimpleNamespace(character=self.tobias), condition_name="Dazed"
            )

        self.assertEqual((step, self.he_reads()), (1, {"Dazed": 1}))

    @tag("regression")
    def test_it_opens_no_combo(self) -> None:
        """Regression for a condition worn down to nothing on a foe that still opened the
        combo that needs it."""
        combo = ComboDefinitionFactory(name="Pincer", required_clash_window_condition=self.dazed)
        self.begin()
        for number, character in enumerate((self.wynn, self.tobias), start=1):
            technique = TechniqueFactory()
            ComboSlotFactory(
                combo=combo, slot_number=number, required_action_type=technique.effect_type
            )
            CombatRoundActionFactory(
                participant=self.fight_now().participants.get(character_sheet=character.sheet_data),
                round_number=1,
                focused_action=technique,
                focused_opponent_target=self.brute,
            )
        with self.commits():
            held = apply_condition(self.brute.objectdb, self.dazed).instance

        def offered() -> list[str]:
            response = self.api(self.account_of(self.wynn)).get(
                f"/api/combat/{self.fight_pk}/available_combos/"
            )
            self.assertEqual(response.status_code, 200, response.content)
            return [row["combo_name"] for row in response.json()]

        self.assertEqual(offered(), ["Pincer"])

        decay_condition_severity(held, held.severity)

        self.assertEqual(offered(), [])

    @tag("regression")
    def test_it_takes_nothing_from_a_boss_break_bar(self) -> None:
        """Regression for a hold on a boss that had faded to nothing in the round it landed
        and was still counted against the break bar."""
        self.brute.tier = OpponentTier.BOSS
        self.brute.break_bar_threshold = self.brute.break_bar_current = 10
        self.brute.save()
        charm = ConditionTemplateFactory(
            name="Swayed", category=ConditionCategoryFactory(alters_behavior=True)
        )
        self.begin()
        with self.commits():
            held = apply_condition(self.brute.objectdb, charm).instance
        decay_condition_severity(held, held.severity)

        with (
            force_every_check_outcome(ensure_canonical_check_outcome("Success")),
            self.commits(),
        ):
            self.telnet(self.orla, "encounter resolve")

        self.assertEqual(self.fight_now().opponents.get(pk=self.brute.pk).break_bar_current, 10)

    @tag("regression")
    def test_it_leaves_the_fight_panel(self) -> None:
        """Regression for a condition worn down to nothing that the fight panel still showed."""
        self.mark("Dazed")
        self.fade(self.dazed)

        for reader in (self.gm, self.api(self.account_of(self.tobias))):
            response = reader.get(f"/api/combat/{self.fight_pk}/")
            self.assertEqual(response.status_code, 200, response.content)
            listed = {
                seat["character_name"]: [row["name"] for row in seat["active_conditions"]]
                for seat in response.json()["participants"]
            }
            self.assertEqual(listed["Tobias"], [])


@tag("regression")
class ADissolvedBondEndsItsCondition(_TwoWillingSouls):
    """Regression for a dissolved tether: its condition came off without the ordinary
    after-effects."""

    def test_a_death_it_held_back_comes_due(self) -> None:
        """Regression for a dissolved tether: a death its condition held back never came
        due. Staff make a condition hold a death back by listing ``death_deferred`` on it."""
        self.telnet(self.ysmay, "tether burden Corvin resonance=Ruin")
        pk = self.session_pk()
        self.telnet(self.corvin, f"ritual join {pk} role=sineater")
        self.telnet(self.ysmay, f"ritual fire {pk}")
        self.assertBonded()
        held = ConditionInstance.objects.get(
            target=self.ysmay, condition__name="Soul Tether Active"
        )
        held.condition.properties.add(PropertyFactory(name="death_deferred"))
        vitals = CharacterVitals.objects.create(
            character_sheet=self.sinner, death_certain_pending=True
        )

        self.assertIn("The tether dissolves.", self.telnet(self.ysmay, "tether dissolve"))

        self.assertFalse(ConditionInstance.objects.filter(pk=held.pk).exists())
        vitals.refresh_from_db()
        self.assertEqual(vitals.life_state, CharacterLifeState.DEAD)


class AFightShowsWhoIsReady(JourneyCase):
    """A fighter's page is told who has made their choice, and not what they chose."""

    def play_a_round(self, pace_mode: str) -> list[list[bool]]:
        """Three fighters, two of whom declare in turn. What the third reads about all three,
        before anybody declares and after each of the two."""
        fight = make_fight(pcs=3, pace_mode=pace_mode)
        characters = []
        for sheet in fight.sheets:
            RosterTenureFactory(
                roster_entry=RosterEntryFactory(character_sheet=sheet),
                player_data=PlayerDataFactory(),
                end_date=None,
            )
            characters.append(sheet.character)
        url = f"/api/combat/{fight.encounter.pk}/"
        seen = [self.who_is_ready(characters[2], url, fight.participants)]
        for character in characters[:2]:
            fled = self.api_as(character).post(f"{url}flee/", {}, format="json")
            self.assertEqual(fled.status_code, 200, fled.data)
            seen.append(self.who_is_ready(characters[2], url, fight.participants))
        return seen

    def who_is_ready(self, character, url: str, participants) -> list[bool]:
        read = self.api_as(character).get(url)
        self.assertEqual(read.status_code, 200, read.data)
        self.assertEqual(read.data["current_round_actions"], [])
        by_id = {row["id"]: row for row in read.data["participants"]}
        return [by_id[participant.pk]["is_ready"] for participant in participants]

    @tag("regression")
    def test_every_fighter_who_is_ready_is_counted(self) -> None:
        """Regression for #5997: a fight page counted only the viewer's own choice."""
        for pace_mode in (PaceMode.READY, PaceMode.MANUAL):
            with self.subTest(pace_mode=pace_mode):
                self.assertEqual(
                    self.play_a_round(pace_mode),
                    [[False, False, False], [True, False, False], [True, True, False]],
                )
