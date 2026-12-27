"""Damage with no attacker can kill, and nobody dies because their player is away (#5664).

Ysmay starts each journey with almost no health and no anima, so the harm below takes her past
0, and every roll fails: the death check, each stage of bleeding out, and the draw at the end of
it. Hobb stands by, because a downed character's fate only comes due while somebody could help.

A journey character has no session, which is what a player who is away looks like;
``connect`` seats the player at the keyboard.
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import patch

from django.test import override_settings, tag
from evennia.objects.models import ObjectDB

from actions.factories import ActionTemplateFactory
from evennia_extensions.factories import RoomProfileFactory
from integration_tests.harness import JourneyCase
from integration_tests.test_defending_a_room_journeys import exit_between
from integration_tests.test_player_harm_never_kills_players_journeys import (
    BLOW,
    connect,
    leave_at_deaths_door,
    pool_of,
    seed_dying,
    venom,
)
from world.areas.positioning.constants import PositionKind
from world.areas.positioning.factories import wire_fall_triggers
from world.areas.positioning.models import Position
from world.areas.positioning.plummet import begin_plummet, resolve_catch
from world.areas.positioning.plummet_content import ensure_fall_content
from world.areas.positioning.services import force_move_to_position
from world.battles.constants import BattleActionKind, BattleSideRole
from world.battles.resolution import resolve_battle_round
from world.battles.services import (
    add_place,
    add_side,
    add_unit,
    begin_battle_round,
    create_battle,
    declare_battle_action,
    enlist_participant,
)
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.constants import EffectTarget, EffectType
from world.checks.test_helpers import force_every_check_outcome, make_check_result
from world.combat.factories import (
    CombatEncounterFactory,
    CombatOpponentFactory,
    CombatParticipantFactory,
    ThreatPoolEntryFactory,
)
from world.combat.interpose_content import ensure_interpose_content
from world.combat.models import (
    CombatEncounter,
    CombatOpponent,
    CombatOpponentAction,
    CombatParticipant,
)
from world.combat.services import resolve_round
from world.conditions.constants import DurationType
from world.conditions.factories import ConditionTemplateFactory
from world.conditions.models import ConditionInstance, ConditionTemplate
from world.conditions.services import apply_condition, get_condition_instance
from world.magic.factories import CharacterTechniqueFactory, TechniqueFactory
from world.mechanics.factories import DeathDeferredPropertyFactory, SituationTrapLinkFactory
from world.mechanics.situation_services import instantiate_situation
from world.room_features.factories import TrapFactory
from world.scenes.constants import RoundStatus, SceneRoundMode
from world.scenes.models import SceneRound
from world.scenes.round_services import (
    advance_scene_round_for_action,
    ensure_round_for_acute_condition,
)
from world.stories.factories import StoryFactory, StoryProtectedSubjectFactory
from world.stories.types import StoryStatus
from world.traits.models import CheckOutcome
from world.vitals.models import CharacterVitals
from world.vitals.peril_designations import bleed_out_condition_id, plummeting_template
from world.vitals.services import can_act, is_dead, tick_round_for_targets

#: One level of fall deals 5; from 2 health that is past 0, and a fall that stops leaves 1.
HEALTH_BEFORE_A_FALL = 2


def every_roll_fails():
    return force_every_check_outcome(CheckOutcome.objects.get(name="Failure"))


def open_round(character: ObjectDB) -> SceneRound:
    """An open round in ``character``'s room, with everyone there in it."""
    rnd = ensure_round_for_acute_condition(character.sheet_data)
    rnd.mode = SceneRoundMode.OPEN
    rnd.save(update_fields=["mode"])
    return rnd


