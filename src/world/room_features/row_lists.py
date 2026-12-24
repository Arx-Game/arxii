"""The rows a room keeps in memory about what stands, hangs or is posted in it (#5557).

A step into a room asks about its civic hub, traps, clue triggers, ward, alarm, decorations,
re-entry bars, posted guards and doormen, mission givers, instanced destinations and
functionaries. Each table's rows hang off one room profile, so the profile keeps them in a
list and a reader filters the list in Python. A row's save or delete drops the list it is in
(``PopsParentRowsMixin`` on each model, naming the list in ``parent_cached_rows``); a queryset
``update_with_reason``, ``bulk_create`` or cascade delete drops it too (``core.managers``,
``core.deletion``).

Anything that depends on the clock is compared by the reader, never baked into a list.
"""

from __future__ import annotations

from evennia_extensions.cached_property import PrunedCachedProperty


class RoomRowListsMixin:
    """The row lists ``RoomProfile`` keeps for the room features, guards and warrants at it."""

    @PrunedCachedProperty
    def cached_room_feature_instances(self) -> list:
        """The feature installed here, dissolved or not (at most one: the key is one-to-one).
        A reader skips one with ``dissolved_at`` set."""
        from world.room_features.models import RoomFeatureInstance  # noqa: PLC0415

        return list(
            RoomFeatureInstance.objects.filter(room_profile=self).select_related("feature_kind")
        )

    @PrunedCachedProperty
    def cached_ward_details(self) -> list:
        """The ward set on this room, dissolved or lapsed or not (at most one)."""
        from world.room_features.models import RoomWardDetails  # noqa: PLC0415

        return list(RoomWardDetails.objects.filter(room_profile=self))

    @PrunedCachedProperty
    def cached_alarm_details(self) -> list:
        """The alarm set on this room, dissolved or not (at most one)."""
        from world.room_features.models import RoomAlarmDetails  # noqa: PLC0415

        return list(RoomAlarmDetails.objects.filter(room_profile=self))

    @PrunedCachedProperty
    def cached_armed_traps(self) -> list:
        """The armed traps set in this room, in the order ``Trap`` lists them. Disarming one
        saves it, which drops this list."""
        from world.room_features.models import Trap  # noqa: PLC0415

        return list(Trap.objects.filter(room_profile=self, is_armed=True))

    @PrunedCachedProperty
    def cached_clue_triggers(self) -> list:
        """The clue triggers that fire on entering this room."""
        from world.clues.models import ClueTrigger  # noqa: PLC0415

        return list(
            ClueTrigger.objects.filter(room_profile=self, is_active=True).select_related("clue")
        )

    @PrunedCachedProperty
    def cached_decorations(self) -> list:
        """The decorations placed in this room, in the order they were placed."""
        from world.buildings.models import RoomDecoration  # noqa: PLC0415

        return list(
            RoomDecoration.objects.filter(room_profile=self)
            .select_related("kind")
            .order_by("placed_at", "pk")
        )

    @PrunedCachedProperty
    def cached_polish_rows(self) -> list:
        """What this room is polished in, one row a category (#5771)."""
        from world.buildings.models import RoomPolish  # noqa: PLC0415

        return list(RoomPolish.objects.filter(room=self).select_related("category"))

    @PrunedCachedProperty
    def cached_expulsion_bars(self) -> list:
        """The re-entry bars on this room that have not been lifted. Lifting one saves it,
        which drops this list. A bar never ends by the clock."""
        from world.npc_services.models import ExpulsionBar  # noqa: PLC0415

        return list(ExpulsionBar.objects.filter(room=self, lifted_at__isnull=True))

    @PrunedCachedProperty
    def cached_npc_assignments(self) -> list:
        """The NPCs posted to this room now (guard, doorman, servant), newest first."""
        from world.npc_services.models import NPCAssignment  # noqa: PLC0415

        return list(
            NPCAssignment.objects.filter(room=self, is_active=True).select_related(
                "functionary", "npc_asset"
            )
        )

    @PrunedCachedProperty
    def cached_functionaries(self) -> list:
        """The NPC placements standing in this room now, with their roles."""
        from world.npc_services.models import Functionary  # noqa: PLC0415

        return list(Functionary.objects.filter(room=self, is_active=True).select_related("role"))

    @PrunedCachedProperty
    def cached_instance_data(self) -> list:
        """The instance record of this room, when it is an instanced room (at most one)."""
        from world.instances.models import InstancedRoom  # noqa: PLC0415

        return list(InstancedRoom.objects.filter(room=self))
