"""Journeys for dodging attacks and getting clear of area attacks (#4676, #5066).

The cellar is four places in a row, Doorway - Floor - Stage - Gallery, joined by open edges.
Every power here is the capability ``traversal``. Staff have authored two applications of
it that dodge: **Evade** (needs the ``teleport`` property, lands by blinking) and **Tumble**
(needs nothing, lands by walking). Ondrelle knows Blink Step, a technique marked
``teleport`` that grants traversal 4 and costs 2 anima; Malvaine's trained acrobatics raise
traversal by 3 (a modifier on her sheet, no properties); Bram has neither. Blades are
spawned beside them with a 10-damage strike that carries a defence check.

- Shot at three times in one round, Ondrelle dodges each time automatically: each dodge is
  a cast of Blink Step, so each costs its 2 anima, and each technique roll (forced to a bare
  success) gives strength 4, added to her defence roll; each one after the first is 2
  harder (bonus 4, then 2, then 0) and costs a rising extra step of anima (#5424). No cap:
  all three fire.
- She sets where to land while declaring ("If you're attacked, you'll dodge to Gallery."),
  and a dodge that at least partly succeeds puts her there; a failed one leaves her in place.
  Turned off ("Your magic won't help you defend until you turn it on again.") her techniques
  and wards stop (she pays nothing and gets no bonus from them), trained movement keeps
  working, and it stays off in later rounds (#5424). The landing resets each round.
- Strength 4 reaches a neighbouring place (the MovementConfig bands: 1 a neighbour, 5 two
  places, 10 anywhere), so her plan offers the Floor and the Gallery beside her Stage.
  A failed technique roll still pays and gives no strength: she dodges in place.
- Malvaine (strength 3, a neighbour) cannot plan the Gallery from the Doorway ("Your dodge
  can't reach Gallery."). Bram cannot plan at all ("Nothing you have lets you dodge.").
- Malvaine's acrobatic dodge reaches Tumble, not Evade (she carries no teleport), and costs
  physical fatigue, not anima.
- Typed on telnet: ``combat dodge Gallery``, ``combat dodge off``.
- The plan is private: the encounter payload shows it to its owner only.
- A wound-up fire flask covering the Floor shows a round ahead, with its place in the
  encounter payload. When it lands, Malvaine, who planned to leap to the Stage, is not hit
  and stands on the Stage; Bram, who braced, is hit. Someone who walked out of the Floor on
  their turn is not hit; dodging in place does not escape it.

Expected values come from the spec (#4651 decisions 5 to 8; #5066 decisions 3, 4, 11, 17)
and the MovementConfig field defaults: 1 base fatigue per non-technique dodge, a step of 2
per reaction, strength bands 1 / 5 / 10. A recording defence roll stands in for
perform_check, so the bonus and penalty it was handed can be read back; the technique roll
is forced (``roll_technique``).
"""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock, patch

from django.test import override_settings, tag