class _AnyDamageCase(JourneyCase):
    """Ysmay at death's door with Hobb beside her."""

    def setUp(self) -> None:
        super().setUp()
        seed_dying()
        self.room = self.make_room("The Lantern")
        self.ysmay = self.make_player("Ysmay", room=self.room)
        self.hobb = self.make_player("Hobb", room=self.room)
        # Staff, because he forces on rounds that somebody's peril rides on (#5034).
        self.account_of(self.hobb).is_staff = True
        self.account_of(self.hobb).save()
        leave_at_deaths_door(self.ysmay)
        connect(self, self.hobb)

    def set_health(self, health: int) -> None:
        vitals = CharacterVitals.objects.get(character_sheet=self.ysmay.sheet_data)
        vitals.health = health
        vitals.save(update_fields=["health"])

    def health(self) -> int:
        return CharacterVitals.objects.get(character_sheet=self.ysmay.sheet_data).health

    def is_bleeding_out(self) -> bool:
        return ConditionInstance.objects.filter(
            target_id=self.ysmay.pk, condition_id=bleed_out_condition_id()
        ).exists()

    def assert_bleeding_out_kills_her(self) -> None:
        """A death check she failed, then bleeding out to the end."""
        self.assertTrue(self.is_bleeding_out())
        with every_roll_fails():
            for _ in range(8):
                tick_round_for_targets([self.ysmay])
        self.assertTrue(is_dead(self.ysmay.sheet_data))

    def assert_she_outlives_bleeding_out(self) -> None:
        with every_roll_fails():
            for _ in range(8):
                tick_round_for_targets([self.ysmay])
        self.assertFalse(is_dead(self.ysmay.sheet_data))


