"""Player-facing room actions — the room-editor MVP seam (#1470) + the Room Builder (#670).

``RoomEditAction`` lets a room's **owner or tenant** edit the room they're
standing in (or targeting via ``room_id``): its display name, description, and
public/private listing (#2452 widened this from owner-only). It is the single
seam both telnet (``CmdManageRoom``) and the web (action-dispatch +
``RoomEditorPanel``) call. Owner-or-tenant standing is gated by
``IsRoomTenantPrerequisite``; the write + the public-toggle guard live in
``world.locations.services.set_room_display_data``.

The Room Builder actions (#670) follow the same shape: thin dispatch over
``world.buildings.room_services`` / ``world.locations.services``, permission
re-checked in the service, per-operation prerequisites (owner structural /
tenant redescribe — relationship, not lifecycle). Structural success messages
carry the space budget (``Space: used/total``) per the ratified UX.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from evennia.objects.models import ObjectDB

from actions.base import Action
from actions.constants import ActionCategory
from actions.definitions.magic_shapes import AnyResonance
from actions.errors import NOT_IN_ROOM_MESSAGE
from actions.inputs.kinds import (
    Choice,
    Flag,
    IdUnder,
    InputKind,
    Number,
    Record,
    Target,
    Text,
    sent_as,
)
from actions.inputs.shapes import FaceScope, KnownFace, Shape, best_named
from actions.kwarg_parsing import id_kwarg
from actions.prerequisites import (
    HasCharacterSheetPrerequisite,
    IsRoomOwnerPrerequisite,
    IsRoomTenantPrerequisite,
    IsRoomTrusteePrerequisite,
    Prerequisite,
)
from actions.types import ActionResult, PersonInput, TargetType
from evennia_extensions.services.exits import is_unfound_secret, unfound_secret_exits
from world.locations.constants import RoomListing

_NOT_PART_OF_BUILDING_MESSAGE = "This room isn't part of a building."
_NOT_IN_ROOM_MESSAGE = NOT_IN_ROOM_MESSAGE
EXIT_TYPECLASS = "typeclasses.exits.Exit"

if TYPE_CHECKING:
    from actions.types import ActionContext


@dataclass
class RoomEditAction(Action):
    """Owner or tenant edits the room they're standing in: name, description,
    public/private (#2452).

    Operates on ``actor.location`` (the room the actor is in), or the resolved
    ``room_id`` when the web canvas supplies one. Each field is optional — only
    those supplied are changed.
    """

    key: str = "edit_room"
    name: str = "Edit Room"
    icon: str = "home"

    inputs: ClassVar[dict[str, InputKind]] = {
        "name": Text(optional=True),
        "description": Text(optional=True),
    }
    category: str = "locations"
    action_category: ActionCategory = ActionCategory.PHYSICAL
    target_type: TargetType = TargetType.SELF

    def get_prerequisites(self) -> list[Prerequisite]:
        return [IsRoomTenantPrerequisite()]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.locations.services import (  # noqa: PLC0415
            RoomEditError,
            set_room_display_data,
        )
        from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

        room = _resolve_room(actor, kwargs)
        if room is None:
            return ActionResult(success=False, message=_no_room_message(kwargs))
        persona = active_persona_for_sheet(actor.sheet_data)
        try:
            set_room_display_data(
                room=room,
                persona=persona,
                name=kwargs.get("name"),
                description=kwargs.get("description"),
                is_public=kwargs.get("is_public"),
            )
        except RoomEditError as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(success=True, message="Room updated.")


@dataclass
class PurchaseBuildingAction(Action):
    """Buy a listed Building with coin (#2991). Kwarg: ``listing_id``.

    No ownership prerequisite — the buyer is *becoming* the owner; funds and
    listing-availability are checked service-side by ``purchase_building``.
    """

    key: str = "purchase_building"
    name: str = "Purchase Building"
    icon: str = "key"
    category: str = "locations"
    action_category: ActionCategory = ActionCategory.PHYSICAL
    target_type: TargetType = TargetType.SELF

    def get_prerequisites(self) -> list[Prerequisite]:
        return [HasCharacterSheetPrerequisite()]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.buildings.models import BuildingListing  # noqa: PLC0415
        from world.buildings.services import (  # noqa: PLC0415
            BuildingPurchaseError,
            purchase_building,
        )

        listing = (
            BuildingListing.objects.filter(pk=kwargs.get("listing_id"))
            .select_related("building")
            .first()
        )
        if listing is None:
            return ActionResult(success=False, message="No such building listing.")
        try:
            purchase_building(persona=_persona_for(actor), listing=listing)
        except BuildingPurchaseError as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(
            success=True,
            message=f"You purchase {listing.building} for {listing.price_coppers} coppers.",
        )


def _persona_for(actor: ObjectDB):
    from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

    return active_persona_for_sheet(actor.sheet_data)


def _resolve_room(actor: ObjectDB, kwargs: dict[str, Any]) -> ObjectDB | None:
    """The action's anchor room: explicit ``room_id`` (web canvas) else ``actor.location``."""
    from evennia_extensions.models import RoomProfile  # noqa: PLC0415

    room_id = kwargs.get("room_id")
    if room_id:
        profile = RoomProfile.objects.filter(objectdb_id=room_id).select_related("objectdb").first()
        return profile.objectdb if profile else None
    return actor.location


def _no_room_message(kwargs: dict[str, Any]) -> str:
    return "No such room." if kwargs.get("room_id") else _NOT_IN_ROOM_MESSAGE


def _budget_suffix(room: ObjectDB) -> str:
    """``Space: used/total`` for the room's building — every structural reply carries it."""
    from world.buildings.room_services import building_for_room, space_used  # noqa: PLC0415

    building = building_for_room(room)
    if building is None:
        return ""
    return f" Space: {space_used(building)}/{building.space_budget}."


def _anchor(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
    bound: dict[str, Any],
) -> ObjectDB | None:
    """The room a verb works on: the one the web named (``room_id``), else where she stands."""
    room = bound.get("room")
    return room if room is not None else actor.location


def _building_of(room: ObjectDB | None) -> int | None:
    from evennia_extensions.models import RoomProfile  # noqa: PLC0415

    if room is None:
        return None
    try:
        return room.room_profile.area_id
    except RoomProfile.DoesNotExist:
        return None


@dataclass(frozen=True)
class AnchorRoom(Shape):
    """The room the web canvas names with ``room_id``. Never typed: a line works on the room
    she stands in."""

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        from evennia_extensions.models import RoomProfile  # noqa: PLC0415

        return isinstance(value, ObjectDB) and RoomProfile.objects.filter(pk=value.pk).exists()

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        return []

    def lookup_id(self, actor: ObjectDB, raw_id: object, suffix: str = "id") -> object | None:
        from evennia_extensions.models import RoomProfile  # noqa: PLC0415

        room_id = id_kwarg(raw_id)
        if room_id is None:
            return None
        profile = RoomProfile.objects.filter(objectdb_id=room_id).select_related("objectdb").first()
        return profile.objectdb if profile else None


@dataclass(frozen=True)
class RoomInBuilding(Shape):
    """A room of the same building as the one she works on, by name (or the start of one) or by
    the number the web sends."""

    @property
    def reads(self) -> tuple[str, ...]:
        return ("room",)

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        if not isinstance(value, ObjectDB):
            return False
        area_id = _building_of(_anchor(actor, bound))
        return area_id is not None and _building_of(value) == area_id

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        from evennia_extensions.models import RoomProfile  # noqa: PLC0415

        area_id = _building_of(_anchor(actor, bound))
        if area_id is None:
            return []
        rooms = [
            profile.objectdb
            for profile in RoomProfile.objects.filter(area_id=area_id).select_related("objectdb")
        ]
        return best_named(text, rooms, lambda room: [room.db_key])

    def lookup_id(self, actor: ObjectDB, raw_id: object, suffix: str = "id") -> object | None:
        return AnchorRoom().lookup_id(actor, raw_id, suffix)


@dataclass(frozen=True)
class ExitHere(Shape):
    """An exit out of the room she works on, by name (or the start of one) or by number.

    A secret exit she has not found is answered as if it were not there (#6300)."""

    @property
    def reads(self) -> tuple[str, ...]:
        return ("room",)

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        room = _anchor(actor, bound)
        return (
            isinstance(value, ObjectDB)
            and room is not None
            and value.db_typeclass_path == EXIT_TYPECLASS
            and value.db_location_id == room.pk
            and not is_unfound_secret(value, actor)
        )

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        room = _anchor(actor, bound)
        if room is None:
            return []
        unfound = unfound_secret_exits(room, actor)
        exits = [
            each
            for each in ObjectDB.objects.filter(db_typeclass_path=EXIT_TYPECLASS, db_location=room)
            if each not in unfound
        ]
        return best_named(text, exits, lambda each: [each.db_key])

    def lookup_id(self, actor: ObjectDB, raw_id: object, suffix: str = "id") -> object | None:
        exit_id = id_kwarg(raw_id)
        if exit_id is None:
            return None
        found = ObjectDB.objects.filter(pk=exit_id, db_typeclass_path=EXIT_TYPECLASS).first()
        return None if found is None or is_unfound_secret(found, actor) else found


@dataclass(frozen=True)
class SizeTier(Shape):
    """A room size tier by name (or the start of one)."""

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        from evennia_extensions.models import RoomSizeTier  # noqa: PLC0415

        return isinstance(value, RoomSizeTier)

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        from evennia_extensions.models import RoomSizeTier  # noqa: PLC0415

        return best_named(text, RoomSizeTier.objects.all(), lambda tier: [tier.name])

    def lookup_id(self, actor: ObjectDB, raw_id: object, suffix: str = "id") -> object | None:
        from evennia_extensions.models import RoomSizeTier  # noqa: PLC0415

        size_id = id_kwarg(raw_id)
        return None if size_id is None else RoomSizeTier.objects.filter(pk=size_id).first()


def _style_names(
    _actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character, unread here
    _bound: dict[str, Any],
) -> list[str]:
    from world.buildings.models import ArchitecturalStyle  # noqa: PLC0415

    return list(ArchitecturalStyle.objects.filter(is_active=True).values_list("name", flat=True))


def _fixture_kind_names(
    _actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character, unread here
    _bound: dict[str, Any],
) -> list[str]:
    from world.buildings.models import DecorationKind  # noqa: PLC0415

    return list(DecorationKind.objects.values_list("name", flat=True))


def _placed_fixture_names(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
    bound: dict[str, Any],
) -> list[str]:
    from world.buildings.models import RoomDecoration  # noqa: PLC0415

    room = _anchor(actor, bound)
    if room is None:
        return []
    return list(
        RoomDecoration.objects.filter(room_profile_id=room.pk).values_list("kind__name", flat=True)
    )


def _building_kind_names(
    _actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character, unread here
    _bound: dict[str, Any],
) -> list[str]:
    from world.buildings.models import BuildingKind  # noqa: PLC0415

    return list(BuildingKind.objects.values_list("name", flat=True))


@dataclass(frozen=True)
class CanonicalName(Shape):
    """One name out of a list the game reads (styles, fixture kinds, building kinds), found by
    the exact name (any case) or the start of one. The bound value is the name as the game
    spells it, so the action reads the same string it always has. With ``numbers`` a row's
    number is also taken as typed."""

    source: Callable[[ObjectDB, dict[str, Any]], list[str]]
    reading: tuple[str, ...] = ()
    numbers: bool = False

    @property
    def reads(self) -> tuple[str, ...]:
        return self.reading

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        if not isinstance(value, str) or not value.strip():
            return False
        if self.numbers and value.strip().isdigit():
            return True
        return value.strip().lower() in {name.lower() for name in self.source(actor, bound)}

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        typed = text.strip()
        if self.numbers and typed.isdigit():
            return [typed]
        return best_named(typed, sorted(set(self.source(actor, bound))), lambda name: [name])

    def lookup_id(self, actor: ObjectDB, raw_id: object, suffix: str = "id") -> object | None:
        return None


@dataclass(frozen=True)
class DirectionWord(Shape):
    """The direction an exit leads (``north``, ``up``, ``stairs``): any word, as typed; the
    building service decides whether it is one."""

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        return isinstance(value, str) and bool(value.strip())

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        return [text.strip()] if text.strip() else []

    def lookup_id(self, actor: ObjectDB, raw_id: object, suffix: str = "id") -> object | None:
        return None


@dataclass(frozen=True)
class DecorationTemplate(Shape):
    """A decoration project template, by name or number."""

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        from world.buildings.models import ProjectTemplate  # noqa: PLC0415

        return isinstance(value, ProjectTemplate)

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        from world.buildings.models import ProjectTemplate  # noqa: PLC0415

        typed = text.strip()
        found = list(ProjectTemplate.objects.filter(name__iexact=typed))
        if not found and typed.isdigit():
            found = list(ProjectTemplate.objects.filter(pk=int(typed)))
        return found

    def lookup_id(self, actor: ObjectDB, raw_id: object, suffix: str = "id") -> object | None:
        from world.buildings.models import ProjectTemplate  # noqa: PLC0415

        template_id = id_kwarg(raw_id)
        if template_id is None:
            return None
        return ProjectTemplate.objects.filter(pk=template_id).first()


def _persona_id_under(key: str) -> Callable[[Any], dict[str, Any]]:
    """A ``wire`` that writes the face a person input names under ``key`` (the number the web
    sends)."""

    def wire(value: Any) -> dict[str, Any]:
        return {key: value.persona.pk} if isinstance(value, PersonInput) else {}

    return wire


@dataclass
class _RoomBuilderAction(Action):
    """Shared shape for the structural verbs (#670): the owner's and a trustee's (#5829)."""

    category: str = "locations"
    action_category: ActionCategory = ActionCategory.PHYSICAL
    target_type: TargetType = TargetType.SELF

    def get_prerequisites(self) -> list[Prerequisite]:
        return [IsRoomTrusteePrerequisite()]


@dataclass
class _OwnerOnlyBuilderAction(_RoomBuilderAction):
    """A building verb whose service leaves the gate to the deed: style and upkeep."""

    def get_prerequisites(self) -> list[Prerequisite]:
        return [IsRoomOwnerPrerequisite()]


@dataclass
class DigRoomAction(_RoomBuilderAction):
    """Dig a stub room off the current room: direction + name, all else defaulted.

    Optional kwargs: ``description``, ``size`` (RoomSizeTier name), ``like``
    (name of an exemplar room in the building whose size/desc are copied).
    """

    key: str = "dig_room"
    name: str = "Dig Room"
    icon: str = "hammer"

    inputs: ClassVar[dict[str, InputKind]] = {
        "room": Record(AnchorRoom(), optional=True),
        "direction": Record(DirectionWord()),
        "name": Text(),
        "like": Record(RoomInBuilding(), optional=True),
        "size": Record(SizeTier(), optional=True),
    }

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.buildings.room_services import RoomBuildError, dig_room  # noqa: PLC0415

        room = _resolve_room(actor, kwargs)
        if room is None:
            return ActionResult(success=False, message=_no_room_message(kwargs))
        size = kwargs.get("size")
        like = kwargs.get("like")
        try:
            profile = dig_room(
                persona=_persona_for(actor),
                from_room=room,
                direction=kwargs.get("direction") or "",
                name=kwargs.get("name") or "",
                description=kwargs.get("description") or "",
                like=like,
                size=size,
            )
        except RoomBuildError as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(
            success=True,
            message=f"{profile.objectdb.db_key} dug.{_budget_suffix(room)}",
        )


@dataclass
class ResizeRoomAction(_RoomBuilderAction):
    """Change the size tier of the room you're standing in (instant, budget-checked)."""

    key: str = "resize_room"
    name: str = "Resize Room"
    icon: str = "expand"

    inputs: ClassVar[dict[str, InputKind]] = {
        "size": Record(SizeTier()),
    }

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.buildings.room_services import RoomBuildError, resize_room  # noqa: PLC0415

        room = _resolve_room(actor, kwargs)
        if room is None:
            return ActionResult(success=False, message=_no_room_message(kwargs))
        size = kwargs["size"]
        try:
            resize_room(persona=_persona_for(actor), room=room, size=size)
        except RoomBuildError as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(success=True, message=f"Room is now {size.name}.{_budget_suffix(room)}")


@dataclass
class RemoveRoomAction(_RoomBuilderAction):
    """Remove the room you're standing in (you and its contents move to the entry room)."""

    key: str = "remove_room"
    name: str = "Remove Room"
    icon: str = "trash"

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.buildings.room_services import (  # noqa: PLC0415
            RoomBuildError,
            building_for_room,
            remove_room,
            space_used,
        )

        room = _resolve_room(actor, kwargs)
        if room is None:
            return ActionResult(success=False, message=_no_room_message(kwargs))
        building = building_for_room(room)
        try:
            remove_room(persona=_persona_for(actor), room=room)
        except RoomBuildError as exc:
            return ActionResult(success=False, message=exc.user_message)
        suffix = ""
        if building is not None:
            suffix = f" Space: {space_used(building)}/{building.space_budget}."
        return ActionResult(success=True, message=f"Room removed.{suffix}")


@dataclass
class LinkRoomsAction(_RoomBuilderAction):
    """Create a named exit pair between the current room and another room here.

    Kwargs: ``to`` (room name), ``there`` (exit name from here), ``back`` (exit name from
    there). The web sends them as ``name_there`` and ``name_back``.
    """

    key: str = "link_rooms"
    name: str = "Link Rooms"
    icon: str = "link"

    inputs: ClassVar[dict[str, InputKind]] = {
        "room": Record(AnchorRoom(), optional=True),
        "to": Record(RoomInBuilding(), kwarg_for_web="to_room_id"),
        "there": sent_as("name_there", Text()),
        "back": sent_as("name_back", Text()),
    }

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.buildings.room_services import RoomBuildError, link_rooms  # noqa: PLC0415

        room = _resolve_room(actor, kwargs)
        if room is None:
            return ActionResult(success=False, message=_no_room_message(kwargs))
        other = kwargs["to"]
        try:
            link_rooms(
                persona=_persona_for(actor),
                room_a=room,
                room_b=other,
                name_ab=kwargs.get("there") or "",
                name_ba=kwargs.get("back") or "",
            )
        except RoomBuildError as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(success=True, message=f"Linked to {other.db_key}.")


@dataclass
class UnlinkRoomsAction(_RoomBuilderAction):
    """Remove an exit (and its reverse) from the current room. Kwarg: ``exit``."""

    key: str = "unlink_rooms"
    name: str = "Unlink Rooms"
    icon: str = "unlink"

    inputs: ClassVar[dict[str, InputKind]] = {
        "room": Record(AnchorRoom(), optional=True),
        "exit": Record(ExitHere()),
    }

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.buildings.room_services import RoomBuildError, unlink_rooms  # noqa: PLC0415

        room = _resolve_room(actor, kwargs)
        if room is None:
            return ActionResult(success=False, message=_no_room_message(kwargs))
        exit_obj = kwargs["exit"]
        try:
            unlink_rooms(persona=_persona_for(actor), exit_obj=exit_obj)
        except RoomBuildError as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(success=True, message="Exit removed.")


@dataclass
class RenameExitAction(_RoomBuilderAction):
    """Rename an exit in the current room. Kwargs: ``exit``, ``name``."""

    key: str = "rename_exit"
    name: str = "Rename Exit"
    icon: str = "pencil"

    inputs: ClassVar[dict[str, InputKind]] = {
        "room": Record(AnchorRoom(), optional=True),
        "exit": Record(ExitHere()),
        "name": Text(),
    }

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.buildings.room_services import RoomBuildError, rename_exit  # noqa: PLC0415

        room = _resolve_room(actor, kwargs)
        if room is None:
            return ActionResult(success=False, message=_no_room_message(kwargs))
        exit_obj = kwargs["exit"]
        try:
            rename_exit(
                persona=_persona_for(actor), exit_obj=exit_obj, name=kwargs.get("name") or ""
            )
        except RoomBuildError as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(success=True, message="Exit renamed.")


@dataclass
class PlaceRoomAction(_RoomBuilderAction):
    """Re-place a room on the building map grid (cosmetic; web canvas drag).

    Kwargs: ``room_id``, ``grid_x``, ``grid_y``, optional ``floor``.
    """

    key: str = "place_room"
    name: str = "Place Room"
    icon: str = "move"

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.buildings.room_services import RoomBuildError, place_room  # noqa: PLC0415

        room = _resolve_room(actor, kwargs)
        if room is None:
            return ActionResult(success=False, message=_no_room_message(kwargs))
        try:
            grid_x, grid_y = int(kwargs["grid_x"]), int(kwargs["grid_y"])
        except (KeyError, TypeError, ValueError):
            return ActionResult(success=False, message="Pick a spot on the map.")
        floor = kwargs.get("floor")
        try:
            place_room(
                persona=_persona_for(actor),
                room=room,
                grid_x=grid_x,
                grid_y=grid_y,
                floor=int(floor) if floor is not None else None,
            )
        except RoomBuildError as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(success=True, message="Room placed.")


@dataclass
class SetBuildingStyleAction(_OwnerOnlyBuilderAction):
    """Dress the building in an architectural style. Kwargs: ``style``, optional ``room_id``.

    Default (living-realm) styles are open; throwback styles (#1469) require
    the codex knowledge their research projects grant (``can_build_style``).
    """

    key: str = "set_building_style"
    name: str = "Set Building Style"
    icon: str = "landmark"

    inputs: ClassVar[dict[str, InputKind]] = {
        "style": Record(CanonicalName(_style_names)),
    }

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.buildings.models import ArchitecturalStyle  # noqa: PLC0415
        from world.buildings.room_services import building_for_room  # noqa: PLC0415
        from world.buildings.services import (  # noqa: PLC0415
            can_build_style,
            set_building_style,
        )

        room = _resolve_room(actor, kwargs)
        if room is None:
            return ActionResult(success=False, message=_no_room_message(kwargs))
        building = building_for_room(room)
        if building is None:
            return ActionResult(success=False, message=_NOT_PART_OF_BUILDING_MESSAGE)
        style_name = (kwargs.get("style") or "").strip()
        if not style_name:
            options = ", ".join(
                ArchitecturalStyle.objects.filter(is_active=True).values_list("name", flat=True)
            )
            return ActionResult(success=False, message=f"Pick a style: {options}.")
        style = ArchitecturalStyle.objects.filter(name__iexact=style_name).first()
        if style is None:
            return ActionResult(success=False, message=f"No style named '{style_name}'.")
        if not can_build_style(_persona_for(actor), style):
            return ActionResult(
                success=False,
                message=f"You haven't learned to build in the {style.name} style.",
            )
        set_building_style(building, style)
        return ActionResult(
            success=True, message=f"{building.area.name} is now built in the {style.name} style."
        )


# What the actor is told after handing out each rung (#3902). Keyed by the raw
# ``LocationRole`` value so the action never imports the enum at module import time.
_GRANT_MESSAGES: dict[str, str] = {
    "guest": "{tenant} now holds a key here.",
    "tenant": "{tenant} is now a tenant here.",
    "trustee": "{tenant} is now a trustee here.",
}


@dataclass
class AssignRoomTenantAction(_RoomBuilderAction):
    """Hand a persona a grant of the current room (#670, ladder #3902).

    Kwargs: ``tenant_persona_id`` and ``kind`` (a ``LocationRole`` value; defaults to
    ``tenant``, which is what every caller meant before rungs existed). This is the
    one player surface that mints a grant, so it is where a key, a tenancy or a
    trusteeship is actually given; the service decides whether the actor may.
    """

    key: str = "assign_room_tenant"
    name: str = "Assign Tenant"
    icon: str = "user-plus"

    inputs: ClassVar[dict[str, InputKind]] = {
        "tenant": Target(
            KnownFace(FaceScope.ANYWHERE), wire=_persona_id_under("tenant_persona_id")
        ),
    }

    def get_prerequisites(self) -> list[Prerequisite]:
        # TENANT-or-above, not owner-only (#3902): a tenant hands out guest keys. The
        # exact rung the actor may give is the service's decision (``can_grant``);
        # this is only the "has any say here" UX gate.
        return [IsRoomTenantPrerequisite()]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.locations.constants import LocationRole  # noqa: PLC0415
        from world.locations.services import RoomEditError, assign_room_tenant  # noqa: PLC0415
        from world.scenes.known_faces import known_persona  # noqa: PLC0415

        room = _resolve_room(actor, kwargs)
        if room is None:
            return ActionResult(success=False, message=_no_room_message(kwargs))
        tenant = known_persona(kwargs.get("tenant_persona_id"))
        if tenant is None:
            return ActionResult(success=False, message="No such persona.")
        kind = str(kwargs.get("kind") or LocationRole.TENANT).lower()
        if kind not in LocationRole.values:
            return ActionResult(
                success=False, message="Grant a guest key, a tenancy, or a trusteeship."
            )
        try:
            assign_room_tenant(
                persona=_persona_for(actor), room=room, tenant_persona=tenant, kind=kind
            )
        except RoomEditError as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(success=True, message=_GRANT_MESSAGES[kind].format(tenant=tenant.name))


@dataclass
class EndRoomTenancyAction(Action):
    """End a room grant: the holder departs, the owner or whoever granted it revokes.

    Kwarg: ``tenancy_id``.
    """

    key: str = "end_room_tenancy"
    name: str = "End Tenancy"
    icon: str = "user-minus"
    category: str = "locations"
    action_category: ActionCategory = ActionCategory.PHYSICAL
    target_type: TargetType = TargetType.SELF

    def get_prerequisites(self) -> list[Prerequisite]:
        return [HasCharacterSheetPrerequisite()]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.locations.models import LocationTenancy  # noqa: PLC0415
        from world.locations.services import RoomEditError, end_room_tenancy  # noqa: PLC0415

        tenancy = LocationTenancy.objects.filter(pk=kwargs.get("tenancy_id")).first()
        if tenancy is None:
            return ActionResult(success=False, message="No such tenancy.")
        try:
            end_room_tenancy(persona=_persona_for(actor), tenancy=tenancy)
        except RoomEditError as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(success=True, message="Tenancy ended.")


@dataclass
class SetPrimaryHomeAction(Action):
    """Make the room you're standing in your home (requires owner or tenant standing here)."""

    key: str = "set_primary_home"
    name: str = "Set Home"
    icon: str = "home"
    category: str = "locations"
    action_category: ActionCategory = ActionCategory.PHYSICAL
    target_type: TargetType = TargetType.SELF

    def get_prerequisites(self) -> list[Prerequisite]:
        return [IsRoomTenantPrerequisite()]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.locations.services import RoomEditError, set_primary_home  # noqa: PLC0415

        room = actor.location
        if room is None:
            return ActionResult(success=False, message=_NOT_IN_ROOM_MESSAGE)
        try:
            set_primary_home(persona=_persona_for(actor), room=room)
        except RoomEditError as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(success=True, message="This is home now.")


@dataclass
class TagRoomResonanceAction(Action):
    """Tag the room you're standing in with a resonance you've claimed (#2036).

    Thin wrapper over ``world.magic.services.gain.tag_room_resonance`` — the
    already-idempotent room-aura cascade write. Gated on owner-or-tenant
    standing (``IsRoomTenantPrerequisite``, widened #2036) rather than a
    direct tenancy row, so an owner with no personal ``LocationTenancy`` can
    still dress their own room. The claimed-resonance check mirrors the same
    predicate the pose/scene-entry endorsement services use — you can only
    tag with a resonance already on your own sheet.
    """

    key: str = "tag_room_resonance"
    name: str = "Tag Room Aura"
    icon: str = "sparkles"

    inputs: ClassVar[dict[str, InputKind]] = {
        "resonance": Record(AnyResonance(), wire=IdUnder("resonance_id")),
    }
    category: str = "locations"
    action_category: ActionCategory = ActionCategory.PHYSICAL
    target_type: TargetType = TargetType.SELF

    def get_prerequisites(self) -> list[Prerequisite]:
        return [IsRoomTenantPrerequisite()]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from evennia_extensions.models import RoomProfile  # noqa: PLC0415
        from world.magic.models import Resonance  # noqa: PLC0415
        from world.magic.services.gain import tag_room_resonance  # noqa: PLC0415

        room = actor.location
        if room is None:
            return ActionResult(success=False, message=_NOT_IN_ROOM_MESSAGE)
        resonance = Resonance.objects.filter(pk=kwargs.get("resonance_id")).first()
        if resonance is None:
            return ActionResult(success=False, message="No such resonance.")
        sheet = actor.sheet_data
        if not sheet.resonances.filter(resonance=resonance).exists():
            return ActionResult(success=False, message="You haven't claimed that resonance.")
        try:
            profile = room.room_profile
        except RoomProfile.DoesNotExist:
            return ActionResult(success=False, message="This room can't hold a resonance aura.")
        tag_room_resonance(profile, resonance)
        return ActionResult(success=True, message=f"You tag this room with {resonance.name}.")


@dataclass
class UntagRoomResonanceAction(Action):
    """Remove a resonance tag from the room you're standing in (#2036).

    Mirrors ``TagRoomResonanceAction`` over ``untag_room_resonance``, same
    owner-or-tenant gate. No claimed-resonance check on removal — untagging
    something you can no longer claim is still a valid "undo."
    """

    key: str = "untag_room_resonance"
    name: str = "Untag Room Aura"
    icon: str = "sparkles"

    inputs: ClassVar[dict[str, InputKind]] = {
        "resonance": Record(AnyResonance(), wire=IdUnder("resonance_id")),
    }
    category: str = "locations"
    action_category: ActionCategory = ActionCategory.PHYSICAL
    target_type: TargetType = TargetType.SELF

    def get_prerequisites(self) -> list[Prerequisite]:
        return [IsRoomTenantPrerequisite()]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from evennia_extensions.models import RoomProfile  # noqa: PLC0415
        from world.magic.models import Resonance  # noqa: PLC0415
        from world.magic.services.gain import untag_room_resonance  # noqa: PLC0415

        room = actor.location
        if room is None:
            return ActionResult(success=False, message=_NOT_IN_ROOM_MESSAGE)
        resonance = Resonance.objects.filter(pk=kwargs.get("resonance_id")).first()
        if resonance is None:
            return ActionResult(success=False, message="No such resonance.")
        try:
            profile = room.room_profile
        except RoomProfile.DoesNotExist:
            return ActionResult(success=False, message="This room can't hold a resonance aura.")
        untag_room_resonance(profile, resonance)
        return ActionResult(success=True, message=f"You untag {resonance.name} from this room.")


@dataclass
class CommissionDecorationAction(_RoomBuilderAction):
    """Commission a decoration ProjectTemplate. Kwargs: ``template_id``, ``here`` (bool).

    ``here=True`` (the web sends ``target_room``) decorates the room you're standing in;
    otherwise the whole building.
    """

    key: str = "commission_decoration"
    name: str = "Commission Decoration"
    icon: str = "paintbrush"

    inputs: ClassVar[dict[str, InputKind]] = {
        "template": Record(DecorationTemplate(), wire=IdUnder("template_id")),
        "here": sent_as("target_room", Flag()),
    }

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.buildings.models import ProjectTemplate  # noqa: PLC0415
        from world.buildings.room_services import (  # noqa: PLC0415
            RoomBuildError,
            building_for_room,
            commission_decoration,
        )

        room = _resolve_room(actor, kwargs)
        if room is None:
            return ActionResult(success=False, message=_no_room_message(kwargs))
        building = building_for_room(room)
        if building is None:
            return ActionResult(success=False, message=_NOT_PART_OF_BUILDING_MESSAGE)
        template = ProjectTemplate.objects.filter(pk=kwargs.get("template_id")).first()
        if template is None:
            return ActionResult(success=False, message="No such decoration template.")
        try:
            project = commission_decoration(
                persona=_persona_for(actor),
                building=building,
                template=template,
                room=room if kwargs.get("here") else None,
            )
        except RoomBuildError as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(
            success=True,
            message=f"'{template.name}' commissioned (project #{project.pk}).",
        )


@dataclass
class StartExtensionAction(_RoomBuilderAction):
    """Open a BUILDING_EXTENSION project for this building. Kwarg: ``units`` added."""

    key: str = "start_building_extension"
    name: str = "Extend Building"
    icon: str = "plus-square"

    inputs: ClassVar[dict[str, InputKind]] = {
        "units": Number(minimum=1),
    }

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.buildings.room_services import (  # noqa: PLC0415
            RoomBuildError,
            building_for_room,
            start_building_extension,
        )

        room = _resolve_room(actor, kwargs)
        if room is None:
            return ActionResult(success=False, message=_no_room_message(kwargs))
        building = building_for_room(room)
        if building is None:
            return ActionResult(success=False, message=_NOT_PART_OF_BUILDING_MESSAGE)
        added = kwargs["units"]
        try:
            project = start_building_extension(
                persona=_persona_for(actor), building=building, added_budget=added
            )
        except RoomBuildError as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(
            success=True,
            message=f"Extension project #{project.pk} opened (+{added} units on completion).",
        )


@dataclass
class PlaceFixtureAction(_RoomBuilderAction):
    """Place a comfort fixture in a room. Kwargs: ``kind``, optional ``room_id``,
    optional ``item_instance_id`` (crafted-furniture kinds, #2991 amendment).

    Fixtures are the build-to-win mitigation tools (#1514): stackable,
    presence-only (no toggle — a hearth is always lit). Priced per #2991:
    ``DecorationKind.cost_coppers`` is charged to the placer unless the kind is
    crafted-furniture (``crafted_item_template`` set), in which case an
    ``item_instance_id`` of a held matching crafted piece is required instead.
    """

    key: str = "place_room_fixture"
    name: str = "Place Fixture"
    icon: str = "flame"

    inputs: ClassVar[dict[str, InputKind]] = {
        "kind": Record(CanonicalName(_fixture_kind_names)),
    }

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from evennia_extensions.models import RoomProfile  # noqa: PLC0415
        from world.buildings.models import DecorationKind  # noqa: PLC0415
        from world.buildings.services import (  # noqa: PLC0415
            DecorationPlacementError,
            place_decoration,
        )
        from world.items.models import ItemInstance  # noqa: PLC0415

        room = _resolve_room(actor, kwargs)
        if room is None:
            return ActionResult(success=False, message=_no_room_message(kwargs))
        kind_name = (kwargs.get("kind") or "").strip()
        kind = DecorationKind.objects.filter(name__iexact=kind_name).first() if kind_name else None
        if kind is None:
            options = ", ".join(DecorationKind.objects.values_list("name", flat=True))
            return ActionResult(success=False, message=f"Pick a fixture: {options}.")
        try:
            profile = room.room_profile
        except RoomProfile.DoesNotExist:
            return ActionResult(success=False, message="This room can't hold fixtures.")
        item_instance = None
        item_instance_id = kwargs.get("item_instance_id")
        if item_instance_id:
            item_instance = ItemInstance.objects.filter(pk=item_instance_id).first()
        try:
            place_decoration(
                profile,
                kind,
                buyer_persona=_persona_for(actor),
                item_instance=item_instance,
            )
        except DecorationPlacementError as exc:
            return ActionResult(success=False, message=exc.user_message)
        suffix = f" (-{kind.cost_coppers}c)" if kind.cost_coppers and item_instance is None else ""
        return ActionResult(success=True, message=f"{kind.name} placed.{suffix}")


@dataclass
class RemoveFixtureAction(_RoomBuilderAction):
    """Remove a placed comfort fixture. Kwargs: ``kind``, optional ``room_id``."""

    key: str = "remove_room_fixture"
    name: str = "Remove Fixture"
    icon: str = "flame-kindling"

    inputs: ClassVar[dict[str, InputKind]] = {
        "room": Record(AnchorRoom(), optional=True),
        "kind": Record(CanonicalName(_placed_fixture_names, reading=("room",))),
    }

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.buildings.models import RoomDecoration  # noqa: PLC0415
        from world.buildings.services import remove_decoration  # noqa: PLC0415

        room = _resolve_room(actor, kwargs)
        if room is None:
            return ActionResult(success=False, message=_no_room_message(kwargs))
        kind_name = (kwargs.get("kind") or "").strip()
        decoration = (
            RoomDecoration.objects.filter(room_profile_id=room.pk, kind__name__iexact=kind_name)
            .order_by("-placed_at")
            .first()
            if kind_name
            else None
        )
        if decoration is None:
            return ActionResult(success=False, message=f"No '{kind_name}' fixture here.")
        name = decoration.kind.name
        remove_decoration(decoration)
        return ActionResult(success=True, message=f"{name} removed.")


def _kind_flags(kind: Any) -> str:
    """Bracketed comma-joined short-names of a ``BuildingKind``'s active flags.

    Display-only — the glossary says the flags carry no mechanical weight, so a
    model method would imply otherwise.
    """
    _NAMES = (
        ("is_residential", "residential"),
        ("is_commercial", "commercial"),
        ("is_fortified", "fortified"),
        ("is_occult", "occult"),
        ("is_maritime", "maritime"),
        ("is_agrarian", "agrarian"),
        ("is_aerial", "aerial"),
        ("is_subterranean", "subterranean"),
        ("is_secret", "secret"),
    )
    active = [label for field, label in _NAMES if getattr(kind, field)]
    return f" [{', '.join(active)}]" if active else ""


@dataclass
class StartBuildingRenovationAction(_RoomBuilderAction):
    """Commission a funded renovation re-pointing the building to a new kind.

    Kwargs: ``target_kind`` (str — name or pk), optional ``room_id`` (web canvas).
    Bare invocation lists all ``BuildingKind`` rows excluding the building's
    current kind.
    """

    key: str = "start_building_renovation"
    name: str = "Renovate Building"
    icon: str = "hammer"

    inputs: ClassVar[dict[str, InputKind]] = {
        # Left out, the action lists the kinds the building may become.
        "target_kind": Record(
            CanonicalName(_building_kind_names, numbers=True), optional=True, label="kind"
        ),
    }

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.buildings.models import BuildingKind  # noqa: PLC0415
        from world.buildings.renovation_services import (  # noqa: PLC0415
            start_building_renovation,
        )
        from world.buildings.room_services import (  # noqa: PLC0415
            RoomBuildError,
            building_for_room,
        )

        room = _resolve_room(actor, kwargs)
        if room is None:
            return ActionResult(success=False, message=_no_room_message(kwargs))
        building = building_for_room(room)
        if building is None:
            return ActionResult(success=False, message=_NOT_PART_OF_BUILDING_MESSAGE)
        target = (kwargs.get("target_kind") or "").strip()
        if not target:
            lines = [
                f"{kind.name}{_kind_flags(kind)}"
                for kind in BuildingKind.objects.exclude(pk=building.kind_id)
            ]
            return ActionResult(success=False, message="Renovate to: " + ", ".join(lines))
        kind = (
            BuildingKind.objects.get(pk=target)
            if target.isdigit()
            else BuildingKind.objects.filter(name__iexact=target).first()
        )
        if kind is None:
            return ActionResult(success=False, message=f"No building kind named '{target}'.")
        try:
            project = start_building_renovation(
                persona=_persona_for(actor), building=building, target_kind=kind
            )
        except RoomBuildError as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(
            success=True,
            message=f"'{kind.name}' renovation commissioned (project #{project.pk}).",
        )


@dataclass
class StartBuildingActivationAction(_RoomBuilderAction):
    """Commission the project bringing a granted building to life.

    Distinct from ``start_building_renovation`` (kind-swap) and
    ``refurbish_building`` (priced instant recovery, refused on an
    un-activated granted building) — this is the one-time commissioning
    step for a granted building's activation arc.
    """

    key: str = "start_building_activation"
    name: str = "Activate Property Grant"
    icon: str = "hammer"

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.buildings.property_grant_services import (  # noqa: PLC0415
            start_building_activation,
        )
        from world.buildings.room_services import RoomBuildError, building_for_room  # noqa: PLC0415

        room = _resolve_room(actor, kwargs)
        if room is None:
            return ActionResult(success=False, message=_no_room_message(kwargs))
        building = building_for_room(room)
        if building is None:
            return ActionResult(success=False, message=_NOT_PART_OF_BUILDING_MESSAGE)
        try:
            project = start_building_activation(persona=_persona_for(actor), building=building)
        except RoomBuildError as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(
            success=True,
            message=f"Activation commissioned (project #{project.pk}). Fund it via project/donate.",
        )


def _building_condition_status(building) -> str:
    """Owner-only condition/upkeep readout (#1930).

    The public renown payload carries only the fiction label; exact
    arrears / miss counts / ultra state surface here, on the owner's own
    actions.
    """
    from world.buildings.upkeep_services import building_weekly_upkeep  # noqa: PLC0415

    parts = [
        f"Condition: {building.get_condition_tier_display()}.",
        f"Weekly upkeep: {building_weekly_upkeep(building)} coppers.",
    ]
    if building.upkeep_arrears:
        parts.append(f"Arrears owed: {building.upkeep_arrears} coppers.")
    if building.consecutive_missed_upkeep:
        parts.append(f"Missed weeks: {building.consecutive_missed_upkeep}.")
    if building.ultra_upkeep:
        parts.append("Ultra upkeep: ON.")
    if building.mothballed_at is not None:
        parts.append("Mothballed (hidden, and upkeep is frozen).")
    return " ".join(parts)


def _resolve_building_and_purse(actor: ObjectDB, kwargs: dict[str, Any]):
    """Shared resolution for the condition action family (#1930).

    Returns ``(building, purse, error_result)`` — exactly one of
    building/error_result is set; purse accompanies a resolved building.
    """
    from world.buildings.room_services import building_for_room  # noqa: PLC0415
    from world.currency.services import get_or_create_purse  # noqa: PLC0415

    room = _resolve_room(actor, kwargs)
    if room is None:
        return None, None, ActionResult(success=False, message=_no_room_message(kwargs))
    building = building_for_room(room)
    if building is None:
        return (
            None,
            None,
            ActionResult(success=False, message="This room isn't part of a building."),
        )
    persona = _persona_for(actor)
    purse = get_or_create_purse(persona.character_sheet)
    return building, purse, None


@dataclass
class SettleBuildingArrearsAction(_OwnerOnlyBuilderAction):
    """Pay off the building's accrued upkeep arrears (#1930).

    Bare invocation shows the owner-only condition/arrears status; pass
    ``confirm`` to pay. Kwargs: optional ``room_id`` (web canvas),
    optional ``confirm``.
    """

    key: str = "settle_building_arrears"
    name: str = "Settle Upkeep Arrears"
    icon: str = "coins"

    inputs: ClassVar[dict[str, InputKind]] = {
        "confirm": Flag(),
    }

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from django.core.exceptions import ValidationError  # noqa: PLC0415

        from world.buildings.condition_services import settle_upkeep_arrears  # noqa: PLC0415

        building, purse, error = _resolve_building_and_purse(actor, kwargs)
        if error is not None:
            return error
        if not kwargs.get("confirm"):
            status = _building_condition_status(building)
            return ActionResult(success=False, message=f"{status} Confirm to settle.")
        try:
            paid = settle_upkeep_arrears(building=building, payer_purse=purse)
        except ValidationError as exc:
            return ActionResult(success=False, message=exc.messages[0])
        if paid == 0:
            return ActionResult(success=True, message="Nothing is owed on this building.")
        return ActionResult(success=True, message=f"You settle {paid} coppers of back upkeep.")


@dataclass
class RefurbishBuildingAction(_OwnerOnlyBuilderAction):
    """Restore the building's condition to Excellent for coppers (#1930).

    Distinct from the ``start_building_renovation`` kind-swap project —
    refurbishment is the priced condition restore. Bare invocation quotes
    the cost; pass ``confirm`` to pay. Kwargs: optional ``room_id``,
    optional ``confirm``.
    """

    key: str = "refurbish_building"
    name: str = "Refurbish Building"
    icon: str = "paint-roller"

    inputs: ClassVar[dict[str, InputKind]] = {
        "confirm": Flag(),
    }

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from django.core.exceptions import ValidationError  # noqa: PLC0415

        from world.buildings.condition_services import (  # noqa: PLC0415
            ConditionServiceError,
            refurbish_building,
            refurbish_cost,
        )

        building, purse, error = _resolve_building_and_purse(actor, kwargs)
        if error is not None:
            return error
        if not kwargs.get("confirm"):
            status = _building_condition_status(building)
            cost = refurbish_cost(building)
            return ActionResult(
                success=False,
                message=f"{status} Refurbishing to Excellent costs {cost} coppers. "
                "Confirm to proceed.",
            )
        try:
            cost = refurbish_building(building=building, payer_purse=purse)
        except ConditionServiceError as exc:
            return ActionResult(success=False, message=exc.user_message)
        except ValidationError as exc:
            return ActionResult(success=False, message=exc.messages[0])
        return ActionResult(
            success=True,
            message=f"Craftsmen sweep through for {cost} coppers. The building is "
            "restored to excellent condition.",
        )


@dataclass
class PrepareBuildingAction(_OwnerOnlyBuilderAction):
    """Grand preparation: commission the cleanup project pushing above normal (#1930).

    The party-preparation loop — each project pushes one tier above
    Excellent (then Immaculate) for a temporary prestige kick that decays
    back within about a week. The cost is a proportion of the house's
    prestige; the commissioned project is funded with coppers
    (``project/donate``) and sped along with AP Household Command checks
    (``project/check``). Bare invocation quotes the cost; pass ``confirm``
    to commission. Kwargs: optional ``room_id``, optional ``confirm``.
    """

    key: str = "prepare_building"
    name: str = "Grand Preparation"
    icon: str = "sparkles"

    inputs: ClassVar[dict[str, InputKind]] = {
        "confirm": Flag(),
    }

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.buildings.condition_services import (  # noqa: PLC0415
            ConditionServiceError,
            prepare_cost,
            start_building_preparation,
        )

        building, _purse, error = _resolve_building_and_purse(actor, kwargs)
        if error is not None:
            return error
        if not kwargs.get("confirm"):
            status = _building_condition_status(building)
            try:
                cost = prepare_cost(building)
            except ConditionServiceError as exc:
                return ActionResult(success=False, message=f"{status} {exc.user_message}")
            return ActionResult(
                success=False,
                message=f"{status} A grand preparation will take {cost} coppers of funding. "
                "Confirm to commission the project.",
            )
        try:
            project = start_building_preparation(building=building, persona=_persona_for(actor))
        except ConditionServiceError as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(
            success=True,
            message=f"The household begins the grand preparation (project #{project.pk}). "
            f"Fund it with 'project/donate {project.pk}=<coppers>' or lend a hand with "
            f"'project/check {project.pk}=Direct the Household'.",
        )


@dataclass
class ToggleUltraUpkeepAction(_OwnerOnlyBuilderAction):
    """Toggle the ultra-upkeep premium that holds Immaculate condition (#1930).

    While on (and affordable), the weekly sweep charges an outrageous
    premium on top of normal upkeep to keep the building Immaculate past
    its dwell. Kwargs: optional ``room_id``.
    """

    key: str = "toggle_ultra_upkeep"
    name: str = "Ultra Upkeep"
    icon: str = "gem"

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.buildings.condition_services import set_ultra_upkeep  # noqa: PLC0415
        from world.buildings.constants import ULTRA_UPKEEP_MULTIPLIER  # noqa: PLC0415
        from world.buildings.upkeep_services import building_weekly_upkeep  # noqa: PLC0415

        building, _purse, error = _resolve_building_and_purse(actor, kwargs)
        if error is not None:
            return error
        enabled = not building.ultra_upkeep
        set_ultra_upkeep(building=building, enabled=enabled)
        if enabled:
            premium = ULTRA_UPKEEP_MULTIPLIER * building_weekly_upkeep(building)
            return ActionResult(
                success=True,
                message=f"Ultra upkeep is on. It costs {premium} coppers a week on top of "
                "normal upkeep while the building is Immaculate.",
            )
        return ActionResult(success=True, message="Ultra upkeep is off.")


@dataclass
class RenameRoomAction(RoomEditAction):
    """Give the room you stand in a new name (#2452): the name half of editing it."""

    key: str = "rename_room"
    name: str = "Rename Room"
    icon: str = "pencil"

    inputs: ClassVar[dict[str, InputKind]] = {"name": Text()}


@dataclass
class DescribeRoomAction(RoomEditAction):
    """Give the room you stand in a new description (#2452): the description half of editing
    it."""

    key: str = "describe_room"
    name: str = "Describe Room"
    icon: str = "pencil"

    inputs: ClassVar[dict[str, InputKind]] = {"description": Text()}


@dataclass
class SetRoomListingAction(RoomEditAction):
    """Make the room you stand in public or private (#2452): the listing half of editing it."""

    key: str = "set_room_listing"
    name: str = "Set Room Listing"
    icon: str = "eye"

    inputs: ClassVar[dict[str, InputKind]] = {"listing": Choice(RoomListing)}

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        return super().execute(
            actor,
            context,
            **{**kwargs, "is_public": kwargs["listing"] == RoomListing.PUBLIC},
        )


@dataclass
class DropRoomAction(RemoveRoomAction):
    """Remove the room you stand in once you have said you mean it: contents and everyone here
    move to the entry room (#670). The web asks first in its own dialog and calls
    ``remove_room``."""

    key: str = "drop_room"
    name: str = "Drop Room"

    inputs: ClassVar[dict[str, InputKind]] = {"confirm": Flag()}

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        if not kwargs["confirm"]:
            return ActionResult(
                success=False,
                message=(
                    "This removes the room you're standing in (contents and everyone here "
                    "move to the entry room). Type 'room/drop/confirm' to proceed."
                ),
            )
        return super().execute(actor, context, **kwargs)


@dataclass
class AssignRoomKeyAction(AssignRoomTenantAction):
    """Hand a persona a guest key to the room (#3902): the guest rung of the grant ladder."""

    key: str = "assign_room_key"
    name: str = "Give Room Key"

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        return super().execute(actor, context, **{**kwargs, "kind": "guest"})


@dataclass
class AssignRoomTrusteeAction(AssignRoomTenantAction):
    """Make a persona a trustee of the room (#3902): the trustee rung of the grant ladder."""

    key: str = "assign_room_trustee"
    name: str = "Name Room Trustee"

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        return super().execute(actor, context, **{**kwargs, "kind": "trustee"})


@dataclass
class EvictFromRoomAction(Action):
    """Remove a person's standing in the room you stand in (#3902).

    Concurrent grants are legal by design and can differ in rung, so a person may hold a tenancy
    and a guest key to one place. Evicting takes the strongest grant; a second eviction takes the
    next one down. Authorization is ``end_room_tenancy``'s: it still refuses a rung the actor
    could not have granted.
    """

    key: str = "evict_from_room"
    name: str = "Evict"
    icon: str = "user-minus"
    category: str = "locations"
    action_category: ActionCategory = ActionCategory.PHYSICAL
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {
        "person": Target(KnownFace(FaceScope.ANYWHERE)),
    }

    def get_prerequisites(self) -> list[Prerequisite]:
        return [HasCharacterSheetPrerequisite()]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from django.db.models import Q  # noqa: PLC0415
        from django.utils import timezone  # noqa: PLC0415

        from evennia_extensions.models import RoomProfile  # noqa: PLC0415
        from world.locations.constants import LOCATION_ROLE_RANK  # noqa: PLC0415
        from world.locations.models import LocationTenancy  # noqa: PLC0415

        persona = kwargs["person"].persona
        room = actor.location
        try:
            profile = room.room_profile if room is not None else None
        except RoomProfile.DoesNotExist:
            profile = None
        if profile is None:
            return ActionResult(success=False, message=NOT_IN_ROOM_MESSAGE)
        now = timezone.now()
        grants = list(
            LocationTenancy.objects.filter(room_profile=profile, tenant_persona=persona).filter(
                Q(ends_at__isnull=True) | Q(ends_at__gt=now)
            )
        )
        if not grants:
            return ActionResult(success=False, message=f"{persona.name} holds no grant here.")
        tenancy = max(grants, key=lambda row: LOCATION_ROLE_RANK.get(row.kind, -1))
        return EndRoomTenancyAction().execute(actor, context, tenancy_id=tenancy.pk)


@dataclass
class RoomMapAction(Action):
    """Draw the map of the building you stand in, on one floor (the ground floor by default). A
    read: it changes nothing."""

    key: str = "room_map"
    name: str = "Room Map"
    icon: str = "map"
    category: str = "locations"
    action_category: ActionCategory = ActionCategory.PHYSICAL
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {"floor": Number(minimum=0, optional=True)}

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.buildings.map_render import render_building_map  # noqa: PLC0415
        from world.buildings.room_services import building_for_room  # noqa: PLC0415

        room = actor.location
        building = building_for_room(room) if room is not None else None
        if building is None:
            return ActionResult(success=False, message=_NOT_PART_OF_BUILDING_MESSAGE)
        return ActionResult(
            success=True, message=render_building_map(building, floor=kwargs.get("floor", 0))
        )