from actions.factories import ActionTemplateFactory
from flows.constants import EventName
from flows.consts import FlowActionChoices
from flows.factories import (
    FlowDefinitionFactory,
    FlowStepDefinitionFactory,
    TriggerDefinitionFactory,
)
from integration_tests.harness import JourneyCase
from world.areas.positioning.constants import CreatureTraversal
from world.areas.positioning.factories import PositionFactory
from world.areas.positioning.services import connect_positions, place_in_position, position_of
from world.checks.factories import CheckTypeFactory
from world.checks.test_helpers import make_check_result
from world.combat.constants import (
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
from world.combat.models import CombatParticipant, PendingOpponentAttack
from world.combat.services import begin_declaration_phase, resolve_round
from world.combat.services.boss.creature_spawn import spawn_from_creature_template
from world.combat.services.dodge_check_in import announce_soulfray_check_ins
from world.combat.test_helpers import seed_damage_levels
from world.conditions.constants import BLINK_CONDITION_NAME
from world.conditions.factories import (
    CapabilityTypeFactory,
    ConditionInstanceFactory,
    ConditionStageFactory,
    ConditionTemplateFactory,
    SoulfrayTemplateFactory,
)
from world.conditions.models import ConditionInstance
from world.fatigue.models import FatiguePool
from world.magic.factories import (
    CharacterAnimaFactory,
    CharacterTechniqueFactory,
    GiftFactory,
    TechniqueCapabilityGrantFactory,
    TechniqueFactory,
    ensure_soulfray_config,
)
from world.magic.models import CharacterTechnique
from world.magic.models.anima import CharacterAnima
from world.magic.services.effect_handlers import BLINK_DODGE_HANDLER_PATH
from world.mechanics.factories import (
    CharacterEngagementFactory,
    ModifierCategoryFactory,
    MovementApplicationFactory,
    PropertyFactory,
)
from world.mechanics.models import CharacterModifier, ModifierSource, ModifierTarget
from world.scenes.constants import RoundStatus
from world.seeds.checks import seed_check_resolution_tables
from world.vitals.models import CharacterVitals
from world.vitals.seeds import ensure_foundational_capabilities

STRIKE = 10
DODGED_TO = "If you're attacked, you'll dodge to {place}."
DODGE_IN_PLACE = "If you're attacked, you'll dodge in place."
DODGE_OFF = "Your magic won't help you defend until you turn it on again."
CANNOT_REACH = "Your dodge can't reach {place}."
NO_DODGE = "Nothing you have lets you dodge."


class RecordingRoll:
    """A defence roll that returns the given success levels in turn and keeps its kwargs."""

    def __init__(self, *levels: int) -> None:
        self.levels = list(levels)
        self.calls: list[dict[str, Any]] = []

    def __call__(self, *_args: object, **kwargs: Any) -> MagicMock:
        self.calls.append(kwargs)
        level = self.levels.pop(0) if self.levels else 0
        return make_check_result(level)

    def extras(self) -> list[int]:
        return [call["extra_modifiers"] for call in self.calls]


class RollByCharacter(RecordingRoll):
    """A defence roll whose success level depends on who rolls, not on the order."""

    def __init__(self, levels: dict[str, int], default: int = 0) -> None:
        super().__init__()
        self.by_name = levels
        self.default = default

    def __call__(self, character: Any, *_args: object, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        return make_check_result(self.by_name.get(character.db_key, self.default))


def _clean_hit(*args: object, **kwargs: object) -> MagicMock:
    return make_check_result(2)


class _TheCellar(JourneyCase):
    """Doorway - Floor - Stage - Gallery, open edges, a fight in DECLARING round 1."""

    def setUp(self) -> None:
        super().setUp()
        seed_check_resolution_tables()
        with override_settings(SEED_SAMPLE_CONTENT=True):
            ensure_foundational_capabilities()
        OpponentTierTemplateFactory(tier=OpponentTier.MOOK, base_health=30, base_soak=0)
        self.room = self.make_room("The Cellar")
        self.doorway = PositionFactory(room=self.room, name="Doorway")
        self.floor = PositionFactory(room=self.room, name="Floor")
        self.stage = PositionFactory(room=self.room, name="Stage")
        self.gallery = PositionFactory(room=self.room, name="Gallery")
        connect_positions(self.doorway, self.floor)
        connect_positions(self.floor, self.stage)
        connect_positions(self.stage, self.gallery)
        self.encounter = CombatEncounterFactory(
            status=RoundStatus.DECLARING, round_number=1, room=self.room
        )
        self.defense = CheckTypeFactory(name="Evade")
        self.traversal = CapabilityTypeFactory(name="traversal", innate_baseline=0)
        self.teleport = PropertyFactory(name="teleport")
        MovementApplicationFactory(
            name="Evade",
            capability=self.traversal,
            required_effect_property=self.teleport,
            dodges=True,
            way_of_moving=CreatureTraversal.BLINKS,
        )
        MovementApplicationFactory(name="Tumble", capability=self.traversal, dodges=True)
        self.blink_step = TechniqueFactory(
            name="Blink Step",
            anima_cost=2,
            intensity=1,
            control=1,
            action_template=ActionTemplateFactory(check_type=CheckTypeFactory(name="Blink Cast")),
        )
        self.blink_step.properties.add(self.teleport)
        TechniqueCapabilityGrantFactory(
            technique=self.blink_step,
            capability=self.traversal,
            base_value=4,
            intensity_multiplier=0,
        )
        self.technique_level = 1
        self.participants: dict[int, CombatParticipant] = {}

    def fighter(self, name: str, *, at, capability=None, value: int = 0, blinks: bool = False):
        character = self.make_player(name, room=self.room)
        sheet = character.sheet_data
        CharacterVitals.objects.create(
            character_sheet=sheet, health=100, max_health=100, base_max_health=100
        )
        CharacterAnimaFactory(character=sheet, current=20, maximum=20)
        CharacterEngagementFactory(character=sheet)
        self.participants[character.pk] = CombatParticipantFactory(
            encounter=self.encounter, character_sheet=sheet, status=ParticipantStatus.ACTIVE
        )
        place_in_position(character, at)
        if blinks:
            CharacterTechniqueFactory(character=sheet, technique=self.blink_step)
        if capability is not None:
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
                character=sheet, target=target, value=value, source=ModifierSource.objects.create()
            )
        self.watch(character)
        return character

    def blade(self, name: str, *, at, **entry_kwargs: object):
        pool = ThreatPoolFactory(name=f"{name} attacks")
        ThreatPoolEntryFactory(
            pool=pool,
            name=entry_kwargs.pop("attack_name", f"{name} strike"),
            delivery=StrikeDelivery.MISSILE,
            targeting_mode=TargetingMode.SINGLE,
            target_selection=TargetSelection.HIGHEST_THREAT,
            defense_check_type=self.defense,
            **entry_kwargs,
        )
        template = CreatureTemplateFactory(
            name=name, tier=OpponentTier.MOOK, threat_pool=pool, speed_hops=0
        )
        return spawn_from_creature_template(self.encounter, template, position=at)

    def resolve(self, roll: RecordingRoll) -> None:
        technique_roll = make_check_result(
            self.technique_level, check_type=self.blink_step.action_template.check_type
        )
        with patch(
            "world.combat.services.movement_use.roll_technique", return_value=technique_roll
        ):
            resolve_round(self.encounter, defense_check_fn=roll, offense_check_fn=_clean_hit)

    def participant(self, character) -> CombatParticipant:
        return CombatParticipant.objects.get(pk=self.participants[character.pk].pk)

    def health(self, character) -> int:
        return CharacterVitals.objects.get(character_sheet=character.sheet_data).health

    def anima(self, character) -> int:
        return CharacterAnima.objects.get(character_id=character.sheet_data.pk).current


class DodgingAutomatically(_TheCellar):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_damage_levels()

    def setUp(self) -> None:
        super().setUp()
        self.ondrelle = self.fighter("Ondrelle", at=self.stage, blinks=True)

    def test_three_shots_three_dodges_each_paid_and_harder(self) -> None:
        for name in ("Archer", "Bowman", "Slinger"):
            self.blade(name, at=self.gallery)
        roll = RecordingRoll(2, 2, 2)

        self.resolve(roll)

        self.assertEqual(roll.extras(), [4, 2, 0])
        self.assertEqual(self.participant(self.ondrelle).reactions_used, 3)
        # Each dodge casts Blink Step for 2 anima; each one after the first costs a rising
        # step more (#5424): 12 percent of the 2, then 25 percent, each rounded up to 1.
        self.assertEqual(self.anima(self.ondrelle), 20 - (2 + (2 + 1) + (2 + 1)))
        self.assertEqual(position_of(self.ondrelle), self.stage)  # no landing set: in place

    def test_her_defense_card_shows_what_the_dodge_added(self) -> None:
        """The dodge's 4 is part of what the dice used, so her defense roll shows it (#4884)."""
        self.blade("Archer", at=self.gallery)
        roll = RecordingRoll(2)

        self.resolve(roll)

        self.assertEqual(roll.extras(), [4])
        response = self.api(self.account_of(self.ondrelle)).get(
            "/api/checks/consequence-outcomes/",
            {"character": self.ondrelle.sheet_data.pk, "encounter": self.encounter.pk},
        )
        self.assertEqual(response.status_code, 200, response.content)
        (row,) = [r for r in response.json()["results"] if r["check_name"] == "Evade"]
        self.assertEqual(
            [(line["label"], line["direction"]) for line in row["modifiers"]],
            [("Dodge (Blink Step: strength 4 · 2 anima)", "bonus")],
        )
        self.assertEqual(row["roll_breakdown"]["lines"], [])

    def test_the_dodge_roll_is_a_line_of_its_own_and_the_label_has_no_bare_level(self) -> None:
        """Regression for #5373. The label printed the roll as "roll +1" and no line carried it."""
        self.blade("Archer", at=self.gallery)

        self.resolve(RecordingRoll(2))

        response = self.api(self.account_of(self.ondrelle)).get(
            "/api/checks/consequence-outcomes/",
            {"character": self.ondrelle.sheet_data.pk, "encounter": self.encounter.pk},
        )
        self.assertEqual(response.status_code, 200, response.content)
        rows = {row["check_name"]: row for row in response.json()["results"]}
        self.assertEqual(set(rows), {"Evade", "Blink Cast"})
        self.assertEqual(rows["Blink Cast"]["success_level_name"], "<result at 1>")
        self.assertEqual(
            [line["label"] for line in rows["Evade"]["modifiers"]],
            ["Dodge (Blink Step: strength 4 · 2 anima)"],
        )

    def test_a_failed_technique_roll_still_pays_and_dodges_in_place(self) -> None:
        self.web(self.ondrelle, "combat_dodge", position_id=self.gallery.pk)
        self.blade("Archer", at=self.doorway)
        self.technique_level = 0
        roll = RecordingRoll(2)

        self.resolve(roll)

        self.assertEqual(roll.extras(), [0])  # no strength: no bonus
        self.assertEqual(self.anima(self.ondrelle), 18)
        self.assertEqual(position_of(self.ondrelle), self.stage)

    def test_a_stronger_roll_is_a_bigger_bonus(self) -> None:
        """Each success level above a bare success adds half the grant (the default 50%)."""
        self.blade("Archer", at=self.doorway)
        self.technique_level = 3
        roll = RecordingRoll(2)

        self.resolve(roll)

        self.assertEqual(roll.extras(), [8])  # 4 x (100 + 50 x 2) / 100

    def test_a_planned_landing_is_where_a_good_dodge_puts_her(self) -> None:
        told = self.web(self.ondrelle, "combat_dodge", position_id=self.gallery.pk)
        self.assertTrue(told.detail.success)
        self.assertEqual(told.detail.message, DODGED_TO.format(place="Gallery"))
        self.blade("Archer", at=self.doorway)

        self.resolve(RecordingRoll(1))

        self.assertEqual(position_of(self.ondrelle), self.gallery)

    def test_a_failed_dodge_leaves_her_where_she_was(self) -> None:
        self.web(self.ondrelle, "combat_dodge", position_id=self.gallery.pk)
        self.blade("Archer", at=self.doorway)

        self.resolve(RecordingRoll(0))

        self.assertEqual(position_of(self.ondrelle), self.stage)
        self.assertEqual(self.anima(self.ondrelle), 18)  # the attempt was still paid

    def test_turned_off_with_only_a_technique_she_pays_nothing_and_gets_no_bonus(self) -> None:
        """The switch stops magic: with nothing but Blink Step to dodge with, nothing answers."""
        told = self.web(self.ondrelle, "combat_dodge", dodge=False)
        self.assertEqual(told.detail.message, DODGE_OFF)
        self.blade("Archer", at=self.doorway)
        roll = RecordingRoll(0)

        self.resolve(roll)

        # The defense roll, then the toughness roll that meets the hit it did not avoid.
        self.assertEqual(roll.extras(), [0, 0])
        self.assertEqual(self.anima(self.ondrelle), 20)
        self.assertEqual(self.participant(self.ondrelle).reactions_used, 0)

    def test_the_stance_is_held_and_the_landing_and_reactions_reset_each_round(self) -> None:
        """The stance persists across rounds (#5424): turned off, it stays off. The planned
        landing and the count of reactions made are the round's own and reset."""
        self.blade("Archer", at=self.gallery)  # the fight goes on to round 2
        self.web(self.ondrelle, "combat_dodge", dodge=False)
        self.resolve(RecordingRoll())
        begin_declaration_phase(self.encounter)

        plan = self.participant(self.ondrelle)
        self.assertFalse(plan.dodge_enabled)
        self.assertIsNone(plan.dodge_landing)
        self.assertEqual(plan.reactions_used, 0)

    def test_typed_on_telnet(self) -> None:
        self.assertIn(
            DODGED_TO.format(place="Gallery"), self.telnet(self.ondrelle, "combat dodge Gallery")
        )
        self.assertEqual(self.participant(self.ondrelle).dodge_landing, self.gallery)
        self.assertIn(DODGE_IN_PLACE, self.telnet(self.ondrelle, "combat dodge here"))
        self.assertIsNone(self.participant(self.ondrelle).dodge_landing)
        self.assertIn(DODGE_OFF, self.telnet(self.ondrelle, "combat dodge off"))
        self.assertFalse(self.participant(self.ondrelle).dodge_enabled)

    def test_the_plan_reaches_its_owner_only(self) -> None:
        self.web(self.ondrelle, "combat_dodge", position_id=self.gallery.pk)
        bram = self.fighter("Bram", at=self.floor)
        url = f"/api/combat/{self.encounter.pk}/"

        mine = self.api(self.account_of(self.ondrelle)).get(url).json()
        theirs = self.api(self.account_of(bram)).get(url).json()

        def plan_of(payload: dict, character) -> Any:
            seat = self.participant(character).pk
            row = next(p for p in payload["participants"] if p["id"] == seat)
            return row["dodge_plan"]

        own = plan_of(mine, self.ondrelle)
        self.assertTrue(own["enabled"])
        self.assertEqual(own["landing_id"], self.gallery.pk)
        self.assertEqual({o["name"] for o in own["options"]}, {"Stage", "Floor", "Gallery"})
        self.assertEqual(
            own["cost_line"],
            "Each defense casts Blink Step: 2 anima and a roll whose strength is the bonus. "
            "Each defense after the first this round is harder and costs more anima.",
        )
        self.assertEqual(
            own["techniques"],
            [
                {
                    "id": self.blink_step.pk,
                    "name": "Blink Step",
                    "cost_line": own["cost_line"],
                    "is_default": False,
                }
            ],
        )
        self.assertTrue(own["into_soulfray"])
        self.assertIsNone(plan_of(theirs, self.ondrelle))


class ReachAndCost(_TheCellar):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_damage_levels()

    def test_an_adjacent_dodge_cannot_plan_a_far_place(self) -> None:
        malvaine = self.fighter("Malvaine", at=self.doorway, capability=self.traversal, value=3)

        told = self.web(malvaine, "combat_dodge", position_id=self.gallery.pk)

        self.assertFalse(told.detail.success)
        self.assertEqual(told.detail.message, CANNOT_REACH.format(place="Gallery"))

    def test_no_capability_no_plan_and_a_plain_roll(self) -> None:
        bram = self.fighter("Bram", at=self.floor)
        told = self.web(bram, "combat_dodge")
        self.assertEqual(told.detail.message, NO_DODGE)
        self.blade("Archer", at=self.stage)
        roll = RecordingRoll(0)

        self.resolve(roll)

        self.assertEqual(roll.extras(), [0, 0])  # the defense roll, then the toughness roll
        self.assertEqual(self.anima(bram), 20)

    def test_an_acrobatic_dodge_costs_fatigue_not_anima(self) -> None:
        malvaine = self.fighter("Malvaine", at=self.floor, capability=self.traversal, value=3)
        self.blade("Archer", at=self.gallery)
        before = FatiguePool.objects.filter(character_sheet=malvaine.sheet_data).first()
        before_total = 0 if before is None else before.physical_current

        self.resolve(RecordingRoll(2))

        after = FatiguePool.objects.get(character_sheet=malvaine.sheet_data)
        self.assertGreater(after.physical_current, before_total)
        self.assertEqual(self.anima(malvaine), 20)


class MagicOffInDefense(_TheCellar):
    """The switch turns off magic only (#5424): a trained dodge keeps answering."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_damage_levels()

    def trained_blinker(self):
        """She knows Blink Step (strength 4, 2 anima) and trains Tumble (strength 3, fatigue)."""
        return self.fighter(
            "Malvaine", at=self.stage, capability=self.traversal, value=3, blinks=True
        )

    def test_with_magic_on_the_stronger_technique_answers(self) -> None:
        malvaine = self.trained_blinker()
        self.blade("Archer", at=self.gallery)
        roll = RecordingRoll(2)

        self.resolve(roll)

        self.assertEqual(roll.extras()[0], 4)
        self.assertEqual(self.anima(malvaine), 18)

    def test_trained_movement_still_dodges_and_no_anima_is_spent(self) -> None:
        malvaine = self.trained_blinker()
        self.blade("Archer", at=self.gallery)
        self.web(malvaine, "combat_dodge", dodge=False)
        roll = RecordingRoll(2)
        fatigue = FatiguePool.objects.filter(character_sheet=malvaine.sheet_data).first()
        tired_before = 0 if fatigue is None else fatigue.physical_current

        self.resolve(roll)

        self.assertEqual(roll.extras()[0], 3, "the trained movement's strength, not Blink Step's")
        self.assertEqual(self.anima(malvaine), 20, "no anima is spent")
        self.assertGreater(
            FatiguePool.objects.get(character_sheet=malvaine.sheet_data).physical_current,
            tired_before,
            "the trained dodge costs fatigue as before",
        )

    def test_only_a_character_with_a_magic_way_to_defend_is_offered_the_switch(self) -> None:
        malvaine = self.trained_blinker()
        tumbler = self.fighter("Tumbler", at=self.stage, capability=self.traversal, value=3)
        url = f"/api/combat/{self.encounter.pk}/"

        def has_magic(viewer, character) -> bool:
            payload = self.api(self.account_of(viewer)).get(url).json()
            seat = self.participant(character).pk
            return next(p for p in payload["participants"] if p["id"] == seat)["dodge_plan"][
                "has_magic"
            ]

        self.assertTrue(has_magic(malvaine, malvaine), "Blink Step is a technique")
        self.assertFalse(has_magic(tumbler, tumbler), "trained Tumble alone is not magic")


class GettingClearOfAnAreaAttack(_TheCellar):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_damage_levels()

    def setUp(self) -> None:
        super().setUp()
        self.malvaine = self.fighter("Malvaine", at=self.floor, capability=self.traversal, value=3)
        self.bram = self.fighter("Bram", at=self.floor)
        self.captain = self.blade(
            "Captain",
            at=self.doorway,
            attack_name="Holy fire",
            covers_place=True,
            windup_rounds=1,
        )

    def test_the_flask_shows_a_round_ahead_and_only_leaving_escapes_it(self) -> None:
        self.resolve(RecordingRoll())  # round 1: the captain winds up
        pending = PendingOpponentAttack.objects.get(encounter=self.encounter)
        self.assertEqual(pending.covered_position, self.floor)
        url = f"/api/combat/{self.encounter.pk}/"
        row = self.api(self.account_of(self.bram)).get(url).json()["pending_attacks"][0]
        self.assertEqual(row["covered_position_name"], "Floor")
        self.assertEqual(row["attack_name"], "Holy fire")

        begin_declaration_phase(self.encounter)
        self.web(self.malvaine, "combat_dodge", position_id=self.stage.pk)
        self.resolve(RollByCharacter({"Malvaine": 1}))  # round 2: it lands

        self.assertEqual(position_of(self.malvaine), self.stage)
        self.assertEqual(self.health(self.malvaine), 100)
        self.assertLess(self.health(self.bram), 100)

    def test_walking_out_on_your_turn_escapes_it(self) -> None:
        self.resolve(RecordingRoll())
        begin_declaration_phase(self.encounter)
        self.web(self.bram, "move_to_position", position_id=self.doorway.pk)
        self.web(self.malvaine, "combat_dodge", dodge=False)

        self.resolve(RecordingRoll(0))

        self.assertEqual(self.health(self.bram), 100)
        self.assertLess(self.health(self.malvaine), 100)

    def test_dodging_in_place_does_not_escape_it(self) -> None:
        self.resolve(RecordingRoll())
        begin_declaration_phase(self.encounter)
        roll = RecordingRoll(0, 0)

        self.resolve(roll)

        self.assertLess(self.health(self.malvaine), 100)
        self.assertEqual(self.participant(self.malvaine).reactions_used, 0)  # no dodge, no cost


class PhaseStepFollowsTheDodgePlan(_TheCellar):
    """Phase Step is a dodge source against an NPC attack (#4676): her defense roll
    decides the hit, her plan decides the landing, and the ward's own cost is charged."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_damage_levels()

    def setUp(self) -> None:
        super().setUp()
        self.bram = self.fighter("Bram", at=self.floor)
        template = ConditionTemplateFactory(name=BLINK_CONDITION_NAME, reactive_anima_cost=3)
        flow = FlowDefinitionFactory()
        FlowStepDefinitionFactory(
            flow=flow,
            action=FlowActionChoices.CALL_SERVICE_FUNCTION,
            variable_name=BLINK_DODGE_HANDLER_PATH,
        )
        template.reactive_triggers.add(
            TriggerDefinitionFactory(flow_definition=flow, event_name=EventName.DAMAGE_PRE_APPLY)
        )
        ConditionInstanceFactory(condition=template, target=self.bram)
        self.blade("Archer", at=self.doorway)

    def test_a_good_roll_lands_her_where_she_planned_and_the_ward_is_paid(self) -> None:
        told = self.web(self.bram, "combat_dodge", position_id=self.gallery.pk)
        self.assertEqual(told.detail.message, DODGED_TO.format(place="Gallery"))

        self.resolve(RecordingRoll(2))

        self.assertEqual(position_of(self.bram), self.gallery)
        self.assertEqual(self.anima(self.bram), 17)  # the ward's 3, not the dodge's 2
        self.assertEqual(self.health(self.bram), 100)

    def test_a_failed_roll_is_a_hit_not_an_all_or_nothing_cancel(self) -> None:
        self.web(self.bram, "combat_dodge", position_id=self.gallery.pk)

        self.resolve(RecordingRoll(0))

        self.assertEqual(position_of(self.bram), self.floor)
        self.assertLess(self.health(self.bram), 100)
        self.assertEqual(self.anima(self.bram), 17)  # paid for the attempt


class TwoGiftsOneProperty(_TheCellar):
    """A light-gift technique marked teleport dodges by blinking with nothing else authored,
    at its own price (#5066 verification 1); she picks which answers, and saves a default."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_damage_levels()

    def setUp(self) -> None:
        super().setUp()
        self.light_step = TechniqueFactory(
            name="Light Step",
            gift=GiftFactory(name="Radiance"),
            anima_cost=5,
            intensity=1,
            control=1,
            action_template=ActionTemplateFactory(check_type=CheckTypeFactory(name="Light Cast")),
        )
        self.light_step.properties.add(self.teleport)
        TechniqueCapabilityGrantFactory(
            technique=self.light_step,
            capability=self.traversal,
            base_value=3,
            intensity_multiplier=0,
        )
        self.ondrelle = self.fighter("Ondrelle", at=self.stage, blinks=True)
        CharacterTechniqueFactory(character=self.ondrelle.sheet_data, technique=self.light_step)

    def test_her_strongest_answers_until_she_picks_another(self) -> None:
        self.blade("Archer", at=self.gallery)
        roll = RecordingRoll(2)

        self.resolve(roll)

        self.assertEqual(roll.extras(), [4])  # Blink Step's 4 beats Light Step's 3
        self.assertEqual(self.anima(self.ondrelle), 18)  # Blink Step's own 2

    def test_she_picks_light_step_and_pays_its_own_price(self) -> None:
        told = self.web(self.ondrelle, "dodge_settings", technique_id=self.light_step.pk)
        self.assertTrue(told.detail.success, told.detail.message)
        self.assertEqual(told.detail.message, "You'll dodge with Light Step.")
        self.blade("Archer", at=self.gallery)
        roll = RecordingRoll(2)

        self.resolve(roll)

        self.assertEqual(roll.extras(), [3])
        self.assertEqual(self.anima(self.ondrelle), 15)  # Light Step's own 5

    def test_typed_on_telnet_she_picks_and_returns_to_her_default(self) -> None:
        told = self.telnet(self.ondrelle, "combat dodgewith Light Step")
        self.assertIn("You'll dodge with Light Step.", told)
        self.assertEqual(self.participant(self.ondrelle).dodge_technique, self.light_step)
        told = self.telnet(self.ondrelle, "combat dodgewith default")
        self.assertIn("You'll dodge with your default.", told)
        self.assertIsNone(self.participant(self.ondrelle).dodge_technique)

    def test_a_saved_default_answers_in_every_fight(self) -> None:
        told = self.telnet(self.ondrelle, "combat dodgedefault Light Step")
        self.assertIn("Light Step is your default dodge.", told)
        hold = CharacterTechnique.objects.get(
            character=self.ondrelle.sheet_data, technique=self.light_step
        )
        self.assertTrue(hold.default_dodge)
        self.web(self.ondrelle, "dodge_settings", technique_id="")  # back to the default
        self.blade("Archer", at=self.gallery)
        roll = RecordingRoll(2)

        self.resolve(roll)

        self.assertEqual(roll.extras(), [3])

    def test_a_technique_that_does_not_dodge_cannot_be_picked(self) -> None:
        other = TechniqueFactory(name="Ember Lash")
        CharacterTechniqueFactory(character=self.ondrelle.sheet_data, technique=other)

        told = self.web(self.ondrelle, "dodge_settings", technique_id=other.pk)

        self.assertFalse(told.detail.success)
        self.assertEqual(told.detail.message, "None of your techniques that dodge is that one.")


class DodgingIntoSoulfray(_TheCellar):
    """At zero anima her dodge still casts and overspends into Soulfray while her box is
    ticked; in Soulfray her turn asks her to keep or stop (#5066 decision 13)."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_damage_levels()

    def setUp(self) -> None:
        super().setUp()
        self.soulfray = SoulfrayTemplateFactory()
        self.fraying = ConditionStageFactory(
            condition=self.soulfray, stage_order=1, name="Fraying", severity_threshold=1
        )
        ensure_soulfray_config()
        self.ondrelle = self.fighter("Ondrelle", at=self.stage, blinks=True)
        pool = CharacterAnima.objects.get(character=self.ondrelle.sheet_data)
        pool.current = 0
        pool.save(update_fields=["current"])

    def soulfray_on(self, character) -> ConditionInstance | None:
        return ConditionInstance.objects.filter(target=character, condition=self.soulfray).first()

    def test_with_no_anima_she_still_dodges_and_soulfray_rises(self) -> None:
        for name in ("Archer", "Bowman"):
            self.blade(name, at=self.gallery)
        roll = RecordingRoll(2, 2)

        self.resolve(roll)

        self.assertEqual(roll.extras(), [4, 2])  # both dodges happened
        self.assertIsNotNone(self.soulfray_on(self.ondrelle))

    def test_in_soulfray_her_turn_asks_and_her_answer_holds(self) -> None:
        ConditionInstanceFactory(
            target=self.ondrelle, condition=self.soulfray, current_stage=self.fraying, severity=1
        )
        url = f"/api/combat/{self.encounter.pk}/"
        payload = self.api(self.account_of(self.ondrelle)).get(url).json()
        seat = self.participant(self.ondrelle).pk
        plan = next(p for p in payload["participants"] if p["id"] == seat)["dodge_plan"]
        self.assertEqual(plan["soulfray_check_in"]["stage_name"], "Fraying")

        told = self.telnet(self.ondrelle, "decline dodgesoulfray")
        self.assertIn("You won't dodge when it would cost you Soulfray.", told)
        self.assertFalse(self.participant(self.ondrelle).dodge_into_soulfray)
        self.blade("Archer", at=self.gallery)
        roll = RecordingRoll(2)

        self.resolve(roll)

        self.assertEqual(roll.extras(), [0])  # no dodge
        self.assertEqual(self.participant(self.ondrelle).reactions_used, 0)

    @tag("regression")
    def test_with_magic_off_in_defense_her_turn_asks_nothing(self) -> None:
        """Regression for #5424. "No magic in defense" drops her technique from every dodge,
        yet her turn still asked whether to keep dodging into Soulfray, on the web payload and
        on telnet. With magic back on, the same turn asks."""
        ConditionInstanceFactory(
            target=self.ondrelle, condition=self.soulfray, current_stage=self.fraying, severity=1
        )
        seat = self.participant(self.ondrelle).pk
        url = f"/api/combat/{self.encounter.pk}/"

        def check_in() -> dict | None:
            payload = self.api(self.account_of(self.ondrelle)).get(url).json()
            plan = next(p for p in payload["participants"] if p["id"] == seat)["dodge_plan"]
            return plan["soulfray_check_in"]

        self.watch(self.ondrelle)
        self.web(self.ondrelle, "combat_dodge", dodge=False)

        self.assertIsNone(check_in())
        with self.captureOnCommitCallbacks(execute=True):
            announce_soulfray_check_ins(self.encounter)
        self.assertNotIn("You are in Soulfray", self.said(self.ondrelle))

        self.web(self.ondrelle, "combat_dodge", dodge=True)

        self.assertEqual(check_in()["stage_name"], "Fraying")
        with self.captureOnCommitCallbacks(execute=True):
            announce_soulfray_check_ins(self.encounter)
        self.assertIn("You are in Soulfray (Fraying)", self.said(self.ondrelle))

    def test_she_can_choose_to_keep_dodging_into_it(self) -> None:
        ConditionInstanceFactory(
            target=self.ondrelle, condition=self.soulfray, current_stage=self.fraying, severity=1
        )
        told = self.web(self.ondrelle, "dodge_settings", into_soulfray=True)
        self.assertEqual(told.detail.message, "You'll keep dodging into Soulfray.")
        self.blade("Archer", at=self.gallery)
        roll = RecordingRoll(2)

        self.resolve(roll)

        self.assertEqual(roll.extras(), [4])