@override_settings(SEED_SAMPLE_CONTENT=True)
class AFallWithNoAttacker(_AnyDamageCase):
    """The floor gives way under Ysmay."""

    def setUp(self) -> None:
        super().setUp()
        ensure_fall_content()
        wire_fall_triggers()
        self.yard = self.make_room("The Yard")
        self.door = exit_between("door", self.room, self.yard)
        self.ground = Position.objects.create(
            room=self.room, name="the floor", kind=PositionKind.PRIMARY
        )
        self.drop = Position.objects.create(
            room=self.room, name="the drop", kind=PositionKind.CHASM, elevation_anchor=self.ground
        )
        for character in (self.ysmay, self.hobb):
            force_move_to_position(character, self.ground)
        self.set_health(HEALTH_BEFORE_A_FALL)

    def fall(self) -> None:
        force_move_to_position(self.ysmay, self.drop)
        with every_roll_fails():
            begin_plummet(self.ysmay, self.drop)

    def resolve_the_round(self, *passing: ObjectDB) -> None:
        with every_roll_fails(), self.captureOnCommitCallbacks(execute=True):
            for character in passing:
                self.web(character, "pass_round")
            self.web(self.hobb, "force_resolve_round")

    def test_a_fall_she_acts_in_can_kill(self) -> None:
        connect(self, self.ysmay)
        self.fall()

        self.resolve_the_round(self.ysmay)

        self.assertTrue(self.is_bleeding_out())
        # Dying but still conscious, so it goes on only in the rounds she takes part in.
        for _ in range(12):
            self.resolve_the_round(self.ysmay)
        self.assertTrue(is_dead(self.ysmay.sheet_data))

    def test_the_same_fall_with_no_action_stops_at_1(self) -> None:
        connect(self, self.ysmay)
        self.fall()

        self.resolve_the_round(self.hobb)

        self.assertEqual(self.health(), 1)
        self.assertFalse(self.is_bleeding_out())

    def test_a_fall_with_her_player_gone_stops_at_1(self) -> None:
        self.hobb.location = self.yard
        self.hobb.save()

        self.fall()

        self.assertEqual(self.health(), 1)
        self.assertFalse(self.is_bleeding_out())

    @tag("regression")
    def test_a_fall_softened_to_nothing_calls_for_no_death_check(self) -> None:
        """Regression for #5691. A landing that does no damage cannot start her dying."""
        connect(self, self.ysmay)
        self.fall()
        self.set_health(0)
        partial = SimpleNamespace(
            resolution_type=None, check_result=SimpleNamespace(success_level=0)
        )
        while get_condition_instance(self.ysmay, plummeting_template()).severity:
            resolve_catch(self.ysmay, self.hobb, partial)
        # Set down on the floor with the fall still to land.
        force_move_to_position(self.ysmay, self.ground)

        self.resolve_the_round(self.ysmay)

        self.assertIsNone(get_condition_instance(self.ysmay, plummeting_template()))
        self.assertEqual(self.health(), 0)
        self.assertFalse(self.is_bleeding_out())

    def test_a_fall_nobody_is_there_to_catch_can_kill_a_player_who_is_there(self) -> None:
        connect(self, self.ysmay)
        self.hobb.location = self.yard
        self.hobb.save()

        self.fall()

        self.assert_bleeding_out_kills_her()

    def test_the_last_catcher_leaves_before_she_acts(self) -> None:
        connect(self, self.ysmay)
        self.fall()

        with every_roll_fails(), self.captureOnCommitCallbacks(execute=True):
            self.telnet(self.hobb, "door")

        self.assertEqual(self.health(), 1)
        self.assertFalse(self.is_bleeding_out())

    def walk_the_only_catcher_out_of_a_fight(self, *, she_declares: bool) -> None:
        """Ysmay is fighting; Hobb, who is not, could catch her and leaves."""
        connect(self, self.ysmay)
        self.fight(self.ysmay)
        if she_declares:
            ensure_interpose_content()
            self.assertIn("interpose", self.telnet(self.ysmay, "combat interpose"))
        self.fall()

        with every_roll_fails(), self.captureOnCommitCallbacks(execute=True):
            self.telnet(self.hobb, "door")

    def test_the_last_catcher_leaves_a_fight_before_she_acts(self) -> None:
        self.walk_the_only_catcher_out_of_a_fight(she_declares=False)

        self.assertEqual(self.health(), 1)
        self.assertFalse(self.is_bleeding_out())

    def test_the_last_catcher_leaves_a_fight_after_she_acts(self) -> None:
        self.walk_the_only_catcher_out_of_a_fight(she_declares=True)

        self.assertTrue(self.is_bleeding_out())

    def test_in_an_open_round_somebody_elses_action_cannot_drop_her_past_1(self) -> None:
        connect(self, self.ysmay)
        rnd = open_round(self.hobb)
        self.fall()

        with every_roll_fails(), self.captureOnCommitCallbacks(execute=True):
            advance_scene_round_for_action(rnd, acted_by=self.hobb.sheet_data)

        self.assertEqual(self.health(), 1)
        self.assertFalse(self.is_bleeding_out())

    def test_in_an_open_round_her_own_action_lets_the_fall_kill(self) -> None:
        connect(self, self.ysmay)
        rnd = open_round(self.hobb)
        self.fall()

        with every_roll_fails(), self.captureOnCommitCallbacks(execute=True):
            advance_scene_round_for_action(rnd, acted_by=self.ysmay.sheet_data)

        self.assertTrue(self.is_bleeding_out())

    def test_a_fall_in_a_fight_she_acts_in_can_kill(self) -> None:
        connect(self, self.ysmay)
        encounter = self.fight()
        ensure_interpose_content()
        self.assertIn("interpose", self.telnet(self.ysmay, "combat interpose"))
        self.fall()

        with every_roll_fails(), self.captureOnCommitCallbacks(execute=True):
            resolve_round(CombatEncounter.objects.get(pk=encounter.pk))

        self.assert_bleeding_out_kills_her()

    def test_a_fall_in_a_fight_with_no_action_stops_at_1(self) -> None:
        connect(self, self.ysmay)
        encounter = self.fight()
        self.fall()

        with every_roll_fails(), self.captureOnCommitCallbacks(execute=True):
            resolve_round(CombatEncounter.objects.get(pk=encounter.pk))

        self.assertEqual(self.health(), 1)
        self.assertFalse(self.is_bleeding_out())

    def test_a_fall_after_a_blow_knocks_her_out_in_a_fight_stops_at_1(self) -> None:
        """She declared nothing and could act when the round began."""
        connect(self, self.ysmay)
        encounter = self.fight()
        opponent = CombatOpponent.objects.get(encounter=encounter)
        entry = ThreatPoolEntryFactory(pool=opponent.threat_pool, name="Cudgel")
        entry.conditions_applied.add(ConditionTemplate.get_by_name("Unconscious"))
        CombatOpponentAction.objects.create(
            opponent=opponent,
            round_number=encounter.round_number,
            threat_entry=entry,
            damage_scale=0,
        ).targets.add(
            CombatParticipant.objects.get(
                encounter=encounter, character_sheet=self.ysmay.sheet_data
            )
        )
        self.fall()

        with every_roll_fails(), self.captureOnCommitCallbacks(execute=True):
            resolve_round(CombatEncounter.objects.get(pk=encounter.pk))

        self.assertFalse(can_act(self.ysmay.sheet_data))
        self.assertEqual(self.health(), 1)
        self.assertFalse(self.is_bleeding_out())

    def fight(self, *fighters: ObjectDB) -> CombatEncounter:
        encounter = CombatEncounterFactory(
            room=self.room, status=RoundStatus.DECLARING, round_number=1
        )
        for character in fighters or (self.ysmay, self.hobb):
            CombatParticipantFactory(encounter=encounter, character_sheet=character.sheet_data)
        CombatOpponentFactory(encounter=encounter, name="Ogre")
        return encounter


