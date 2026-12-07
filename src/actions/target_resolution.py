"""Resolve typed action/menu identities without granting permission to act.

Persona resolution retains the shared persona-to-character hop. Menu resolution
additionally checks the viewer's readable scope; actions still enforce their rules.
"""

from __future__ import annotations

from django.db.models import Q
from evennia.objects.models import ObjectDB

from actions.constants import CANNOT_SEE_THEM_MESSAGE
from actions.kwarg_parsing import id_kwarg
from actions.target_menu_types import MenuTargetKind, MenuTargetRequest, ResolvedMenuTarget
from core_management.permissions import is_staff_observer
from flows.object_states.base_state import project_display_name
from flows.service_functions.serializers.room_state import exit_hidden_from_viewer
from world.conditions.services import can_perceive, concealed_from, passes_concealment_check
from world.items.models import ItemInstance
from world.items.services.appearance import visible_worn_items_for
from world.scenes.models import Persona
from world.scenes.place_services import active_places
from world.scenes.services import active_persona_for_sheet, same_face_for


def resolve_persona_pk_to_character(persona_id: object) -> ObjectDB | None:
    """Return the character behind the ``Persona`` with pk ``persona_id``, or ``None``."""
    from world.scenes.models import Persona  # noqa: PLC0415

    if persona_id is None:
        return None
    try:
        persona = Persona.objects.get(pk=persona_id)
    except (Persona.DoesNotExist, TypeError, ValueError):
        return None
    return persona.character_sheet.character


def persona_answers_for(actor: ObjectDB, persona_id: object) -> bool:
    """Whether an action aimed at this persona may reach the character behind it (#5403).

    Only the face being worn is answered, so a click on an old pose never connects one face
    to another. The character, staff, and a viewer whose ``PersonaDiscovery`` already links
    the two faces are answered for any of them. An id that names no persona answers True:
    there is no one behind it to give away.

    This is the one rule a look, the persona menu and ``Action.check_availability`` (for every
    action that takes a persona id) share.
    """
    pk = id_kwarg(persona_id)
    if pk is None:
        return True
    try:
        persona = Persona.objects.get(pk=pk)
    except Persona.DoesNotExist:
        return True
    sheet = persona.character_sheet
    if sheet.pk == actor.pk or is_staff_observer(actor):
        return True
    try:
        worn = active_persona_for_sheet(sheet)
    except Persona.DoesNotExist:
        return False
    return same_face_for(actor.character_sheet, persona, worn)


def persona_not_worn_refusal(
    actor: ObjectDB, kwargs: dict[str, object], persona_kwargs: frozenset[str]
) -> str | None:
    """The refusal line when a persona id in ``kwargs`` names a face not worn now, else None.

    ``persona_kwargs`` names the kwargs that carry a persona id for this action. A value that
    is already a resolved character (telnet resolves a typed name to the face worn) or is
    absent is not a persona id and is skipped.
    """
    for name in persona_kwargs:
        value = kwargs.get(name)
        if value is None or isinstance(value, ObjectDB):
            continue
        if not persona_answers_for(actor, value):
            return CANNOT_SEE_THEM_MESSAGE
    return None


# Keep typed context rejection and existing ITEMS routing explicit at this boundary.
def resolve_menu_target(actor: ObjectDB, request: MenuTargetRequest) -> ResolvedMenuTarget | None:
    """Resolve a typed target in the actor's current readable scope."""
    if not isinstance(request.kind, MenuTargetKind) or not _positive_id(request.target_id):
        return None
    if request.kind is MenuTargetKind.ITEMS:
        return _resolve_contextual_menu_item(actor, request)
    if request.owner_persona_id is not None or request.container_item_id is not None:
        return None
    if request.kind is MenuTargetKind.PLACES:
        return _resolve_menu_place(actor, request)
    if request.kind in (MenuTargetKind.OBJECTS, MenuTargetKind.EXITS):
        return _resolve_room_menu_object(actor, request)
    return None


def _positive_id(value: object) -> bool:
    return type(value) is int and value > 0


def _resolve_contextual_menu_item(
    actor: ObjectDB, request: MenuTargetRequest
) -> ResolvedMenuTarget | None:
    """Keep owner and container assertions exclusive, with exact integer identities."""
    if request.container_item_id is not None:
        if request.owner_persona_id is not None or not _positive_id(request.container_item_id):
            return None
        return _resolve_contained_menu_item(actor, request)
    if request.owner_persona_id is not None:
        if not _positive_id(request.owner_persona_id):
            return None
        return _resolve_worn_menu_item(actor, request)
    return _resolve_menu_item(actor, request)


