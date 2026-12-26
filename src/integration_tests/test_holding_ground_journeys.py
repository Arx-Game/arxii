"""Journeys for held ground (#4663, slice 2 of #4651).

A ready enemy holds the place it stands in. A walker who steps into a held place stops
there for the round; one who starts the round there may walk out. A flier passes over it,
and so does a leaper. NPCs obey the same rule when they route toward player characters.

The causeway is five positions in a row, Lane - Gate - Yard - Hall - Tower, joined by open
edges, with a fight in DECLARING round 1.

- Kit has three hops a round (movement level 1 plus 26 points: the seeded ladder's second
  level is 26 points in, and each level after it is 8 points wide). A Bandit stands in
  the Yard. Kit walks from the Gate into the Yard and is told "You are stopped by Bandit.";
  she has no hops left, and a step on to the Hall is refused.
- A Bandit already DEFEATED holds nothing: Kit walks into the Yard and keeps two hops.
- Kit starting the round in the Yard beside the Bandit walks out to the Hall for one hop.
- Kit in the air above the Gate flies on above the Yard and is not stopped.
- Kit's move list marks the Yard: "Held by Bandit: you'd stop there."; so does a climb
  over a hedge onto a held Ledge, and telnet's ``position`` listing ("; held by Bandit").
- Kit flying above the Yard lands in it and is stopped, as any entry.
- When Kit rolls to get past, Wren in the room is told how it went.
- A phased Hobb (intangible) holds nothing, in planning and in resolution alike.
- Kit climbs a Thorn Hedge (a 2-hop crossing) onto the Ledge the Bandit holds: her
  three hops are spent once, all of them, not two and then three more.
- A Bandit fighting on Kit's side (ALLY) holds nothing against her.
- A Grey Wolf (three hops) at the Tower goes for Wren at the Lane. Hobb stands in the
  Yard between them: the walking wolf stops in the Yard. A leaping wolf goes past him to
  the Gate, beside Wren. With Hobb unconscious, the walking wolf goes past him too. A
  Bandit fighting on the players' side in the Yard stops the walking wolf the same way.
- A broken Bandit in the Yard backs away from Hobb in the Hall. The far end past Hobb
  (Tower - Spire - Peak - Summit) is farther, but Hobb holds the way: it heads for the
  Lane instead of being cornered.

Expected values are the rows built here; "You are stopped by {name}." and
"Held by {name}: you'd stop there." are the spec's copy.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta
from unittest.mock import MagicMock, patch

from django.test import override_settings
from django.utils import timezone

from actions.player_interface import get_player_actions
from integration_tests.harness import JourneyCase
from world.areas.positioning.constants import CreatureTraversal, PositionKind
from world.areas.positioning.factories import PositionFactory
from world.areas.positioning.services import connect_positions, place_in_position, position_of
from world.checks.constants import EffectType
from world.checks.factories import ConsequenceEffectFactory, ConsequenceFactory
from world.checks.test_helpers import SeededLevelLadderMixin, make_check_result
from world.checks.types import CheckResult
from world.combat.constants import (
    CombatAllegiance,
    OpponentMoveKind,
    OpponentStatus,
    OpponentTier,
    ParticipantStatus,
    StrikeDelivery,
    TargetingMode,
    TargetSelection,
)
from world.combat.factories import (
    CombatEncounterFactory,
    CombatParticipantFactory,
    CreatureTemplateFactory,
    OpponentTierTemplateFactory,
    ThreatPoolEntryFactory,
    ThreatPoolFactory,
)
from world.combat.models import (
    CombatOpponent,
    CombatOpponentAction,
    CombatOpponentMove,
    CombatParticipant,
    MovementConfig,
)
from world.combat.services import resolve_round, select_npc_actions
from world.combat.services.boss.creature_spawn import spawn_from_creature_template
from world.combat.services.movement_budget import hops_left
from world.combat.test_helpers import seed_damage_levels
from world.conditions.constants import FoundationalCapability
from world.conditions.factories import (
    CapabilityTypeFactory,
    ConditionCapabilityEffectFactory,
    ConditionCategoryFactory,
    ConditionTemplateFactory,
    DamageTypeFactory,
)
from world.conditions.models import CapabilityType
from world.conditions.services import apply_condition, get_effective_capability_value
from world.magic.factories import CharacterAnimaFactory
from world.mechanics.challenge_resolution import resolve_challenge
from world.mechanics.factories import (
    AerialPropertyFactory,
    ApplicationFactory,
    ChallengeApproachFactory,
    ChallengeInstanceFactory,
    ChallengeTemplateConsequenceFactory,
    ChallengeTemplateFactory,
    CharacterEngagementFactory,
    ModifierCategoryFactory,
    MovementApplicationFactory,
)
from world.mechanics.models import (
    ChallengeInstance,
    CharacterChallengeRecord,
    CharacterModifier,
    ModifierSource,
    ModifierTarget,
)
from world.mechanics.services import get_capability_sources_for_character
from world.scenes.constants import RoundStatus
from world.seeds.checks import seed_check_resolution_tables
from world.traits.factories import CheckOutcomeFactory
from world.vitals.models import CharacterVitals
from world.vitals.seeds import ensure_foundational_capabilities, ensure_unconscious_condition
from world.vitals.services import can_act

FULL_HEALTH = 100
BITE = 10
# Movement is level 1, and one hop is a whole level: 26 points reach level 2 (18 points to
# level 1, 8 a level) so level 3 is three hops a round, and 8 more is a fourth.
EXTRA_MOVEMENT = 26
ONE_MORE_HOP = 8
CAPABILITY_RAISE = 3
STOPPED_BY = "You are stopped by {name}."
HELD_BY = "Held by {name}: you'd stop there."
NO_MOVEMENT_LEFT = "You have no movement left this round."
GOT_PAST = "You get past {name}."
GOT_PAST_PARTLY = "You get past {name}, but not cleanly."
STOPS_YOU = "{name} stops you."
NO_WAY_PAST = "There is no way past them."
NO_WAY_OF_HERS = "You have no way past them."
NOT_HELD = "No one holds that place."
NOT_THAT_WAY = "You cannot get past them that way."
NOT_IN_FIGHT = "There is no fight here to get past anyone in."
NO_PATH = "There is no path to there."
GET_PAST_ENTRY = "Get past {name} into {place}"
ROOM_GOT_PAST = "{name} gets past {holder} into {place}."
ROOM_GOT_PAST_PARTLY = "{name} gets past {holder} into {place}, but not cleanly."
ROOM_STOPPED = "{holder} stops {name} in {place}."
LISTED_HELD = "; held by {name}"
STUMBLE = 5  # the partial pass's authored strike, below the interpose threshold (10)
#: What the stumble takes from Kit: any amount below 12.5 reads as damage level 1, and level 1
#: against a level 1 character's toughness (0.5) loses 32.5 percent, so 5 x 0.675 is 3.4.
STUMBLE_LANDS = 3
CHALLENGE_PERFORM_CHECK = "world.mechanics.challenge_resolution.perform_check"


def _full_strength(*args: object, **kwargs: object) -> MagicMock:
    """A defence roll at success level 0, which takes the blow at full strength."""
    return make_check_result(0)


def _clean_hit(*args: object, **kwargs: object) -> MagicMock:
    """An offence roll at success level 2, which lands a PC's strike."""
    return make_check_result(2)


