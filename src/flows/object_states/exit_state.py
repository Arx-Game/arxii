"""Exit permission predicates shared by inspection and execution."""

from typing import TYPE_CHECKING, cast

from django.db.models import prefetch_related_objects

from evennia_extensions.cached_property import fill_cold_lists
from evennia_extensions.constants import ExitKind
from evennia_extensions.models import ObjectDisplayData
from evennia_extensions.services.exits import is_locked, profile_of
from flows.object_states.base_state import BaseState

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB
    from evennia.objects.objects import DefaultObject


def _actor_lacks_room_standing(actor_obj: "ObjectDB", room: "ObjectDB") -> bool:
    from world.locations.constants import LocationRole  # noqa: PLC0415
    from world.locations.services import has_standing  # noqa: PLC0415
    from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

    sheet = actor_obj.character_sheet
    if sheet is None:
        return True
    persona = active_persona_for_sheet(sheet)
    return not has_standing(persona, cast("DefaultObject", room), at_least=LocationRole.GUEST)


def preload_exits(exits: "list[ObjectDB]") -> None:
    """Load what a look reads from every exit, one query for each kind of row.

    Without it each exit asks for its own rows the first time, so a room's first look costs
    more the more doors it has (#5819). Only what an exit does not hold yet is read; what it
    holds, and how a write drops it, are unchanged.
    """
    if not exits:
        return
    from behaviors.models import BehaviorPackageInstance  # noqa: PLC0415
    from flows.trigger_handler import fill_trigger_rows  # noqa: PLC0415
    from world.conditions.handlers import fill_condition_rows  # noqa: PLC0415
    from world.instances.models import InstancedRoom  # noqa: PLC0415
    from world.missions.models import MissionGiver  # noqa: PLC0415

    prefetch_related_objects(
        exits, "db_destination__room_profile", "display_data", "exit_profile", "sheet_data"
    )
    _fill_aliases(exits)
    fill_condition_rows([exit_obj.conditions for exit_obj in exits])
    fill_trigger_rows([exit_obj.trigger_handler for exit_obj in exits])
    fill_cold_lists(
        exits,
        "cached_behavior_packages",
        lambda ids: (
            (row.obj_id, row)
            for row in BehaviorPackageInstance.objects.select_related("definition").filter(
                obj_id__in=ids
            )
        ),
    )
    fill_cold_lists(
        exits,
        "cached_mission_givers",
        lambda ids: (
            (row.target_id, row)
            for row in MissionGiver.objects.filter(target_id__in=ids).order_by("pk")
        ),
    )
    profiles = [
        exit_obj.db_destination.room_profile_or_none
        for exit_obj in exits
        if exit_obj.db_destination is not None
    ]
    fill_cold_lists(
        [profile for profile in profiles if profile is not None],
        "cached_instance_data",
        lambda ids: ((row.room_id, row) for row in InstancedRoom.objects.filter(room_id__in=ids)),
    )
    for exit_obj in exits:
        if exit_obj.item_data.__dict__.get("_display_data_cache") is None:
            exit_obj.item_data.__dict__["_display_data_cache"] = _display_row(exit_obj)


def _display_row(exit_obj: "ObjectDB") -> "ObjectDisplayData | None":
    try:
        return exit_obj.display_data
    except ObjectDisplayData.DoesNotExist:
        return None


def _fill_aliases(exits: "list[ObjectDB]") -> None:
    """Evennia's alias handler for each exit that has read none, from one query."""
    cold = {
        exit_obj.pk: exit_obj.aliases
        for exit_obj in exits
        if not exit_obj.aliases.__dict__.get("_cache_complete")
        and not exit_obj.aliases.__dict__.get("_cache")
    }
    if not cold:
        return
    found: dict[int, dict[str, object]] = {pk: {} for pk in cold}
    links = (
        exits[0]
        .db_tags.through.objects.filter(
            objectdb_id__in=list(cold), tag__db_model="objectdb", tag__db_tagtype="alias"
        )
        .select_related("tag")
    )
    for link in links:
        tag = link.tag
        category = tag.db_category.lower() if tag.db_category else None
        found[link.objectdb_id][f"{tag.db_key.lower()}-{category}"] = tag
    for pk, handler in cold.items():
        handler._cache = found[pk]  # noqa: SLF001 - what ``TagHandler._fullcache`` sets
        handler._cache_complete = True  # noqa: SLF001


def builtin_traversal_allowed(exit_obj: "ObjectDB", actor_obj: "ObjectDB | None" = None) -> bool:
    """Check the existing window, lock, bars and publication gates in order."""
    profile = profile_of(exit_obj)
    if profile and profile.exit_kind == ExitKind.WINDOW and not profile.is_open:
        return False
    if actor_obj is None:
        return True
    if _halves_refusing(exit_obj, actor_obj):
        return False
    from world.apartments.doors import hidden_door_ids  # noqa: PLC0415

    # An absent resident's door is no way in for a stranger, locked or not (#5819).
    if exit_obj.pk in hidden_door_ids(exit_obj.location, actor_obj):
        return False
    if actor_obj.is_story_runner:
        return True
    destination = exit_obj.destination
    if destination is None:
        return True
    destination_profile = destination.room_profile_or_none
    return destination_profile is None or destination_profile.published_at is not None


NO_WAY_MESSAGE = "You cannot go that way."
LOCKED_MESSAGE = "That way is locked."


def traversal_refusal(exit_obj: "ObjectDB", actor_obj: "ObjectDB | None") -> str:
    """What to tell ``actor_obj``, whom ``exit_obj`` just refused.

    An absent resident's door is never said to be there, so never said to be locked.
    """
    from world.apartments.doors import hidden_door_ids  # noqa: PLC0415

    if (
        actor_obj is None
        or not any(is_locked(half) for half in _halves_refusing(exit_obj, actor_obj))
        or exit_obj.pk in hidden_door_ids(exit_obj.location, actor_obj)
    ):
        return NO_WAY_MESSAGE
    return LOCKED_MESSAGE


def _halves_refusing(exit_obj: "ObjectDB", actor_obj: "ObjectDB") -> "list[ObjectDB]":
    """The exits of this door whose lock or bars stop this actor going through.

    They stop a stranger going into the room they guard, never out of it (#5829).
    """
    from world.apartments.doors import holding_halves, room_the_lock_guards  # noqa: PLC0415

    refusing = []
    for half in holding_halves(exit_obj):
        room = room_the_lock_guards(half)
        if room is None or room == exit_obj.location:
            continue
        if _actor_lacks_room_standing(actor_obj, room):
            refusing.append(half)
    return refusing


class ExitState(BaseState):
    """State wrapper for exit objects."""

    def can_move(self, actor: BaseState | None = None, dest: BaseState | None = None) -> bool:
        """Prevent moving exits."""
        return False

    def can_traverse(self, actor: BaseState | None = None) -> bool:
        """Run built-in gates before the unchanged ordered execution hooks."""
        if not builtin_traversal_allowed(self.obj, None if actor is None else actor.obj):
            return False
        result = self._run_package_hook("can_traverse", actor)
        return bool(result) if result is not None else True
