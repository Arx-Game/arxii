"""Declaring and routing redirects away from a target."""

from __future__ import annotations

from typing import TYPE_CHECKING

from world.combat.constants import OpponentStatus
from world.combat.models import CombatEncounter, CombatOpponent

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from world.magic.services.cast_observation import CastAudience
    from world.mechanics.models import ObjectProperty


def _validate_redirect_declaration(
    encounter: CombatEncounter,
    redirect_opponent_target: CombatOpponent | None,
    redirect_object_target: ObjectDB | None,  # noqa: OBJECTDB_PARAM
) -> None:
    """Validate a redirect declaration's destination kwargs (#2210).

    Extracted from :func:`declare_interpose` to keep its complexity in check.
    Mutually exclusive; each populated kwarg is validated against the
    encounter it's being declared into. Both ``None`` ("away") needs no
    validation.
    """
    from world.mechanics.services import volatile_object_property  # noqa: PLC0415

    if redirect_opponent_target is not None and redirect_object_target is not None:
        msg = "Cannot interpose: choose at most one redirect destination."
        raise ValueError(msg)

    if redirect_opponent_target is not None and (
        redirect_opponent_target.encounter_id != encounter.pk
        or redirect_opponent_target.status != OpponentStatus.ACTIVE
    ):
        msg = "Redirect target must be an active opponent in this encounter."
        raise ValueError(msg)

    if redirect_object_target is not None:
        if redirect_object_target.db_location_id != encounter.room_id:
            msg = "Redirect target must be an object in the encounter room."
            raise ValueError(msg)
        if volatile_object_property(redirect_object_target) is None:
            msg = "Redirect target is not volatile."
            raise ValueError(msg)


def _redirect_away(
    encounter: CombatEncounter, interposer_label: str, *, audience: CastAudience
) -> None:
    """Broadcast the "away" redirect outcome — a silent deflection, no target hit.

    ``interposer_label`` is the face the guardian presents (``_resolve_technique_redirect``).
    ``audience`` is who noticed her cast the guard; everyone else reads the same event with
    nobody named (#5659).
    """
    from world.combat.interaction_services import broadcast_action_outcome  # noqa: PLC0415

    broadcast_action_outcome(
        encounter=encounter,
        narration=f"{interposer_label} turns the blow aside — it goes wide, harming no one.",
        audience=audience,
        unattributed_narration="The blow turns aside and goes wide, harming no one.",
    )


def _redirect_to_object(  # noqa: PLR0913 - the guardian, the object and who saw it done
    encounter: CombatEncounter,
    interposer: ObjectDB,  # noqa: OBJECTDB_PARAM
    interposer_label: str,
    obj: ObjectDB,  # noqa: OBJECTDB_PARAM
    obj_property: ObjectProperty,
    *,
    audience: CastAudience,
) -> None:
    """Detonate the declared volatile object through the shared detonation service (#4154).

    Untiered: every consequence in the object's pool fires, and its damage reaches the
    enemies at the object's spot only. The blast skips each enemy's pre-apply band (the
    redirect's loop guard) and credits no one (``from_redirect``); the guardian is still
    the effects' source and a legend award's participant. An object with no ``Position``
    (shouldn't happen for a volatile object placed in a room with staged positions, but a
    defensive guard) degrades to "away" rather than firing at "everyone in the room."
    """
    from world.areas.positioning.services import position_of  # noqa: PLC0415
    from world.character_sheets.models import CharacterSheet  # noqa: PLC0415
    from world.combat.services.detonation import detonate_volatile_object  # noqa: PLC0415

    if position_of(obj) is None:
        _redirect_away(encounter, interposer_label, audience=audience)
        return

    # A character's sheet shares its ObjectDB's pk.
    detonate_volatile_object(
        encounter,
        obj_property,
        outcome_tier=None,
        actor_label=interposer_label,
        setter_sheet=CharacterSheet.objects.filter(pk=interposer.pk).first(),
        from_redirect=True,
        audience=audience,
    )
