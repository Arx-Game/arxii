"""Test-only helpers for the combat damage pipeline (#5424). NOT a production code path."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from world.combat.services import CombatTechniqueResolver


def seed_damage_levels() -> None:
    """The level tables a hit's damage is read from (#5424), which a test database lacks."""
    from evennia.utils.idmapper.models import flush_cache

    from world.seeds.modifier_values import seed_modifier_value_tables

    seed_modifier_value_tables()
    flush_cache()


def damage_dealt_by(resolver: CombatTechniqueResolver, outcome: str = "Success") -> list:
    """The damage results of the resolver's cast with every roll landing as ``outcome``.

    Runs the steps ``__call__`` runs for damage: the attack roll against each target, then
    each landed target's impact roll and damage. A cast with no target rolls nothing.
    """
    from world.checks.test_helpers import force_every_check_outcome
    from world.traits.services import ensure_canonical_check_outcome

    with force_every_check_outcome(ensure_canonical_check_outcome(outcome)):
        inputs = resolver._offense_inputs()
        target = resolver.action.focused_opponent_target
        targets = resolver._resolved_opponent_targets()
        attack = resolver._roll_against(inputs, target) if target is not None else None
        attacks = resolver._attack_rolls(inputs, attack, targets) if attack is not None else {}
        return resolver._apply_damage(
            attacks=attacks, targets=targets, inputs=inputs, check_result=attack
        )