class _TheCauseway(SeededLevelLadderMixin, JourneyCase):
    """Lane - Gate - Yard - Hall - Tower, open edges, and a fight in DECLARING round 1."""

    def setUp(self) -> None:
        super().setUp()
        seed_check_resolution_tables()
        with override_settings(SEED_SAMPLE_CONTENT=True):  # movement and awareness
            ensure_foundational_capabilities()
        AerialPropertyFactory()
        OpponentTierTemplateFactory(tier=OpponentTier.MOOK, base_health=30, base_soak=0)
        self.flight = CapabilityTypeFactory(name="winged flight", innate_level_tenths=0)
        MovementApplicationFactory(
            name="Fly", capability=self.flight, way_of_moving=CreatureTraversal.FLIES
        )
        self.climbing = CapabilityTypeFactory(name="climbing", innate_level_tenths=0)
        MovementApplicationFactory(
            name="Climb", capability=self.climbing, way_of_moving=CreatureTraversal.CLIMBS
        )
        self.room = self.make_room("The Causeway")
        self.lane = PositionFactory(room=self.room, name="Lane")
        self.gate = PositionFactory(room=self.room, name="Gate")
        self.yard = PositionFactory(room=self.room, name="Yard")
        self.hall = PositionFactory(room=self.room, name="Hall")
        self.tower = PositionFactory(room=self.room, name="Tower")
        connect_positions(self.lane, self.gate)
        connect_positions(self.gate, self.yard)
        connect_positions(self.yard, self.hall)
        connect_positions(self.hall, self.tower)
        self.encounter = CombatEncounterFactory(
            status=RoundStatus.DECLARING, round_number=1, room=self.room
        )

    def raise_capability(self, character, capability: CapabilityType, value: int) -> None:
        """A modifier on the sheet (the species/distinction shape) raising ``capability``."""
        target, _ = ModifierTarget.objects.get_or_create(
            name=f"capability_{capability.pk}",
            category=ModifierCategoryFactory(name="capability"),
            defaults={
                "description": "",
                "display_order": 0,
                "is_active": True,
                "target_capability": capability,
            },
        )
        CharacterModifier.objects.create(
            character=character.sheet_data,
            target=target,
            value=value,
            source=ModifierSource.objects.create(),
        )

    def fighter(self, name: str, *, at, flies: bool = False, climbs: bool = False):
        character = self.make_player(name, room=self.room)
        sheet = character.sheet_data
        CharacterVitals.objects.create(
            character_sheet=sheet, health=FULL_HEALTH, max_health=FULL_HEALTH, base_max_health=100
        )
        CharacterAnimaFactory(character=sheet, current=20, maximum=20)
        CharacterEngagementFactory(character=sheet)
        CombatParticipantFactory(
            encounter=self.encounter, character_sheet=sheet, status=ParticipantStatus.ACTIVE
        )
        movement = CapabilityType.objects.get(name=FoundationalCapability.MOVEMENT)
        self.raise_capability(character, movement, EXTRA_MOVEMENT)
        if flies:
            self.raise_capability(character, self.flight, CAPABILITY_RAISE)
        if climbs:
            self.raise_capability(character, self.climbing, CAPABILITY_RAISE)
        place_in_position(character, at)
        return character

    def creature(
        self, name: str, *, at, hops: int = 1, traversal: str = CreatureTraversal.WALKS
    ) -> CombatOpponent:
        """An enemy spawned from its bestiary entry at ``at``, with one bite of 10."""
        pool = ThreatPoolFactory(name=f"{name} attacks")
        ThreatPoolEntryFactory(
            pool=pool,
            name=f"{name} strike",
            delivery=StrikeDelivery.MELEE,
            targeting_mode=TargetingMode.SINGLE,
            target_selection=TargetSelection.HIGHEST_THREAT,
        )
        template = CreatureTemplateFactory(
            name=name,
            tier=OpponentTier.MOOK,
            threat_pool=pool,
            speed_hops=hops,
            traversal=traversal,
        )
        return spawn_from_creature_template(self.encounter, template, position=at)

    def participant(self, character) -> CombatParticipant:
        return CombatParticipant.objects.get(
            encounter=self.encounter, character_sheet=character.sheet_data
        )

    def on_our_side(self, opponent: CombatOpponent) -> CombatOpponent:
        opponent.allegiance = CombatAllegiance.ALLY
        opponent.save(update_fields=["allegiance"])
        return opponent

    def resolve(self) -> None:
        resolve_round(self.encounter, defense_check_fn=_full_strength, offense_check_fn=_clean_hit)