@override_settings(SEED_SAMPLE_CONTENT=True)
class PoisonWithNoAttacker(_AnyDamageCase):
    def poison(self, source: ObjectDB | None = None) -> None:
        apply_condition(self.ysmay, venom(), source_character=source)

    def resolve_the_scene_round(self) -> None:
        with every_roll_fails(), self.captureOnCommitCallbacks(execute=True):
            self.web(self.ysmay, "pass_round")
            self.web(self.hobb, "force_resolve_round")

    def test_a_tick_in_a_scene_round_can_kill(self) -> None:
        connect(self, self.ysmay)
        self.poison()
        ensure_round_for_acute_condition(self.ysmay.sheet_data)

        self.resolve_the_scene_round()

        self.assertTrue(self.is_bleeding_out())
        for _ in range(12):
            self.resolve_the_scene_round()
        self.assertTrue(is_dead(self.ysmay.sheet_data))

    def test_her_own_poison_can_kill_her(self) -> None:
        connect(self, self.ysmay)
        self.poison(source=self.ysmay)

        with every_roll_fails():
            tick_round_for_targets([self.ysmay])

        self.assert_bleeding_out_kills_her()

    def test_a_tick_in_a_fight_can_kill(self) -> None:
        connect(self, self.ysmay)
        self.poison()
        encounter = CombatEncounterFactory(
            room=self.room, status=RoundStatus.DECLARING, round_number=1
        )
        CombatParticipantFactory(encounter=encounter, character_sheet=self.ysmay.sheet_data)
        CombatOpponentFactory(encounter=encounter, name="Ogre")

        with every_roll_fails(), self.captureOnCommitCallbacks(execute=True):
            resolve_round(encounter)

        self.assert_bleeding_out_kills_her()

    def test_her_own_conjured_snare_can_kill_her(self) -> None:
        connect(self, self.ysmay)
        pool = pool_of(EffectType.DEAL_DAMAGE, label="snare", damage_amount=BLOW)
        consequence = pool.entries.get().consequence
        consequence.outcome_tier = CheckOutcome.objects.get(name="Failure")
        consequence.save()
        effect = consequence.effects.get()
        effect.target = EffectTarget.SELF
        effect.save()
        TrapFactory(
            room_profile=RoomProfileFactory(objectdb=self.room),
            name="Snare",
            consequence_pool=pool,
            is_hidden=False,
            duration_rounds=3,
            created_by_sheet=self.ysmay.sheet_data,
        )

        with every_roll_fails(), self.captureOnCommitCallbacks(execute=True):
            self.telnet(self.ysmay, "trap disarm Snare")

        self.assert_bleeding_out_kills_her()

    def test_audere_still_holds_death_off(self) -> None:
        connect(self, self.ysmay)
        deferred = ConditionTemplateFactory(
            name="Deferred", default_duration_type=DurationType.PERMANENT
        )
        deferred.properties.add(DeathDeferredPropertyFactory())
        apply_condition(self.ysmay, deferred)
        self.poison()

        with every_roll_fails():
            tick_round_for_targets([self.ysmay])

        self.assert_she_outlives_bleeding_out()

    def test_story_protection_still_holds(self) -> None:
        connect(self, self.ysmay)
        StoryProtectedSubjectFactory(
            story=StoryFactory(status=StoryStatus.ACTIVE), subject_sheet=self.ysmay.sheet_data
        )
        self.poison()

        with every_roll_fails():
            tick_round_for_targets([self.ysmay])

        self.assert_she_outlives_bleeding_out()


