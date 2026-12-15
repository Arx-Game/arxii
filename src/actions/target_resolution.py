"""Resolve typed action/menu identities without granting permission to act.

Persona resolution retains the shared persona-to-character hop. Menu resolution
additionally checks the viewer's readable scope; actions still enforce their rules.
"""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING, Any, cast

from django.core.exceptions import ValidationError
from django.db.models import Q
from evennia.objects.models import ObjectDB

from actions.constants import CANNOT_SEE_THEM_MESSAGE
from actions.kwarg_parsing import id_kwarg
from actions.prerequisites import IsSceneGMPrerequisite
from actions.target_menu_types import (
    MENU_TARGET_KEY,
    MenuTargetKind,
    MenuTargetRequest,
    ResolvedMenuTarget,
)
from flows.object_states.base_state import project_display_name
from flows.service_functions.serializers.room_state import exit_hidden_from_viewer
from world.conditions.services import can_perceive, concealed_from, passes_concealment_check
from world.items.models import ItemInstance
from world.items.services.appearance import visible_worn_items_for
from world.scenes.constants import PersonaType
from world.scenes.known_faces import known_persona
from world.scenes.models import Persona
from world.scenes.name_search import face_reaches, finds_by_real_name, worn_persona
from world.scenes.persona_display import identity_revealed_to_viewer
from world.scenes.place_services import active_places
from world.scenes.real_person import character_behind
from world.scenes.services import active_persona_for_sheet

if TYPE_CHECKING:
    from actions.base import Action
    from actions.types import PlayerAction


# The kwarg a web client sends beside its ids: each web key mapped to the label its picker
# showed. Only the not-found line reads it (#5350).
LABELS_KWARG = "labels"


def clean_labels(raw: object) -> dict[str, str]:
    """The labels a client sent, kept only when well formed (#5350).

    ``labels`` maps a web key (``recipient_persona_id``) to the label the picker showed. A
    not-found line quotes it back to the same client, so it is never read as anything else.
    Anything but a dict of short strings is dropped, entry by entry.
    """
    longest = Persona._meta.get_field("name").max_length  # noqa: SLF001 - the field's own cap
    if not isinstance(raw, dict):
        return {}
    return {
        key: value
        for key, value in raw.items()
        if isinstance(key, str)
        and isinstance(value, str)
        and 0 < len(value) <= longest
        and len(key) <= longest
    }


def resolve_persona_pk_to_character(persona_id: object) -> ObjectDB | None:
    """Return the character behind the ``Persona`` with pk ``persona_id``, or ``None``."""
    persona = known_persona(persona_id)
    return None if persona is None else character_behind(persona)


def persona_answers_for(actor: ObjectDB, persona_id: object) -> bool:
    """Whether an action aimed at this persona may reach the character behind it (#5403).

    The rule is ``world.scenes.name_search.face_reaches``. An id that names no persona answers
    True: there is no one behind it to give away.

    This is the one gate a look, the persona menu and ``Action.check_availability`` (for every
    action that takes a persona id) share.
    """
    persona = known_persona(id_kwarg(persona_id))
    return persona is None or face_reaches(actor, persona)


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


def character_for_web_ref(
    actor: ObjectDB, *, persona_id: object = None, object_id: object = None
) -> ObjectDB | None:
    """What a web client's persona id or object id reaches for ``actor``, or None (#5403).

    A persona id answers by ``face_reaches`` (the face worn, or one the actor knows is the
    same person). An object id answers for anything that is not a character, and for a
    character showing their own primary face. A character showing another face is reached by
    object id only by someone cleared to know who it is: the character, staff, a GM acting
    as a GM, the GM of the scene here, a viewer who has seen through the face, and a
    soul-tethered partner. Otherwise the answer is the same as for an id nobody has, so a
    sheet number read elsewhere says nothing about the figure under a mask.

    This grants no permission to act: presence and concealment are the caller's questions.
    """
    if persona_id is not None:
        persona = known_persona(id_kwarg(persona_id))
        if persona is None or not face_reaches(actor, persona):
            return None
        return character_behind(persona)
    target = _object_with_id(object_id)
    if target is None or _object_id_answers_for(actor, target):
        return target
    return None


def _object_with_id(value: object) -> ObjectDB | None:
    """The object ``value`` names as a primary key, read the way a query would read it."""
    if value is None or isinstance(value, bool):
        return None
    try:
        pk = ObjectDB._meta.pk.to_python(value)  # noqa: SLF001
        return ObjectDB.objects.get(pk=pk)
    except (ValidationError, OverflowError, ObjectDB.DoesNotExist):
        return None


def _object_id_answers_for(actor: ObjectDB, target: ObjectDB) -> bool:
    face = worn_persona(target)
    if face is None or face.persona_type == PersonaType.PRIMARY:
        return True
    if target == actor or finds_by_real_name(actor):
        return True
    sheet = actor.character_sheet
    if identity_revealed_to_viewer(face, viewer_sheet=sheet):
        return True
    if sheet is not None and any(row.target_id == target.pk for row in sheet.cached_soul_tethers):
        return True
    return IsSceneGMPrerequisite().is_met(actor)[0]


