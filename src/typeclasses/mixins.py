from functools import partial
from typing import TYPE_CHECKING, Any, Self, Union

from django.utils.functional import cached_property
from evennia.typeclasses.attributes import ModelAttributeBackend
from evennia.utils.utils import is_iter, lazy_property, make_iter

from core.descriptors import ReverseOneToOneOrNone
from core.message_text import fill_template
from core.outgoing import send
from evennia_extensions.cached_property import PoppedCachedProperty, PrunedCachedProperty
from evennia_extensions.nicks import NickHandler
from flows.object_states.base_state import BaseState
from flows.scene_data_manager import SceneDataManager
from flows.trigger_handler import TriggerHandler

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB
    from evennia.objects.objects import DefaultObject

    from world.character_sheets.models import CharacterSheet

DEFAULT_GENDER = "neutral"


class ObjectParent:
    """
    This is a mixin that can be used to override *all* entities inheriting at
    some distance from DefaultObject (Objects, Exits, Characters and Rooms).

    Just add any method that exists on `DefaultObject` to this class. If one
    of the derived classes has itself defined that same hook already, that will
    take precedence.

    """

    state_class = BaseState

    def msg(self: Union[Self, "DefaultObject"], *args: Any, **kwargs: Any) -> None:
        """Send a message to whoever plays this object, on commit inside ``sent_on_commit``."""
        send(partial(super().msg, *args, **kwargs))

    @lazy_property
    def nicks(self) -> NickHandler:
        """Evennia's nicks, held to our limits (#5699)."""
        return NickHandler(self, ModelAttributeBackend)

    @property
    def item_data(self: Union[Self, "DefaultObject"]):
        """Return a handler that provides unified data access for serialization."""
        from evennia_extensions.data_handlers import ObjectItemDataHandler

        return ObjectItemDataHandler(self)

    def get_object_state(
        self: Union[Self, "DefaultObject"],
        context: "SceneDataManager",
    ) -> BaseState:
        return self.state_class(obj=self, context=context)

    def msg_contents(
        self: Union[Self, "DefaultObject"],
        text=None,
        exclude=None,
        from_obj=None,
        mapping=None,
        raise_funcparse_errors=False,
        **kwargs,
    ) -> None:
        """Evennia's room broadcast, with each listener's line filled by ``fill_template``.

        Evennia's own reads the name ``$You()`` put in as part of the template, so a
        character whose name holds a brace could not speak (#5759). The rest is its contract:
        ``text`` may be ``(message, options)``, and ``from_obj`` is who "you" is. A listener a
        block keeps apart from ``from_obj`` hears nothing (ADR-6074), and one who muted them
        misses what they pose or say.
        """
        from core.wire_options import TextFrameOption
        from world.scenes.block_services import listeners_kept_from
        from world.scenes.mute_services import listeners_told_nothing_by
        from world.scenes.name_search import worn_persona

        template, options = text, {}
        if text and is_iter(text):
            template, options = text[0], text[1] if len(text) > 1 else {}
        caller = from_obj or self
        filled = {"you": caller, **(mapping or {})}
        excluded = make_iter(exclude) if exclude else ()
        face = worn_persona(from_obj) if from_obj is not None else None
        is_roleplay = options.get(TextFrameOption.INTERACTION_ECHO.value)
        kept_from = listeners_told_nothing_by if is_roleplay else listeners_kept_from
        kept_out = kept_from(face, self.contents) if face is not None else ()
        for receiver in self.contents:
            if receiver in excluded or receiver.pk in kept_out:
                continue
            line = fill_template(
                template,
                caller=caller,
                receiver=receiver,
                mapping=filled,
                raise_errors=raise_funcparse_errors,
            )
            receiver.msg(text=(line, options), from_obj=from_obj, **kwargs)

    @cached_property
    def trigger_handler(self: Union[Self, "DefaultObject"]) -> TriggerHandler:
        """Populate-once cache of active triggers for this object."""
        return TriggerHandler(owner=self)

    @PoppedCachedProperty
    def conditions(self: Union[Self, "DefaultObject"]):
        """Populate-once cache of active ConditionInstance rows for this object.

        Returns a ConditionHandler that loads the owner's active conditions on
        first access and serves subsequent reads query-free.  Character overrides
        this with CharacterConditionHandler (adds resistance_modifier).

        Dropped by every ``ConditionInstance`` write (``parent_cached_rows``).
        """
        from world.conditions.handlers import ConditionHandler

        return ConditionHandler(self)

    @PrunedCachedProperty
    def cached_behavior_packages(self: Union[Self, "DefaultObject"]) -> list:
        """The behavior packages attached to this object, loaded once (#5403).

        Every state built for the object reads them. ``BehaviorPackageInstance.save()``
        and ``delete()`` drop the list; a queryset or cascade delete nulls the deleted
        row's pk and the list skips it.
        """
        from behaviors.models import BehaviorPackageInstance

        return list(BehaviorPackageInstance.objects.select_related("definition").filter(obj=self))

    @PrunedCachedProperty
    def cached_object_properties(self: Union[Self, "DefaultObject"]) -> list:
        """The ``ObjectProperty`` rows stored on this object, loaded once (#5350).

        The one property reader asks it on every read of the object. ``ObjectProperty``
        saves and deletes drop the list (``PopsParentRowsMixin``).
        """
        from world.mechanics.models import ObjectProperty

        return list(ObjectProperty.objects.filter(object=self))

    @PrunedCachedProperty
    def cached_mission_givers(self: Union[Self, "DefaultObject"]) -> list:
        """The mission givers bound to this object, loaded once (#5403).

        Every look at the object asks whether it is a board or a detail giver.
        ``MissionGiver`` saves and deletes drop the list (``PopsParentRowsMixin``).
        """
        from world.missions.models import MissionGiver

        return list(MissionGiver.objects.filter(target=self).order_by("pk"))

    @PrunedCachedProperty
    def cached_challenge_instances(self: Union[Self, "DefaultObject"]) -> list:
        """The active challenges standing at this object, loaded once (#5557).

        Every step through an exit asks whether a challenge blocks it. ``ChallengeInstance``
        saves, deletes and ``update_with_reason`` writes drop the list
        (``PopsParentRowsMixin``). The loader leaves out an ended challenge, because a
        raw update that ends one leaves the row in memory marked active.
        """
        from world.mechanics.models import ChallengeInstance

        return list(
            ChallengeInstance.objects.filter(location=self, is_active=True)
            .select_related("template")
            .order_by("pk")
        )

    @PrunedCachedProperty
    def cached_opponent_rows(self: Union[Self, "DefaultObject"]) -> list:
        """Where this body stands as an opponent in an open fight, loaded once (#5998).

        Every look asks whether it has fallen. ``CombatOpponent`` saves and deletes drop the
        list (``PopsParentRowsMixin``). A fight that ends saves no opponent, so a reader asks
        the row's encounter as well.
        """
        from world.combat.services.encounter.participant import open_opponent_rows

        return list(open_opponent_rows([self.pk]))

    def active_mission_giver(self: Union[Self, "DefaultObject"], giver_kind: str):
        """The first active giver of ``giver_kind`` bound to this object, or None."""
        return next(
            (
                giver
                for giver in self.cached_mission_givers
                if giver.giver_kind == giver_kind and giver.is_active
            ),
            None,
        )

    @property
    def character_sheet(self: Union[Self, "DefaultObject"]) -> "CharacterSheet | None":
        """This object's CharacterSheet, or None for anything that isn't a character.

        The safe, explicit replacement for ``obj.character_sheet``:
        ``sheet_data`` is the reverse OneToOne from ``CharacterSheet.character`` and
        raises on sheetless objects — the getattr idiom only "worked" because Django's
        RelatedObjectDoesNotExist subclasses AttributeError, which also swallowed
        genuine attribute bugs. Use this on maybe-not-a-character objects; use
        ``obj.sheet_data`` directly where a missing sheet is a hard bug.
        """
        from world.character_sheets.models import CharacterSheet

        try:
            return self.sheet_data
        except CharacterSheet.DoesNotExist:
            return None

    # Reverse-OneToOne safe accessors (the *_or_none family, #2386): missing row
    # → None; genuine attribute bugs still raise. Use the raw accessor where a
    # missing row is a hard bug; use world.areas.services.get_room_profile when
    # you want get-or-create.
    room_profile_or_none = ReverseOneToOneOrNone("room_profile")
    item_instance_or_none = ReverseOneToOneOrNone("item_instance")

    @cached_property
    def positions_cached(self: Union[Self, "DefaultObject"]) -> list:
        """This object's tactical positions — the Prefetch/query shared interface.

        Lives on ObjectParent (not Room) because ``Position.room`` is an FK to
        bare ObjectDB: any object may be asked for its positions and answers
        with an empty list rather than AttributeError. Combat's encounter
        queryset pre-fills this name via ``Prefetch(..., to_attr=
        "positions_cached")`` (world/combat/views.py); independent callers get
        the same shape — nested ``passable_edges_as_a`` / ``passable_edges_as_b``
        / ``all_edges_as_a`` attrs and the rampart join — from this lazy query
        (4 bounded queries, no per-position N+1). Invalidated by
        Position/PositionEdge save/delete and the bulk positioning services via
        ``world.areas.positioning.models.invalidate_position_graph_caches``.
        """
        from django.db.models import Prefetch

        from world.areas.positioning.models import PositionEdge, PositionFeature

        passable = PositionEdge.objects.filter(is_passable=True)
        return list(
            self.positions.select_related(
                "rampart__element_profile", "terrain__art"
            ).prefetch_related(
                Prefetch(
                    "features",
                    queryset=PositionFeature.objects.select_related("feature_type__art"),
                    to_attr="features_cached",
                ),
                Prefetch("edges_as_a", queryset=passable, to_attr="passable_edges_as_a"),
                Prefetch("edges_as_b", queryset=passable, to_attr="passable_edges_as_b"),
                Prefetch(
                    "edges_as_a",
                    queryset=PositionEdge.objects.select_related(
                        "gating_challenge__template", "source_rampart"
                    ),
                    to_attr="all_edges_as_a",
                ),
            )
        )

    @property
    def scene_data(self: Union[Self, "DefaultObject"]):
        """Return the SceneDataManager from our containing location."""
        if self.location:
            return self.location.scene_data
        return None

    @property
    def scene_state(self: Union[Self, "DefaultObject"]) -> BaseState | None:
        """Return the state object representing this entity in the scene."""
        scene_data = self.scene_data
        if scene_data:
            return scene_data.get_state_by_pk(self.pk)
        return None

    @property
    def gender(self: Union[Self, "DefaultObject"]) -> str:
        """Gender used by funcparser pronoun helpers."""
        return DEFAULT_GENDER

    def get_display_name(
        self: Union[Self, "DefaultObject"],
        looker=None,
        **kwargs,
    ) -> str:
        """Return the display name using state data when available.

        A character with no location (offline, offstage) is still named by the face they wear
        (#5403): without a state here the stock name, the real one, would be printed.
        """
        state = self.scene_state
        if state is None and self.character_sheet is not None:
            from flows.scene_data_manager import SceneDataManager

            state = SceneDataManager().initialize_state_for_object(self)
        if state:
            # A looker with no location has no state of their own; the object stands in.
            looker_state = (looker.scene_state or looker) if looker else None
            return state.get_display_name(looker_state, **kwargs)
        return super().get_display_name(looker, **kwargs)

    def get_search_result(  # noqa: PLR0913 - mirrors Evennia's signature exactly
        self: Union[Self, "DefaultObject"],
        searchdata,
        attribute_name=None,
        typeclass=None,
        candidates=None,
        exact=False,
        use_dbref=None,
        tags=None,
        **kwargs,
    ):
        """Evennia's name search, with a character matched only by the face it wears (#5403).

        Every typed lookup (``look``, any command that resolves a name through ``search``)
        passes here. A character whose real name the searcher may not know is never found by
        it, and is found by the name of the persona worn now. A search near the searcher
        never finds what it cannot perceive (#5350). Searches by attribute or by dbref are
        Evennia's own.
        """
        results = super().get_search_result(
            searchdata,
            attribute_name=attribute_name,
            typeclass=typeclass,
            candidates=candidates,
            exact=exact,
            use_dbref=use_dbref,
            tags=tags,
            **kwargs,
        )
        if attribute_name is not None or (
            isinstance(searchdata, str) and searchdata.startswith("#")
        ):
            return results
        from world.scenes.name_search import narrow_to_worn_names

        found = narrow_to_worn_names(self, searchdata, results, candidates=candidates, exact=exact)
        from world.apartments.doors import without_apartment_doors

        # An apartment's door bears its resident's name (#5819). Near the searcher it answers
        # to the name only when nobody else does; a search of the whole game never finds it.
        others = without_apartment_doors(found)
        return perceived_by(self, others or found) if candidates is not None else others


def perceived_by(searcher: "DefaultObject | ObjectDB", found: list) -> list:
    """The matches of a local name search that ``searcher`` perceives (#5350).

    A concealed character or thing is left out, so a typed name answers as if it matched
    nothing, the way the room's list of characters already leaves it out. Evennia's
    candidates are already what is in reach, so only the concealment half of
    ``can_perceive`` is asked. The searcher always finds itself. Only a character perceives:
    a room or a thing that searches keeps every match. Staff and a GM acting as one keep
    every match too, as they do for real names, so their tools can name a hidden character.
    """
    from typeclasses.characters import Character  # characters imports this module
    from world.conditions.services import passes_concealment_check
    from world.scenes.name_search import finds_by_real_name

    if not isinstance(searcher, Character) or finds_by_real_name(searcher):
        return found
    return [obj for obj in found if obj == searcher or passes_concealment_check(searcher, obj)]