class AWalkerStopsInHeldGround(_TheCauseway):
    def test_walker_entering_held_ground_stops(self) -> None:
        self.creature("Bandit", at=self.yard)
        kit = self.fighter("Kit", at=self.gate)

        result = self.web(kit, "move_to_position", position_id=self.yard.pk)

        self.assertTrue(result.detail.success, result.detail.message)
        self.assertIn("stopped", result.detail.message)
        self.assertIn(STOPPED_BY.format(name="Bandit"), result.detail.message)
        self.assertEqual(position_of(kit), self.yard)
        self.assertEqual(hops_left(self.participant(kit)), 0)

        onward = self.web(kit, "move_to_position", position_id=self.hall.pk)

        self.assertFalse(onward.detail.success)
        self.assertEqual(position_of(kit), self.yard)

    def test_defeated_or_unconscious_holder_holds_nothing(self) -> None:
        bandit = self.creature("Bandit", at=self.yard)
        bandit.status = OpponentStatus.DEFEATED
        bandit.save(update_fields=["status"])
        kit = self.fighter("Kit", at=self.gate)

        result = self.web(kit, "move_to_position", position_id=self.yard.pk)

        self.assertTrue(result.detail.success, result.detail.message)
        self.assertNotIn("stopped", result.detail.message or "")
        self.assertEqual(position_of(kit), self.yard)
        self.assertEqual(self.participant(kit).hops_used, 1)
        self.assertEqual(hops_left(self.participant(kit)), 2)

    def test_starting_in_held_ground_can_leave(self) -> None:
        self.creature("Bandit", at=self.yard)
        kit = self.fighter("Kit", at=self.yard)

        result = self.web(kit, "move_to_position", position_id=self.hall.pk)

        self.assertTrue(result.detail.success, result.detail.message)
        self.assertEqual(position_of(kit), self.hall)
        self.assertEqual(self.participant(kit).hops_used, 1)

    def test_aerial_mover_is_not_stopped(self) -> None:
        self.creature("Bandit", at=self.yard)
        kit = self.fighter("Kit", at=self.gate, flies=True)
        self.telnet(kit, "position/fly")
        above_yard = self.room.positions.get(kind=PositionKind.AERIAL, elevation_anchor=self.yard)

        result = self.web(kit, "move_to_position", position_id=above_yard.pk)

        self.assertTrue(result.detail.success, result.detail.message)
        self.assertNotIn("stopped", result.detail.message or "")
        self.assertEqual(position_of(kit), above_yard)
        self.assertEqual(self.participant(kit).hops_used, 2)

    def test_a_climb_into_held_ground_spends_the_hops_once(self) -> None:
        ledge = PositionFactory(room=self.room, name="Ledge")
        hedge = ChallengeInstanceFactory(
            template=ChallengeTemplateFactory(name="Thorn Hedge"), location=self.room
        )
        connect_positions(self.gate, ledge, is_passable=False, gating_challenge=hedge)
        self.creature("Bandit", at=ledge)
        kit = self.fighter("Kit", at=self.gate, climbs=True)

        result = self.web(kit, "move_to_position", position_id=ledge.pk)

        self.assertTrue(result.detail.success, result.detail.message)
        self.assertEqual(result.detail.message, STOPPED_BY.format(name="Bandit"))
        self.assertEqual(position_of(kit), ledge)
        self.assertEqual(self.participant(kit).hops_used, 3)  # all three, spent once
        self.assertEqual(hops_left(self.participant(kit)), 0)

    def test_an_opponent_on_her_side_holds_nothing(self) -> None:
        self.on_our_side(self.creature("Bandit", at=self.yard))
        kit = self.fighter("Kit", at=self.gate)

        result = self.web(kit, "move_to_position", position_id=self.yard.pk)

        self.assertTrue(result.detail.success, result.detail.message)
        self.assertNotIn("stopped", result.detail.message or "")
        self.assertEqual(self.participant(kit).hops_used, 1)

    def test_the_position_listing_marks_held_places(self) -> None:
        self.creature("Bandit", at=self.yard)
        kit = self.fighter("Kit", at=self.gate)

        said = self.telnet(kit, "position")

        yard_line = next(line for line in said.splitlines() if line.strip().startswith("Yard"))
        lane_line = next(line for line in said.splitlines() if line.strip().startswith("Lane"))
        self.assertTrue(yard_line.endswith(LISTED_HELD.format(name="Bandit")), yard_line)
        self.assertNotIn("held by", lane_line)

    def test_landing_in_held_ground_stops_her(self) -> None:
        bandit = self.creature("Bandit", at=self.yard)
        kit = self.fighter("Kit", at=self.gate, flies=True)
        movement = CapabilityType.objects.get(name=FoundationalCapability.MOVEMENT)
        self.raise_capability(kit, movement, ONE_MORE_HOP)  # four hops: up, across, down, one spare
        self.telnet(kit, "position/fly")
        above_yard = self.room.positions.get(kind=PositionKind.AERIAL, elevation_anchor=self.yard)
        self.web(kit, "move_to_position", position_id=above_yard.pk)

        result = self.web(kit, "land")

        self.assertTrue(result.detail.success, result.detail.message)
        self.assertIn(STOPPED_BY.format(name=bandit.name), result.detail.message)
        self.assertEqual(position_of(kit), self.yard)
        self.assertEqual(hops_left(self.participant(kit)), 0)

    def test_landing_on_open_ground_keeps_her_spare_hop(self) -> None:
        kit = self.fighter("Kit", at=self.gate, flies=True)
        movement = CapabilityType.objects.get(name=FoundationalCapability.MOVEMENT)
        self.raise_capability(kit, movement, ONE_MORE_HOP)
        self.telnet(kit, "position/fly")

        result = self.web(kit, "land")

        self.assertTrue(result.detail.success, result.detail.message)
        self.assertNotIn("stopped", result.detail.message)
        self.assertEqual(hops_left(self.participant(kit)), 2)

    def test_a_climb_into_held_ground_is_marked_held(self) -> None:
        ledge = PositionFactory(room=self.room, name="Ledge")
        hedge = ChallengeInstanceFactory(
            template=ChallengeTemplateFactory(name="Thorn Hedge"), location=self.room
        )
        connect_positions(self.gate, ledge, is_passable=False, gating_challenge=hedge)
        self.creature("Bandit", at=ledge)
        kit = self.fighter("Kit", at=self.gate, climbs=True)

        moves = {action.display_name: action for action in get_player_actions(kit)}

        climb = next(action for name, action in moves.items() if name.startswith("Climb over"))
        self.assertEqual(climb.description, HELD_BY.format(name="Bandit"))
        self.assertEqual(moves["Move to Lane"].description, "3 hops left this round.")

    def test_move_list_marks_held_places(self) -> None:
        self.creature("Bandit", at=self.yard)
        kit = self.fighter("Kit", at=self.gate)

        moves = {action.display_name: action for action in get_player_actions(kit)}

        self.assertEqual(moves["Move to Yard"].description, HELD_BY.format(name="Bandit"))
        self.assertNotEqual(moves["Move to Lane"].description, HELD_BY.format(name="Bandit"))