@override_settings(SEED_SAMPLE_CONTENT=True)
class AnIdlePlayerInAnOpenRound(_AnyDamageCase):
    """An open round moves on anybody's action, and Ysmay's player takes none."""

    def setUp(self) -> None:
        super().setUp()
        connect(self, self.ysmay)
        self.round = open_round(self.hobb)

    def act(self, character: ObjectDB, times: int = 8) -> None:
        with every_roll_fails(), self.captureOnCommitCallbacks(execute=True):
            for _ in range(times):
                advance_scene_round_for_action(self.round, acted_by=character.sheet_data)

    def stage(self) -> int:
        return ConditionInstance.objects.get(
            target_id=self.ysmay.pk, condition_id=bleed_out_condition_id()
        ).current_stage.stage_order

    def assert_held_until_she_acts(self) -> None:
        self.assertTrue(self.is_bleeding_out())
        stage, health = self.stage(), self.health()

        self.act(self.hobb)

        self.assertFalse(is_dead(self.ysmay.sheet_data))
        self.assertEqual((self.stage(), self.health()), (stage, health))
        self.act(self.ysmay)
        self.assertTrue(is_dead(self.ysmay.sheet_data))

    def test_a_poison_takes_her_to_bleeding_out_and_no_further(self) -> None:
        apply_condition(self.ysmay, venom())

        self.act(self.hobb)

        self.assert_held_until_she_acts()

    def test_a_bleed_out_an_npc_dealt_holds_the_same_way(self) -> None:
        brute = CharacterSheetFactory().character
        apply_condition(
            self.ysmay,
            ConditionTemplate.objects.get(pk=bleed_out_condition_id()),
            source_character=brute,
        )

        self.assert_held_until_she_acts()


@override_settings(SEED_SAMPLE_CONTENT=True)
class ATrapAGmPlaced(_AnyDamageCase):
    """The GM's snare names nobody. Ysmay walks into it."""

    def setUp(self) -> None:
        super().setUp()
        self.yard = self.make_room("The Yard")
        self.door = exit_between("door", self.yard, self.room)
        RoomProfileFactory(objectdb=self.room)
        pool = pool_of(EffectType.DEAL_DAMAGE, label="snare", damage_amount=BLOW)
        consequence = pool.entries.get().consequence
        consequence.outcome_tier = CheckOutcome.objects.get(name="Failure")
        consequence.save()
        effect = consequence.effects.get()
        effect.target = EffectTarget.SELF
        effect.save()
        self.ysmay.location = self.yard
        self.ysmay.save()
        link = SituationTrapLinkFactory(name="Snare", consequence_pool=pool)
        instantiate_situation(link.situation_template, self.room)

    def walk_in(self) -> None:
        with every_roll_fails(), self.captureOnCommitCallbacks(execute=True):
            self.telnet(self.ysmay, "door")

    def test_it_can_kill(self) -> None:
        connect(self, self.ysmay)
        self.walk_in()

        self.assert_bleeding_out_kills_her()

    def test_a_victim_whose_player_disconnects_outlives_the_bleed_out(self) -> None:
        connected = connect(self, self.ysmay)
        self.walk_in()
        connected.stop()

        self.assert_she_outlives_bleeding_out()


@override_settings(SEED_SAMPLE_CONTENT=True)
class ALostBattleActionWithNobodyAcrossTheField(_AnyDamageCase):
    def test_it_can_kill(self) -> None:
        connect(self, self.ysmay)
        battle = create_battle(name="The Gates Fall")
        attackers = add_side(battle=battle, role=BattleSideRole.ATTACKER)
        defenders = add_side(battle=battle, role=BattleSideRole.DEFENDER)
        place = add_place(battle=battle, name="The Gates")
        unit = add_unit(battle=battle, side=defenders, name="Foes", descriptor="infantry")
        participant = enlist_participant(
            battle=battle, character_sheet=self.ysmay.sheet_data, side=attackers, place=place
        )
        battle_round = begin_battle_round(battle=battle)
        technique = TechniqueFactory(action_template=ActionTemplateFactory(), damage_profile=False)
        CharacterTechniqueFactory(character=self.ysmay.sheet_data, technique=technique)
        declare_battle_action(
            participant=participant,
            action_kind=BattleActionKind.STRIKE,
            technique=technique,
            target_unit=unit,
        )

        with (
            patch("world.battles.resolution.resolve_battle_technique") as strike,
            every_roll_fails(),
        ):
            strike.return_value = make_check_result(-BLOW)
            resolve_battle_round(battle_round=battle_round)

        self.assert_bleeding_out_kills_her()
