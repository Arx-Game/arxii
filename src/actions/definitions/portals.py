"""Portal anchor lifecycle actions — install/dissolve (#2222).

Two thin REGISTRY actions wrapping ``world.magic.services.portal_travel``'s
``install_portal_anchor``/``dissolve_portal_anchor``. Kept out of ``movement.py``, which holds
the way through (``TravelAction``). Both act on the actor's CURRENT room (mirrors the Sanctum
family's "installation in room" shape, `actions/definitions/sanctum.py`). Each declares its
inputs, so telnet (`commands/portals.py`) and the web are read by the same rules.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from actions.base import Action
from actions.errors import (
    NOT_IN_ROOM_MESSAGE,
    TARGET_MISSING_MESSAGE,
    TARGET_UNAVAILABLE_MESSAGE,
)
from actions.inputs.kinds import InputKind, Record, Text
from actions.inputs.shapes import NamedRow, Shape, best_named
from actions.kwarg_parsing import id_kwarg
from actions.types import ActionResult, TargetType
from world.magic.exceptions import (
    PortalAnchorDissolveNotAllowed,
    PortalAnchorFundsInsufficient,
    PortalAnchorKindAlreadyInstalled,
    PortalAnchorStandingRequired,
)
from world.magic.models import PortalAnchor, PortalAnchorKind

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB


_MSG_NO_ACTIVE_CHARACTER = "No active character."

_INSTALL_EXC = (
    PortalAnchorStandingRequired,
    PortalAnchorKindAlreadyInstalled,
    PortalAnchorFundsInsufficient,
)


def _all_kinds(_actor: ObjectDB) -> Any:  # noqa: OBJECTDB_PARAM - the acting character
    # A gate that any Gifted character can use is staff's to place (#6274).
    return PortalAnchorKind.objects.filter(gifted_anima_cost__isnull=True)


# A kind of portal anchor a player can install, by its name (any case, else the start of one)
# or its number.
ANCHOR_KIND = NamedRow(PortalAnchorKind, _all_kinds)


def anchors_in_room(location: Any) -> list[PortalAnchor]:
    """Active ``PortalAnchor`` rows a player could dissolve in *location*'s room, or ``[]``.

    A gate that any Gifted character can use is staff's to remove, whoever owns the room
    (#6274).

    Shared by ``DissolvePortalAnchorAction`` and the ``AnchorHere`` shape so the room lookup
    lives in one place (mirrors ``sanctum_in_room`` in `actions/definitions/sanctum.py`).
    """
    from evennia_extensions.models import RoomProfile  # noqa: PLC0415

    if location is None:
        return []
    room_profile = RoomProfile.objects.filter(objectdb=location).first()
    if room_profile is None:
        return []
    return list(
        PortalAnchor.objects.active()
        .filter(room_profile=room_profile, kind__gifted_anima_cost__isnull=True)
        .select_related("kind")
    )


@dataclass(frozen=True)
class AnchorHere(Shape):
    """An active portal anchor installed in the actor's room, named by its kind.

    The value is the ``PortalAnchor``. The web sends its number under ``<name>_id``.
    """

    needs_room: ClassVar[bool] = True

    def admits(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
        value: object,
        bound: dict[str, Any],
    ) -> bool:
        return isinstance(value, PortalAnchor) and any(
            each.pk == value.pk for each in anchors_in_room(actor.location)
        )

    def named(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
        text: str,
        bound: dict[str, Any],
    ) -> list[Any]:
        return best_named(text, anchors_in_room(actor.location), lambda each: [each.kind.name])

    def offered(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
        bound: dict[str, Any],
    ) -> list[Any] | None:
        return anchors_in_room(actor.location)

    def lookup_id(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
        raw_id: object,
        suffix: str = "id",
    ) -> object | None:
        anchor_id = id_kwarg(raw_id)
        return next(
            (each for each in anchors_in_room(actor.location) if each.pk == anchor_id), None
        )


@dataclass
class PortalAnchorActionBase(Action):
    """Shared base for the two portal-anchor lifecycle verbs."""

    key: str = ""
    name: str = ""
    icon: str = ""
    category: str = "magic"
    target_type: TargetType = TargetType.SELF

    def _persona(self, actor: ObjectDB) -> Any:
        from django.core.exceptions import ObjectDoesNotExist  # noqa: PLC0415

        from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

        try:
            sheet = actor.sheet_data
        except (AttributeError, ObjectDoesNotExist):
            return None
        return active_persona_for_sheet(sheet)

    @staticmethod
    def _fail(message: str) -> ActionResult:
        return ActionResult(success=False, message=message)


@dataclass
class InstallPortalAnchorAction(PortalAnchorActionBase):
    """Install a portal anchor of a given kind in the actor's current room.

    inputs:
        kind: the ``PortalAnchorKind`` (the web sends ``kind_id``).
        name: what the anchor is called.
    """

    key: str = "portal_anchor_install"
    name: str = "Install Portal Anchor"
    icon: str = "door-open"

    inputs: ClassVar[dict[str, InputKind]] = {"kind": Record(ANCHOR_KIND), "name": Text()}

    def execute(self, actor: ObjectDB, context: Any = None, **kwargs: Any) -> ActionResult:
        from world.magic.services.portal_travel import install_portal_anchor  # noqa: PLC0415

        persona = self._persona(actor)
        if persona is None:
            return self._fail(_MSG_NO_ACTIVE_CHARACTER)

        room = actor.location
        if room is None:
            return self._fail(NOT_IN_ROOM_MESSAGE)

        try:
            anchor = install_portal_anchor(persona, room, kwargs["kind"], kwargs["name"].strip())
        except _INSTALL_EXC as exc:
            return self._fail(exc.user_message)

        return ActionResult(
            success=True,
            message=f"You install {anchor.name} here.",
            data={"anchor_id": anchor.pk, "kind_id": anchor.kind_id},
        )


@dataclass
class DissolvePortalAnchorAction(PortalAnchorActionBase):
    """Dissolve a portal anchor in the actor's current room (owner-gated, no refund).

    inputs:
        anchor: an active anchor of this room, named by its kind (the web sends
            ``anchor_id``). Left out, it is the sole active anchor of the room; a room with
            several asks which.
    """

    key: str = "portal_anchor_dissolve"
    name: str = "Dissolve Portal Anchor"
    icon: str = "door-closed"

    inputs: ClassVar[dict[str, InputKind]] = {"anchor": Record(AnchorHere(), optional=True)}

    def execute(self, actor: ObjectDB, context: Any = None, **kwargs: Any) -> ActionResult:
        from world.magic.services.portal_travel import dissolve_portal_anchor  # noqa: PLC0415

        persona = self._persona(actor)
        if persona is None:
            return self._fail(_MSG_NO_ACTIVE_CHARACTER)

        anchor = kwargs.get("anchor")
        if anchor is None:
            candidates = anchors_in_room(actor.location)
            if not candidates:
                return self._fail(TARGET_UNAVAILABLE_MESSAGE)
            if len(candidates) > 1:
                return self._fail(TARGET_MISSING_MESSAGE)
            anchor = candidates[0]

        try:
            dissolve_portal_anchor(persona, anchor)
        except PortalAnchorDissolveNotAllowed as exc:
            return self._fail(exc.user_message)

        return ActionResult(
            success=True,
            message=f"{anchor.name} dissolves.",
            data={"anchor_id": anchor.pk},
        )
