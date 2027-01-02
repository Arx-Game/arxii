"""NPC routing by effective allegiance (#4091, Decisions 1-5)."""

from unittest.mock import MagicMock, patch

from django.test import TestCase, tag

from world.checks.factories import CheckTypeFactory
from world.checks.test_helpers import make_check_result
from world.combat.constants import (
    ENTITY_TYPE_PC,
    ActionCategory,
    CombatAllegiance,
    WaitingStrikeReason,
)
from world.combat.factories import (
    CombatEncounterFactory,
    CombatOpponentFactory,
    PendingOpponentAttackFactory,
    ThreatPoolEntryFactory,
    ThreatPoolFactory,
)
from world.combat.models import CombatOpponentAction, CombatRoundAction
from world.combat.services import (
    CombatTechniqueResolver,
    _resolve_npc_action,
    combatants_hostile_to,
    resolve_round,
    select_npc_actions,
)
from world.combat.services.rounds.waiting_strikes import StrikeResult
from world.combat.test_helpers import FightSetup, make_fight
from world.combat.types import ActionOutcome
from world.conditions.constants import Allegiance
from world.conditions.factories import (
    ConditionInstanceFactory,
    ConditionTemplateFactory,
)
from world.conditions.services import has_condition
from world.fatigue.constants import EffortLevel
from world.magic.factories import (
    EffectTypeFactory,
    GiftFactory,
    TechniqueDamageProfileFactory,
    TechniqueFactory,
)
from world.magic.types.power_ledger import PowerLedger
from world.scenes.constants import RoundStatus
from world.vitals.models import CharacterVitals


class RoutingTests(FightSetup, TestCase):
    fight_options = {"opponents": 2}

    @classmethod
    def setUpTestData(cls):
        check = CheckTypeFactory(name="Routing break")
        cls.charm = ConditionTemplateFactory(
            name="Routing charm",
            sets_allegiance=Allegiance.ALLY_OF_CASTER,
            allegiance_break_check_type=check,
        )
        cls.turn = ConditionTemplateFactory(
            name="Routing turn",
            sets_allegiance=Allegiance.TURNED,
            allegiance_break_check_type=check,
        )

    def setUp(self):
        super().setUp()
        self.enc, self.pc = self.encounter, self.participant
        self.a, self.b = self.fight.opponents
        for opp in (self.a, self.b):
            ThreatPoolEntryFactory(pool=opp.threat_pool)

    def _actions_for(self, opp):
        return [x for x in select_npc_actions(self.enc) if x.opponent_id == opp.pk]

    def test_charmed_attacks_enemy_never_pc(self):
        ConditionInstanceFactory(
            target=self.a.objectdb,
            condition=self.charm,
            source_character=self.pc.character_sheet.character,
        )
        actions = self._actions_for(self.a)
        self.assertTrue(actions)
        for action in actions:
            self.assertEqual(list(action.targets.all()), [])
            self.assertEqual(list(action.opponent_targets.all()), [self.b])

    def test_charm_without_source_still_never_targets_pc(self):  # Review Focus 2
        ConditionInstanceFactory(target=self.a.objectdb, condition=self.charm)
        for action in self._actions_for(self.a):
            self.assertEqual(list(action.targets.all()), [])

    def test_turned_attacks_its_own_side(self):
        ConditionInstanceFactory(target=self.a.objectdb, condition=self.turn)
        actions = self._actions_for(self.a)
        self.assertTrue(actions)
        for action in actions:
            self.assertEqual(list(action.targets.all()), [])
            self.assertEqual(list(action.opponent_targets.all()), [self.b])

    def test_enemy_ignores_turned_npc(self):
        ConditionInstanceFactory(target=self.a.objectdb, condition=self.turn)
        for action in self._actions_for(self.b):
            self.assertEqual(list(action.opponent_targets.all()), [])
            self.assertIn(self.pc, list(action.targets.all()))

    def test_ally_summon_targets_turned_and_enemy(self):
        ally = CombatOpponentFactory(encounter=self.enc, allegiance=CombatAllegiance.ALLY)
        ConditionInstanceFactory(target=self.a.objectdb, condition=self.turn)
        hostile = combatants_hostile_to(ally)["opponents"]
        self.assertCountEqual(hostile, [self.a, self.b])

    def _hostile_queries_for(self, attacker_count: int) -> int:
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        from world.combat.models import CombatOpponent
        from world.npc_services.allegiance import effective_allegiances

        attackers = []
        for _ in range(attacker_count):
            attacker = CombatOpponentFactory(encounter=self.enc)
            ConditionInstanceFactory(target=attacker.objectdb, condition=self.charm)
            attackers.append(attacker)
        all_active = list(CombatOpponent.objects.filter(encounter=self.enc))
        allegiances = effective_allegiances(all_active)
        with CaptureQueriesContext(connection) as ctx:
            for attacker in attackers:
                hostile = combatants_hostile_to(
                    attacker, allegiances=allegiances, opponents=all_active
                )["opponents"]
                self.assertIn(self.b, hostile)
        return len(ctx.captured_queries)

    def test_hostile_pool_queries_stay_flat_as_charmed_attackers_grow(self):
        """#4091 final review: a passed-in opponent list is reused, never
        re-queried once per charmed or turned attacker."""
        self.assertEqual(self._hostile_queries_for(1), 0)
        self.assertEqual(self._hostile_queries_for(4), 0)

    def test_opponent_pk_never_reads_participant_threat(self):
        # Threat-map pk collision: opponent targets must ignore participant threat maps.
        ConditionInstanceFactory(target=self.a.objectdb, condition=self.charm)
        actions = self._actions_for(self.a)
        self.assertTrue(all(a.opponent_targets.exists() for a in actions))


