"""Read-only context on the Volatile object kind page (#4154): pure reads, no writes.

- ``pool_lines``: the detonation pool's consequences, by outcome tier, each with its
  effects on one line, from the same merge the draw uses
  (``actions.services.get_effective_consequences``).
- ``placed_now``: how many objects carry the property, in how many rooms, and how many
  situation templates place a challenge that lists it.
"""

from __future__ import annotations

from dataclasses import dataclass

from actions.models import ConsequencePool
from actions.services import get_effective_consequences
from world.checks.constants import EffectType
from world.checks.models import ConsequenceEffect
from world.mechanics.models import ObjectProperty, Property, SituationTemplate

_EDGE_EFFECTS = (EffectType.SEVER_EDGE, EffectType.CONNECT_EDGE)


@dataclass(frozen=True)
class PoolLine:
    """One consequence of the pool: its outcome tier, what it does, and its narration."""

    tier: str
    effects: tuple[str, ...]
    narration: str


@dataclass(frozen=True)
class PlacedNow:
    """Where a property is used today."""

    objects: int
    rooms: int
    situations: int


def effect_summary(effect: ConsequenceEffect) -> str:
    """One effect as a short phrase: "Deal Damage 12 fire", "Add Property Burning"."""
    parts = [effect.get_effect_type_display()]
    if effect.damage_amount is not None:
        parts.append(str(effect.damage_amount))
    if effect.damage_type_id:
        parts.append(effect.damage_type.name)
    if effect.condition_template_id:
        parts.append(effect.condition_template.name)
    if effect.property_id:
        parts.append(effect.property.name)
    if effect.distinction_id:
        parts.append(effect.distinction.name)
    if effect.effect_type in _EDGE_EFFECTS and effect.position_name:
        parts.append(f"{effect.position_name} - {effect.position_name_b}")
    elif effect.position_name:
        parts.append(effect.position_name)
    return " ".join(parts)


def pool_lines(pool: ConsequencePool | None) -> list[PoolLine]:
    """The pool's consequences, best outcome tier first; two queries after the merge."""
    if pool is None:
        return []
    weighted = sorted(
        get_effective_consequences(pool),
        key=lambda item: (-item.consequence.outcome_tier.success_level, item.consequence.label),
    )
    effects: dict[int, list[str]] = {}
    for effect in (
        ConsequenceEffect.objects.filter(consequence_id__in=[w.consequence.pk for w in weighted])
        .select_related("damage_type", "condition_template", "property", "distinction")
        .order_by("consequence_id", "execution_order", "pk")
    ):
        effects.setdefault(effect.consequence_id, []).append(effect_summary(effect))
    return [
        PoolLine(
            tier=item.consequence.outcome_tier.name,
            effects=tuple(effects.get(item.consequence.pk, ())),
            narration=item.consequence.label,
        )
        for item in weighted
    ]


def placed_now(prop: Property | None) -> PlacedNow:
    """Objects carrying ``prop``, the rooms they stand in, and situation templates using it.

    A situation template uses the property when one of its challenge templates lists it
    (``ChallengeTemplateProperty``), which is how a placed challenge gets its properties.
    """
    if prop is None:
        return PlacedNow(0, 0, 0)
    carriers = ObjectProperty.objects.filter(property=prop)
    rooms = (
        carriers.exclude(object__db_location__isnull=True)
        .values("object__db_location")
        .distinct()
        .count()
    )
    situations = (
        SituationTemplate.objects.filter(challenges__challenge_template_properties__property=prop)
        .distinct()
        .count()
    )
    return PlacedNow(objects=carriers.count(), rooms=rooms, situations=situations)


def _count(number: int, noun: str) -> str:
    return f"{number} {noun}{'' if number == 1 else 's'}"


def placed_text(placed: PlacedNow) -> str:
    """ "2 objects in 1 room - 1 situation template" (a middle dot between the parts)."""
    return (
        f"{_count(placed.objects, 'object')} in {_count(placed.rooms, 'room')}"
        f" · {_count(placed.situations, 'situation template')}"
    )
