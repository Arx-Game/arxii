"""What a round that fails to resolve leaves behind: nothing (#5753).

The database rolls such a round back. The identity map does not: a row the round wrote keeps
the refused values for every later reader (``core.identity_map``). And until a declaration
changes, the round would fail the same way again.
"""

from __future__ import annotations

from functools import cache

from django.apps import apps
from evennia.objects.models import ObjectDB
from evennia.utils.idmapper.models import SharedMemoryModel

from core.identity_map import CacheGuard
from core.table_cache import forget_all_table_reads
from evennia_extensions.mixins import clear_django_cached_properties
from world.areas.positioning.models import Position, invalidate_position_graph_caches
from world.character_sheets.models import CharacterSheet
from world.combat.constants import ParticipantStatus
from world.combat.models import (
    ClashContributionDeclaration,
    CombatEncounter,
    CombatOpponent,
    CombatParticipant,
    CombatRoundAction,
    CombatRoundActionTarget,
    RoundChallengeDeclaration,
    SustainedAction,
)
from world.combat.services.thing_damage import things_to_strike
from world.magic.audere_majora import any_character_mid_audere_majora_crossing
from world.mechanics.meters.runtime import _STATES as _METERS

_OWNERS = (CombatEncounter, CombatParticipant, CombatOpponent, CharacterSheet, ObjectDB, Position)


@cache
def _our_models() -> tuple[type[SharedMemoryModel], ...]:
    """Every identity-mapped model of this app, and the game objects."""
    return (
        ObjectDB,
        *(
            model
            for model in apps.get_app_config("arxii").get_models()
            if issubclass(model, SharedMemoryModel) and not model._meta.proxy  # noqa: SLF001
        ),
    )


@cache
def _models_of_a_fight() -> dict[type[SharedMemoryModel], list[tuple[str, type]]]:
    """Each model with a key to a fight, its fighters, their sheets, their objects or a place
    in the room, and those keys: a fighter's anima, vitals, fatigue, conditions, engagement,
    declarations, a thing's damage, a wall between two places, a rampart, ..."""
    found = {}
    for model in _our_models():
        keys = [
            (field.attname, field.related_model)
            for field in model._meta.concrete_fields  # noqa: SLF001
            if field.is_relation and field.related_model in _OWNERS
        ]
        if keys:
            found[model] = keys
    return found


class FightInMemory:
    """The fight's rows as the identity map holds them before a try, to put them back after."""

    def __init__(self, encounter: CombatEncounter) -> None:
        self._encounter = encounter
        self._guard = CacheGuard()
        seats = encounter.participants.values_list("pk", "character_sheet_id")
        foes = encounter.opponents.values_list("pk", "objectdb_id")
        participant_ids = {pk for pk, _ in seats}
        opponent_ids = {pk for pk, _ in foes}
        room = encounter.room
        things = things_to_strike(room) if room is not None else []
        # A sheet has the pk of its character object.
        body_ids = {body for _, body in [*seats, *foes] if body is not None}
        ids: dict[type, set[int]] = {
            CombatEncounter: {encounter.pk},
            CombatParticipant: participant_ids,
            CombatOpponent: opponent_ids,
            CharacterSheet: body_ids,
            ObjectDB: body_ids | {thing.pk for thing in things},
            Position: set(Position.objects.filter(room=room).values_list("pk", flat=True)),
        }
        self._bodies = [
            body for pk in body_ids if (body := ObjectDB.get_cached_instance(pk)) is not None
        ]
        self._bodies += things
        self._rows = [
            encounter,
            *(
                row
                for model, keys in _models_of_a_fight().items()
                for row in model.get_all_cached_instances()
                if any(row.__dict__.get(name) in ids[owner] for name, owner in keys)
            ),
        ]
        self._guard.keep(*self._rows, *self._bodies)
        self._guard.watch_created(*_our_models())

    def put_back(self) -> None:
        """Call this after the rollback. A row the try created or read is evicted, and what the
        kept rows had worked out from others is worked out again."""
        self._guard.restore()
        forget_all_table_reads()
        for row in self._rows:
            clear_django_cached_properties(row)
            row.__dict__.pop("_prefetched_objects_cache", None)
            row.__dict__.pop(_METERS, None)
        for body in self._bodies:
            triggers = body.__dict__.get("trigger_handler")
            clear_django_cached_properties(body)
            if triggers is not None:
                # It also counts what has fired this scene, which no row holds.
                triggers.refresh()
                body.__dict__["trigger_handler"] = triggers
            body.contents_cache.init()
        if self._encounter.room is not None:
            self._encounter.room.contents_cache.init()
            invalidate_position_graph_caches(self._encounter.room)


def declarations_of_the_round(encounter: CombatEncounter) -> tuple[object, ...]:
    """What the round resolves from, to tell a changed one by: everything declared for it, who
    holds a seat, and whether a pause or an undecided Audere Majora crossing holds it up."""
    of_the_round = {
        "participant__encounter": encounter,
        "round_number": encounter.round_number,
    }
    rows = (
        encounter.participants.order_by("pk").values_list("pk", "status"),
        encounter.opponents.order_by("pk").values_list("pk", "status"),
        CombatRoundAction.objects.filter(**of_the_round).order_by("pk").values_list(),
        CombatRoundActionTarget.objects.filter(
            action__participant__encounter=encounter, action__round_number=encounter.round_number
        )
        .order_by("pk")
        .values_list(),
        RoundChallengeDeclaration.objects.filter(**of_the_round).order_by("pk").values_list(),
        ClashContributionDeclaration.objects.filter(**of_the_round).order_by("pk").values_list(),
        SustainedAction.objects.filter(encounter=encounter).order_by("pk").values_list(),
    )
    held_up = encounter.is_paused or any_character_mid_audere_majora_crossing(
        seat.character_sheet
        for seat in encounter.participants.filter(status=ParticipantStatus.ACTIVE).select_related(
            "character_sheet"
        )
    )
    return (encounter.round_number, held_up, *(tuple(found) for found in rows))