class SideChangedAfterTheBlowWasAimedTests(FightSetup, TestCase):
    """An enemy won over after it aimed a blow at a player does not land that blow (ADR-4091).

    ADR-4091, in-fight routing: a charmed or a turned opponent never targets a player
    character, and a calmed one skips its round.
    """

    fight_options = {"pc_health": 1000, "pc_max_health": 1000}

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        check = CheckTypeFactory(name="Side changed break")
        cls.holds = {
            kind: ConditionTemplateFactory(
                name=f"Side changed {kind}",
                sets_allegiance=kind,
                allegiance_break_check_type=check,
            )
            for kind in (Allegiance.ALLY_OF_CASTER, Allegiance.TURNED, Allegiance.NEUTRAL)
        }

    def setUp(self):
        super().setUp()
        broadcast = patch("world.scenes.interaction_services._broadcast_to_location")
        broadcast.start()
        self.addCleanup(broadcast.stop)

    def _health(self, fight) -> int:
        return CharacterVitals.objects.get(character_sheet=fight.sheet).health

    @tag("regression")
    def test_wind_up_begun_before_the_hold_never_lands_on_the_player(self):
        """Regression for #6231. An enemy began a wind-up at one player in round 1 and
        was charmed, turned or calmed before it came due in round 2. The blow still landed
        on that player."""
        for kind, hold in self.holds.items():
            with self.subTest(kind=kind):
                fight = self.new_fight(round_number=2)
                PendingOpponentAttackFactory(
                    encounter=fight.encounter,
                    opponent=fight.opponent,
                    threat_entry=ThreatPoolEntryFactory(windup_rounds=1),
                    target=fight.participant,
                    declared_round=1,
                    resolves_round=2,
                )
                ConditionInstanceFactory(target=fight.opponent.objectdb, condition=hold)

                resolve_round(fight.encounter)

                self.assertEqual(self._health(fight), 1000)

    @tag("regression")
    def test_blow_aimed_before_the_hold_never_lands_on_the_player(self):
        """Regression for #6231. An enemy aimed its blow at a player when the round
        began and was charmed, turned or calmed before its own turn in that round. It
        struck the player all the same."""
        for kind, hold in self.holds.items():
            with self.subTest(kind=kind):
                fight = self.new_fight()
                ThreatPoolEntryFactory(pool=fight.opponent.threat_pool)
                rows = select_npc_actions(fight.encounter)
                self.assertEqual([list(row.targets.all()) for row in rows], [[fight.participant]])
                ConditionInstanceFactory(target=fight.opponent.objectdb, condition=hold)

                resolve_round(fight.encounter)

                self.assertEqual(self._health(fight), 1000)
                # The clash detection reads the stored rows at the round's end.
                self.assertFalse(
                    CombatOpponentAction.objects.filter(opponent=fight.opponent).exists()
                )

    def test_a_waiting_strike_that_wins_it_over_stops_the_blow(self):
        """The hold lands inside the enemy's own turn, as it begins its attack."""
        for kind, hold in self.holds.items():
            with self.subTest(kind=kind):
                fight = self.new_fight()
                ThreatPoolEntryFactory(pool=fight.opponent.threat_pool)
                select_npc_actions(fight.encounter)

                def win_over(_encounter, mover, *, reason, _hold=hold, **_kwargs):
                    if reason != WaitingStrikeReason.ATTACKING:
                        return StrikeResult()
                    ConditionInstanceFactory(target=mover.objectdb, condition=_hold)
                    fired = ActionOutcome(entity_type=ENTITY_TYPE_PC, entity_label="waiter")
                    return StrikeResult(outcomes=[fired])

                with patch(
                    "world.combat.services.rounds.action_resolution.fire_waiting_strikes",
                    side_effect=win_over,
                ):
                    resolve_round(fight.encounter)

                self.assertEqual(self._health(fight), 1000)


