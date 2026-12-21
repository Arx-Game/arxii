"""Conjured Barrier challenge seed (#4606).

A spell-made wall gates its edge with an instance of the "Conjured Barrier"
:class:`~world.mechanics.models.ChallengeTemplate` (``create_obstacle`` mints it by
name), so anyone may climb over or break through it (ADR-0109). Without the
template a Barricade cast fails, so the row is seeded here and listed on the
Required content dashboard.

One approach, a capability matched to a property the challenge holds:

* **Climb Over** — the ``traversal`` capability against ``elevated`` ("Ascend").

It rolls the Athletics check the "security" cluster composes. A clean success
resolves the challenge for everyone (DESTROY), which opens the wall: the walker
rule reads an inactive gate as open (``edge_blocks_crossing``).

Breaking through is damage, not an approach (#5350): the wall's prop holds the
``BARRIER_DURABILITY_PROPERTY_NAME`` property, which carries a ``PropertyDurability`` row,
so a strike at it takes from its pool (``strike_thing``) and the blow that empties the pool
resolves the challenge the same way.

The challenge, its properties, capabilities, applications and approaches are
content-repo-owned (#2698), so every row is looked up through
``authored_or_sample`` and invented only under ``SEED_SAMPLE_CONTENT``. Safe to
call repeatedly.
"""

from world.areas.positioning.constants import CONJURED_BARRIER_CHALLENGE_NAME
from world.checks.models import CheckCategory, CheckType, Consequence
from world.conditions.models import CapabilityType
from world.mechanics.constants import (
    DEFAULT_DURABILITY_PROPERTY_NAME,
    ChallengeType,
    ResolutionType,
)
from world.mechanics.models import (
    Application,
    ChallengeApproach,
    ChallengeCategory,
    ChallengeTemplate,
    ChallengeTemplateConsequence,
    ChallengeTemplateProperty,
    Property,
    PropertyCategory,
    PropertyDurability,
)
from world.seeds.sample_content import authored_or_sample
from world.traits.models import CheckOutcome

# 45 points (the old Normal band) converts to level 2 (#5093).
_BARRIER_SEVERITY_LEVEL: int = 2
_BARRIER_CHECK_TYPE_NAME: str = "Athletics"

#: The property the wall's prop holds; its value is the wall's toughness level.
BARRIER_DURABILITY_PROPERTY_NAME: str = "Conjured Barrier"

#: The property category the barrier's and the default durability's properties sit in.
PHYSICAL_PROPERTY_CATEGORY_NAME: str = "Physical"

# (property name, property category, capability, application, approach, fiction)
_BARRIER_APPROACHES: tuple[tuple[str, str, str, str, str, str], ...] = (
    (
        "elevated",
        "Environmental",
        "traversal",
        "Ascend",
        "Climb Over",
        "You find holds in the conjured wall and haul yourself over the top.",
    ),
)


def _ensure_destroy_on_success(template: ChallengeTemplate) -> None:
    """Link a SUCCESS-tier DESTROY consequence: getting past opens the wall for all."""
    success, _ = CheckOutcome.objects.get_or_create(
        name="Success",
        defaults={"description": "The action succeeds cleanly.", "success_level": 1},
    )
    consequence, _ = Consequence.objects.get_or_create(
        outcome_tier=success,
        label="The wall is passed",
        defaults={
            "mechanical_description": "The conjured wall no longer bars the way.",
            "weight": 1,
            "character_loss": False,
        },
    )
    ChallengeTemplateConsequence.objects.get_or_create(
        challenge_template=template,
        consequence=consequence,
        defaults={"resolution_type": ResolutionType.DESTROY},
    )


#: The toughness level a sample "Unreinforced Thing" gets (a placeholder; staff set the real one).
DEFAULT_DURABILITY_SAMPLE_LEVEL: int = 1


def ensure_default_durability_content() -> None:
    """Idempotently seed the default durability (#5350): the property whose durability row is
    how tough a thing with none of its own is, so nothing is unbreakable. The level is a
    placeholder that staff set; an authored row is left as it is."""
    physical = authored_or_sample(PropertyCategory, {}, name=PHYSICAL_PROPERTY_CATEGORY_NAME)
    if physical is None:
        return
    prop = authored_or_sample(
        Property, {"category": physical}, name=DEFAULT_DURABILITY_PROPERTY_NAME
    )
    if prop is None:
        return
    authored_or_sample(
        PropertyDurability,
        {"default_level": DEFAULT_DURABILITY_SAMPLE_LEVEL},
        property=prop,
    )


def ensure_conjured_barrier_content() -> None:
    """Idempotently seed the "Conjured Barrier" challenge, its approach and its durability."""
    ensure_default_durability_content()
    category = authored_or_sample(
        ChallengeCategory,
        {"description": "Physical obstacles and structures."},
        name="Physical",
    )
    if category is None:
        return
    template = authored_or_sample(
        ChallengeTemplate,
        {
            "description_template": "A conjured wall bars the way.",
            "severity_level": _BARRIER_SEVERITY_LEVEL,
            "goal": "Get past the conjured wall.",
            "category": category,
            "challenge_type": ChallengeType.INHIBITOR,
        },
        name=CONJURED_BARRIER_CHALLENGE_NAME,
    )
    if template is None:
        return
    _ensure_destroy_on_success(template)

    check_category = authored_or_sample(CheckCategory, {}, name="Physical")
    check_type = (
        authored_or_sample(CheckType, {}, name=_BARRIER_CHECK_TYPE_NAME, category=check_category)
        if check_category is not None
        else None
    )
    for (
        prop_name,
        prop_category,
        capability_name,
        app_name,
        display,
        fiction,
    ) in _BARRIER_APPROACHES:
        property_category = authored_or_sample(PropertyCategory, {}, name=prop_category)
        if property_category is None:
            continue
        prop = authored_or_sample(Property, {"category": property_category}, name=prop_name)
        if prop is None:
            continue
        # The challenge holds the property so the approach surfaces in
        # _match_approaches (offered iff the challenge carries the target property).
        ChallengeTemplateProperty.objects.get_or_create(
            challenge_template=template, property=prop, defaults={"value": 1}
        )
        capability = authored_or_sample(CapabilityType, {}, name=capability_name)
        if capability is None:
            continue
        application = authored_or_sample(
            Application, {}, name=app_name, capability=capability, target_property=prop
        )
        if application is None or check_type is None:
            continue
        authored_or_sample(
            ChallengeApproach,
            {"check_type": check_type, "display_name": display, "custom_description": fiction},
            challenge_template=template,
            application=application,
        )
    physical = authored_or_sample(PropertyCategory, {}, name=PHYSICAL_PROPERTY_CATEGORY_NAME)
    if physical is None:
        return
    durable = authored_or_sample(
        Property, {"category": physical}, name=BARRIER_DURABILITY_PROPERTY_NAME
    )
    if durable is not None:
        PropertyDurability.objects.get_or_create(property=durable)