def _resolve_worn_menu_item(
    actor: ObjectDB,
    request: MenuTargetRequest,
) -> ResolvedMenuTarget | None:
    """Resolve exposed equipment under a current public owner assertion."""
    assert request.owner_persona_id is not None  # noqa: S101 - checked by the caller
    item = resolve_worn_menu_items(actor, request.owner_persona_id, [request.target_id]).get(
        request.target_id
    )
    if item is None:
        return None
    return ResolvedMenuTarget(
        request=request,
        label=item.display_name,
        item=item,
        game_object=item.game_object,
    )


def resolve_worn_menu_items(
    actor: ObjectDB, owner_persona_id: int, item_ids: list[int]
) -> dict[int, ItemInstance]:
    """The items among ``item_ids`` that a worn-item menu request for this owner resolves.

    The one worn-equipment scope rule: the owner persona is the face worn now, the wearer is
    in the actor's room and perceived, and each item is in play, held and equipped by the
    wearer, on the wearer, not concealed and not hidden under another layer. A whole worn
    list costs the same few queries as one item (#5403).
    """
    if not item_ids:
        return {}
    try:
        persona = Persona.objects.get(pk=owner_persona_id)
    except Persona.DoesNotExist:
        return {}
    sheet = persona.character_sheet
    if active_persona_for_sheet(sheet) != persona:
        return {}
    wearer = sheet.character
    room = actor.location
    if room is None or wearer.location != room:
        return {}
    if actor.pk != wearer.pk and not can_perceive(actor, wearer):
        return {}

    # The wearer's cached equipment is the list of what is equipped: asking again costs
    # nothing (#5403).
    wanted = set(item_ids)
    items = {
        row.item_instance.pk: row.item_instance
        for row in visible_worn_items_for(wearer, observer=actor)
        if row.item_instance.pk in wanted
        and row.item_instance.destroyed_at is None
        and row.item_instance.holder_character_sheet_id == sheet.pk
        and row.item_instance.contained_in_id is None
    }
    if not items:
        return {}
    # Acting asks more than seeing: the wearer and staff see a concealed item listed, but
    # nobody acts on one before detecting it, the wearer included (#4184).
    objects = [item.game_object for item in items.values() if item.game_object is not None]
    unseen = concealed_from(actor.character_sheet, [obj.pk for obj in objects]) if objects else ()
    return {
        pk: item
        for pk, item in items.items()
        if item.game_object is None
        or (item.game_object.location == wearer and item.game_object.pk not in unseen)
    }


def _resolve_menu_item(
    actor: ObjectDB,
    request: MenuTargetRequest,
) -> ResolvedMenuTarget | None:
    """Resolve an uncontained owned row or perceptible carried/room item."""
    scope = Q(game_object__db_location=actor)
    room = actor.location
    if room is not None:
        scope |= Q(game_object__db_location=room)
    sheet = actor.character_sheet
    if sheet is not None:
        scope |= Q(game_object__isnull=True, holder_character_sheet=sheet)
    item = (
        ItemInstance.objects.in_play()
        .filter(scope, pk=request.target_id, contained_in__isnull=True)
        .select_related("template", "game_object")
        .first()
    )
    if item is None:
        return None
    game_object = item.game_object
    if game_object is not None and not can_perceive(actor, game_object):
        return None
    return ResolvedMenuTarget(
        request=request,
        label=item.display_name,
        item=item,
        game_object=game_object,
    )


# Keep kind, perception and attached-item checks together before projecting a label.
def _resolve_room_menu_object(
    actor: ObjectDB,
    request: MenuTargetRequest,
) -> ResolvedMenuTarget | None:
    """Resolve an ordinary room object or exit by its ObjectDB identity."""
    room = actor.location
    if room is None or not room.is_typeclass("typeclasses.rooms.Room", exact=False):
        return None
    game_object = ObjectDB.objects.filter(
        pk=request.target_id,
        db_location=room,
    ).first()
    if game_object is None:
        return None
    if request.kind is MenuTargetKind.EXITS:
        if not game_object.is_typeclass("typeclasses.exits.Exit", exact=False):
            return None
        if not can_perceive(actor, game_object):
            return None
        if exit_hidden_from_viewer(game_object, actor):
            return None
        item = None
    else:
        valid, item = _ordinary_room_item(actor, game_object)
        if not valid:
            return None
    return ResolvedMenuTarget(
        request=request,
        label=_room_menu_label(room, game_object, actor, item),
        item=item,
        game_object=game_object,
    )


