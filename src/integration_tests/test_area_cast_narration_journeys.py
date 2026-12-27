"""Journeys for an area cast's combat narration (#4842).

Hobb is a fighter in the Yard. He sweeps the room with an AREA technique of one Fire profile
and every check in the round is forced to Success, the impact roll included, so the same hit
always deals the same damage. The Hound is a mook, the Wyrm an elite and the Drake a boss,
and a tougher opponent takes less of the same hit, so the sweep costs the three of them
different amounts. How much each lost is read back from its health.

Expected results come from the spec, not from running the code: the round's narration names
each opponent the sweep hurt with the damage it took, the focused target first. A single-target
strike keeps the one-figure line.
"""

from __future__ import annotations

from django.db import connection
from django.test import tag
from django.test.utils import CaptureQueriesContext

from actions.constants import ActionBackend, ActionTargetType
from actions.errors import ActionDispatchError
from actions.factories import ActionTemplateFactory
from actions.player_interface import dispatch_player_action
from actions.types import ActionRef
from integration_tests.harness import JourneyCase
from world.checks.factories import CheckTypeFactory, CheckTypeTraitFactory
from world.checks.test_helpers import force_every_check_outcome
from world.combat.constants import ActionCategory, OpponentTier, ParticipantStatus
from world.combat.duels import create_pvp_duel
from world.combat.factories import (
    CombatEncounterFactory,
    CombatOpponentActionFactory,
    CombatOpponentFactory,
    CombatParticipantFactory,
    ThreatPoolEntryFactory,
)
from world.combat.models import CombatOpponent, CombatRoundAction
from world.combat.services import begin_declaration_phase, resolve_round
from world.combat.services.damage_level import npc_blow_damage
from world.combat.test_helpers import seed_damage_levels
from world.companions.mount_content import MOUNTED_CONDITION_NAME
from world.conditions.factories import ConditionTemplateFactory, DamageTypeFactory
from world.conditions.services import apply_condition, has_condition
from world.fatigue.constants import EffortLevel
from world.magic.factories import (
    CharacterAnimaFactory,
    CharacterTechniqueFactory,
    EffectTypeFactory,
    GiftFactory,
    TechniqueAppliedConditionFactory,
    TechniqueDamageProfileFactory,
    TechniqueFactory,
    TechniqueStyleFactory,
)
from world.magic.models import Technique
from world.scenes.constants import InteractionMode, RoundStatus
from world.scenes.models import Interaction
from world.traits.factories import CheckSystemSetupFactory, StatTraitFactory
from world.traits.models import CheckOutcome
from world.vitals.models import CharacterVitals