def web_action_kwargs(
    actor: ObjectDB, action: Action, kwargs: dict[str, Any]
) -> dict[str, Any] | None:
    """A web client's kwargs for ``action`` with characters checked, or None to refuse (#5403).

    For every name in ``action.objectdb_target_kwargs``: ``<name>_persona_id`` becomes the
    character under ``<name>``, and an object id under ``<name>`` or ``<name>_id`` that is a
    character must reach them (``character_for_web_ref``) and be someone the actor can
    perceive. A caller refuses with ``CANNOT_SEE_THEM_MESSAGE``, which is what a character
    who is not there is answered, so the two read alike. Things, places and numbers nobody
    has are left for the action to answer. An action whose own GM gate runs before it reads
    a target (``gm_gated_targets``) names people wherever they are.
    """
    resolved = dict(kwargs)
    for key in action.unplaced_character_kwargs:
        value = resolved.get(key)
        if value is not None:
            resolved[key] = _named_or_nobody_each(actor, value)
    # A typed menu request carries its own wire, which its action resolves.
    typed_menu = MENU_TARGET_KEY in kwargs
    for name in action.objectdb_target_kwargs:
        if not _settle_target_kwarg(actor, action, resolved, name, typed_menu=typed_menu):
            return None
    return resolved


def _settle_target_kwarg(
    actor: ObjectDB,
    action: Action,
    resolved: dict[str, Any],
    name: str,
    *,
    typed_menu: bool,
) -> bool:
    """Check one target name of ``resolved`` in place. False refuses the request."""
    persona_key = f"{name}_persona_id"
    reads_it = typed_menu or persona_key in action.persona_ids_it_reads
    if not reads_it and resolved.get(persona_key) is not None:
        target = character_for_web_ref(actor, persona_id=resolved.pop(persona_key))
        if target is None or not (action.gm_gated_targets or _in_front_of(actor, target)):
            return False
        resolved[name] = target
    if action.gm_gated_targets:
        return True
    return all(web_object_ref_passes(actor, resolved.get(key)) for key in (name, f"{name}_id"))


# A primary key no row has, so an action answers it with its own "not found" line.
_NOBODY = -1


def _named_or_nobody_each(actor: ObjectDB, value: object) -> object:
    """``_named_or_nobody`` for one value, or for each of a list or tuple of them."""
    if isinstance(value, (list, tuple)):
        return [_named_or_nobody(actor, each) for each in value]
    return _named_or_nobody(actor, value)


def _named_or_nobody(actor: ObjectDB, value: object) -> object:
    if character_for_web_ref(actor, object_id=value) is None:
        return _NOBODY
    return value


def web_object_ref_passes(actor: ObjectDB, value: object) -> bool:
    """False when ``value`` is the id of a character the actor may not name that way."""
    if isinstance(value, ObjectDB):
        return True
    target = _object_with_id(value)
    if target is None or target.character_sheet is None:
        return True
    return character_for_web_ref(actor, object_id=target.pk) is not None and _in_front_of(
        actor, target
    )


def character_in_front_of(actor: ObjectDB, persona_id: object) -> ObjectDB | None:
    """The character a clicked face reaches, when the actor can perceive them (#5403)."""
    target = character_for_web_ref(actor, persona_id=persona_id)
    if target is None or not _in_front_of(actor, target):
        return None
    return target


def named_by_face(actor: ObjectDB, actions: list[PlayerAction]) -> list[PlayerAction]:
    """``actions`` as a web client is sent them: no number for a character under another face.

    Such a target is named by the face worn, which dispatch resolves (#5403).
    """
    return [_by_face(actor, action) for action in actions]


def web_ids_of(
    actor: ObjectDB | None,  # noqa: OBJECTDB_PARAM - the viewer's body, or nobody
    obj: ObjectDB,  # noqa: OBJECTDB_PARAM - a prop or a character
) -> tuple[int | None, int | None]:
    """``(object_id, persona_id)`` for ``obj`` as a web client is sent them (#5403).

    A thing has its object id. A character has the face it wears, and its object id only
    when ``character_for_web_ref`` would take that number back from ``actor``.
    """
    face = worn_persona(obj)
    if face is None:
        return obj.pk, None
    answers = face.persona_type == PersonaType.PRIMARY or (
        actor is not None and _object_id_answers_for(actor, obj)
    )
    return (obj.pk if answers else None), face.pk


def _options_by_face(actor: ObjectDB, action: PlayerAction) -> PlayerAction:
    if not action.volatile_object_options:
        return action
    options = []
    for option in action.volatile_object_options:
        target = _object_with_id(option.object_id)
        if target is not None:
            object_id, persona_id = web_ids_of(actor, target)
            option = replace(option, object_id=object_id, persona_id=persona_id)  # noqa: PLW2901
        options.append(option)
    return cast("PlayerAction", replace(action, volatile_object_options=tuple(options)))


def _by_face(actor: ObjectDB, action: PlayerAction) -> PlayerAction:
    action = _options_by_face(actor, action)
    number = action.target_object_id
    if number is None or character_for_web_ref(actor, object_id=number) is not None:
        return action
    target = _object_with_id(number)
    if target is None:
        return action
    face_id = worn_persona(target).pk
    ref = action.ref
    if ref.target_object_id is not None:
        ref = replace(ref, target_object_id=None, target_persona_id=face_id)
    return cast(
        "PlayerAction",
        replace(action, ref=ref, target_object_id=None, target_persona_id=face_id),
    )


def _in_front_of(actor: ObjectDB, target: ObjectDB) -> bool:
    return target == actor or can_perceive(actor, target)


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
    persona = known_persona(owner_persona_id)
    if persona is None:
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