class AnNpcStopsInHeldGround(_TheCauseway):
    """A wolf at the Tower goes for Wren at the Lane; Hobb stands in the Yard between."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_damage_levels()

    def setUp(self) -> None:
        super().setUp()
        self.hobb = self.fighter("Hobb", at=self.yard)
        self.wren = self.fighter("Wren", at=self.lane)

    def wolf_going_for_wren(self, traversal: str) -> CombatOpponent:
        wolf = self.creature("Grey Wolf", at=self.tower, hops=3, traversal=traversal)
        bite = CombatOpponentAction.objects.create(
            opponent=wolf, round_number=1, threat_entry=wolf.threat_pool.entries.get()
        )
        bite.targets.set([self.participant(self.wren)])
        return wolf

    def test_npc_walker_stops_at_a_pc_holding_the_way(self) -> None:
        wolf = self.wolf_going_for_wren(CreatureTraversal.WALKS)

        self.resolve()

        self.assertEqual(position_of(wolf.objectdb), self.yard)

    def test_npc_leaper_passes_held_ground(self) -> None:
        wolf = self.wolf_going_for_wren(CreatureTraversal.LEAPS)

        self.resolve()

        self.assertEqual(position_of(wolf.objectdb), self.gate)

    def test_a_planning_pass_reads_held_ground_once_for_every_opponent(self) -> None:
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        for index in range(3):
            self.creature(f"Grey Wolf {index}", at=self.tower, hops=3)

        with CaptureQueriesContext(connection) as queries:
            select_npc_actions(self.encounter)

        # The one read of where each side's opponents stand (it selects their allegiance
        # beside their places), shared by all three wolves' plans.
        reads = [
            q["sql"]
            for q in queries.captured_queries
            if "objectposition" in q["sql"].lower()
            and "combatopponent" in q["sql"].lower()
            and '"allegiance"' in q["sql"].lower()
        ]
        self.assertEqual(len(reads), 1, reads)

    def test_an_unconscious_pc_holds_nothing(self) -> None:
        with override_settings(SEED_SAMPLE_CONTENT=True):
            unconscious = ensure_unconscious_condition()
        apply_condition(self.hobb, unconscious)
        self.assertFalse(can_act(self.hobb.sheet_data))
        wolf = self.wolf_going_for_wren(CreatureTraversal.WALKS)

        self.resolve()

        self.assertEqual(position_of(wolf.objectdb), self.gate)

    def test_a_phased_pc_holds_nothing(self) -> None:
        """Planning and resolution read the same holders: an intangible PC blocks nobody."""
        phased = ConditionTemplateFactory(
            name="Phased", category=ConditionCategoryFactory(grants_intangibility=True)
        )
        apply_condition(self.hobb, phased)
        wolf = self.wolf_going_for_wren(CreatureTraversal.WALKS)

        self.resolve()

        self.assertEqual(position_of(wolf.objectdb), self.gate)


class AnAllyHoldsTheWay(_TheCauseway):
    """No player stands between: a Bandit fighting on the players' side holds the Yard."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_damage_levels()

    def test_an_ally_opponent_stops_an_enemy_walker(self) -> None:
        wren = self.fighter("Wren", at=self.lane)
        bandit = self.on_our_side(self.creature("Bandit", at=self.yard))
        wolf = self.creature("Grey Wolf", at=self.tower, hops=3)
        bite = CombatOpponentAction.objects.create(
            opponent=wolf, round_number=1, threat_entry=wolf.threat_pool.entries.get()
        )
        bite.targets.set([self.participant(wren)])

        self.resolve()

        # The bandit may step up to meet it first; wherever it stands, the wolf stops there
        # and never reaches the Gate beside Wren.
        self.assertEqual(position_of(wolf.objectdb), position_of(bandit.objectdb))
        self.assertNotEqual(position_of(wolf.objectdb), self.gate)