class AreaCastNarration(JourneyCase):
    """Hobb in the Yard, sweeping three opponents with an area technique."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_damage_levels()

    def setUp(self) -> None:
        super().setUp()
        CheckSystemSetupFactory.create()
        self.yard = self.make_room("The Yard")
        self.hobb = self.make_player("Hobb", room=self.yard)
        self.sheet = self.hobb.sheet_data
        CharacterVitals.objects.create(
            character_sheet=self.sheet, health=100, max_health=100, base_max_health=100
        )
        CharacterAnimaFactory(character=self.sheet, current=20, maximum=30)
        self.check_type = CheckTypeFactory()
        CheckTypeTraitFactory(check_type=self.check_type, trait=StatTraitFactory(), weight=1)
        self.fire = DamageTypeFactory(name="Fire")
        self.encounter = CombatEncounterFactory(
            status=RoundStatus.DECLARING, round_number=1, room=self.yard
        )
        CombatParticipantFactory(
            encounter=self.encounter, character_sheet=self.sheet, status=ParticipantStatus.ACTIVE
        )
        self.hound = self.opponent("Hound")
        self.wyrm = self.opponent("Wyrm", tier=OpponentTier.ELITE)
        self.drake = self.opponent("Drake", tier=OpponentTier.BOSS)

    def opponent(self, name: str, *, tier: str = OpponentTier.MOOK, health: int = 200):
        return CombatOpponentFactory(
            encounter=self.encounter, name=name, health=health, max_health=200, tier=tier
        )

    def lost(self, opponent: CombatOpponent, started_with: int = 200) -> int:
        """What ``opponent`` lost, read from its health (a defeated one keeps what it had)."""
        return started_with - CombatOpponent.objects.get(pk=opponent.pk).health

    def technique(self, target_type: str, *, style=None, gift_name: str = "Ember") -> Technique:
        """A Physical technique with the given reach (and casting style, if any)."""
        technique = TechniqueFactory(
            gift=GiftFactory(name=gift_name, style=style),
            name="Sweep",
            target_type=target_type,
            anima_cost=1,
            effect_type=EffectTypeFactory(base_power=10),
            damage_profile=False,
            action_category=ActionCategory.PHYSICAL,
            action_template=ActionTemplateFactory(check_type=self.check_type),
        )
        TechniqueDamageProfileFactory(
            technique=technique,
            damage_type=None,
            minimum_success_level=1,
            uses_equipped_weapon=False,
        )
        CharacterTechniqueFactory(character=self.sheet, technique=technique)
        return technique

    def declare_and_resolve(self, technique: Technique, focused) -> None:
        """Hobb casts ``technique`` focused on ``focused`` and the round resolves."""
        ref = ActionRef(
            backend=ActionBackend.COMBAT, technique_id=technique.pk, action_slot="focused"
        )
        declared = dispatch_player_action(
            self.hobb,
            ref,
            {"effort_level": EffortLevel.MEDIUM, "focused_opponent_target_id": focused.pk},
        )
        self.assertTrue(declared.deferred, declared)
        with force_every_check_outcome(CheckOutcome.objects.get(name="Success")):
            resolve_round(self.encounter)

    def cast_at(self, technique: Technique, focused) -> str:
        """Hobb casts ``technique`` focused on ``focused``; the round's outcome line."""
        self.declare_and_resolve(technique, focused)
        return (
            Interaction.objects.filter(mode=InteractionMode.OUTCOME, content__contains="Sweep")
            .order_by("-pk")
            .first()
            .content
        )

    def test_an_area_sweep_names_each_hurt_opponent_with_its_own_damage(self) -> None:
        # Hobb focuses the Wyrm, so the room reads the focused Wyrm first, then the others.
        line = self.cast_at(self.technique(ActionTargetType.AREA), self.wyrm)

        wyrm, hound, drake = (self.lost(o) for o in (self.wyrm, self.hound, self.drake))
        self.assertEqual(
            line,
            f"Hobb’s Sweep strikes Wyrm for {wyrm} damage, Hound for {hound} damage "
            f"and Drake for {drake} damage.",
        )
        self.assertGreater(min(wyrm, hound, drake), 0, "a landed hit always hurts")

    def test_a_single_target_strike_keeps_the_one_figure_line(self) -> None:
        line = self.cast_at(self.technique(ActionTargetType.SINGLE), self.hound)

        hound = self.lost(self.hound)
        self.assertGreater(hound, 0)
        self.assertEqual(line, f"Hobb’s Sweep strikes Hound for {hound} damage.")
        self.assertEqual(self.lost(self.wyrm), 0, "the others were not struck")

    def mook_hit(self) -> int:
        """What one hit of the sweep's damage costs a mook: a single-target cast at the Hound,
        read from its health. The next round is opened and the Hound left standing."""
        before = self.lost(self.hound)
        self.cast_at(self.technique(ActionTargetType.SINGLE, gift_name="Ash"), self.hound)
        begin_declaration_phase(self.encounter)
        return self.lost(self.hound) - before

    def test_an_area_hit_that_defeats_one_opponent_names_it(self) -> None:
        # The Marsh Wyrm has 1 health left, so any landed hit drops it; the Hound (200 health)
        # takes the same hit and stands. The tail names who fell, not "them".
        hit = self.mook_hit()
        self.assertGreater(hit, 0)
        self.wyrm.delete()
        self.drake.delete()
        wyrm = self.opponent("Marsh Wyrm", health=1)

        line = self.cast_at(self.technique(ActionTargetType.AREA), wyrm)

        self.assertEqual(
            line,
            f"Hobb’s Sweep strikes Marsh Wyrm for {hit} damage and Hound for {hit} damage, "
            "defeating Marsh Wyrm.",
        )

    def test_an_area_hit_that_defeats_two_opponents_names_both(self) -> None:
        # The Marsh Wyrm and the Pack Hound have 1 health each, so both fall, the focused Wyrm
        # first.
        hit = self.mook_hit()
        wyrm = self.opponent("Marsh Wyrm", health=1)
        self.opponent("Pack Hound", health=1)
        for standing in (self.wyrm, self.hound, self.drake):
            standing.delete()

        line = self.cast_at(self.technique(ActionTargetType.AREA), wyrm)

        self.assertEqual(
            line,
            f"Hobb’s Sweep strikes Marsh Wyrm for {hit} damage and Pack Hound for {hit} damage, "
            "defeating Marsh Wyrm and Pack Hound.",
        )

    def test_a_single_target_defeat_still_says_them(self) -> None:
        # Only the Pack Hound is struck, and its 1 health does not survive.
        hit = self.mook_hit()
        hound = self.opponent("Pack Hound", health=1)

        line = self.cast_at(self.technique(ActionTargetType.SINGLE), hound)

        self.assertEqual(line, f"Hobb’s Sweep strikes Pack Hound for {hit} damage, defeating them.")

    def test_a_concealed_area_cast_splits_the_same_way(self) -> None:
        # Hobb's gift has a concealing style and Mira is in the Yard; with no detection check
        # authored nobody can name the caster, so Mira reads the effect with no caster in it,
        # split the same way, the focused Wyrm first, while Hobb himself still reads the
        # attributed line.
        self.make_player("Mira", room=self.yard)
        style = TechniqueStyleFactory(name="Veiled", cast_concealment=3)

        self.declare_and_resolve(self.technique(ActionTargetType.AREA, style=style), self.wyrm)

        wyrm, hound, drake = (self.lost(o) for o in (self.wyrm, self.hound, self.drake))
        figures = f"{hound} damage and Drake for {drake} damage."
        lines = sorted(
            Interaction.objects.filter(mode=InteractionMode.OUTCOME).values_list(
                "content", flat=True
            )
        )
        self.assertEqual(
            lines,
            sorted(
                [
                    f"Hobb’s Sweep strikes Wyrm for {wyrm} damage, Hound for {figures}",
                    f"Wyrm is struck for {wyrm} damage, Hound for {figures}",
                ]
            ),
        )

    def opponent_name_queries(self, technique: Technique, focused) -> int:
        """How many times the round selects only (id, name) from the opponent table."""
        table = connection.ops.quote_name(self.hound._meta.db_table)
        names_only = f'{table}."id" AS "pk", {table}."name" AS "name" FROM {table}'
        with CaptureQueriesContext(connection) as queries:
            self.declare_and_resolve(technique, focused)
        return sum(1 for q in queries.captured_queries if names_only in q["sql"])

    def test_the_label_lookup_is_one_query_only_for_a_multi_opponent_hit(self) -> None:
        # Two opponents hurt: the names are fetched in one query. One opponent hurt: none.
        area = self.technique(ActionTargetType.AREA)
        self.assertEqual(self.opponent_name_queries(area, self.wyrm), 1)

        self.encounter.refresh_from_db()
        solo_encounter = CombatEncounterFactory(
            status=RoundStatus.DECLARING, round_number=1, room=self.yard
        )
        CombatParticipantFactory(
            encounter=solo_encounter, character_sheet=self.sheet, status=ParticipantStatus.ACTIVE
        )
        self.encounter.status = RoundStatus.COMPLETED
        self.encounter.save()
        self.encounter = solo_encounter
        only = self.opponent("Lone Hound")
        self.assertEqual(self.opponent_name_queries(area, only), 0)

    def test_an_npc_attack_keeps_the_one_figure_line(self) -> None:
        # The Hound mauls Hobb; an opponent's attack on a participant is never split, so the
        # room reads the single-figure line, with the damage Hobb lost.
        entry = ThreatPoolEntryFactory(name="Maul")
        action = CombatOpponentActionFactory(
            opponent=self.hound, round_number=1, threat_entry=entry
        )
        participant = self.encounter.participants.get()
        action.targets.add(participant)
        CombatRoundAction.objects.create(
            participant=participant, round_number=1, focused_action=None, focused_category=None
        )
        blow = npc_blow_damage(self.hound, entry, self.sheet)

        with force_every_check_outcome(CheckOutcome.objects.get(name="Success")):
            resolve_round(self.encounter)

        lost = 100 - CharacterVitals.objects.get(character_sheet=self.sheet).health
        line = (
            Interaction.objects.filter(mode=InteractionMode.OUTCOME, content__contains="Maul")
            .get()
            .content
        )
        self.assertGreater(lost, 0)
        self.assertEqual(lost, blow, "the blow, less Hobb's toughness, as the opponent deals it")
        self.assertEqual(line, f"Hound’s Maul strikes Hobb for {lost} damage.")

    def duel_with_wren(self) -> tuple[CombatOpponent, CombatOpponent]:
        """Hobb leaves the three for a duel. Returns his own body in it, and Wren's."""
        wren = self.make_player("Wren", room=self.yard)
        CharacterVitals.objects.create(
            character_sheet=wren.sheet_data, health=100, max_health=100, base_max_health=100
        )
        self.encounter.delete()
        self.encounter = create_pvp_duel(self.sheet, wren.sheet_data, self.yard)
        bodies = self.encounter.opponents
        return bodies.get(objectdb=self.hobb), bodies.get(objectdb=wren)

    @tag("regression")
    def test_an_area_cast_in_a_duel_spares_the_caster(self) -> None:
        """Regression for #5964. In a duel each fighter's body is one of the opponents, so a
        sweep at every foe around her struck the caster too, and could beat her."""
        hobb, wren = self.duel_with_wren()

        line = self.cast_at(self.technique(ActionTargetType.AREA), wren)

        self.assertGreater(self.lost(wren, started_with=100), 0)
        self.assertEqual(self.lost(hobb, started_with=100), 0)
        self.assertNotIn("Hobb for", line)

    @tag("regression")
    def test_a_group_cast_in_a_duel_spares_the_caster(self) -> None:
        """Regression for #5964. A duelist who picked the group herself could put her own body
        in it behind the rival."""
        hobb, wren = self.duel_with_wren()
        technique = self.technique(ActionTargetType.FILTERED_GROUP)
        ref = ActionRef(
            backend=ActionBackend.COMBAT, technique_id=technique.pk, action_slot="focused"
        )
        dispatch_player_action(
            self.hobb,
            ref,
            {
                "effort_level": EffortLevel.MEDIUM,
                "focused_opponent_target_ids": [wren.pk, hobb.pk],
            },
        )

        with force_every_check_outcome(CheckOutcome.objects.get(name="Success")):
            resolve_round(self.encounter)

        self.assertGreater(self.lost(wren, started_with=100), 0)
        self.assertEqual(self.lost(hobb, started_with=100), 0)

    @tag("regression")
    def test_a_passive_against_enemies_spares_the_duelist_who_uses_it(self) -> None:
        """Regression for #5964. A passive that weakens every enemy also landed on the
        duelist who used it, since her own body is one of the opponents."""
        _hobb, wren = self.duel_with_wren()
        technique = self.technique(ActionTargetType.SINGLE)
        shaken = ConditionTemplateFactory(name="Shaken")
        TechniqueAppliedConditionFactory(technique=technique, condition=shaken)
        self.telnet(self.hobb, f"cast/secondary {technique.name}")

        resolve_round(self.encounter)

        self.assertTrue(has_condition(wren.objectdb, shaken))
        self.assertFalse(has_condition(self.hobb, shaken))

    @tag("regression")
    def test_nobody_can_attack_her_own_body(self) -> None:
        """Regression for #5964. A duelist could aim a strike or a technique at herself, and
        so could a player who joined the fight that a cast at her began."""
        hobb, _wren = self.duel_with_wren()
        technique = self.technique(ActionTargetType.SINGLE)
        CheckTypeFactory(name="Unarmed Attack")

        with self.assertRaises(ActionDispatchError) as refused:
            self.declare_and_resolve(technique, hobb)
        self.assertEqual(refused.exception.user_message, "You cannot be your own opponent.")
        self.assertIn("You cannot be your own opponent.", self.telnet(self.hobb, "strike Hobb"))
        apply_condition(self.hobb, ConditionTemplateFactory(name=MOUNTED_CONDITION_NAME))
        charge = self.telnet(self.hobb, f"combat charge Hobb with {technique.name}")
        self.assertIn("You cannot be your own opponent.", charge)
        # The body that a cast at a player puts in the fight mirrors nobody.
        hobb.mirrors_participant = None
        hobb.save(update_fields=["mirrors_participant"])
        self.assertIn("You cannot be your own opponent.", self.telnet(self.hobb, "strike Hobb"))
        self.assertFalse(CombatRoundAction.objects.filter(participant__encounter=self.encounter))
