"""absorb_pool / reflect_damage find their condition by field, not by name (#4572).

A barrier or reflect condition staff name anything else must still work; the
shipped "Aegis Field" / "Mirror Ward" rows are just the default spelling.

* ``absorb_pool`` designates any active instance of the bearer holding a buffer
  (``absorb_remaining > 0``).
* ``reflect_damage`` and ``blink_dodge`` designate an instance whose template carries a
  reactive trigger whose flow calls the handler, the same data ``protective_flavor``
  reads.

The bearer may be an NPC opponent's body (a CombatOpponent objectdb), not only a PC.
"""

from django.test import TestCase

from flows.constants import EventName
from flows.consts import FlowActionChoices
from flows.events.payloads import DamagePreApplyPayload, DamageSource
from flows.factories import (
    FlowDefinitionFactory,
    FlowStepDefinitionFactory,
    TriggerDefinitionFactory,
)
from world.areas.positioning.factories import ObjectPositionFactory, PositionFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.factories import CheckTypeFactory
from world.checks.test_helpers import force_check_outcome
from world.combat.damage_source import classify_source
from world.combat.factories import CombatOpponentFactory
from world.combat.interpose_content import MELEE_DEFENSE_CHECK_TYPE_NAME
from world.combat.test_helpers import seed_damage_levels
from world.conditions.constants import (
    BLINK_CONDITION_NAME,
    FORCE_FIELD_CONDITION_NAME,
    REFLECT_CONDITION_NAME,
)
from world.conditions.factories import ConditionInstanceFactory, ConditionTemplateFactory
from world.conditions.models import ConditionInstance, ConditionTemplate
from world.magic.effect_palette_content import ensure_force_field_content, ensure_reflect_content
from world.magic.factories import CharacterAnimaFactory
from world.magic.services.effect_handlers import (
    BLINK_DODGE_HANDLER_PATH,
    REFLECT_DAMAGE_HANDLER_PATH,
    absorb_pool,
    blink_dodge,
    reflect_damage,
)
from world.traits.factories import CheckOutcomeFactory


def _bearer():
    bearer = CharacterSheetFactory().character
    anima = CharacterAnimaFactory(character=bearer.sheet_data, current=10, maximum=10)
    return bearer, anima


def _ward_template(name: str, handler_path: str, *, cost: int = 2):
    """A ward called *name*: a template whose trigger flow calls *handler_path*."""
    template = ConditionTemplateFactory(name=name, reactive_anima_cost=cost)
    flow = FlowDefinitionFactory()
    FlowStepDefinitionFactory(
        flow=flow,
        action=FlowActionChoices.CALL_SERVICE_FUNCTION,
        variable_name=handler_path,
    )
    template.reactive_triggers.add(
        TriggerDefinitionFactory(flow_definition=flow, event_name=EventName.DAMAGE_PRE_APPLY)
    )
    return template


def _reflect_template(name: str):
    """A reflect ward called *name*: a template whose trigger flow calls reflect_damage."""
    return _ward_template(name, REFLECT_DAMAGE_HANDLER_PATH)


class AbsorbPoolDesignatesByBufferTests(TestCase):
    def test_barrier_with_a_different_name_still_absorbs(self) -> None:
        bearer, anima = _bearer()
        template = ConditionTemplateFactory(name="Moonlit Bulwark", reactive_anima_cost=1)
        instance = ConditionInstanceFactory(condition=template, target=bearer, absorb_remaining=20)
        payload = DamagePreApplyPayload(
            target=bearer,
            amount=15,
            damage_type=None,
            source=DamageSource(type="environment", ref=None),
        )

        absorb_pool(payload=payload)

        self.assertEqual(payload.amount, 0)
        instance.refresh_from_db()
        self.assertEqual(instance.absorb_remaining, 5)
        anima.refresh_from_db()
        self.assertEqual(anima.current, 9)

    def test_npc_opponent_bearer_absorbs(self) -> None:
        npc = CombatOpponentFactory().objectdb
        template = ConditionTemplateFactory(name="Hide Of Stone", reactive_anima_cost=0)
        instance = ConditionInstanceFactory(condition=template, target=npc, absorb_remaining=12)
        payload = DamagePreApplyPayload(
            target=npc,
            amount=15,
            damage_type=None,
            source=DamageSource(type="environment", ref=None),
        )

        absorb_pool(payload=payload)

        self.assertEqual(payload.amount, 3)
        # The 12-point buffer is spent, so the barrier ends.
        self.assertFalse(ConditionInstance.objects.filter(pk=instance.pk).exists())

    def test_shipped_aegis_field_still_absorbs(self) -> None:
        bearer, _anima = _bearer()
        ensure_force_field_content()
        template = ConditionTemplate.objects.get(name=FORCE_FIELD_CONDITION_NAME)
        instance = ConditionInstanceFactory(condition=template, target=bearer, absorb_remaining=20)
        payload = DamagePreApplyPayload(
            target=bearer,
            amount=8,
            damage_type=None,
            source=DamageSource(type="environment", ref=None),
        )

        absorb_pool(payload=payload)

        self.assertEqual(payload.amount, 0)
        instance.refresh_from_db()
        self.assertLess(instance.absorb_remaining, 20)

    def test_oldest_buffer_drains_first_regardless_of_name(self) -> None:
        bearer, _anima = _bearer()
        older = ConditionInstanceFactory(
            condition=ConditionTemplateFactory(name="Older Veil", reactive_anima_cost=0),
            target=bearer,
            absorb_remaining=10,
        )
        newer = ConditionInstanceFactory(
            condition=ConditionTemplateFactory(name=FORCE_FIELD_CONDITION_NAME),
            target=bearer,
            absorb_remaining=10,
        )
        payload = DamagePreApplyPayload(
            target=bearer,
            amount=4,
            damage_type=None,
            source=DamageSource(type="environment", ref=None),
        )

        absorb_pool(payload=payload)

        older.refresh_from_db()
        newer.refresh_from_db()
        self.assertEqual(older.absorb_remaining, 6)
        self.assertEqual(newer.absorb_remaining, 10)

    def test_resolved_or_empty_buffers_are_ignored(self) -> None:
        bearer, _anima = _bearer()
        template = ConditionTemplateFactory(name="Spent Veil", reactive_anima_cost=0)
        ConditionInstanceFactory(condition=template, target=bearer, absorb_remaining=0)
        payload = DamagePreApplyPayload(
            target=bearer,
            amount=9,
            damage_type=None,
            source=DamageSource(type="environment", ref=None),
        )

        absorb_pool(payload=payload)

        self.assertEqual(payload.amount, 9)
        self.assertEqual(ConditionInstance.objects.filter(target=bearer).count(), 1)


