"""Tests for reflect_damage handler + bypass_pre_apply loop guard (#1584).

SQLite-safe: bypass_pre_apply=True skips the only DAMAGE_PRE_APPLY emit;
the rest is plain health arithmetic (no DISTINCT ON). Direct factory
construction throughout — no apply_condition calls.

Four cases:
  1. Primary bounce: ENEMY CombatOpponent attacker → payload.amount==0,
     opponent health drops by the reflected amount, anima cost debited.
  2. Fizzle: anima.current < reactive_anima_cost → amount unchanged,
     opponent health unchanged.
  3. Unresolvable source: classify_source(None) → payload.amount==0,
     no crash, nothing else damaged.
  4. Loop safety: attacker ALSO carries Mirror Ward → exactly one health
     drop, call returns normally (bypass_pre_apply prevents re-emit).
"""

from django.test import TestCase

from flows.constants import EventName
from flows.consts import FlowActionChoices
from flows.events.payloads import DamagePreApplyPayload
from flows.factories import (
    FlowDefinitionFactory,
    FlowStepDefinitionFactory,
    TriggerDefinitionFactory,
)
from world.character_sheets.factories import CharacterSheetFactory
from world.combat.damage_source import classify_source
from world.combat.factories import CombatOpponentFactory
from world.conditions.constants import REFLECT_CONDITION_NAME
from world.conditions.factories import ConditionInstanceFactory, ConditionTemplateFactory
from world.magic.factories import CharacterAnimaFactory
from world.magic.services.effect_handlers import REFLECT_DAMAGE_HANDLER_PATH, reflect_damage


def _make_reflect_template(*, reactive_anima_cost: int = 2):
    """Return a ConditionTemplate seeded as Mirror Ward.

    ``reflect_damage`` designates the reflecting instance by the template's reactive
    trigger (a flow step calling the handler), so the template carries one.
    """
    template = ConditionTemplateFactory(
        name=REFLECT_CONDITION_NAME,
        reactive_anima_cost=reactive_anima_cost,
    )
    flow = FlowDefinitionFactory()
    FlowStepDefinitionFactory(
        flow=flow,
        action=FlowActionChoices.CALL_SERVICE_FUNCTION,
        variable_name=REFLECT_DAMAGE_HANDLER_PATH,
    )
    template.reactive_triggers.add(
        TriggerDefinitionFactory(flow_definition=flow, event_name=EventName.DAMAGE_PRE_APPLY)
    )
    return template


def _make_bearer(*, anima_current: int = 10, reactive_anima_cost: int = 2):
    """Return (bearer ObjectDB, CharacterAnima, ConditionInstance) for the reflector."""
    bearer = CharacterSheetFactory().character
    anima = CharacterAnimaFactory(character=bearer.sheet_data, current=anima_current, maximum=10)
    template = _make_reflect_template(reactive_anima_cost=reactive_anima_cost)
    instance = ConditionInstanceFactory(condition=template, target=bearer)
    return bearer, anima, instance


class ReflectDamagePrimaryBounceTests(TestCase):
    """Primary bounce: NPC attacker → payload zeroed, opponent health drops."""

    def test_bounce_zeroes_payload_and_debits_opponent_health(self) -> None:
        """20 incoming from a MOOK → payload.amount==0, and the 20 lands on the opponent.

        It meets the opponent's own toughness (level 1): 20 reads as damage level 2.16, and a gap
        of 1.16 takes 23.4 percent off. 20 x 0.766 is 15.3.
        """
        bearer, _anima, _instance = _make_bearer(anima_current=10, reactive_anima_cost=2)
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
        self.assertEqual(opponent.health, 50 - 15)

    def test_anima_cost_debited_on_successful_reflect(self) -> None:
        """Reactive anima cost is debited when reflect fires."""
        bearer, anima, _instance = _make_bearer(anima_current=10, reactive_anima_cost=2)
        opponent = CombatOpponentFactory(health=50, soak_value=0)

        payload = DamagePreApplyPayload(
            target=bearer,
            amount=20,
            damage_type=None,
            source=classify_source(opponent),
        )

        reflect_damage(payload=payload)

        anima.refresh_from_db()
        self.assertEqual(anima.current, 8)  # 10 - 2


