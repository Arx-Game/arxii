"""
Room

Rooms are simple containers that has no location of their own.

"""

from django.utils.functional import cached_property
from evennia.objects.objects import DefaultRoom

from evennia_extensions.models import RoomProfile
from flows.object_states.room_state import RoomState
from flows.scene_data_manager import SceneDataManager
from typeclasses.mixins import ObjectParent
from world.forms.studies_after_cast import StudiesAfterCast
from world.narrative.line_cooldowns import LineCooldowns
from world.scenes.models import Scene

# Typeclass path repeated across is_typeclass checks; centralized for dedup.
_CHARACTER_TYPECLASS = "typeclasses.characters.Character"


class Room(ObjectParent, DefaultRoom):
    """
    Rooms are like any Object, except their location is None
    (which is default). They also use basetype_setup() to
    add locks so they cannot be puppeted or picked up.
    (to change that, use at_object_creation instead)

    See mygame/typeclasses/objects.py for a list of
    properties and methods available on all Objects.
    """

    state_class = RoomState

    def at_object_creation(self):
        """Called once when the room is first created via Evennia."""
        super().at_object_creation()
        RoomProfile.objects.get_or_create(objectdb=self)

    @cached_property
    def item_data(self):
        """Room-specific item data handler."""
        from evennia_extensions.data_handlers import RoomItemDataHandler

        return RoomItemDataHandler(self)

    @cached_property
    def line_cooldowns(self) -> LineCooldowns:
        """When each line last fired here, in memory only (#5505): see ``line_cooldowns``."""
        return LineCooldowns()

    @cached_property
    def studies_after_cast(self) -> StudiesAfterCast:
        """Studies waiting on a sight cast in this room's fight, in memory only (#5423)."""
        return StudiesAfterCast()

    @cached_property
    def scene_data(self) -> SceneDataManager:
        """Return the SceneDataManager associated with this room."""
        return SceneDataManager()

    @property
    def active_scene(self) -> Scene | None:
        """Scene currently running in this room.

        Read through ``get_active_scene``, the one location-to-scene resolver, so
        it is derived from the database and only cached in memory. Until #4418 it
        was an ``ndb`` value only ``broadcast_scene_message(START)`` ever set, and
        Start Scene stopped calling that in #3069: every ``room_state`` push after
        a scene began (a PC entering, an NPC placed, a reconnect, a restart)
        carried no scene, and ``/game`` dropped the feed and the scene actions.
        A cached scene that has since finished is dropped and looked up again. An
        empty answer (None) is cached too, so a room with no scene is not queried
        again until a scene starts or ends there (``invalidate_active_scene_cache``).
        """
        from world.scenes.interaction_services import (
            get_active_scene,
            invalidate_active_scene_cache,
        )

        scene = get_active_scene(self)
        if scene is not None and not scene.is_active:
            invalidate_active_scene_cache(self)
            scene = get_active_scene(self)
        return scene

    @active_scene.setter
    def active_scene(self, value: Scene | None) -> None:
        """Cache ``value`` as the active scene for this room (the scene services
        set it when a scene starts or ends)."""
        self._active_scene_cache = value

    @property
    def dominant_affinity(self):
        """Dominant cascade affinity for this room, or None if inert.

        Computed from the room's cascade resonances. Used by the filter DSL
        to gate MOVED triggers on room affinity
        (path: ``destination.dominant_affinity.name``).
        """
        from world.magic.services.resonance_environment import get_room_dominant_affinity

        return get_room_dominant_affinity(self)

    @property
    def sentient_contents(self) -> list:
        """Return objects in this room that have active sessions."""
        sentients = []
        for obj in self.contents:
            try:
                if obj.sessions.all():
                    sentients.append(obj)
            except AttributeError:
                continue
        return sentients

    def _broadcast_room_state(self, exclude=None, leaving=None) -> None:
        """Send ``room_state`` updates to room occupants.

        Args:
            exclude: Object to omit from notifications.
            leaving: Somebody or something on its way out, still in ``contents`` while the
                move runs: it is not sent the list, and the list leaves it out (#5774).
        """
        room_state = self.scene_state
        if room_state is None:
            return
        for obj in self.sentient_contents:
            if obj is exclude or obj is leaving:
                continue
            if hasattr(obj, "send_room_state"):
                obj.send_room_state(leaving=leaving)

    def at_object_delete(self) -> bool:
        """Nobody comes back to a room that is gone, so its scene waits for nobody."""
        if not super().at_object_delete():
            return False
        from world.scenes.round_services import end_scene_of_deleted_room

        end_scene_of_deleted_room(self)
        return True

    def at_object_receive(self, obj, source_location, **kwargs):
        """Notify occupants when an object enters.

        Args:
            obj: Object entering the room.
            source_location: Where the object came from.
            **kwargs: Arbitrary keyword arguments.
        """
        super().at_object_receive(obj, source_location, **kwargs)
        self._end_scene_left_by_others(obj)
        # Before the lists go out: each one says whether its reader runs the scene.
        self._give_scene_to_table_gm(obj)
        self._broadcast_room_state(exclude=obj)
        self._echo_public_gossip(obj)
        self._echo_hub_tidings(obj)

    def _end_scene_left_by_others(self, obj) -> None:
        """A private scene everybody has left does not take in a stranger who walks in."""
        if not obj.is_typeclass(_CHARACTER_TYPECLASS, exact=False):
            return
        from world.player_submissions.services import run_safely
        from world.scenes.round_services import end_scene_left_to_a_stranger

        run_safely("end_scene_left", lambda: end_scene_left_to_a_stranger(self, obj))

    def _give_scene_to_table_gm(self, obj) -> None:
        """Make a table's GM a GM of the scene running here once a member is here with them.

        Asked at every arrival, because either of the two may come second. A room with no
        scene stops at the cached lookup.
        """
        if not obj.is_typeclass(_CHARACTER_TYPECLASS, exact=False):
            return
        from world.player_submissions.services import run_safely
        from world.scenes.interaction_services import get_active_scene
        from world.scenes.scene_admin_services import enroll_present_table_gms

        scene = get_active_scene(self)
        if scene is not None:
            run_safely("table_gm_on_enter", lambda: enroll_present_table_gms(scene, self))

    def _echo_public_gossip(self, obj) -> None:
        """Let a character arriving at a social hub overhear its public gossip (#1572).

        No-op for non-characters and non-hub rooms (the latter short-circuits cheaply, so this
        never touches the region closure on ordinary moves).
        """
        if not obj.is_typeclass(_CHARACTER_TYPECLASS, exact=False):
            return
        from world.secrets.gossip import public_gossip_lines

        lines = public_gossip_lines(self)
        if lines:
            obj.msg("\n".join(lines))

    def _echo_hub_tidings(self, obj) -> None:
        """Give an arriving character a taste of the civic hub's freshest tidings (#1450).

        Only fires in rooms carrying an active hub feature (Notice Board / Town Crier),
        so ordinary moves short-circuit on one cheap feature lookup. Echoes the two
        freshest items; ``tidings local`` is the full read.
        """
        if not obj.is_typeclass(_CHARACTER_TYPECLASS, exact=False):
            return
        from world.areas.services import get_room_profile
        from world.room_features.constants import RoomFeatureServiceStrategy
        from world.room_features.services import active_hub_feature

        feature = active_hub_feature(get_room_profile(self))
        if feature is None:
            return
        from world.tidings.services import hub_feed_for_room

        feed = hub_feed_for_room(self, limit=2)
        if not feed:
            return
        is_crier = feature.feature_kind.service_strategy == RoomFeatureServiceStrategy.TOWN_CRIER
        # PLACEHOLDER flavor lines (Apostate rewrite pass; keep dash-free).
        lead = (
            "|wA crier's voice carries over the square:|n"
            if is_crier
            else "|wFresh postings crowd the notice board here:|n"
        )
        lines = [lead, *(f"  {item.subject}: {item.headline}" for item in feed)]
        obj.msg("\n".join(lines))

    def at_object_leave(self, obj, target_location, **kwargs):
        """Notify occupants when an object leaves.

        Args:
            obj: Object leaving the room.
            target_location: Destination of the object.
            **kwargs: Arbitrary keyword arguments.
        """
        super().at_object_leave(obj, target_location, **kwargs)
        self._broadcast_room_state(leaving=obj)
        # #1479 Task 8: a departure may remove the last potential rescuer from a
        # downed victim in this room — resolve their abandonment fate immediately.
        from world.scenes.round_services import resolve_solo_abandoned_victims

        resolve_solo_abandoned_victims(self, departing=obj)
        # #1479 (plummet): a departure may leave a falling character with no one to
        # catch them — the fall completes to impact immediately rather than freezing
        # mid-air (falling is environmental, never abandonment-pool-resolved).
        from world.areas.positioning.plummet import resolve_unattended_plummets

        resolve_unattended_plummets(self, departing=obj)
        # #1361: a departure may leave this room's active scene empty — finish it
        # immediately rather than leaving it open indefinitely.
        from world.scenes.round_services import finish_scene_walked_out_of

        finish_scene_walked_out_of(self, obj)
        # #2356: remove a departing character from the room's speaker queue.
        if obj.is_typeclass(_CHARACTER_TYPECLASS, exact=False):
            from world.scenes.models import Persona
            from world.scenes.services import active_persona_for_sheet
            from world.scenes.speaker_queue_services import (
                remove_persona_from_room_queues,
            )

            sheet = obj.character_sheet
            if sheet is not None:
                try:
                    persona = active_persona_for_sheet(sheet)
                    remove_persona_from_room_queues(self, persona)
                except Persona.DoesNotExist:
                    pass