class ReflectDamageDesignatesByTriggerTests(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_damage_levels()  # a reflected blow is flat: its level is read back (#5424)

    def test_reflect_ward_with_a_different_name_still_reflects(self) -> None:
        bearer, anima = _bearer()
        ConditionInstanceFactory(condition=_reflect_template("Silver Rebuke"), target=bearer)
        opponent = CombatOpponentFactory(health=50, soak_value=0)
        payload = DamagePreApplyPayload(
            target=bearer,
            amount=20,
            damage_type=None,
            source=classify_source(opponent),
        )

        reflect_damage(payload=payload)

        self.assertEqual(payload.amount, 0)
        opponent.refresh_from_db()
        self.assertLess(opponent.health, 50)  # the bounce lands, less what its toughness takes
        anima.refresh_from_db()
        self.assertEqual(anima.current, 8)

    def test_npc_opponent_bearer_reflects(self) -> None:
        """A reflect ward on an NPC body (no anima) zeroes the blow when it is free."""
        npc = CombatOpponentFactory().objectdb
        ConditionInstanceFactory(
            condition=_ward_template("Thorned Hide", REFLECT_DAMAGE_HANDLER_PATH, cost=0),
            target=npc,
        )
        payload = DamagePreApplyPayload(
            target=npc,
            amount=20,
            damage_type=None,
            source=DamageSource(type="environment", ref=None),
        )

        reflect_damage(payload=payload)

        self.assertEqual(payload.amount, 0)

    def test_shipped_mirror_ward_still_reflects(self) -> None:
        bearer, _anima = _bearer()
        ensure_reflect_content()
        template = ConditionTemplate.objects.get(name=REFLECT_CONDITION_NAME)
        ConditionInstanceFactory(condition=template, target=bearer)
        opponent = CombatOpponentFactory(health=50, soak_value=0)
        payload = DamagePreApplyPayload(
            target=bearer,
            amount=20,
            damage_type=None,
            source=classify_source(opponent),
        )

        reflect_damage(payload=payload)

        self.assertEqual(payload.amount, 0)
        opponent.refresh_from_db()
        self.assertLess(opponent.health, 50)

    def test_template_named_mirror_ward_without_the_trigger_does_not_reflect(self) -> None:
        """The name alone no longer designates a reflect ward."""
        bearer, anima = _bearer()
        template = ConditionTemplateFactory(name=REFLECT_CONDITION_NAME, reactive_anima_cost=2)
        ConditionInstanceFactory(condition=template, target=bearer)
        opponent = CombatOpponentFactory(health=50, soak_value=0)
        payload = DamagePreApplyPayload(
            target=bearer,
            amount=20,
            damage_type=None,
            source=classify_source(opponent),
        )

        reflect_damage(payload=payload)

        self.assertEqual(payload.amount, 20)
        opponent.refresh_from_db()
        self.assertEqual(opponent.health, 50)
        anima.refresh_from_db()
        self.assertEqual(anima.current, 10)


class BlinkDodgeDesignatesByTriggerTests(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_damage_levels()  # the ward rolls a defense at the hazard's level (#5424)
        CheckTypeFactory(name=MELEE_DEFENSE_CHECK_TYPE_NAME)

    def test_blink_ward_with_a_different_name_still_dodges(self) -> None:
        pos_a = PositionFactory()
        PositionFactory(room=pos_a.room)
        bearer = ObjectPositionFactory(position=pos_a).objectdb
        sheet = CharacterSheetFactory(character=bearer)
        anima = CharacterAnimaFactory(character=sheet, current=10, maximum=10)
        ConditionInstanceFactory(
            condition=_ward_template("Veil Step", BLINK_DODGE_HANDLER_PATH), target=bearer
        )
        payload = DamagePreApplyPayload(
            target=bearer,
            amount=15,
            damage_type=None,
            source=DamageSource(type="environment", ref=None),
        )

        with force_check_outcome(CheckOutcomeFactory(name="Success", success_level=1)):
            blink_dodge(payload=payload)

        self.assertEqual(payload.amount, 0)
        anima.refresh_from_db()
        self.assertEqual(anima.current, 8)

    def test_template_named_phase_step_without_the_trigger_does_not_dodge(self) -> None:
        bearer, anima = _bearer()
        template = ConditionTemplateFactory(name=BLINK_CONDITION_NAME, reactive_anima_cost=2)
        ConditionInstanceFactory(condition=template, target=bearer)
        payload = DamagePreApplyPayload(
            target=bearer,
            amount=15,
            damage_type=None,
            source=DamageSource(type="environment", ref=None),
        )

        blink_dodge(payload=payload)

        self.assertEqual(payload.amount, 15)
        anima.refresh_from_db()
        self.assertEqual(anima.current, 10)