class ReflectDamageFizzleTests(TestCase):
    """Fizzle: anima insufficient → nothing changes."""

    def test_fizzle_when_anima_below_cost(self) -> None:
        """anima.current < reactive_anima_cost → amount unchanged, opponent health unchanged."""
        bearer, _anima, _instance = _make_bearer(anima_current=1, reactive_anima_cost=2)
        opponent = CombatOpponentFactory(health=50, soak_value=0)

        payload = DamagePreApplyPayload(
            target=bearer,
            amount=20,
            damage_type=None,
            source=classify_source(opponent),
        )

        reflect_damage(payload=payload)

        self.assertEqual(payload.amount, 20)  # unchanged — fizzle
        opponent.refresh_from_db()
        self.assertEqual(opponent.health, 50)  # unchanged


class ReflectDamageUnresolvableSourceTests(TestCase):
    """Unresolvable source: payload is zeroed, nothing else damaged."""

    def test_environment_source_zeroes_amount_no_crash(self) -> None:
        """classify_source(None) → type='environment', ref=None → payload.amount==0, no crash."""
        bearer, _anima, _instance = _make_bearer(anima_current=10, reactive_anima_cost=2)

        payload = DamagePreApplyPayload(
            target=bearer,
            amount=20,
            damage_type=None,
            source=classify_source(None),
        )

        # Must not raise; nothing external should be damaged.
        reflect_damage(payload=payload)

        self.assertEqual(payload.amount, 0)

    def test_zero_amount_guard_returns_early(self) -> None:
        """payload.amount == 0 → immediate return; no cost deducted."""
        bearer, anima, _instance = _make_bearer(anima_current=10, reactive_anima_cost=2)
        opponent = CombatOpponentFactory(health=50, soak_value=0)

        payload = DamagePreApplyPayload(
            target=bearer,
            amount=0,
            damage_type=None,
            source=classify_source(opponent),
        )

        reflect_damage(payload=payload)

        self.assertEqual(payload.amount, 0)
        anima.refresh_from_db()
        self.assertEqual(anima.current, 10)  # unchanged — early return
        opponent.refresh_from_db()
        self.assertEqual(opponent.health, 50)  # unchanged


class ReflectDamageLoopSafetyTests(TestCase):
    """Loop safety: bypass_pre_apply=True prevents re-emit on the attacker."""

    def test_bounce_is_not_re_reflected_when_attacker_has_mirror_ward(self) -> None:
        """Opponent with Mirror Ward: health drops exactly once; call returns normally.

        bypass_pre_apply=True on the apply_damage_to_opponent call skips
        DAMAGE_PRE_APPLY for the attacker, so the opponent's own reflect
        condition never fires — no infinite recursion, exactly one health drop.
        """
        bearer, _anima, _instance = _make_bearer(anima_current=10, reactive_anima_cost=2)
        opponent = CombatOpponentFactory(health=50, soak_value=0)

        # Give the opponent its own Mirror Ward condition on its objectdb.
        attacker_template = _make_reflect_template(reactive_anima_cost=2)
        ConditionInstanceFactory(condition=attacker_template, target=opponent.objectdb)

        payload = DamagePreApplyPayload(
            target=bearer,
            amount=20,
            damage_type=None,
            source=classify_source(opponent),
        )

        # Should not raise and should not recurse.
        reflect_damage(payload=payload)

        self.assertEqual(payload.amount, 0)
        opponent.refresh_from_db()
        # Health drops exactly once (the 20 through toughness is 15) — not recursed or re-bounced.
        self.assertEqual(opponent.health, 50 - 15)
