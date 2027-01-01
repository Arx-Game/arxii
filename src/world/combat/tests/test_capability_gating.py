"""Tests for combat eligibility via the capability/agency model (Task 7 / #595).

Combat eligibility no longer keys on CharacterVitals.status / dying_final_round.
It now keys on:
- can_act(character.sheet_data): not dead AND has awareness > 0
  (the coarse round-participation gate).
- technique_performable(character.sheet_data, technique): per-technique
  capability requirements.

Tiering:
- Unconscious is a non-progressive condition → apply_condition avoids the PG-only
  DISTINCT ON path, so Unconscious-only tests run on SQLite.
- Bleeding-Out is progressive → apply_condition hits DISTINCT ON → needs PG.
  Those tests carry @tag("postgres").
"""

from functools import partial

from django.test import TestCase, tag

from actions.constants import ActionBackend
from actions.player_interface import dispatch_player_action
from actions.types import ActionRef
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.test_helpers import SeededLevelLadderMixin, seed_doubling_ladder
from world.combat.constants import ActionCategory
from world.combat.models import CombatParticipant, CombatRoundAction
from world.combat.services import (
    declare_action,
    declare_cover,
    declare_demoralize,
    declare_interpose,
    declare_parley,
    declare_rally,
    declare_succor,
    declare_taunt,
    declare_use_item,
    join_and_declare_rally,
    join_and_declare_taunt,
)
from world.combat.test_helpers import FightSetup
from world.conditions.constants import (
    BLEED_OUT_SEED_TEMPLATE_NAME,
    FoundationalCapability,
)
from world.conditions.factories import (
    BleedingOutConditionFactory,
    CapabilityTypeFactory,
    ConditionCapabilityEffectFactory,
    ConditionStageFactory,
    UnconsciousConditionFactory,
)
from world.conditions.services import apply_condition
from world.fatigue.constants import EffortLevel
from world.items.factories import ItemInstanceFactory
from world.magic.factories import (
    EffectTypeFactory,
    GiftFactory,
    TechniqueFactory,
)
from world.vitals.constants import CharacterLifeState
from world.vitals.models import CharacterVitals
from world.vitals.services import can_act

# What a character unfit to act reads (#5848).
NO_STATE = "You are in no state to act."


def _awareness_capability():
    """Get-or-create the foundational AWARENESS capability with innate_level_tenths=10."""
    return CapabilityTypeFactory(name=FoundationalCapability.AWARENESS, innate_level_tenths=10)


def _make_unconscious_condition():
    """Build an Unconscious condition that zeroes the AWARENESS capability."""
    awareness = _awareness_capability()
    condition = UnconsciousConditionFactory()
    ConditionCapabilityEffectFactory(
        condition=condition,
        capability=awareness,
        level_tenths=-100,
    )
    return condition


class CanActTests(TestCase):
    """Direct unit tests of can_act."""

    @classmethod
    def setUpTestData(cls) -> None:
        seed_doubling_ladder()
        cls.sheet = CharacterSheetFactory()
        cls.character = cls.sheet.character
        cls.vitals = CharacterVitals.objects.create(
            character_sheet=cls.sheet,
            health=100,
            max_health=100,
            base_max_health=100,
            life_state=CharacterLifeState.ALIVE,
        )

    def test_alive_and_aware_can_act(self) -> None:
        """ALIVE + awareness baseline 1, no impairment → can_act True."""
        _awareness_capability()
        self.assertTrue(can_act(self.character.sheet_data))

    def test_awareness_unseeded_can_act(self) -> None:
        """No AWARENESS capability seeded at all → graceful True (no blocking)."""
        self.assertTrue(can_act(self.character.sheet_data))

    def test_dead_cannot_act(self) -> None:
        """life_state=DEAD → can_act False regardless of awareness."""
        _awareness_capability()
        self.vitals.life_state = CharacterLifeState.DEAD
        self.vitals.save(update_fields=["life_state"])
        self.assertFalse(can_act(self.character.sheet_data))

    def test_awareness_zeroed_cannot_act(self) -> None:
        """Unconscious zeroes awareness → can_act False even though not dead."""
        condition = _make_unconscious_condition()
        apply_condition(target=self.character, condition=condition)
        self.assertFalse(can_act(self.character.sheet_data))