class ConditionsAppliedOnOpponentTargetTests(FightSetup, TestCase):
    """A charmed NPC's damaging hit applies the threat entry's conditions (#4091).

    Runs on SQLite: ``bulk_apply_conditions`` reads a condition's first stage from the
    template's cached stage list, with no Postgres-only query.
    """

    fight_options = {"opponents": 2, "opponent_fields": {"soak_value": 0}}

    @classmethod
    def setUpTestData(cls):
        check = CheckTypeFactory(name="Routing break conditions")
        cls.charm = ConditionTemplateFactory(
            name="Routing charm conditions",
            sets_allegiance=Allegiance.ALLY_OF_CASTER,
            allegiance_break_check_type=check,
        )
        cls.scorch = ConditionTemplateFactory(name="Routing scorch")

    def setUp(self):
        super().setUp()
        self.enc, self.pc = self.encounter, self.participant
        self.a, self.b = self.fight.opponents
        self.entry = ThreatPoolEntryFactory(pool=self.a.threat_pool)
        self.entry.conditions_applied.add(self.scorch)
        ThreatPoolEntryFactory(pool=self.b.threat_pool)

    def test_charmed_hit_applies_condition_to_opponent_target(self):
        ConditionInstanceFactory(
            target=self.a.objectdb,
            condition=self.charm,
            source_character=self.pc.character_sheet.character,
        )
        actions = select_npc_actions(self.enc)
        action = next(x for x in actions if x.opponent_id == self.a.pk)

        _resolve_npc_action(self.a, action, None, None)

        self.assertTrue(has_condition(self.b.objectdb, self.scorch))


class AreaSparesCharmedOpponentTests(TestCase):
    """A PC's AREA technique skips an effectively-charmed opponent (Decision 4, #4091)."""

    def test_area_technique_skips_charmed_opponent(self) -> None:
        from actions.constants import ActionTargetType

        technique = TechniqueFactory(
            gift=GiftFactory(),
            effect_type=EffectTypeFactory(name="RoutingAoEAttack", base_power=20),
            target_type=ActionTargetType.AREA,
            damage_profile=False,
        )
        TechniqueDamageProfileFactory(technique=technique)

        pool = ThreatPoolFactory()
        ThreatPoolEntryFactory(pool=pool)
        fight = make_fight(opponents=2, opponent_fields={"soak_value": 0, "threat_pool": pool})
        participant = fight.participant
        charmed, enemy = fight.opponents

        check = CheckTypeFactory(name="Routing break aoe")
        charm = ConditionTemplateFactory(
            name="Routing charm aoe",
            sets_allegiance=Allegiance.ALLY_OF_CASTER,
            allegiance_break_check_type=check,
        )
        ConditionInstanceFactory(target=charmed.objectdb, condition=charm)

        action = CombatRoundAction.objects.create(
            participant=participant,
            round_number=1,
            focused_category=ActionCategory.PHYSICAL,
            focused_action=technique,
            focused_opponent_target=enemy,
            effort_level=EffortLevel.MEDIUM,
        )

        resolver = CombatTechniqueResolver(
            participant=participant,
            action=action,
            pull_flat_bonus=0,
            fatigue_category=ActionCategory.PHYSICAL,
            offense_check_type=CheckTypeFactory(),
            offense_check_fn=None,
        )

        with patch("world.combat.services.perform_check") as mock_check:
            mock_check.return_value = make_check_result(1)
            resolver(power=20, ledger=PowerLedger(entries=(), total=20))

        charmed.refresh_from_db()
        enemy.refresh_from_db()
        self.assertEqual(charmed.health, 50, "AREA must spare the charmed opponent")
        self.assertLess(enemy.health, 50, "AREA must still hit the hostile opponent")