def _room_menu_label(
    room: ObjectDB,
    game_object: ObjectDB,
    viewer: ObjectDB,
    item: ItemInstance | None,
) -> str:
    """Read ordinary-object/exit presentation without initializing flow state.

    Args:
        room: The current real room, already checked by the resolver.
        game_object: The scoped ordinary Object or Exit, never a character.
        viewer: The actual actor whose observer-specific decorations apply.
        item: The validated attached item, if this is an item-backed Object.

    Returns:
        The consistent public item base or ordinary-object/exit base, projected
        through any existing flow-local presentation fields for this viewer.
    """
    # Room.scene_data is a cached property; reading its storage cannot invoke it.
    context = room.__dict__.get("scene_data")
    state = context.states.get(game_object.pk) if context is not None else None
    base = item.display_name if item is not None else game_object.key
    if state is None:
        return project_display_name(
            base,
            object_id=game_object.pk,
            viewer_id=viewer.pk,
        )
    if item is None:
        # Do not evaluate BaseState.name; explicit empty/null names are retained.
        base = state.__dict__.get("name", game_object.key)
    return project_display_name(
        base,
        object_id=game_object.pk,
        viewer_id=viewer.pk,
        fake_name=state.fake_name,
        real_name_viewers=state.real_name_viewers,
        name_prefix=state.name_prefix,
        name_suffix=state.name_suffix,
        name_prefix_map=state.name_prefix_map,
        name_suffix_map=state.name_suffix_map,
    )


def _resolve_menu_place(
    actor: ObjectDB,
    request: MenuTargetRequest,
) -> ResolvedMenuTarget | None:
    """Resolve an authored active place in the actor's current real room."""
    room = actor.location
    if room is None or not room.is_typeclass("typeclasses.rooms.Room", exact=False):
        return None
    profile = room.room_profile_or_none
    if profile is None:
        return None
    place = active_places(room_id=profile.pk).filter(pk=request.target_id).first()
    if place is None:
        return None
    return ResolvedMenuTarget(request=request, label=place.name, place=place)


def _resolve_contained_menu_item(
    actor: ObjectDB,
    request: MenuTargetRequest,
) -> ResolvedMenuTarget | None:
    """Resolve an immediate child under a current container assertion."""
    assert request.container_item_id is not None  # noqa: S101
    container_target = _resolve_menu_item(
        actor,
        MenuTargetRequest(MenuTargetKind.ITEMS, request.container_item_id),
    )
    if container_target is None:
        return None
    container = container_target.item
    if container is None or container.game_object is None:
        return None
    if not container.template.is_container:
        return None
    if container.template.supports_open_close and not container.is_open:
        return None
    item = (
        ItemInstance.objects.in_play()
        .filter(pk=request.target_id, contained_in=container)
        .select_related("template", "game_object")
        .first()
    )
    if item is None:
        return None
    game_object = item.game_object
    if game_object is not None:
        if game_object.location != container.game_object:
            return None
        if not passes_concealment_check(actor, game_object):
            return None
    return ResolvedMenuTarget(
        request=request,
        label=item.display_name,
        item=item,
        game_object=game_object,
    )


def _ordinary_room_item(actor: ObjectDB, game_object: ObjectDB) -> tuple[bool, ItemInstance | None]:
    """Reject sibling identities and validate any real attached item relation."""
    # Reject identity-bearing/sibling types even with multiple inheritance.
    if any(
        game_object.is_typeclass(path, exact=False)
        for path in (
            "typeclasses.characters.Character",
            "typeclasses.rooms.Room",
            "typeclasses.exits.Exit",
        )
    ):
        return False, None
    if not game_object.is_typeclass("typeclasses.objects.Object", exact=False):
        return False, None
    if not can_perceive(actor, game_object):
        return False, None
    # Use the real one-to-one relation; no cross-domain integer conversion.
    try:
        attached_item = game_object.item_instance
    except ObjectDB.item_instance.RelatedObjectDoesNotExist:
        attached_item = None
    item = None
    if attached_item is not None:
        item = (
            ItemInstance.objects.in_play()
            .filter(
                pk=attached_item.pk,
                game_object=game_object,
                contained_in__isnull=True,
            )
            .first()
        )
        if item is None:
            return False, None
    return True, item