class DeclareActionCapabilityGatingTests(FightSetup, TestCase):
    """declare_action eligibility now gates on can_act, not vitals.status."""

    @classmethod
    def setUpTestData(cls) -> None:
        seed_doubling_ladder()
        cls.effect_type_attack = EffectTypeFactory(name="Attack", base_power=20)
        cls.gift = GiftFactory()

    def test_unconscious_character_cannot_declare(self) -> None:
        """An Unconscious (awareness=0) participant cannot declare an action."""
        participant, opponent = self.participant, self.opponent
        condition = _make_unconscious_condition()
        apply_condition(target=participant.character_sheet.character, condition=condition)

        technique = TechniqueFactory(gift=self.gift, effect_type=self.effect_type_attack)
        with self.assertRaisesRegex(ValueError, "You are in no state to act"):
            declare_action(
                participant,
                focused_action=technique,
                focused_category=ActionCategory.PHYSICAL,
                effort_level=EffortLevel.MEDIUM,
                focused_opponent_target=opponent,
            )

    @tag("regression")
    def test_unconscious_character_cannot_declare_a_helping_or_social_maneuver(self) -> None:
        """Regression for #ISSUE_TBD. Each was accepted: only a dead character was refused."""
        fight = self.new_fight(pcs=2)
        participant, ally = fight.participants
        opponent = fight.opponents[0]
        character = participant.character_sheet.character
        apply_condition(target=character, condition=_make_unconscious_condition())

        declarations = {
            "cover": partial(declare_cover, participant, ally),
            "demoralize": partial(declare_demoralize, participant, opponent),
            "interpose": partial(declare_interpose, participant, ally),
            "parley": partial(declare_parley, participant, opponent),
            "rally": partial(declare_rally, participant, ally),
            "succor": partial(declare_succor, participant, ally),
            "taunt": partial(declare_taunt, participant, opponent),
            "use item": partial(declare_use_item, participant, ItemInstanceFactory()),
        }
        for name, declaration in declarations.items():
            with self.subTest(declaration=name):
                with self.assertRaises(ValueError) as caught:
                    declaration()
                self.assertEqual(str(caught.exception), NO_STATE)
        # The seam telnet and the web share: the player reads the same sentence.
        told = dispatch_player_action(
            character,
            ActionRef(backend=ActionBackend.REGISTRY, registry_key="combat_interpose"),
            {"ally_participant_id": ally.pk},
        )
        self.assertEqual(told.detail.message, NO_STATE)
        self.assertFalse(CombatRoundAction.objects.filter(participant=participant).exists())

    @tag("regression")
    def test_unconscious_bystander_is_not_seated_by_a_taunt_or_a_rally(self) -> None:
        """Regression for #ISSUE_TBD. She joined the fight and her maneuver was declared."""
        bystander = CharacterSheetFactory()
        apply_condition(target=bystander.character, condition=_make_unconscious_condition())

        joins = {
            "rally": partial(join_and_declare_rally, self.encounter, bystander, self.participant),
            "taunt": partial(join_and_declare_taunt, self.encounter, bystander, self.opponent),
        }
        for name, join in joins.items():
            with self.subTest(join=name):
                with self.assertRaises(ValueError) as caught:
                    join()
                self.assertEqual(str(caught.exception), NO_STATE)
                self.assertFalse(
                    CombatParticipant.objects.filter(character_sheet=bystander).exists()
                )

    def test_conscious_character_can_declare(self) -> None:
        """An ALIVE + aware participant declares normally (sanity baseline)."""
        _awareness_capability()
        participant, opponent = self.participant, self.opponent

        technique = TechniqueFactory(gift=self.gift, effect_type=self.effect_type_attack)
        action = declare_action(
            participant,
            focused_action=technique,
            focused_category=ActionCategory.PHYSICAL,
            effort_level=EffortLevel.MEDIUM,
            focused_opponent_target=opponent,
        )
        self.assertEqual(action.focused_action_id, technique.pk)


@tag("postgres")
class DeclareActionDyingTests(FightSetup, SeededLevelLadderMixin, TestCase):
    """A dying-but-conscious character (Bleeding-Out, awareness intact) can still declare.

    Bleeding-Out is progressive → apply_condition uses PG DISTINCT ON → @tag('postgres').
    """

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.effect_type_attack = EffectTypeFactory(name="Attack", base_power=20)
        cls.gift = GiftFactory()

    def test_dying_conscious_character_can_declare(self) -> None:
        """Bleeding-Out does NOT impair awareness → can_act True → declaration succeeds."""
        _awareness_capability()
        participant, opponent = self.participant, self.opponent

        bleed_out = BleedingOutConditionFactory()
        # Entry stage so apply_condition can set current_stage on a progressive template.
        ConditionStageFactory(
            condition=bleed_out,
            stage_order=1,
            name="Bleeding",
            rounds_to_next=None,
        )
        result = apply_condition(
            target=participant.character_sheet.character,
            condition=bleed_out,
        )
        self.assertTrue(result.success)
        self.assertEqual(bleed_out.name, BLEED_OUT_SEED_TEMPLATE_NAME)

        technique = TechniqueFactory(gift=self.gift, effect_type=self.effect_type_attack)
        action = declare_action(
            participant,
            focused_action=technique,
            focused_category=ActionCategory.PHYSICAL,
            effort_level=EffortLevel.MEDIUM,
            focused_opponent_target=opponent,
        )
        self.assertEqual(action.focused_action_id, technique.pk)