class ABrokenBanditBacksAwayPastHeldGround(_TheCauseway):
    def test_a_broken_walker_heads_for_the_farthest_place_it_can_reach(self) -> None:
        spire = PositionFactory(room=self.room, name="Spire")
        peak = PositionFactory(room=self.room, name="Peak")
        summit = PositionFactory(room=self.room, name="Summit")
        connect_positions(self.tower, spire)
        connect_positions(spire, peak)
        connect_positions(peak, summit)
        self.fighter("Hobb", at=self.hall)
        bandit = self.creature("Bandit", at=self.yard)
        bandit.morale = 20  # at or below BREAK_MORALE_THRESHOLD (25)
        bandit.save(update_fields=["morale"])

        self.resolve()

        # From the Hall the Summit is four away and the Lane three; Hobb holds the way to
        # the Summit, so the bandit backs off toward the Lane rather than being cornered.
        plan = CombatOpponentMove.objects.get(opponent=bandit, round_number=1)
        self.assertEqual(plan.kind, OpponentMoveKind.RETREAT)
        self.assertEqual(plan.goal_position, self.lane)


class AnAcrobatGetsPast(_TheCauseway):
    """Kit, tumbling by a Tumbler's Poise condition, rolls to get past the Bandit in the Yard.

    The pass challenge is "Slip Past", designated on MovementConfig, with one approach by
    acrobatics. Its partial outcome carries a 5-point stumble (DEAL_DAMAGE on the roller).
    Kit has three hops; the pass costs one, and being stopped spends them all.
    """

    def setUp(self) -> None:
        super().setUp()
        self.acrobatics = CapabilityTypeFactory(name="acrobatics", innate_level_tenths=0)
        self.slip_past = ChallengeTemplateFactory(name="Slip Past")
        ChallengeApproachFactory(
            challenge_template=self.slip_past,
            application=ApplicationFactory(name="Tumble", capability=self.acrobatics),
            display_name="Tumble past",
        )
        self.clean = CheckOutcomeFactory(name="Slip-Clean", success_level=1)
        self.partly = CheckOutcomeFactory(name="Slip-Partial", success_level=0)
        self.stopped = CheckOutcomeFactory(name="Slip-Stopped", success_level=-1)
        stumble = ConsequenceFactory(outcome_tier=self.partly, label="Stumble past")
        ConsequenceEffectFactory(
            consequence=stumble,
            effect_type=EffectType.DEAL_DAMAGE,
            damage_amount=STUMBLE,
            damage_type=DamageTypeFactory(name="blunt"),
            target="self",
        )
        ChallengeTemplateConsequenceFactory(challenge_template=self.slip_past, consequence=stumble)
        self.poise = ConditionTemplateFactory(name="Tumbler's Poise")
        ConditionCapabilityEffectFactory(
            condition=self.poise, capability=self.acrobatics, level_tenths=10
        )
        self.bandit = self.creature("Bandit", at=self.yard)

    def designate(self) -> None:
        MovementConfig.objects.create(pk=1, held_ground_challenge=self.slip_past)

    def acrobat(self, name: str = "Kit"):
        character = self.fighter(name, at=self.gate)
        apply_condition(character, self.poise)
        return character

    def roll(self, outcome):
        def forced(_character, check_type, *_args: object, **_kwargs: object) -> CheckResult:
            return CheckResult(
                check_type=check_type,
                outcome=outcome,
                chart=None,
                roller_rank=None,
                target_rank=None,
                rank_difference=0,
                trait_points=0,
                aspect_bonus=0,
                total_points=0,
            )

        return patch(CHALLENGE_PERFORM_CHECK, side_effect=forced)

    def health(self, character) -> int:
        return CharacterVitals.objects.get(character_sheet=character.sheet_data).health

    def test_acrobat_passes_held_ground_cleanly(self) -> None:
        self.designate()
        kit = self.acrobat()

        with self.roll(self.clean):
            result = self.web(kit, "pass_held_ground", position_id=self.yard.pk)

        self.assertTrue(result.detail.success, result.detail.message)
        self.assertEqual(result.detail.message, GOT_PAST.format(name="Bandit"))
        self.assertEqual(position_of(kit), self.yard)
        self.assertEqual(self.participant(kit).hops_used, 1)
        self.assertEqual(self.health(kit), FULL_HEALTH)
        # One-shot: the minted pass challenge is spent.
        minted = ChallengeInstance.objects.get(template=self.slip_past)
        self.assertEqual(minted.target_object, self.bandit.objectdb)
        self.assertFalse(minted.is_active)

        onward = self.web(kit, "move_to_position", position_id=self.hall.pk)

        self.assertTrue(onward.detail.success, onward.detail.message)
        self.assertEqual(position_of(kit), self.hall)

    def test_the_room_sees_her_get_past(self) -> None:
        self.designate()
        kit = self.acrobat()
        wren = self.fighter("Wren", at=self.lane)
        self.watch(wren)

        with self.roll(self.clean):
            self.web(kit, "pass_held_ground", position_id=self.yard.pk)

        self.assertTold(wren, ROOM_GOT_PAST.format(name="Kit", holder="Bandit", place="Yard"))

    def test_the_room_line_names_her_persona_not_her_character_key(self) -> None:
        from world.scenes.constants import PersonaType
        from world.scenes.models import Persona

        self.designate()
        kit = self.acrobat()
        persona = Persona.objects.get(
            character_sheet=kit.sheet_data, persona_type=PersonaType.PRIMARY
        )
        persona.name = "The Grey Masque"
        persona.save(update_fields=["name"])
        wren = self.fighter("Wren", at=self.lane)
        self.watch(wren)

        with self.roll(self.clean):
            self.web(kit, "pass_held_ground", position_id=self.yard.pk)

        line = ROOM_GOT_PAST.format(name="The Grey Masque", holder="Bandit", place="Yard")
        self.assertTold(wren, line)
        self.assertNotTold(wren, "Kit gets past")

    def test_the_room_sees_her_get_past_partly_or_stopped(self) -> None:
        self.designate()
        kit = self.acrobat()
        wren = self.fighter("Wren", at=self.lane)
        pell = self.acrobat("Pell")
        self.watch(wren)

        with self.roll(self.partly):
            self.web(kit, "pass_held_ground", position_id=self.yard.pk)
        with self.roll(self.stopped):
            self.web(pell, "pass_held_ground", position_id=self.yard.pk)

        self.assertTold(
            wren, ROOM_GOT_PAST_PARTLY.format(name="Kit", holder="Bandit", place="Yard")
        )
        self.assertTold(wren, ROOM_STOPPED.format(name="Pell", holder="Bandit", place="Yard"))

    def test_acrobat_passes_held_ground_partially(self) -> None:
        self.designate()
        kit = self.acrobat()

        with self.roll(self.partly):
            result = self.web(kit, "pass_held_ground", position_id=self.yard.pk)

        self.assertTrue(result.detail.success, result.detail.message)
        self.assertEqual(result.detail.message, GOT_PAST_PARTLY.format(name="Bandit"))
        self.assertEqual(position_of(kit), self.yard)
        self.assertEqual(self.participant(kit).hops_used, 1)
        self.assertEqual(self.health(kit), FULL_HEALTH - STUMBLE_LANDS)

    def test_acrobat_is_stopped(self) -> None:
        self.designate()
        kit = self.acrobat()

        with self.roll(self.stopped):
            result = self.web(kit, "pass_held_ground", position_id=self.yard.pk)

        self.assertTrue(result.detail.success, result.detail.message)
        self.assertEqual(result.detail.message, STOPS_YOU.format(name="Bandit"))
        self.assertEqual(position_of(kit), self.yard)
        self.assertEqual(self.participant(kit).hops_used, 3)
        self.assertEqual(hops_left(self.participant(kit)), 0)

    def test_no_pass_offered_without_config(self) -> None:
        kit = self.acrobat()

        moves = [action.display_name for action in get_player_actions(kit)]
        result = self.web(kit, "pass_held_ground", position_id=self.yard.pk)

        self.assertFalse([name for name in moves if name.startswith("Get past")], moves)
        self.assertFalse(result.detail.success)
        self.assertEqual(result.detail.message, NO_WAY_PAST)
        self.assertEqual(position_of(kit), self.gate)
        self.assertEqual(self.participant(kit).hops_used, 0)

    def test_pass_is_offered_by_capability(self) -> None:
        self.designate()
        kit = self.acrobat()
        wren = self.fighter("Wren", at=self.gate)

        kit_moves = {action.display_name: action for action in get_player_actions(kit)}
        wren_moves = [action.display_name for action in get_player_actions(wren)]

        entry = kit_moves[GET_PAST_ENTRY.format(name="Bandit", place="Yard")]
        self.assertEqual(entry.ref.registry_key, "pass_held_ground")
        self.assertEqual(entry.ref.position_id, self.yard.pk)
        self.assertTrue(entry.prerequisite_met)
        self.assertFalse([name for name in wren_moves if name.startswith("Get past")], wren_moves)

    def test_a_species_acrobat_is_offered_the_pass(self) -> None:
        """Acrobatics raised by a sheet modifier alone (a species gift) offers and rolls it."""
        self.designate()
        kit = self.fighter("Kit", at=self.gate)
        self.raise_capability(kit, self.acrobatics, CAPABILITY_RAISE)

        moves = {action.display_name: action for action in get_player_actions(kit)}
        with self.roll(self.clean) as forced:
            result = self.web(kit, "pass_held_ground", position_id=self.yard.pk)

        self.assertIn(GET_PAST_ENTRY.format(name="Bandit", place="Yard"), moves)
        self.assertTrue(result.detail.success, result.detail.message)
        self.assertEqual(result.detail.message, GOT_PAST.format(name="Bandit"))
        self.assertEqual(position_of(kit), self.yard)
        # The capability is what lets her attempt the pass; it adds nothing to the roll itself.
        self.assertEqual(forced.call_args.kwargs["extra_modifiers"], 0)

    def test_an_expired_acrobatics_modifier_counts_nowhere(self) -> None:
        """A lapsed modifier offers no pass and leaves her effective acrobatics at zero."""
        self.designate()
        kit = self.fighter("Kit", at=self.gate)
        self.raise_capability(kit, self.acrobatics, CAPABILITY_RAISE)
        lapsed = CharacterModifier.objects.get(
            character=kit.sheet_data, target__target_capability=self.acrobatics
        )
        lapsed.expires_at = timezone.now() - timedelta(minutes=1)
        lapsed.save(update_fields=["expires_at"])

        moves = [action.display_name for action in get_player_actions(kit)]
        result = self.web(kit, "pass_held_ground", position_id=self.yard.pk)

        self.assertFalse([name for name in moves if name.startswith("Get past")], moves)
        self.assertFalse(result.detail.success)
        self.assertEqual(result.detail.message, NO_WAY_OF_HERS)
        self.assertEqual(get_effective_capability_value(kit.sheet_data, self.acrobatics), 0)

    def test_modifiers_on_one_capability_sum_into_one_source(self) -> None:
        """Two raises (+2, +1) are one source of 3; a raise and a larger cut give none."""
        kit = self.fighter("Kit", at=self.gate)
        self.raise_capability(kit, self.acrobatics, 2)
        self.raise_capability(kit, self.acrobatics, 1)
        wren = self.fighter("Wren", at=self.gate)
        self.raise_capability(wren, self.acrobatics, 2)
        self.raise_capability(wren, self.acrobatics, -5)

        kit_sources = [
            source
            for source in get_capability_sources_for_character(kit)
            if source.capability_id == self.acrobatics.pk
        ]
        wren_sources = [
            source
            for source in get_capability_sources_for_character(wren)
            if source.capability_id == self.acrobatics.pk
        ]

        self.assertEqual([source.value for source in kit_sources], [3])
        self.assertEqual(wren_sources, [])

    def test_pass_by_telnet(self) -> None:
        self.designate()
        kit = self.acrobat()

        with self.roll(self.clean):
            said = self.telnet(kit, "position/pass Yard")

        self.assertIn(GOT_PAST.format(name="Bandit"), said)
        self.assertEqual(position_of(kit), self.yard)
        self.assertEqual(self.participant(kit).hops_used, 1)

    def minted(self):
        return ChallengeInstance.objects.filter(template=self.slip_past)

    def test_a_roll_that_never_reaches_a_check_stops_her(self) -> None:
        """An approach whose action template stops at a gate resolves with no check."""
        self.designate()
        kit = self.acrobat()

        def gate_only(*args: object, **kwargs: object):
            return replace(resolve_challenge(*args, **kwargs), check_result=None)

        with (
            self.roll(self.clean),
            patch("world.combat.services.held_ground_pass.resolve_challenge", gate_only),
        ):
            result = self.web(kit, "pass_held_ground", position_id=self.yard.pk)

        self.assertTrue(result.detail.success, result.detail.message)
        self.assertEqual(result.detail.message, STOPS_YOU.format(name="Bandit"))
        self.assertEqual(position_of(kit), self.yard)
        self.assertEqual(self.participant(kit).hops_used, 3)
        self.assertFalse(self.minted().get().is_active)

    def test_she_rolls_the_approach_she_names(self) -> None:
        self.designate()
        vaulting = CapabilityTypeFactory(name="vaulting", innate_level_tenths=0)
        vault = ChallengeApproachFactory(
            challenge_template=self.slip_past,
            application=ApplicationFactory(name="Vault", capability=vaulting),
            display_name="Vault past",
        )
        springy = ConditionTemplateFactory(name="Springy Step")
        ConditionCapabilityEffectFactory(condition=springy, capability=vaulting, level_tenths=5)
        kit = self.acrobat()
        apply_condition(kit, springy)

        with self.roll(self.clean):
            result = self.web(
                kit, "pass_held_ground", position_id=self.yard.pk, approach_id=vault.pk
            )

        self.assertTrue(result.detail.success, result.detail.message)
        record = CharacterChallengeRecord.objects.get(character=kit.sheet_data)
        self.assertEqual(record.approach, vault)

    def test_an_approach_she_has_no_capability_for_is_refused(self) -> None:
        self.designate()
        soar = ChallengeApproachFactory(
            challenge_template=self.slip_past,
            application=ApplicationFactory(name="Soar", capability=self.flight),
            display_name="Soar past",
        )
        kit = self.acrobat()

        result = self.web(kit, "pass_held_ground", position_id=self.yard.pk, approach_id=soar.pk)

        self.assertFalse(result.detail.success)
        self.assertEqual(result.detail.message, NOT_THAT_WAY)
        self.assertEqual(position_of(kit), self.gate)
        self.assertEqual(self.participant(kit).hops_used, 0)
        self.assertFalse(self.minted().exists())

    def test_a_pass_over_a_wall_costs_the_crossing(self) -> None:
        self.designate()
        ledge = PositionFactory(room=self.room, name="Ledge")
        hedge = ChallengeInstanceFactory(
            template=ChallengeTemplateFactory(name="Thorn Hedge"), location=self.room
        )
        connect_positions(self.gate, ledge, is_passable=False, gating_challenge=hedge)
        self.creature("Brigand", at=ledge)
        kit = self.fighter("Kit", at=self.gate, climbs=True)
        apply_condition(kit, self.poise)

        with self.roll(self.clean):
            result = self.web(kit, "pass_held_ground", position_id=ledge.pk)

        self.assertTrue(result.detail.success, result.detail.message)
        self.assertEqual(result.detail.message, GOT_PAST.format(name="Brigand"))
        self.assertEqual(position_of(kit), ledge)
        self.assertEqual(self.participant(kit).hops_used, 2)

    def test_a_step_a_walk_could_not_take_rolls_nothing(self) -> None:
        self.designate()
        self.creature("Brigand", at=self.hall)  # the Hall is two steps from the Gate
        kit = self.acrobat()

        result = self.web(kit, "pass_held_ground", position_id=self.hall.pk)

        self.assertFalse(result.detail.success)
        self.assertEqual(result.detail.message, NO_PATH)
        self.assertEqual(position_of(kit), self.gate)
        self.assertFalse(self.minted().exists())

    def test_each_refusal_names_its_cause(self) -> None:
        self.designate()
        kit = self.acrobat()
        wren = self.fighter("Wren", at=self.gate)
        bystander = self.make_player("Pell", room=self.room)
        place_in_position(bystander, self.gate)

        not_held = self.web(kit, "pass_held_ground", position_id=self.lane.pk)
        no_way = self.web(wren, "pass_held_ground", position_id=self.yard.pk)
        no_fight = self.web(bystander, "pass_held_ground", position_id=self.yard.pk)

        self.assertEqual(not_held.detail.message, NOT_HELD)
        self.assertEqual(no_way.detail.message, NO_WAY_OF_HERS)
        self.assertEqual(no_fight.detail.message, NOT_IN_FIGHT)
        self.assertFalse(self.minted().exists())
