from typing import TYPE_CHECKING

from world.forms.constants import VOLUNTARY_TRANSFORMATION_CAUSES

if TYPE_CHECKING:
    from world.character_sheets.models import CharacterSheet
    from world.forms.constants import TransformationCause
    from world.forms.models import ActiveAlternateSelf, AlternateSelf

SCALE = 10


def trigger_transformation(
    sheet: "CharacterSheet",
    alt: "AlternateSelf",
    *,
    cause: "TransformationCause",
    instance_value: float = 1.0,
) -> "ActiveAlternateSelf":
    """Cause-path seam for assuming an alternate self.

    All non-voluntary assumption paths (technique, trigger, command invocation)
    flow through this function so audits and per-instance variance are applied
    consistently. ``cause`` says why the transformation happened (#5347). A voluntary cause
    (``VOLUNTARY_TRANSFORMATION_CAUSES``: command, technique, audere) is her own choice, so
    when she was not already wearing the self and it names an ``assumption_act``, she is paid
    that act through the normal gain (an act worth 0 pays nothing). A forced change (the moon,
    a flow's reaction) pays nothing.

    The maintainer's rule (2026-11-29): "It'd be the -action- of transforming that is Abyssal:
    choosing to turn into her Dark Self is an Abyssal act - she owns that choice. What the
    Dark Self -does- may not contaminate her, but letting herself transform does."

    Args:
        sheet: the character assuming the alt-self.
        alt: the ``AlternateSelf`` grant being assumed.
        cause: why the transformation happened.
        instance_value: per-instance multiplier for the granted stat-suite
            (default 1.0 = no scaling).

    Returns:
        The ``ActiveAlternateSelf`` row created or updated by the assumption.
    """
    # Lazy import to avoid a circular dependency with the services package.
    from world.forms.models import ActiveAlternateSelf  # noqa: PLC0415
    from world.forms.services import assume_alternate_self  # noqa: PLC0415

    # An act worth 0 pays nothing (and is not an error): the gain refuses a zero amount, and
    # the self has already been assumed by the time it would.
    pays = (
        cause in VOLUNTARY_TRANSFORMATION_CAUSES
        and alt.assumption_act_id is not None
        and alt.assumption_act.amount > 0
    )
    # Re-assuming the self she already wears is a no-op, so it pays nothing either.
    already_worn = (
        pays and ActiveAlternateSelf.objects.filter(character=sheet, alternate_self=alt).exists()
    )
    active = assume_alternate_self(sheet, alt, instance_value=instance_value)
    if pays and not already_worn:
        from world.magic.services.fall_redemption import (  # noqa: PLC0415
            grant_compromise_resonance,
        )

        grant_compromise_resonance(sheet, alt.assumption_act)
    return active
