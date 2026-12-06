"""Idempotent seed for Charm/Calm condition content (#1590).

Mirrors ``ensure_poison_content``: ``get_or_create`` the Charm category
(``alters_behavior=True`` — the flag combat consults for allegiance) and the
Charmed/Calm templates. Called at the same startup-seed point as poison.

``conditions.ConditionCategory``/``ConditionTemplate`` are content-repo-owned
(#2698) — looked up rather than invented unless ``SEED_SAMPLE_CONTENT`` is on.
"""

from __future__ import annotations

from world.conditions.constants import (
    CALM_CONDITION_NAME,
    CHARM_CONDITION_NAME,
    Allegiance,
    BreakFreeMode,
    DurationType,
)
from world.conditions.models import ConditionCategory, ConditionTemplate
from world.seeds.sample_content import authored_or_sample


def ensure_charm_content() -> None:
    """Idempotently seed the Charm category + Charmed/Calm templates (#1590)."""
    category = authored_or_sample(
        ConditionCategory,
        {
            "description": "Compulsion/charm effects that alter an NPC's behavior.",
            "is_negative": True,
            "alters_behavior": True,
        },
        name="Charm",
    )
    authored_or_sample(
        ConditionTemplate,
        {
            "category": category,
            "description": "Charmed into fighting for the caster.",
            "default_duration_type": DurationType.ROUNDS,
            "default_duration_value": 3,
            "is_stackable": False,
            "can_be_dispelled": True,
            "break_free_mode": BreakFreeMode.SELF_INITIATED,
            "sets_allegiance": Allegiance.ALLY_OF_CASTER,
        },
        name=CHARM_CONDITION_NAME,
    )
    authored_or_sample(
        ConditionTemplate,
        {
            "category": category,
            # The owner's wording (2026-12-06). An existing row is never rewritten here
            # (``authored_or_sample`` returns it as it is), so on a database that already
            # holds Calm, staff change the description in the admin.
            "description": "Calmed down and no longer aggressive.",
            "default_duration_type": DurationType.ROUNDS,
            "default_duration_value": 3,
            "is_stackable": False,
            "can_be_dispelled": True,
            "break_free_mode": BreakFreeMode.SELF_INITIATED,
            "sets_allegiance": Allegiance.NEUTRAL,
        },
        name=CALM_CONDITION_NAME,
    )
