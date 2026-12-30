"""The drink seam (#2852): advance Intoxicated, roll the pass-out, queue the morning.

One function owns the whole drunk arc so every alcohol/drug item is pure
content (an ``INTOXICATE`` consequence effect with a potency): ``imbibe``
applies or advances the staged ``Intoxicated`` condition, and past the
Blackout threshold each further drink rolls the existing stamina check —
failure lands the built ``Unconscious`` condition (wake rolls, deadlines,
bystander rules all inherited) plus ``Hungover`` for the morning after.
"""

from __future__ import annotations

from dataclasses import dataclass
import logging
from typing import TYPE_CHECKING

from world.conditions.intoxication_content import (
    HUNGOVER_CONDITION_NAME,
    INTOXICATED_CONDITION_NAME,
    PASS_OUT_SEVERITY_THRESHOLD,
    PASS_OUT_TENTHS_PER_SEVERITY,
)

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from world.conditions.models import ConditionTemplate
    from world.magic.models import Technique

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ImbibeResult:
    """Outcome of one drink."""

    applied: bool
    severity: int
    passed_out: bool
    description: str


def imbibe(  # noqa: PLR0913 - one keyword per part of a dose
    character: ObjectDB,
    *,
    potency: int,
    condition_template: ConditionTemplate | None = None,
    source_character: ObjectDB | None = None,  # noqa: OBJECTDB_PARAM
    source_technique: Technique | None = None,
    modifier_level: int | None = None,
) -> ImbibeResult:
    """One dose of *potency* for *character* (#2852; substances #2862).

    ``condition_template`` selects which staged intoxicant ladder advances —
    None keeps alcohol's ``Intoxicated``. The pass-out roll fires only when
    the ladder actually reaches the pass-out threshold (Dusted does; Hazed
    tops out at Blissed and can never drop anyone). ``source_character`` is who gave
    somebody else the dose; an intoxicant that can end in death names them (#5664).
    ``modifier_level`` is the level the dose counts at, and a stronger one raises it (#6100).
    """
    from world.conditions.models import ConditionTemplate  # noqa: PLC0415

    if potency <= 0:
        return ImbibeResult(False, 0, False, "The drink has no bite at all.")
    template = condition_template
    if template is None:
        template = ConditionTemplate.objects.filter(name=INTOXICATED_CONDITION_NAME).first()
    if template is None:
        logger.warning("Intoxicant template missing; dose had no effect.")
        return ImbibeResult(False, 0, False, "The drink has no effect.")
    severity = _take_dose(
        character,
        template,
        potency=potency,
        source_character=source_character,
        source_technique=source_technique,
        modifier_level=modifier_level,
    )
    if severity is None:
        return ImbibeResult(False, 0, False, "The drink has no effect.")
    passed_out = False
    if (
        severity >= PASS_OUT_SEVERITY_THRESHOLD
        and _ladder_reaches_pass_out(template)
        and not _stomach_holds(character, severity)
    ):
        passed_out = True
        _pass_out(character, modifier_level)
    description = (
        "The world folds up and puts itself away."
        if passed_out
        else f"The drink lands (severity {severity})."
    )
    return ImbibeResult(True, severity, passed_out, description)


def _take_dose(  # noqa: PLR0913 - one keyword per part of a dose
    character: ObjectDB,
    template: ConditionTemplate,
    *,
    potency: int,
    source_character: ObjectDB | None,
    source_technique: Technique | None,
    modifier_level: int | None,
) -> int | None:
    """Apply or advance the intoxicant and return the severity, or None if nothing landed."""
    from world.conditions.services import (  # noqa: PLC0415
        advance_condition_severity,
        apply_condition,
        can_end_in_death,
        claim_as_source,
        get_active_conditions,
    )

    active = None
    for instance in get_active_conditions(character):
        if instance.condition_id == template.pk:
            active = instance
            break
    if active is None:
        # Each dose takes exactly one of these two branches, so the drinker's build rate
        # for the intoxicant (#5381) scales it once. The severity is read back off the
        # instance because the build rate, or a resist, may have changed what landed.
        harms = source_character is not None and can_end_in_death(template)
        applied = apply_condition(
            character,
            template,
            severity=potency,
            source_character=source_character if harms else None,
            source_technique=source_technique if harms else None,
            modifier_level=modifier_level,
        )
        if applied.instance is None:
            return None
        return applied.instance.severity
    advance_condition_severity(active, potency)
    active.refresh_from_db()
    if claim_as_source(active, source_character, source_technique=source_technique):
        active.save(update_fields=["source_character", "source_persona", "source_technique"])
    if modifier_level is not None and modifier_level > (active.modifier_level or 0):
        active.modifier_level = modifier_level
        active.save(update_fields=["modifier_level"])
    return active.severity


def _ladder_reaches_pass_out(template: ConditionTemplate) -> bool:
    """Whether this intoxicant's staged ladder climbs to the pass-out depth."""
    return template.stages.filter(severity_threshold__gte=PASS_OUT_SEVERITY_THRESHOLD).exists()


def _stomach_holds(character: ObjectDB, severity: int) -> bool:
    """The stamina pass-out roll. Fail-open when the check isn't provisioned.

    Normal at the scene's level, harder for each severity past the threshold (#5405).
    """
    from actions.constants import ActionCategory  # noqa: PLC0415
    from world.checks.gm_words import normal_plus_tenths  # noqa: PLC0415
    from world.checks.services import perform_check  # noqa: PLC0415
    from world.fatigue.services import _ensure_endurance_check_type  # noqa: PLC0415
    from world.scenes.level_services import level_for_character_scene  # noqa: PLC0415

    check_type = _ensure_endurance_check_type(ActionCategory.PHYSICAL)
    if check_type is None:
        logger.warning("Stamina endurance check unavailable; the drinker stays up.")
        return True
    level = level_for_character_scene(character)
    excess = max(0, severity - PASS_OUT_SEVERITY_THRESHOLD)
    difficulty = normal_plus_tenths(PASS_OUT_TENTHS_PER_SEVERITY * excess, level)
    result = perform_check(character, check_type, difficulty)
    return result.success_level > 0


def _pass_out(character: ObjectDB, modifier_level: int | None) -> None:
    """Drop the drinker: the built Unconscious machinery + Hungover queued."""
    from world.conditions.constants import UNCONSCIOUS_CONDITION_NAME  # noqa: PLC0415
    from world.conditions.models import ConditionTemplate  # noqa: PLC0415
    from world.conditions.services import apply_condition  # noqa: PLC0415

    for name in (UNCONSCIOUS_CONDITION_NAME, HUNGOVER_CONDITION_NAME):
        template = ConditionTemplate.objects.filter(name=name).first()
        if template is None:
            logger.warning("%s template missing; pass-out incomplete.", name)
            continue
        apply_condition(
            character,
            template,
            severity=1,
            source_character=character,
            modifier_level=modifier_level,
        )
    character.msg("|rThe last drink is too much. You fall to the floor.|n")
    location = character.location
    if location is not None:
        location.msg_contents(
            "{name} sways twice and then falls to the floor, dead drunk.",
            mapping={"name": character},
            exclude=[character],
        )
