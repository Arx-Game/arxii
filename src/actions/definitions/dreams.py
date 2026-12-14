"""Dream realm actions — sleep, dreamwalk, descend, ascend (#2290)."""

from dataclasses import dataclass
from typing import Any, ClassVar

from actions.base import Action
from actions.types import ActionContext, ActionResult, TargetType

_NO_SHEET_MSG = "You have no character sheet."


@dataclass
class SleepAction(Action):
    """Voluntarily sleep.

    Applies the Sleeping condition (capability-zeroing, same as Unconscious
    but voluntary). Sleep alone is rest: the character's perception relocates
    to the dream space only while she also holds a condition marked as opening
    the dream side (#5381, ``perceives_dreamside()``).

    The first Sleep of an in-character day wipes fatigue, when the character
    is not in a fight (#5381, ``world.fatigue.services.wipe_fatigue_on_sleep``).
    Any other Sleep only sleeps. The wipe is for a character who is asleep: when
    the Sleeping condition did not land (another condition prevents it), nothing
    is wiped and the day's wipe is not used up.
    """

    key: str = "sleep"
    name: str = "Sleep"
    icon: str = "moon"
    category: str = "vitals"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: Any,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from django.core.exceptions import ObjectDoesNotExist  # noqa: PLC0415

        from world.conditions.models import ConditionTemplate  # noqa: PLC0415
        from world.conditions.services import apply_condition, has_condition  # noqa: PLC0415
        from world.fatigue.services import wipe_fatigue_on_sleep  # noqa: PLC0415
        from world.vitals.constants import SLEEPING_CONDITION_NAME  # noqa: PLC0415

        try:
            sheet = actor.sheet_data
        except (AttributeError, ObjectDoesNotExist):
            return ActionResult(success=False, message=_NO_SHEET_MSG)
        if sheet is None:
            return ActionResult(success=False, message=_NO_SHEET_MSG)

        template = ConditionTemplate.objects.filter(name=SLEEPING_CONDITION_NAME).first()
        if template is None:
            return ActionResult(
                success=False,
                message="The dream realm is not yet available.",
            )

        apply_condition(target=actor, condition=template)
        if has_condition(actor, template):
            wipe_fatigue_on_sleep(sheet)
        return ActionResult(success=True, message="You drift into sleep...")


@dataclass
class DescendAction(Action):
    """Descend from a dream reflection into the deep dreaming (#2290).

    Moves the character's ObjectDB to the dream reflection's descent_target
    room. Requires the character to be dreamside (Unconscious, or Sleeping while
    a condition opens the dream side for her, #5381).
    """

    key: str = "descend"
    name: str = "Descend"
    icon: str = "arrow-down"
    category: str = "magic"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: Any,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from django.core.exceptions import ObjectDoesNotExist  # noqa: PLC0415

        from world.dreams.models import DreamReflection  # noqa: PLC0415
        from world.magic.services.resonance_environment import (  # noqa: PLC0415
            refresh_resonance_alignment,
        )
        from world.vitals.services import perceives_dreamside  # noqa: PLC0415

        try:
            sheet = actor.sheet_data
        except (AttributeError, ObjectDoesNotExist):
            return ActionResult(success=False, message=_NO_SHEET_MSG)
        if sheet is None:
            return ActionResult(success=False, message=_NO_SHEET_MSG)
        if not perceives_dreamside(sheet):
            return ActionResult(success=False, message="You must be dreaming to descend.")

        # Find the dream reflection for the character's current room
        reflection = DreamReflection.objects.for_waking_room(actor.location)
        if reflection is None or reflection.descent_target is None:
            return ActionResult(
                success=False,
                message="There is no deeper dream to descend into from here.",
            )

        actor.location = reflection.descent_target.objectdb
        actor.save(update_fields=["db_location"])
        # A direct location write runs no ``at_post_move`` (#3771).
        refresh_resonance_alignment(character_sheet=sheet)
        return ActionResult(
            success=True,
            message="You sink deeper into the dream...",
        )


@dataclass
class AscendAction(Action):
    """Ascend from the deep dreaming back to a dream reflection (#2290).

    Returns the character to the dream room of the nearest active reflection
    whose descent_target matches their current location.
    """

    key: str = "ascend"
    name: str = "Ascend"
    icon: str = "arrow-up"
    category: str = "magic"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: Any,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.dreams.models import DreamReflection  # noqa: PLC0415
        from world.magic.services.resonance_environment import (  # noqa: PLC0415
            refresh_resonance_alignment,
        )

        # Find the reflection whose descent_target is the character's current room
        reflection = DreamReflection.objects.filter(
            descent_target_id=actor.location.pk,
            is_active=True,
        ).first()
        if reflection is None:
            return ActionResult(
                success=False,
                message="You cannot find your way back from here.",
            )

        actor.location = reflection.dream_room.objectdb
        actor.save(update_fields=["db_location"])
        # A direct location write runs no ``at_post_move`` (#3771).
        sheet = actor.character_sheet
        if sheet is not None:
            refresh_resonance_alignment(character_sheet=sheet)
        return ActionResult(
            success=True,
            message="You rise back toward the surface of the dream...",
        )