class GMAppliedConditionRoutingTests(FightSetup, TestCase):
    """A GM-applied allegiance condition routes exactly like a cast one (User Story 6, #4091)."""

    fight_options = {"opponents": 2}

    @classmethod
    def setUpTestData(cls):
        check = CheckTypeFactory(name="Routing break gm")
        cls.turn = ConditionTemplateFactory(
            name="Routing turn gm",
            sets_allegiance=Allegiance.TURNED,
            allegiance_break_check_type=check,
        )

    def setUp(self):
        from evennia_extensions.factories import AccountFactory, CharacterFactory

        super().setUp()
        self.enc, self.pc = self.encounter, self.participant
        self.a, self.b = self.fight.opponents
        for opp in (self.a, self.b):
            ThreatPoolEntryFactory(pool=opp.threat_pool)

        self.gm_account = AccountFactory(username="routing_gm_action", is_staff=True)
        self.gm_actor = CharacterFactory(db_key="RoutingGMAction")
        self.gm_actor.db_account = self.gm_account
        self.gm_actor.save()

    def test_gm_applied_turn_routes_like_a_cast_condition(self):
        from actions.definitions.gm_adjudication import GMApplyConditionAction

        result = GMApplyConditionAction().run(
            actor=self.gm_actor,
            target=self.a.objectdb,
            condition_ref=self.turn.name,
        )
        self.assertTrue(result.success, result.message)

        actions = [x for x in select_npc_actions(self.enc) if x.opponent_id == self.a.pk]
        self.assertTrue(actions)
        for action in actions:
            self.assertEqual(list(action.targets.all()), [])
            self.assertEqual(list(action.opponent_targets.all()), [self.b])


class CmdGMConditionRoutingTelnetTests(TestCase):
    """``gm condition`` dispatches GMApplyConditionAction, routing exactly like a cast one."""

    @classmethod
    def setUpTestData(cls):
        check = CheckTypeFactory(name="Routing break telnet")
        cls.turn = ConditionTemplateFactory(
            name="Routing turn telnet",
            sets_allegiance=Allegiance.TURNED,
            allegiance_break_check_type=check,
        )

    def setUp(self):
        from evennia_extensions.factories import AccountFactory, CharacterFactory
        from world.scenes.factories import PersonaFactory

        self.enc = CombatEncounterFactory(status=RoundStatus.DECLARING)
        room = self.enc.room

        self.gm_account = AccountFactory(username="routing_gm_telnet", is_staff=True)
        self.gm_actor = CharacterFactory(db_key="RoutingGMTelnet", location=room)
        self.gm_actor.db_account = self.gm_account
        self.gm_actor.save()
        self.gm_actor.msg = MagicMock()

        persona = PersonaFactory(
            character_sheet__character__location=room,
            character_sheet__character__db_key="RoutingTelnetNPC",
        )
        self.a = CombatOpponentFactory(encounter=self.enc, persona=persona)
        self.b = CombatOpponentFactory(encounter=self.enc)
        for opp in (self.a, self.b):
            ThreatPoolEntryFactory(pool=opp.threat_pool)

    def _run_cmd(self, args: str) -> list[str]:
        from commands.gm_ops import CmdGMDashboard

        cmd = CmdGMDashboard()
        cmd.caller = self.gm_actor
        cmd.args = args
        cmd.switches = []
        cmd.raw_string = f"gm {args}".strip()
        cmd.func()
        return [str(c.args[0]) for c in self.gm_actor.msg.call_args_list if c.args]

    def test_gm_condition_turns_npc_and_it_routes_at_its_former_side(self):
        messages = self._run_cmd(f"condition {self.a.objectdb.key} condition={self.turn.name}")
        self.assertTrue(any(self.turn.name in m for m in messages))

        actions = [x for x in select_npc_actions(self.enc) if x.opponent_id == self.a.pk]
        self.assertTrue(actions)
        for action in actions:
            self.assertEqual(list(action.targets.all()), [])
            self.assertEqual(list(action.opponent_targets.all()), [self.b])