def _dreamer_named(actor: Any, target: Any, persona_id: int | None) -> tuple[Any, str | None, bool]:
    """``(character, the name asked for, reached)`` for whom a dreamwalk names.

    The web names a dreamer by a face or a number, from anywhere. One who shows another
    face is answered as anybody elsewhere is: not ``reached``, and called what was asked
    for (#5403). ``reached`` dreamers carry no asked name.
    """
    from actions.target_resolution import character_for_web_ref  # noqa: PLC0415
    from world.character_sheets.models import CharacterSheet  # noqa: PLC0415
    from world.scenes.known_faces import contact_face  # noqa: PLC0415
    from world.scenes.name_search import face_reaches  # noqa: PLC0415
    from world.scenes.real_person import character_behind  # noqa: PLC0415

    if persona_id is not None:
        face = contact_face(persona_id)
        if face is None:
            return None, None, False
        if face_reaches(actor, face):
            return character_behind(face), None, True
        return character_behind(face), face.name, False
    if not isinstance(target, int):  # telnet hands over the character it searched
        return target, None, True
    character = character_for_web_ref(actor, object_id=target)
    if character is not None:
        return character, None, True
    sheet = CharacterSheet.objects.filter(pk=target).first()
    if sheet is None:
        return None, None, False
    return sheet.character, sheet.character.key, False


@dataclass
class DreamwalkAction(Action):
    """Travel to a bonded dreamer's dreamspace (#2290).

    Gated by existing relationship infrastructure: the dreamer must have a
    RELATIONSHIP_TRACK or RELATIONSHIP_CAPSTONE thread to the target, or an
    active soul tether bond. Characters sleeping in the same physical room
    share a dreamspace automatically (no dreamwalk needed).

    On success, the dreamer's perception relocates to the target's dream
    room. A ``DreamwalkPresence`` row anchors the walker to the host
    *sheet* (#3003) rather than stashing a destination; the escape lever
    (``wake there`` — wake at the target's location instead of own body's)
    resolves the destination dynamically from the host's current location
    at wake time, so it still follows the host if they've moved.
    """

    # A dreamer is named from anywhere; ``execute`` answers a face not worn now.
    persona_target_kwargs: ClassVar[frozenset[str]] = frozenset()
    key: str = "dreamwalk"
    name: str = "Dreamwalk"
    icon: str = "wind"
    category: str = "magic"
    target_type: TargetType = TargetType.SINGLE

    def execute(  # noqa: C901
        self,
        actor: Any,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from django.core.exceptions import ObjectDoesNotExist  # noqa: PLC0415

        from world.dreams.services import (  # noqa: PLC0415
            announce_dreamwalk_arrival,
            get_dream_space,
            has_dream_bond,
            start_dreamwalk,
        )
        from world.vitals.services import perceives_dreamside  # noqa: PLC0415

        try:
            sheet = actor.sheet_data
        except (AttributeError, ObjectDoesNotExist):
            return ActionResult(success=False, message=_NO_SHEET_MSG)
        if sheet is None:
            return ActionResult(success=False, message=_NO_SHEET_MSG)

        # Must be dreamside to dreamwalk
        if not perceives_dreamside(sheet):
            return ActionResult(
                success=False,
                message="You must be dreaming to dreamwalk.",
            )

        # Resolve the target character. Telnet passes an already-resolved
        # ObjectDB; the web dispatcher's websocket resolver never touches a
        # bare ``target`` kwarg (only ``<field>_id`` names route through
        # ``_resolve_registry_kwargs``), and co-location-scoped visibility
        # (``_is_visible_to``/``can_perceive``) is the wrong gate here anyway —
        # a dreamwalk target is by definition NOT co-located (see the
        # same-room short-circuit below). So resolve a plain pk ourselves,
        # mirroring ``_resolve_room()`` (definitions/locations.py:92-100)
        # rather than declaring ``objectdb_target_kwargs``.
        persona_id = kwargs.get("target_persona_id")
        target = kwargs.get("target")
        if persona_id is None and target is None:
            return ActionResult(success=False, message="Dreamwalk to whom?")
        target, asked_name, reached = _dreamer_named(actor, target, persona_id)
        if target is None:
            return ActionResult(success=False, message="You cannot find that person in the dream.")

        try:
            target_sheet = target.sheet_data
        except (AttributeError, ObjectDoesNotExist):
            target_sheet = None
        if target_sheet is None:
            return ActionResult(success=False, message="You cannot find that person in the dream.")

        # Target must also be dreamside
        name = asked_name or target.get_display_name(actor)
        if not perceives_dreamside(target_sheet):
            return ActionResult(success=False, message=f"{name} is not dreaming.")

        # Check for same room (no dreamwalk needed)
        if reached and actor.location == target.location:
            return ActionResult(
                success=False,
                message=(
                    f"You are already sharing a dreamspace with {target.get_display_name(actor)}."
                ),
            )

        # Gate: check for RELATIONSHIP_TRACK/CAPSTONE thread or soul tether
        if not has_dream_bond(sheet, target_sheet):
            return ActionResult(
                success=False,
                message="You have no bond strong enough to reach that person in dreams.",
            )

        # Relocate perception to the target's dream room
        target_dream_room = get_dream_space(room=target.location)
        if target_dream_room is None:
            return ActionResult(
                success=False,
                message="You cannot find their dream.",
            )

        # Anchor the walker's perception to the target's dreamspace (#3003) —
        # the presence row is the escape lever ``wake`` reads via end_dreamwalk().
        start_dreamwalk(dreamer=sheet, host=target_sheet)
        announce_dreamwalk_arrival(sheet)

        return ActionResult(
            success=True,
            message=f"You dreamwalk toward {name}...",
        )
