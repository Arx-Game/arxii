from __future__ import annotations

import contextlib
from dataclasses import dataclass
from datetime import timedelta
from typing import TYPE_CHECKING, Any, cast
import uuid

from django.core.exceptions import ObjectDoesNotExist
from django.db import IntegrityError, transaction
from django.db.models import F, IntegerField, OuterRef, Q, QuerySet, Subquery
from django.db.models.functions import Coalesce
from django.utils import timezone

from web.webclient.message_types import WebsocketMessageType
from world.conditions.thumbnail_services import persona_face_url
from world.scenes.block_services import (
    listeners_kept_from,
    social_control_excluded_target_ids,
)
from world.scenes.constants import (
    FOLLOWED_BY_EAR_MODES,
    InteractionMode,
    InteractionVisibility,
    PoseKind,
    ScenePrivacyMode,
)
from world.scenes.line_rendering import render_line
from world.scenes.models import (
    Interaction,
    InteractionTargetPersona,
    Persona,
    PoseSubmission,
    Scene,
    ephemeral_interaction_id,
)
from world.scenes.place_models import InteractionReceiver, Place
from world.scenes.reachability import UnreachableError, persona_can_receive
from world.scenes.thread_services import (
    InteractionThreadError,
    ReplyTarget,
    assign_interaction_thread,
    thread_anchor_ids,
    thread_root_id,
)
from world.scenes.types import (
    FeedFieldsPayload,
    InteractionPayload,
    PersonaPayload,
    ReplyParentPayload,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable

    from evennia.accounts.models import AccountDB
    from evennia.objects.models import ObjectDB

    from evennia_extensions.models import RoomProfile
    from world.character_sheets.models import CharacterSheet
    from world.companions.models import Companion
    from world.magic.models import FuryTier, SceneEntryEndorsement
    from world.scenes.models import SceneRound
    from world.scenes.types import NarratedEventPayload
    from world.species.models import Language

DELETION_WINDOW_DAYS = 30

# #3787 Task 4 - approved demo copy (Screen 3). Fixed regardless of WHY a target
# is unreachable (place-scoped, receiver-scoped, or whisper): both routes it
# names (address the room, or whisper) are always available to the writer.
_TARGET_UNREACHABLE_HINT = "Address the room to reach them, or send a whisper. Your draft is kept."
# #3827 - a neutral refusal for a private Block or IC Mute. It must not confirm which
# moderation control matched, while preserving the same typed target-refusal contract.
_TARGET_SOCIAL_CONTROL_DETAIL = "The selected target is unavailable for this interaction."
_TARGET_SOCIAL_CONTROL_HINT = "Your draft is kept."
# The threshold (#3867): present in the room, not yet in the scene.
_THRESHOLD_HINT = (
    "They can be addressed after their first pose, or reached by a whisper. Your draft is kept."
)

# #3787 Task 8 - telnet parity for the web reader's InvolvementFlag ("This happened
# to you"). One phrasing for every row kind that carries target_personas (spec
# decision 8) - see _send_to_objects.
_INVOLVEMENT_MARK_TEXT = "This happened to you."


def _describe_unreachable_targets(personas: list[Persona]) -> str:
    """Player-facing detail naming the unreachable persona(s) (#3787 demo copy).

    Names only personas the caller already resolved via
    ``resolve_characters_by_name(..., character.location)`` -- that function only
    ever returns characters in the writer's own location, so naming them back
    confirms nothing the writer could not already observe (the leak guard).
    """
    names = [p.name for p in personas]
    if len(names) == 1:
        return f"{names[0]} is across the room and will not see table talk."
    joined = ", ".join(names[:-1]) + f" and {names[-1]}"
    return f"{joined} are across the room and will not see table talk."


def _raise_if_social_control_excluded(
    *, initiator_persona: Persona, target_personas: list[Persona] | None
) -> None:
    """Refuse player-authored targets excluded by Block or IC Mute."""
    if not target_personas:
        return
    excluded_target_ids = social_control_excluded_target_ids(
        initiator_persona=initiator_persona,
        target_personas=target_personas,
    )
    if not excluded_target_ids:
        return
    excluded_targets = [target for target in target_personas if target.pk in excluded_target_ids]
    raise UnreachableError(
        excluded_targets,
        _TARGET_SOCIAL_CONTROL_HINT,
        message=_TARGET_SOCIAL_CONTROL_DETAIL,
    )


def _describe_threshold_targets(personas: list[Persona]) -> str:
    """Player-facing detail for a target standing at the threshold (#3867)."""
    names = [p.name for p in personas]
    if len(names) == 1:
        return f"{names[0]} has not joined the scene yet."
    joined = ", ".join(names[:-1]) + f" and {names[-1]}"
    return f"{joined} have not joined the scene yet."


def running_scenes_open_to(persona: Persona, account: AccountDB) -> QuerySet[Scene]:
    """The running scenes a client may name for an action or a cast of this persona.

    Only the scene in the character's room (#3771), or a scene with no room that the player
    already takes part in, or whose battle the character is enlisted in (#5034).
    """
    sheet = persona.character_sheet
    named = Q(location__isnull=True) & (
        Q(participations__account=account) | Q(battle__participants__character_sheet=sheet)
    )
    room_id = sheet.character.db_location_id
    if room_id is not None:
        named |= Q(location_id=room_id)
    return Scene.objects.filter(named, is_active=True).distinct()


def get_active_scene(location: ObjectDB | None) -> Scene | None:
    """The location → active-scene resolver, with in-memory caching (#1370).

    The single public entry point for deriving the scene at a room — shared by the say/pose
    recorders and the telnet scene-derivation commands (consent / endorse / react / etc.), so
    they never hand-roll a parallel ``Scene.objects.filter(...)`` query. Caches the result on
    the location object (which persists in memory via SharedMemoryModel's identity map);
    invalidated by ``invalidate_active_scene_cache()`` when a scene starts or ends.
    Excludes battle-backed scenes (``Scene.objects.active_for_room``, #2010 review) — a
    staged Battle's backing Scene must never hijack the room's RP scene resolution.
    """
    if location is None:
        return None
    try:
        cached: Scene | None = location._active_scene_cache  # noqa: SLF001
    except AttributeError:
        pass
    else:
        # A queryset or cascade delete skips ``Scene.delete()``, which clears this; the
        # deleted row is left with no pk, and is read again here (#5557).
        if cached is None or cached.pk is not None:
            return cached
    scene = Scene.objects.active_for_room(location).first()
    location._active_scene_cache = scene  # noqa: SLF001
    return scene


def invalidate_active_scene_cache(location: ObjectDB) -> None:
    """Clear the cached active scene for a location.

    Call this when a scene starts or ends.
    """
    with contextlib.suppress(AttributeError):
        del location._active_scene_cache  # noqa: SLF001


def broadcast_scene_emit(
    character: ObjectDB,
    text: str,
    *,
    scene: Scene | None = None,
    scene_scoped_push: bool = False,
    push_live: bool | None = None,
) -> None:
    """Broadcast ``text`` as a system EMIT to ``scene`` (or the one active at
    ``character``'s location when ``scene`` is omitted).

    The shared system-announcement seam for character-anchored magic beats (the
    Audere Majora manifestation, the Audere surge line, #3451). No-ops silently
    when: no scene is resolved, or the character has no persona (a plain
    ObjectDB, or a sheet with no PRIMARY row). The row is attributed to the face
    worn now, so a masked character stays masked (#5403).

    Pass ``scene`` explicitly to announce into a specific scene regardless of
    where ``character`` currently stands (#4101 fix round 1) — a GM prompt's
    room-text release must land in the scene the prompt belongs to, not
    whatever is active at the character's CURRENT location if they moved since
    the prompt was created.

    ``scene_scoped_push`` (#4101 fix round 2, must-fix 2) governs where the LIVE
    WebSocket push lands, as opposed to where the row is recorded (always
    ``scene``, regardless of this flag). Default False preserves the original
    behavior for every other caller: ``push_interaction`` defaults to the
    writer's CURRENT location. When True, the push instead targets ``scene``'s
    OWN location, and is skipped entirely (record-only):

    - when ``scene.location`` is None (#4101 fix round 3, ruling N3) -- a
      location-less scene (a Battle, ADR-0081) has no room to push into, and
      ``push_interaction``'s own ``location=None`` default would otherwise
      quietly fall back to the WRITER's CURRENT room, exactly the leak this
      flag exists to prevent. No generic interaction-push seam reaches a
      location-less scene's participants today --
      ``world.battles.services.notify_battle_state_changed`` pushes a slim
      round-state ping to each connected participant by character, telling
      clients to refetch the REST aggregate, not an interaction payload with
      arbitrary EMIT content, so it is not a substitute here. Record only.
    - when the scene is not active, per ``push_live`` below.

    ``push_live`` (#4101 fix round 3, ruling N4) lets the caller supply an
    ALREADY-DECIDED answer to "was the scene active when release was decided"
    instead of this function re-deriving ``scene.is_active`` live at call time.
    This call typically runs well after that decision was made (inside
    ``transaction.on_commit``), by which point an action in the SAME call chain
    (e.g. ``finish_scene_full``/``_finish_event_scenes`` closing the scene
    right after ``expire_scene_prompts`` releases it) may have already flipped
    ``scene.is_active`` to False -- re-checking live would then wrongly skip a
    push that should have gone out, since the scene genuinely WAS active at
    the moment the release was decided. ``None`` (the default) preserves the
    original live re-check, for callers with no such earlier decision point.

    Queries the scene uncached on purpose when resolving by location:
    ``get_active_scene``'s per-location cache is only invalidated by the scene
    start/end services, and this seam is reached from cast/accept paths where a
    scene may have opened through other routes since the location was last
    resolved.
    """
    # No None-guard on location: a location-less character can still share a
    # location-less scene (active_for_room(None) matches it) — the pre-#3451
    # inline behavior, load-bearing for factory-built worlds.
    if scene is None:
        scene = Scene.objects.active_for_room(character.location).first()
    if scene is None:
        return

    from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

    try:
        # sheet_data is CharacterSheet's OneToOne reverse accessor.
        persona = active_persona_for_sheet(character.sheet_data)
    except (AttributeError, Persona.DoesNotExist):
        return

    interaction = create_interaction(
        persona=persona,
        content=text,
        mode=InteractionMode.EMIT,
        scene=scene,
    )
    if not scene_scoped_push:
        push_interaction(
            interaction,
            receiver_persona_ids=[],
            target_persona_ids=[],
            receiver_characters=[],
        )
        return

    if scene.location is None:
        # Recorded above; no room to push into (N3).
        return
    live = scene.is_active if push_live is None else push_live
    if not live:
        # Recorded above; no live push into a room that has moved on.
        return
    push_interaction(
        interaction,
        receiver_persona_ids=[],
        target_persona_ids=[],
        receiver_characters=[],
        location=scene.room,
    )
    # The web push above carries only the structured frame; a telnet onlooker in the
    # scene's room heard nothing of a released authored room line (#3657 tranche 11).
    # Same text line ``deliver_outcome_interaction`` sends, to the same recipients.
    send_outcome_text_to_non_web(interaction, location=scene.room)


def reassign_persona_interactions(
    *,
    source_persona: Persona,
    target_persona: Persona,
) -> int:
    """Reassign all interactions from source_persona to target_persona.

    Both personas must belong to the same CharacterSheet. This is used
    when merging personas (e.g., discovering a temporary disguise is the
    same person as an established identity).

    Returns the number of interactions reassigned.
    """
    if source_persona.character_sheet_id != target_persona.character_sheet_id:
        msg = "Cannot reassign between personas of different characters."
        raise ValueError(msg)

    count = Interaction.objects.filter(
        persona=source_persona,
    ).update_with_reason(
        reason="issue #3817: intentional atomic write",
        persona=target_persona,
    )

    InteractionTargetPersona.objects.filter(
        persona=source_persona,
    ).update_with_reason(
        reason="issue #3817: intentional atomic write",
        persona=target_persona,
    )

    InteractionReceiver.objects.filter(
        persona=source_persona,
    ).update_with_reason(
        reason="issue #3817: intentional atomic write",
        persona=target_persona,
    )

    from world.scenes.models import SceneSummaryRevision  # noqa: PLC0415

    SceneSummaryRevision.objects.filter(
        persona=source_persona,
    ).update_with_reason(
        reason="issue #3817: intentional atomic write",
        persona=target_persona,
    )

    return count


def write_target_personas(interaction: Interaction, target_personas: Iterable[Persona]) -> None:
    """Bulk-write the ``InteractionTargetPersona`` rows naming who this row was about.

    ADR-0293 decision 3 draws the line this function sits on: a SYSTEM-authored row
    records what happened and is not governed by reachability; a PLAYER-authored row
    addresses someone and is. ``create_interaction``'s own ``target_personas`` kwarg
    is the player-authored side and validates with ``persona_can_receive`` (#3787
    Task 4) before calling this. Every system-authored writer calls this directly and
    deliberately skips that validation:

    - ``create_action_interaction_core`` (this module) and
      ``create_npc_action_interaction`` / ``broadcast_action_outcome``
      (``world.combat.interaction_services``) -- combat's resolved actions.
    - ``create_cast_outcome_pose`` (``world.scenes.cast_services``) -- the Narrator
      OUTCOME pose(s) for a resolved standalone cast.
    - ``narrate_privately`` (this module) -- a Narrator line addressed to one player.
    - the resolved-action-request outcome writers in ``world.scenes.action_services``.

    Their shared justification: the target is already governed by the mechanic's own
    targeting rules (a resolved action's target must already be a live participant, a
    cast's target was validated by ``validate_cast_target``, an action request's target
    was fixed and accepted when the request was created), not by the narrative "is this
    persona standing somewhere this pose actually reaches" question
    ``persona_can_receive`` answers -- which several of them could not satisfy in any
    case, since the Narrator's character is never physically placed and a Battle-backed
    scene has ``location=None`` by construction. "System-authored" is about who composed
    the text, not which persona is credited: several of these credit a player's persona
    for machine-rendered content. Does no reachability check of its own; callers that
    need one run it before calling this.
    """
    personas = list(target_personas)
    if interaction.is_unstored:
        interaction.cached_target_personas = [*interaction.cached_target_personas, *personas]
        return
    # Peeked before the bulk_create (#3816 fix round 2): reading
    # interaction.cached_target_personas (rather than peeking) would force a
    # query on a cold cache on a freshly-created interaction, and reading it
    # AFTER the write would re-query the DB (which now includes the rows
    # just inserted below) and then append them again -- doubling the list,
    # which sticks for every later read of this identity-mapped instance. A
    # cold cache is dropped instead, in case a reader filled it during the write.
    existing = interaction.__dict__.get("cached_target_personas")
    InteractionTargetPersona.objects.bulk_create(
        [
            InteractionTargetPersona(
                interaction=interaction,
                timestamp=interaction.timestamp,
                persona=p,
            )
            for p in personas
        ]
    )
    if existing is not None:
        interaction.cached_target_personas = [*existing, *personas]
    else:
        del interaction.cached_target_personas
    # bulk_create calls no save(), so the rows list the feed reads is dropped here.
    del interaction.cached_interaction_targets


def add_interaction_receivers(interaction: Interaction, personas: list[Persona]) -> None:
    """Add ``personas`` to who ``interaction`` is told to: the one writer of receivers.

    A stored row gets ``InteractionReceiver`` rows, each pinned to the account playing that
    persona at the time (#1219, batched to one query). A row that is never stored
    (``Interaction.is_unstored``) holds the personas in memory.
    """
    if interaction.is_unstored:
        interaction.unstored_receivers = (*interaction.unstored_receivers, *personas)
        return
    accounts = accounts_for_personas(personas)
    # Peeked before the bulk_create (#3816 fix round 2): reading
    # interaction.cached_receivers on a cold cache would force a query, and reading it
    # after the write would load the new rows and then append them again. A cold cache
    # is left alone.
    existing = interaction.__dict__.get("cached_receivers")
    created = InteractionReceiver.objects.bulk_create(
        [
            InteractionReceiver(
                interaction=interaction,
                timestamp=interaction.timestamp,
                persona=persona,
                account_id=accounts.get(persona.pk),
            )
            for persona in personas
        ]
    )
    if existing is not None:
        interaction.cached_receivers = [*existing, *created]


def _new_interaction(*, scene: Scene | None, **fields: Any) -> Interaction:
    """The one place an Interaction is made: an ephemeral scene's row is never stored."""
    if scene is not None and scene.is_ephemeral:
        return Interaction.unstored(scene=scene, **fields)
    interaction = Interaction.objects.create(scene=scene, **fields)
    interaction.start_without_children()
    return interaction


def _effective_interaction_receivers(
    *, persona: Persona, place: Place | None, receivers: list[Persona] | None
) -> list[Persona] | None:
    """The explicit receivers, or the face that each other person at the place wears now."""
    from world.scenes.place_services import faces_seated_at  # noqa: PLC0415

    if receivers is not None or place is None:
        return receivers
    # A presence keeps the face its character sat down with (#5778).
    return [
        face
        for face in faces_seated_at(place)
        if face.character_sheet_id != persona.character_sheet_id
    ]


def _validate_interaction_targets(  # noqa: PLR0913
    *,
    persona: Persona,
    target_personas: list[Persona],
    scene: Scene | None,
    place: Place | None,
    receivers: list[Persona] | None,
    mode: str,
    visibility: str,
) -> None:
    """Ensure every target can receive the interaction, then persist targets."""
    from world.scenes.place_services import faces_seated_at  # noqa: PLC0415

    place_presence_ids = None
    if place is not None:
        place_presence_ids = frozenset(face.pk for face in faces_seated_at(place))
    writer_location = persona.character_sheet.character.location
    unreachable = [
        target
        for target in target_personas
        if not persona_can_receive(
            target,
            scene=scene,
            place=place,
            receivers=receivers,
            mode=mode,
            visibility=visibility,
            location=writer_location,
            place_presence_persona_ids=place_presence_ids,
        )
    ]
    if not unreachable:
        return
    threshold = (
        [
            target
            for target in unreachable
            if scene.has_character_present({target.character_sheet_id})
        ]
        if scene is not None and place is None and receivers is None
        else []
    )
    if threshold and len(threshold) == len(unreachable):
        raise UnreachableError(
            unreachable, _THRESHOLD_HINT, message=_describe_threshold_targets(unreachable)
        )
    raise UnreachableError(
        unreachable, _TARGET_UNREACHABLE_HINT, message=_describe_unreachable_targets(unreachable)
    )


def room_profile_of(location: ObjectDB | None) -> RoomProfile | None:
    """The RoomProfile of a location, or None when it has none (a room-less line)."""
    if location is None:
        return None
    try:
        return location.room_profile
    except (AttributeError, ObjectDoesNotExist):
        return None


def create_interaction(  # noqa: PLR0913 - atomic creation requires all interaction fields
    *,
    persona: Persona,
    content: str,
    mode: str,
    scene: Scene | None = None,
    place: Place | None = None,
    room: RoomProfile | None = None,
    receivers: list[Persona] | None = None,
    target_personas: list[Persona] | None = None,
    strain_committed: int = 0,
    strain_effective: int = 0,
    strain_power_bonus: int = 0,
    fury_committed: FuryTier | None = None,
    pose_kind: str = PoseKind.STANDARD,
    visibility: str = InteractionVisibility.DEFAULT,
    language: Language | None = None,
    attributed_companion: Companion | None = None,
    reply_to: ReplyTarget | None = None,
) -> Interaction:
    """Create an atomic RP interaction with optional receiver and thread records.

    Receiver logic:
    - If receivers are explicitly provided, create InteractionReceiver rows.
    - If place is provided without receivers, auto-populate from PlacePresence.
    - If neither place nor receivers, the interaction is public (no receiver rows).

    In an ephemeral scene nothing is written: the returned row is held in memory
    (``Interaction.unstored``) with its receivers and targets, and the delivery seams
    (``push_interaction``, ``deliver_outcome_interaction``, the telnet senders, the wheel)
    reach the same readers they would for a stored row. Code that points a foreign key at
    the row uses ``Interaction.stored``.

    Args:
        persona: The writer's identity (non-nullable).
        content: The actual written text.
        mode: InteractionMode value (pose, emit, say, whisper, etc.).
        scene: Scene container if one was active.
        place: Sub-location where this interaction occurred.
        room: The room a scene-less line was written in (#5482); ignored inside a scene.
        receivers: Explicit list of personas who should receive this.
        target_personas: Explicit IC targets for the interaction.
        strain_committed: Strain the initiator actually committed for this action.
        fury_committed: Realized FuryTier post-resolution (null = no fury).
        pose_kind: PoseKind classification for POSE interactions.
        visibility: InteractionVisibility tier.
        language: Spoken language, or null for universal/untagged content.
        attributed_companion: Cosmetic pose attribution.
        reply_to: Optional serializer-level target used to select a thread.

    Returns:
        The created Interaction.

    Raises:
        InteractionThreadError: ``reply_to`` in an ephemeral scene, which has no threads.
    """
    if reply_to is not None and scene is not None and scene.is_ephemeral:
        raise InteractionThreadError
    writer_account_id = _get_account_for_persona(persona)
    _raise_if_social_control_excluded(
        initiator_persona=persona,
        target_personas=target_personas,
    )
    with transaction.atomic():
        # Pin the writer's account at creation (#1219) — party identity for
        # private-content log visibility, stable across persona hand-offs.
        interaction = _new_interaction(
            persona=persona,
            writer_account_id=writer_account_id,
            content=content,
            mode=mode,
            scene=scene,
            place=place,
            room=room if scene is None else None,
            strain_committed=strain_committed,
            strain_effective=strain_effective,
            strain_power_bonus=strain_power_bonus,
            fury_committed=fury_committed,
            pose_kind=pose_kind,
            visibility=visibility,
            language=language,
            attributed_companion=attributed_companion,
        )
        # Seed the cache instead of leaving it cold (#3816 fix round 2): a new row has
        # no receivers, and add_interaction_receivers appends to a warm cache.
        interaction.cached_receivers = []
        # A new row has no recorded rolls yet; saving one clears these two lists.
        interaction.cached_combat_check_outcomes = []
        interaction.cached_action_check_outcomes = []
        # #1826 — posing in a scene is IC action in its area: lie-low breaks.
        _break_lie_low_for_interaction(persona, scene)

        # Determine receiver list.
        effective_receivers = _effective_interaction_receivers(
            persona=persona, place=place, receivers=receivers
        )

        if effective_receivers:
            add_interaction_receivers(interaction, effective_receivers)

        if target_personas:
            _validate_interaction_targets(
                persona=persona,
                target_personas=target_personas,
                scene=scene,
                place=place,
                receivers=effective_receivers,
                mode=mode,
                visibility=visibility,
            )
            write_target_personas(interaction, target_personas)

        if reply_to is not None:
            assign_interaction_thread(
                interaction=interaction,
                reply_target=reply_to,
                account_id=writer_account_id,
            )

    return interaction


def create_action_interaction_core(  # noqa: PLR0913 - one arg per resolved-action field recorded
    *,
    persona: Persona,
    scene: Scene | None,
    summary_label: str,
    strain_committed: int = 0,
    strain_effective: int = 0,
    strain_power_bonus: int = 0,
    fury_committed: FuryTier | None = None,
    target_personas: list[Persona] | None = None,
) -> Interaction:
    """Create one ACTION-mode Interaction for a resolved action/cast.

    The shared core behind combat's create_action_interaction and the scene
    cast path. Keyed on persona + (nullable) scene.

    ``target_personas`` (#3787 Task 5) records whom this resolved action was
    about -- PC personas only (an NPC opponent has no Persona, so a blow that
    lands on one records no target; that is correct, not a gap). Written via
    ``write_target_personas`` with no reachability check -- see that
    function's docstring for why combat's own targets skip
    ``persona_can_receive``. In an ephemeral scene the row is never stored (see
    ``create_interaction``).
    """
    interaction = _new_interaction(
        persona=persona,
        scene=scene,
        content=summary_label,
        mode=InteractionMode.ACTION,
        strain_committed=strain_committed,
        strain_effective=strain_effective,
        strain_power_bonus=strain_power_bonus,
        fury_committed=fury_committed,
    )
    if target_personas:
        write_target_personas(interaction, target_personas)
    return interaction


def _target_character_ids(target_persona_ids: list[int] | None) -> frozenset[int]:
    """Resolve targeted persona ids to their character (ObjectDB) ids, once per call.

    ``CharacterSheet`` is a ``primary_key=True`` O2O onto ``ObjectDB`` (see
    ``django_notes.md``), so ``Persona.character_sheet_id`` already IS the
    character's own pk -- no join needed. Returns an empty set (no query) when
    there are no targets, which is the overwhelmingly common broadcast.
    """
    if not target_persona_ids:
        return frozenset()
    return frozenset(
        Persona.objects.filter(pk__in=target_persona_ids).values_list(
            "character_sheet_id", flat=True
        )
    )


# The protocol keys Evennia's web transports give a session. ``init_session`` sets
# them: "websocket" (``portal/webclient.py``, and this repo's SecureWebSocketClient,
# which subclasses it) and "ajax/comet" (``portal/webclient_ajax.py``). The
# "webclient/websocket" a protocol instance carries before ``init_session`` runs is
# overwritten, so no live session ever has it; testing for that prefix sent every
# telnet-only line to every web session as well (#4418 real-testing bug G).
WEB_PROTOCOL_KEYS = frozenset({"websocket", "ajax/comet"})


def non_web_sessions(obj: ObjectDB | AccountDB) -> list[Any]:
    """Sessions on ``obj`` that do NOT already receive the structured payload.

    ``obj`` is any session-bearing Evennia entity — a character ``ObjectDB``
    (the usual caller here) or an ``AccountDB`` directly (e.g. a GM prompt's
    ``addressed_to`` account, #4101), since both expose the same
    ``.sessions.all()`` handler.

    A web session is one whose ``protocol_key`` is in ``WEB_PROTOCOL_KEYS``;
    telnet, telnet/ssl and ssh sessions are the rest, and only they get the plain
    text lines (the involvement mark, an outcome's text, a check's result line).
    """
    return [
        session
        for session in obj.sessions.all()
        if str(session.protocol_key or "") not in WEB_PROTOCOL_KEYS
    ]


def _send_involvement_mark(obj: ObjectDB) -> None:
    """Send the plain-text involvement mark to ``obj``'s non-web sessions only.

    ``obj.msg(text)`` with no ``session=`` is protocol-agnostic -- it would
    reach EVERY session ``obj`` has, web included. The web client already
    renders its own ``InvolvementFlag`` chip off ``target_persona_ids``
    (#3787 Task 7), so sending the plain-text line there too would double the
    signal (Task 8 fix round 2, Finding 1). Scoping to ``session=`` a specific
    list is how Evennia targets delivery (``DefaultObject.msg``); passing an
    EMPTY list here would fall back to "all sessions" (Evennia's own
    ``session or self.sessions.all()`` default), so a webclient-only
    character (no non-web session) gets skipped entirely rather than sent
    with an empty list.
    """
    send_text_to_non_web(obj, _INVOLVEMENT_MARK_TEXT)


def send_text_to_non_web(obj: ObjectDB | AccountDB, text: str) -> None:
    """Send ``text`` to ``obj``'s telnet and ssh sessions only (``non_web_sessions``).

    For the plain-text twin of a line the web already gets as a structured frame,
    so a browser never shows it twice. Passing ``session=`` an empty list would
    fall back to every session (Evennia's ``session or self.sessions.all()``), so a
    web-only character is skipped rather than sent an empty list.
    """
    non_web = non_web_sessions(obj)
    if non_web:
        obj.msg(text, session=non_web)


def _send_to_objects(
    objects: Iterable[ObjectDB],
    payload: InteractionPayload,
    *,
    render_for: Callable[[ObjectDB], str] | None = None,
) -> None:
    """Send an interaction payload to specific objects via WebSocket.

    When ``render_for`` is given (#2993 per-recipient language comprehension),
    each object gets its own copy of the payload with ``content`` rebuilt via
    ``render_for(obj)``. ``InteractionPayload`` is a TypedDict, so the per-object
    payload is rebuilt via dict-spread rather than ``dataclasses.replace``.

    Telnet involvement mark (#3787 Task 8, spec decisions 7+8): the
    ``interaction=`` kwarg above is a WebSocket-only message type -- a bare
    telnet session never receives it (no ``interaction`` outputfunc is
    registered for that protocol), so it gives telnet no equivalent of the
    web reader's ``InvolvementFlag`` ("This happened to you"). Every recipient
    named in ``payload["target_persona_ids"]`` additionally gets one plain-text
    line, ``_send_involvement_mark``, scoped to their non-web sessions only
    (see that function's docstring -- a webclient session already got the
    structured signal above and must not also get the raw line). This is the
    one shared seam every targeted row already passes through (pose tagging,
    whisper, mutter, and combat's unconcealed action outcome all build their
    payload via ``_build_interaction_payload`` and reach clients only through
    this function or ``_broadcast_to_location``), so one rule here covers
    every row kind with no per-mode copy (decision 8) and no duplicated
    targeting logic in a command class.

    A block leaves its other side out here, as the feed does on a reload (ADR-6074). A player who
    muted the face gets the frame without its words, as the feed gives them the row.
    """
    from world.scenes.mute_services import ic_muter_account_ids  # noqa: PLC0415

    objects = list(objects)
    target_character_ids = _target_character_ids(payload.get("target_persona_ids"))
    # ``get`` by pk answers from the identity map.
    persona = Persona.objects.get(pk=payload["persona"]["id"])
    kept_out = listeners_kept_from(persona, objects)
    muters = ic_muter_account_ids(persona=persona)
    for obj in objects:
        if obj.pk in kept_out:
            continue
        try:
            obj_payload = payload
            if obj.db_account_id in muters:
                obj_payload = cast(
                    InteractionPayload, {**payload, "content": "", "line": "", "is_muted": True}
                )
            elif render_for is not None:
                content = render_for(obj)
                obj_payload = cast(
                    InteractionPayload,
                    {**payload, "content": content, "line": _line_for(payload, content)},
                )
            obj.msg(interaction=((), obj_payload))
            if obj.pk in target_character_ids:
                _send_involvement_mark(obj)
        except AttributeError:
            continue


def _broadcast_to_location(
    location: ObjectDB,
    payload: InteractionPayload,
    *,
    render_for: Callable[[ObjectDB], str] | None = None,
) -> None:
    """Send an interaction payload to all objects in a location via WebSocket."""
    _send_to_objects(location.contents, payload, render_for=render_for)


def _line_for(payload: InteractionPayload, content: str, *, first_name: str = "") -> str:
    """The sentence a viewer reads for ``content`` under ``payload``'s actor and mode (#3858).

    A companion pose (#3294) reads as the companion; a language-tagged say names
    the language. Called once by the builder and again per object when a
    comprehension renderer rewrites the content, so the garbled read is a
    garbled sentence, never a bare fragment. Only a pose reads ``first_name``, and no
    pose is garbled.
    """
    name = payload["attributed_companion_name"] or payload["persona"]["name"]
    return render_line(
        name,
        payload["mode"],
        content,
        language_name=payload["language_name"],
        place_name=payload.get("place_name"),
        first_name="" if payload["attributed_companion_name"] else first_name,
    )


def _build_interaction_payload(  # noqa: PLR0913 - payload needs all interaction fields
    *,
    interaction_id: int,
    persona: Persona,
    content: str,
    mode: str,
    timestamp: str,
    scene_id: int | None,
    thread_id: str | None = None,
    root_thread_id: str | None = None,
    place_id: int | None = None,
    place_name: str | None = None,
    receiver_persona_ids: list[int] | None = None,
    target_persona_ids: list[int] | None = None,
    language_id: int | None = None,
    language_name: str | None = None,
    attributed_companion_id: int | None = None,
    attributed_companion_name: str | None = None,
    reply_to: ReplyParentPayload | None = None,
    narrates: NarratedEventPayload | None = None,
    interaction: Interaction | None = None,
    scene: Scene | None = None,
) -> InteractionPayload:
    """Build a structured interaction payload for WebSocket delivery.

    ``reply_to`` (#3787) mirrors ``InteractionSerializer.get_reply_to``'s REST shape so
    the parent chip appears for every viewer the moment the reply lands, instead of only
    after a refetch. It defaults to ``None`` for every payload built for a row that
    cannot have a parent (combat outcomes, companion emotes, tavern games, GM
    adjudications, ephemeral pushes); ``push_interaction`` is the one builder that
    resolves it. See ``_reply_parent_payload`` for the privacy gate.

    ``interaction`` (#4508) is the persisted row, when there is one: the room-wide feed
    fields (``pose_kind``, endorsements, tags, reactions...) are read off it by
    ``_feed_fields_payload``. Without a row they take the defaults a bare row would get,
    with ``scene`` (the ephemeral pusher has it in hand) deciding ``conversation`` and
    ``availability``.
    """
    feed = _feed_fields_payload(interaction, scene_id=scene_id, scene=scene)
    payload = InteractionPayload(
        id=interaction_id,
        persona=PersonaPayload(
            id=persona.pk,
            name=persona.name,
            thumbnail_url=persona_face_url(persona),
        ),
        content=content,
        line="",
        mode=mode,
        timestamp=timestamp,
        thread_id=thread_id,
        root_thread_id=root_thread_id,
        scene_id=scene_id,
        place_id=place_id,
        place_name=place_name,
        receiver_persona_ids=receiver_persona_ids or [],
        target_persona_ids=target_persona_ids or [],
        language_id=language_id,
        language_name=language_name,
        attributed_companion_id=attributed_companion_id,
        attributed_companion_name=attributed_companion_name,
        reply_to=reply_to,
        narrates=narrates,
        action_links=[],
        visibility=feed["visibility"],
        pose_kind=feed["pose_kind"],
        endorsee_sheet_id=feed["endorsee_sheet_id"],
        endorsable_resonances=feed["endorsable_resonances"],
        conversation=feed["conversation"],
        availability=feed["availability"],
        pose_endorsers=feed["pose_endorsers"],
        entry_endorsers=feed["entry_endorsers"],
        reactions=feed["reactions"],
        reaction_windows=feed["reaction_windows"],
        dramatic_moment_tags=feed["dramatic_moment_tags"],
        act_marks=feed["act_marks"],
        pending_picks=feed["pending_picks"],
        pending_actions=feed["pending_actions"],
        check_lines=feed["check_lines"],
    )
    payload["line"] = _line_for(payload, content, first_name=persona.first_name)
    return payload


def scene_entry_endorsements_for(scene: Scene | int) -> dict[int, list[SceneEntryEndorsement]]:
    """A scene's entry endorsements keyed by the endorsee's sheet id (#1138).

    The one lookup the REST feed's serializer context and the live push both read, so
    ``entry_endorsers`` is the same list on either path. Each row has its endorser's
    primary persona prefetched as ``cached_primary_persona``.
    """
    from django.db.models import Prefetch  # noqa: PLC0415

    from world.magic.models import SceneEntryEndorsement  # noqa: PLC0415
    from world.scenes.constants import PersonaType  # noqa: PLC0415

    rows = (
        SceneEntryEndorsement.objects.filter(scene=scene)
        .select_related(
            "endorser_sheet",
            "endorser_sheet__active_alternate_self__alternate_self",  # #4889: persona_face_url
            "endorser_sheet__form_state__active_fake_overlay",
            # #5290: the face the endorser wore; persona_face_url reads its sheet's
            # presented face and worn alternate self.
            "endorser_persona__character_sheet__active_alternate_self__alternate_self",
            "endorser_persona__character_sheet__form_state__active_fake_overlay",
            "resonance",
        )
        .prefetch_related(
            Prefetch(
                "endorser_sheet__personas",
                queryset=Persona.objects.filter(persona_type=PersonaType.PRIMARY),
                to_attr="cached_primary_persona",
            )
        )
    )
    by_endorsee: dict[int, list[SceneEntryEndorsement]] = {}
    for row in rows:
        by_endorsee.setdefault(row.endorsee_sheet_id, []).append(row)
    return by_endorsee


def _feed_fields_payload(
    interaction: Interaction | None, *, scene_id: int | None, scene: Scene | None
) -> FeedFieldsPayload:
    """The room-wide REST feed fields for a live frame (#4508).

    Runs ``InteractionListSerializer``'s own field methods on the row with a context
    that has no viewer, so the shapes cannot drift from the REST feed and a per-viewer
    sub-field (``reacted``, ``my_reaction``) comes out false or null. One consequence
    of "no viewer": ``endorsee_sheet_id`` and ``dramatic_moment_tags[].character_sheet_id``
    follow the persona-reveal rule for a stranger, so a disguised author's sheet id is
    null on the push even when a given reader could see it over REST.
    """
    from world.scenes.interaction_serializers import (  # noqa: PLC0415
        InteractionListSerializer,
        availability_for,
        conversation_for,
    )

    if interaction is None or interaction.is_unstored:
        # Nothing can be done to a row that is not stored, so it carries the defaults a
        # bare row would get; the rolls it holds are still its check lines.
        held = interaction
        return FeedFieldsPayload(
            visibility=InteractionVisibility.DEFAULT if held is None else held.visibility,
            pose_kind=PoseKind.STANDARD if held is None else held.pose_kind,
            endorsee_sheet_id=None,
            endorsable_resonances=[],
            conversation=conversation_for(scene_id),
            availability=availability_for(scene if held is None else held.scene),
            pose_endorsers=[],
            entry_endorsers=[],
            reactions=[],
            reaction_windows=[],
            dramatic_moment_tags=[],
            check_lines=[] if held is None else InteractionListSerializer().get_check_lines(held),
            act_marks=[],
            pending_picks=[],
            pending_actions=[],
        )
    context: dict[str, Any] = {}
    if interaction.pose_kind == PoseKind.ENTRY and interaction.scene_id is not None:
        context["scene_entry_endorsements"] = scene_entry_endorsements_for(interaction.scene_id)
    serializer = InteractionListSerializer(interaction, context=context)
    return FeedFieldsPayload(
        visibility=interaction.visibility,
        pose_kind=interaction.pose_kind,
        endorsee_sheet_id=serializer.get_endorsee_sheet_id(interaction),
        endorsable_resonances=serializer.get_endorsable_resonances(interaction),
        conversation=serializer.get_conversation(interaction),
        availability=serializer.get_availability(interaction),
        pose_endorsers=serializer.get_pose_endorsers(interaction),
        entry_endorsers=serializer.get_entry_endorsers(interaction),
        reactions=cast("list[dict[str, Any]]", serializer.get_reactions(interaction)),
        reaction_windows=serializer.get_reaction_windows(interaction),
        dramatic_moment_tags=serializer.get_dramatic_moment_tags(interaction),
        check_lines=serializer.get_check_lines(interaction),
        act_marks=serializer.get_act_marks(interaction),
        pending_picks=serializer.get_pending_picks(interaction),
        # No viewer, so no line: the target of a pending action is named per viewer.
        pending_actions=[],
    )


def _action_links_payload(interaction: Interaction) -> list[dict[str, Any]]:
    """The actions a POSE carries, serialized as the REST feed serializes them (#4418).

    Read off ``cached_action_links``, which the pose's ``on_created`` hook filled
    before this push, so it costs no query on a submitted pose. Other modes carry
    no actions.
    """
    from world.scenes.interaction_serializers import (  # noqa: PLC0415
        InteractionActionLinkSerializer,
    )

    if interaction.mode != InteractionMode.POSE:
        return []
    links = interaction.cached_action_links
    return list(InteractionActionLinkSerializer(links, many=True).data) if links else []


def _root_thread_id(interaction: Interaction) -> str | None:
    """The top of the nesting tree this row's exchange belongs to (#3787).

    A row's thread is what it ANSWERS, so answering a reply nests a thread inside
    the one the answered row lives in and a single back-and-forth spans several
    threads. This is the one key every row of that exchange shares, so a reader
    renders the whole of it as one card. Null when the row's own thread IS the
    root, and for a row that answers nothing, mirroring
    ``InteractionSerializer.get_root_thread_id`` so the live push and the refetch
    group a row identically. No extra query: ``_reply_parent_payload`` fetches the
    same thread row on this same push, and a row that answers nothing never
    touches the database here.
    """
    if interaction.thread_id is None:
        return None
    root_id = thread_root_id(interaction.thread_id)
    return None if root_id is None else str(root_id)


def _reply_parent_payload(interaction: Interaction) -> ReplyParentPayload | None:
    """The parent chip for a LIVE push, or ``None`` when it cannot be sent safely.

    The REST serializer gates this per viewer, against
    ``Interaction.objects.readable_by(user, ...)`` for the request's own account. A WebSocket
    push has no single viewer -- one payload goes to every object in the room -- and
    re-running that queryset once per recipient account would put a query per player in
    the room on every reply. So this gate is structural and evaluated once per push: the
    parent goes on the wire only when it is ROOM-HEARD IN THIS SAME SCENE (the shared
    ``managers.room_heard_q`` classification, not a second copy of it).

    **What this gate guarantees, stated exactly.** It discloses strictly less than the
    live push it rides on already delivers to that same audience. It does NOT match
    per-recipient REST visibility, and two known cases send a parent ``visible_to``
    would withhold from that recipient:

    1. A room-heard parent in a PRIVATE scene, to a bystander standing in the room who
       is neither a participant, nor its GM, nor a prior writer or receiver in it.
       ``visible_to``'s ``present_scene_ids`` clause (``managers.py``) keys on having
       AUTHORED or RECEIVED something in the scene, not on standing there.
    2. A parent older than ``visible_to``'s 90-day ``time_bound``, which the room-heard
       predicate does not carry.

    Both are accepted rather than fixed. The disclosure is an opaque id and an ISO
    timestamp with no path to content: ``ParentChip`` (``scenes/components/PoseUnit.tsx``)
    renders "a pose not currently loaded" on a lookup miss and never fetches. And both
    recipients are, in the same breath, receiving the REPLY's full text over the same
    ``_broadcast_to_location`` call. So the parent id tells them strictly less than the
    push already has. Do not restate this as "can never over-disclose".

    Every narrower parent -- a whisper, a table-scoped aside, a row escalated to
    PERCEIVED_ONLY or VERY_PRIVATE, or a parent in another scene -- sends ``None``
    rather than guess, and those readers still get the chip from the REST serializer's
    own per-viewer gate on their next fetch.

    **Cost.** A couple of small queries per reply push, and none at all for the
    overwhelmingly common row that answers nothing: ``thread_id`` is a plain column
    already on the row, so the ``None`` branch below never touches the database.
    """
    # A row answers something only if it belongs to a thread (#3787), and
    # ``assign_interaction_thread`` (``world/scenes/thread_services.py``) is the only
    # writer of ``interaction.thread``. So a null ``thread_id`` means "answers
    # nothing" without a lookup. Pinned by ``test_a_reply_always_carries_a_thread_id``.
    if interaction.thread_id is None:
        return None
    thread = interaction.thread
    if thread is None:
        return None
    # The thread's anchor is its first member; the anchor itself answers whatever its
    # thread was split off from. Both come from the same batched resolver the REST
    # serializer uses, so the two channels cannot drift apart.
    anchors = thread_anchor_ids(
        [thread.pk] if thread.parent_id is None else [thread.pk, thread.parent_id]
    )
    anchor_id = anchors.get(thread.pk)
    if anchor_id is None:
        return None
    parent_id = anchor_id if interaction.pk != anchor_id else anchors.get(thread.parent_id)
    if parent_id is None:
        return None
    if interaction.scene_id is None:
        return None
    parent_timestamp = (
        Interaction.objects.room_heard()
        .filter(pk=parent_id, scene_id=interaction.scene_id)
        .values_list("timestamp", flat=True)
        .first()
    )
    if parent_timestamp is None:
        return None
    return ReplyParentPayload(id=str(parent_id), timestamp=parent_timestamp.isoformat())


def _language_render_for(
    interaction: Interaction,
    persona: Persona,
    listeners: Iterable[ObjectDB],
) -> Callable[[ObjectDB], str] | None:
    """Per-recipient language-comprehension renderer for the broadcast branch (#2993).

    None when the interaction carries no language or a universal one and every listener
    follows speech in full (#5350) — the caller then skips the per-object payload rebuild
    and broadcasts identical content, exactly as before #2993. The writer and staff always get
    ground truth; any object without a resolvable sheet (no CharacterSheet — e.g. an NPC prop or
    other non-player object) also gets ground truth rather than a garbled read.
    The listener reads comprehension (trained plus active-condition bonuses, #4090),
    computed for every object in ``listeners`` with one batched ``comprehension_values``
    read before any delivery; the speaker's band stays on trained fluency.
    """
    language = interaction.language if interaction.language_id else None
    return _speech_render_for(
        content=interaction.content,
        mode=interaction.mode,
        language=language,
        persona=persona,
        listeners=listeners,
    )


def _speech_render_for(
    *,
    content: str,
    mode: str,
    language: Language | None,
    persona: Persona,
    listeners: Iterable[ObjectDB],
) -> Callable[[ObjectDB], str] | None:
    """The renderer behind ``_language_render_for``, for a line with or without a stored row
    (an ephemeral scene writes none, #5373)."""
    tagged = language is not None and not language.is_universal

    from world.species.language_constants import Fluency, fluency_band  # noqa: PLC0415
    from world.species.language_services import (  # noqa: PLC0415
        comprehension_values,
        fluency_value,
        listener_sheets,
        render_speech,
        speech_bands,
    )

    speaker_sheet = persona.character_sheet
    writer_char = speaker_sheet.character
    # CharacterSheet shares ObjectDB's pk, so a listener's pk is its sheet pk.
    heard_by = [obj for obj in listeners if obj.pk != writer_char.pk]
    listener_pks = [obj.pk for obj in heard_by]
    # How well each listener follows speech at all (hearing, or a way of following it, #5350):
    # worked out once for the whole audience, empty when nobody's hearing can be lowered.
    # Only what is said, whispered or muttered is followed by ear: a pose or an emit is read.
    bands = speech_bands(listener_sheets(heard_by)) if mode in FOLLOWED_BY_EAR_MODES else {}
    if not tagged and all(band == Fluency.FLUENT for band in bands.values()):
        return None

    if tagged and language is not None:
        speaker_band = fluency_band(fluency_value(speaker_sheet, language))
        listener_values = comprehension_values(listener_pks, language)
    else:
        speaker_band = Fluency.FLUENT
        listener_values = {}

    def _render_for(obj: ObjectDB) -> str:
        if obj.pk == writer_char.pk:
            return content
        # obj.account is a plain nullable attribute on every ObjectDB (never
        # raises); obj.sheet_data is the reverse OneToOne from
        # CharacterSheet.character and raises ObjectDoesNotExist — not
        # AttributeError — for a non-player object with no linked sheet
        # (matches the existing sheet_data-access pattern in this file, e.g.
        # personas_for_characters).
        account = obj.account
        if account is not None and account.is_staff:
            return content
        try:
            sheet = obj.sheet_data
        except ObjectDoesNotExist:
            return content
        return render_speech(
            content,
            language=language,
            speaker_band=speaker_band,
            listener_value=listener_values.get(sheet.pk, 0),
            speech_band=bands.get(sheet.pk, Fluency.FLUENT),
        )

    return _render_for


#: Modes the room hears unless the row names receivers: the full words of a mutter (#905) and a
#: GM's private emit (#5778).
_SCOPED_BY_RECEIVERS = frozenset({InteractionMode.MUTTER, InteractionMode.EMIT})


def _is_delivery_receiver_scoped(interaction: Interaction, *, has_receivers: bool = False) -> bool:
    """Whether this row's live audience is limited to its writer and receivers.

    Any escalated visibility is receiver-scoped, not room-heard. Before #2710 this
    predicate tested only whisper/place, so a VERY_PRIVATE pose would have broadcast to
    the whole room over the WebSocket — no live caller did that, but the next one
    would have. Fixed on sight.

    ``has_receivers`` (#3807) draws the same MUTTER distinction
    ``_is_receiver_scoped`` (the read-visibility predicate ``can_view_interaction``
    uses) already draws: a mutter's full text is receiver-scoped exactly like a
    whisper, while the public #905 fragment (no ``InteractionReceiver`` rows) is
    room-heard. Before #3807 no MUTTER row reached this function's WebSocket branch
    live (nothing delivered a resolved-action MUTTER row at all), so this gap was
    latent; wiring delivery without it would have broadcast a mutter's full text to
    the whole room. The caller resolves ``has_receivers`` itself (from a passed-in
    receiver list or a query) since it is the one already fetching that list.

    Shared (#3807) by ``push_interaction`` (the WebSocket payload's audience) and
    ``deliver_outcome_interaction`` (the telnet involvement line's audience) so the
    two channels never disagree about who heard a row -- see ``_query_receivers``
    for the other half of that shared decision.
    """
    if interaction.mode in _SCOPED_BY_RECEIVERS and has_receivers:
        return True
    if interaction.mode == InteractionMode.MUTTER:
        return False
    return (
        interaction.mode == InteractionMode.WHISPER
        or interaction.place_id is not None
        or interaction.visibility != InteractionVisibility.DEFAULT
    )


def _query_receivers(interaction: Interaction) -> tuple[list[int], list[ObjectDB]]:
    """Query ``InteractionReceiver`` rows for ``interaction`` (persona ids + characters).

    The un-cached fallback ``push_interaction`` uses when its caller has no
    already-resolved receiver list to pass in, and what ``deliver_outcome_interaction``
    (#3807) always uses -- it has no such precomputed list to reuse. A row that is never
    stored answers from the personas it holds.
    """
    if interaction.is_unstored:
        held = interaction.unstored_receivers
        return [p.pk for p in held], [p.character_sheet.character for p in held]
    receivers = list(
        InteractionReceiver.objects.filter(
            interaction=interaction,
        ).select_related("persona__character_sheet__character")
    )
    r_ids = [r.persona_id for r in receivers]
    r_chars = [r.persona.character_sheet.character for r in receivers]
    return r_ids, r_chars


def _narrates_for(interaction: Interaction) -> NarratedEventPayload | None:
    """The GM-prompt event this row narrates, if any (#4101) -- peek-only, no query."""
    from world.gm.prompt_services import narrated_event_payload  # noqa: PLC0415

    return narrated_event_payload(interaction)


def _delivery_audience(
    interaction: Interaction,
    *,
    receiver_characters: list[ObjectDB],  # noqa: OBJECTDB_PARAM - receivers are any puppet
    receiver_ids: list[int],
) -> tuple[bool, list[ObjectDB] | None]:
    """Who a row reaches: ``(receiver_scoped, writer + receivers or None)``.

    The one audience rule ``push_interaction`` and ``notify_interaction_changed`` share:
    a receiver-scoped row (whisper, place-scoped, escalated visibility) reaches its
    writer's character and its receivers; any other row reaches the room, which the
    caller broadcasts to ``location``. The list is ``None`` for a room-heard row.
    """
    receiver_scoped = _is_delivery_receiver_scoped(interaction, has_receivers=bool(receiver_ids))
    if not receiver_scoped:
        return False, None
    writer_char = interaction.persona.character_sheet.character
    # dict.fromkeys: a writer who is also a receiver is listed once, order kept.
    return True, list(dict.fromkeys([writer_char, *receiver_characters]))


def notify_interaction_changed(interaction: Interaction) -> None:
    """Tell a pose's audience it changed so each page refetches it (#4508).

    An endorsement, reaction or tag landed on (or left) ``interaction``. The frame
    carries ids only: what each viewer may see of the pose is per-viewer, so each page
    refetches through the REST retrieve instead of trusting a room-wide payload.
    Registered on commit, so a write that rolls back never announces. The audience is
    ``push_interaction``'s: writer + receivers for a receiver-scoped pose, else the
    room of the scene the pose belongs to (the writer's own location when the scene
    holds no room, as a battle scene does). A pose in no scene has no feed to refresh.
    """
    if interaction.scene_id is None or interaction.is_unstored:
        return

    def _send() -> None:
        r_ids, r_chars = _query_receivers(interaction)
        scoped, objects = _delivery_audience(
            interaction, receiver_characters=r_chars, receiver_ids=r_ids
        )
        if not scoped:
            # The scene's room, not the writer's present one: a writer who walked
            # away before the commit must not move the frame to the wrong room.
            location = interaction.scene.room
            if location is None:
                location = interaction.persona.character_sheet.character.location
            if location is None:
                return
            objects = list(location.contents)
        _send_changed_frame(
            objects or [],
            {"interaction_id": interaction.pk, "scene_id": interaction.scene_id},
        )

    transaction.on_commit(_send)


def _send_changed_frame(objects: Iterable[ObjectDB], frame: dict[str, int | None]) -> None:
    """Send the ids-only ``interaction_changed`` frame to each object."""
    for obj in objects:
        obj.msg(**{WebsocketMessageType.INTERACTION_CHANGED.value: ((), frame)})


def _delivery_location(
    interaction: Interaction,
    location: ObjectDB | None,  # noqa: OBJECTDB_PARAM - any room may host a delivery
) -> ObjectDB | None:  # noqa: OBJECTDB_PARAM - the room's own object
    """``location`` when given, else the room the writer persona's character is in."""
    if location is None:
        return interaction.persona.character_sheet.character.location
    return location


def _delivery_target_ids(
    interaction: Interaction, target_persona_ids: list[int] | None
) -> list[int]:
    if target_persona_ids is not None:
        return target_persona_ids
    if interaction.is_unstored:
        return [persona.pk for persona in interaction.cached_target_personas]
    return list(
        InteractionTargetPersona.objects.filter(interaction=interaction).values_list(
            "persona_id", flat=True
        )
    )


def push_interaction(
    interaction: Interaction,
    *,
    receiver_persona_ids: list[int] | None = None,
    target_persona_ids: list[int] | None = None,
    receiver_characters: list[ObjectDB] | None = None,
    # #3807: a Narrator-authored row (cast outcome poses, treatment outcomes) has an
    # unplaced writer, so this lets a caller hand in the room/scene location instead
    # of deriving one from the writer persona's own (nonexistent) location.
    location: ObjectDB | None = None,  # noqa: OBJECTDB_PARAM - any room may host this push
) -> None:
    """Push a persisted interaction payload to connected clients via WebSocket.

    Uses Evennia's msg() which routes through the WebSocket to connected
    web clients. The message type 'interaction' will be handled by a new
    WS_MESSAGE_TYPE on the frontend.

    Whispers are sent only to the writer and receivers. Place-scoped
    interactions are sent to the writer and receivers. All other modes
    broadcast to the entire room.

    When called from record_interaction / record_whisper_interaction, the
    receiver and target IDs are passed directly to avoid re-querying rows
    that were just created. When called standalone (e.g. from tests),
    falls back to querying.

    ``location`` (#3807) defaults to the writer persona's own character location --
    byte-identical to before. When given explicitly, it is used instead: a
    receiver-scoped row (whisper, place-scoped, escalated visibility) still reaches
    its writer + receivers even when neither ``location`` nor the writer's own
    location resolves (a Narrator-authored row, or a location-less Battle scene);
    only the room-heard broadcast branch actually needs a real location and is
    skipped when none is available.
    """
    persona = interaction.persona
    location = _delivery_location(interaction, location)

    # Use passed IDs if available; otherwise fall back to querying. Resolved before
    # the receiver_scoped decision (#3807) since MUTTER needs to know whether any
    # receiver rows exist to tell its receiver-scoped full text from its room-heard
    # fragment (see _is_delivery_receiver_scoped).
    if receiver_persona_ids is None or receiver_characters is None:
        r_ids, r_chars = _query_receivers(interaction)
    else:
        r_ids = receiver_persona_ids
        r_chars = receiver_characters

    receiver_scoped, audience = _delivery_audience(
        interaction, receiver_characters=r_chars, receiver_ids=r_ids
    )
    if not receiver_scoped and location is None:
        return

    t_ids = _delivery_target_ids(interaction, target_persona_ids)

    payload = _build_interaction_payload(
        interaction_id=interaction.pk,
        persona=persona,
        content=interaction.content,
        mode=interaction.mode,
        timestamp=interaction.timestamp.isoformat(),
        thread_id=str(interaction.thread_id) if interaction.thread_id else None,
        root_thread_id=_root_thread_id(interaction),
        scene_id=interaction.scene_id,
        place_id=interaction.place_id,
        place_name=interaction.place.name if interaction.place_id else None,
        receiver_persona_ids=r_ids,
        target_persona_ids=t_ids,
        language_id=interaction.language_id,
        language_name=interaction.language.name if interaction.language_id else None,
        attributed_companion_id=interaction.attributed_companion_id,
        attributed_companion_name=(
            interaction.attributed_companion.name if interaction.attributed_companion_id else None
        ),
        reply_to=_reply_parent_payload(interaction),
        narrates=_narrates_for(interaction),
        interaction=interaction,
    )
    payload["action_links"] = _action_links_payload(interaction)

    if receiver_scoped:
        # Receiver-scoped modes (whisper, place-scoped, escalated visibility) keep
        # full text to their explicit receivers — the speaker chose this audience,
        # so it never gets the language garble (#2993).
        # Their hearing still grades it (#5350): only the language never garbles it.
        _send_to_objects(
            audience or [],
            payload,
            render_for=_speech_render_for(
                content=interaction.content,
                mode=interaction.mode,
                language=None,
                persona=persona,
                listeners=audience or [],
            ),
        )
    elif location is not None:
        _broadcast_to_location(
            location,
            payload,
            render_for=_language_render_for(interaction, persona, location.contents),
        )


# #3807: any room may host this delivery -- a Narrator-authored row's own writer has
# no location, so the caller passes the scene/initiator location explicitly.
def deliver_outcome_interaction(interaction: Interaction, *, location: ObjectDB | None) -> None:  # noqa: OBJECTDB_PARAM
    """Deliver a persisted outcome row live, on commit, to whatever it reaches.

    The shared fix for #3807: a resolved social check, treatment outcome, or cast
    outcome pose was persisted and delivered to nobody live -- no WebSocket push, no
    telnet line -- unlike every other production ``create_interaction`` caller.
    Callers write the row (and any target rows, since the WS payload's involvement
    mark depends on ``target_persona_ids``) and then call this once per row.

    Registers a ``transaction.on_commit`` callback (never delivers a row whose
    transaction rolls back) that:

    1. Pushes the structured payload via ``push_interaction(interaction,
       location=location)``, letting it resolve receivers/targets itself.
    2. Sends ``interaction.content`` as plain text (``send_outcome_text_to_non_web``)
       to the non-web sessions (``non_web_sessions`` — telnet/ssh parity, mirrors
       ``_send_involvement_mark``)
       of exactly the objects the push reached: a receiver-scoped row reaches its
       writer + receiver characters regardless of ``location`` (a Narrator writer is
       unplaced, and a Battle-backed scene has none either); any other row reaches
       ``location.contents`` -- skipped entirely when ``location`` is ``None`` (a
       location-less scene has no room to broadcast a telnet line into).
    """

    def _deliver() -> None:
        push_interaction(interaction, location=location)
        send_outcome_text_to_non_web(interaction, location=location)

    transaction.on_commit(_deliver)


def outcome_recipients(
    interaction: Interaction,
    *,
    location: ObjectDB | None,  # noqa: OBJECTDB_PARAM - any room may host it, see above
) -> list[ObjectDB]:  # noqa: OBJECTDB_PARAM - the room's own characters
    """The objects ``interaction`` reaches live, given the room it was heard in.

    A receiver-scoped row (whisper, a mutter with receivers, place-scoped, or any
    non-default visibility) reaches its writer's character and its receivers whatever
    ``location`` is. Any other row reaches ``location.contents``, where ``location``
    defaults to the room the writer's character is in, or nobody when neither resolves.
    This is the audience ``push_interaction`` delivers to.
    """
    location = _delivery_location(interaction, location)
    r_ids, r_chars = _query_receivers(interaction)
    _scoped, audience = _delivery_audience(
        interaction, receiver_characters=r_chars, receiver_ids=r_ids
    )
    if audience is not None:
        return audience
    if location is not None:
        return list(location.contents)
    return []


def send_outcome_text_to_non_web(
    interaction: Interaction,
    *,
    location: ObjectDB | None,  # noqa: OBJECTDB_PARAM - any room may host it, see above
    exclude: Iterable[ObjectDB] = (),  # noqa: OBJECTDB_PARAM - the room's own characters
) -> None:
    """Send ``interaction.content`` as plain text to the non-web sessions it reaches, now.

    ``exclude`` leaves out characters told the same event in their own words (a striker
    hears "You strike ..." instead of the room's line, #4858).

    The telnet/ssh-parity half of ``deliver_outcome_interaction``, factored out so
    a caller that pushes the structured payload itself, synchronously, can add the
    same text line without the on-commit deferral (#4091 fix round 4: the
    encounter OUTCOME line has to reach the web before the aftermath digest that
    ``complete_encounter`` pushes immediately after it). Recipients are exactly the
    objects ``push_interaction`` reaches: a receiver-scoped row reaches its writer +
    receiver characters regardless of ``location``; any other row reaches
    ``location.contents`` (the writer's room when ``location`` is ``None``), or nobody when
    neither resolves. Webclient
    sessions are skipped (``non_web_sessions``), so nothing reaches a web session
    twice.
    """
    from world.scenes.mute_services import listeners_told_nothing_by  # noqa: PLC0415

    recipients = outcome_recipients(interaction, location=location)
    excluded = {obj.pk for obj in exclude} | listeners_told_nothing_by(
        interaction.persona, recipients
    )
    for obj in recipients:
        if obj.pk in excluded:
            continue
        non_web = non_web_sessions(obj)
        if non_web:
            obj.msg(interaction.content, session=non_web)


def push_ephemeral_interaction(  # noqa: PLR0913 - ephemeral payload mirrors persisted payload
    *,
    persona: Persona,
    content: str,
    mode: str,
    scene: Scene,
    recipients: list[ObjectDB] | None = None,
    place_id: int | None = None,
    place_name: str | None = None,
    receiver_persona_ids: list[int] | None = None,
    target_persona_ids: list[int] | None = None,
    attributed_companion: Companion | None = None,
    render_for: Callable[[ObjectDB], str] | None = None,
) -> None:
    """Push an ephemeral interaction payload — real-time delivery without persistence.

    For ephemeral scenes, the content is never written to the database. This
    function builds and broadcasts a payload directly so players still see
    each other's poses in real-time. The content exists only in transit.

    Uses a negative timestamp-based ID (with monotonic counter) to distinguish
    from persisted interactions on the frontend (no DB primary key exists).

    Args:
        persona: The writer's identity.
        content: The interaction text.
        mode: InteractionMode value.
        scene: The ephemeral scene.
        recipients: If provided, send only to these objects (e.g. whisper).
            Otherwise broadcast to the full room.
        place_id: Optional place ID for place-scoped interactions.
        place_name: Optional place name for display.
        receiver_persona_ids: IDs of receiver personas.
        target_persona_ids: IDs of target personas.
        attributed_companion: Cosmetic pose attribution (#3294) — see ``record_interaction``.
        render_for: Per-object content for a broadcast, as ``_speech_render_for`` builds it
            (what each listener follows of a say, #5350); None sends one line to everyone.
    """
    now = timezone.now()

    payload = _build_interaction_payload(
        interaction_id=ephemeral_interaction_id(now),
        persona=persona,
        content=content,
        mode=mode,
        timestamp=now.isoformat(),
        scene_id=scene.pk,
        scene=scene,
        place_id=place_id,
        place_name=place_name,
        receiver_persona_ids=receiver_persona_ids,
        target_persona_ids=target_persona_ids,
        attributed_companion_id=attributed_companion.pk if attributed_companion else None,
        attributed_companion_name=attributed_companion.name if attributed_companion else None,
    )

    if recipients is not None:
        _send_to_objects(
            recipients,
            payload,
            render_for=_speech_render_for(
                content=content,
                mode=mode,
                language=None,
                persona=persona,
                listeners=recipients,
            ),
        )
    else:
        location = persona.character_sheet.character.location
        if location is None:
            return
        _broadcast_to_location(location, payload, render_for=render_for)


def _is_receiver_scoped(interaction: Interaction) -> bool:
    """Whether this interaction is limited to its writer and named receivers.

    Whispers, table talk (place-scoped) and receiver-scoped mutters stay between
    writer and receivers even inside a public scene, mirroring the real-time push
    rule so the persisted log never shows more than the room heard. A mutter
    WITHOUT receiver rows is the public fragment (#905) — what the room heard —
    and is not receiver-scoped, so it falls through to scene-level visibility. An emit
    is told apart the same way: one with receivers is a GM's private emit (#5778).
    """
    if interaction.mode == InteractionMode.WHISPER or interaction.place_id is not None:
        return True
    return (
        interaction.mode in _SCOPED_BY_RECEIVERS
        and InteractionReceiver.objects.filter(interaction=interaction).exists()
    )


def _private_scene_admits(scene: Scene, persona: Persona, *, is_writer: bool) -> bool:
    """Whether a private scene's log is open to this persona.

    Participation is Account-based (via ``SceneParticipation``), so a persona
    whose character has no current tenure resolves to no account and is admitted
    only as the writer.
    """
    from world.scenes.models import SceneParticipation  # noqa: PLC0415

    account_id = _get_account_for_persona(persona)
    if account_id is None:
        return is_writer
    is_participant = SceneParticipation.objects.filter(
        scene=scene,
        account_id=account_id,
    ).exists()
    return is_participant or is_writer


def can_view_interaction(
    interaction: Interaction,
    persona: Persona,
    *,
    is_staff: bool = False,
) -> bool:
    """Check if a persona can view an interaction.

    This gate governs an IC ACTION (a scene reaction — "did you actually witness
    this event?"), which is why it exists as a second cascade alongside
    ``InteractionQuerySet.readable_by`` (read-visibility for the scene log and the
    REST detail) rather than being redundant with it: a reactor whose account can
    technically read the log is still blocked here if their PERSONA never
    perceived the event (#2710).

    Visibility cascade:
    1. very_private -> writer + InteractionReceiver check (not staff)
    2. perceived_only -> writer + InteractionReceiver check (+ staff) (#2710)
    3. Whisper or place-scoped -> writer + InteractionReceiver check (+ staff),
       regardless of scene privacy — mirrors the real-time push rule so the
       persisted log never shows more than the room heard
    4. Private scene -> all scene participants (Account-based via SceneParticipation)
    5. Public -> everyone
    """
    is_writer = interaction.persona_id == persona.pk
    # A receiver row names the face worn when it was heard (#5403), so any face of the
    # same character counts.
    is_receiver = InteractionReceiver.objects.filter(
        interaction=interaction,
        persona__character_sheet_id=persona.character_sheet_id,
    ).exists()
    heard_it = is_receiver or is_writer

    # Very private: only original receivers and writer, never staff
    if interaction.visibility == InteractionVisibility.VERY_PRIVATE:
        return heard_it

    # Staff can see everything except very_private
    if is_staff:
        return True

    # Perceived only (#2710): only the characters who actually perceived the
    # event, plus staff (already returned True above). Unlike VERY_PRIVATE this
    # tier still admits staff — checked here, after the staff early-return.
    if interaction.visibility == InteractionVisibility.PERCEIVED_ONLY:
        return heard_it

    if _is_receiver_scoped(interaction):
        return heard_it

    # Private scene: all scene participants
    scene = interaction.scene
    if scene is not None and scene.privacy_mode == ScenePrivacyMode.PRIVATE:
        return _private_scene_admits(scene, persona, is_writer=is_writer)

    # Public scene, or no scene at all (pose/emit/say/shout/action) = public
    return True


def _get_account_for_persona(persona: Persona) -> int | None:
    """The id of the account playing a persona's character now, or None.

    Read off the character (``Character.active_account``): the tenure holder, or the
    borrower while a story NPC is lent, the same rule as ``playing_accounts_for_sheets``.
    The character keeps its entry, tenure and loans once read, so a second line by the
    same writer asks the database nothing (#5557).
    """
    account = persona.character_sheet.character.active_account
    return account.pk if account is not None else None


def accounts_for_personas(personas: list[Persona]) -> dict[int, int]:
    """Map persona pk -> the account playing it now, for a batch of personas, in one query.

    The batched form of ``_get_account_for_persona`` — used when pinning receiver accounts at
    interaction creation so a place-scoped (whole-room) interaction stays O(1) queries.
    Personas whose character has no current tenure are simply absent from the map. Public
    (#2710) so callers outside this module — e.g. concealing a cast's ACTION interaction in
    ``world.scenes.cast_services`` — can pin receiver accounts without reaching for an
    underscore-prefixed name. Who plays it follows ``playing_accounts_for_sheets``.
    """
    sheet_to_account = playing_accounts_for_sheets({p.character_sheet_id for p in personas})
    return {
        p.pk: sheet_to_account[p.character_sheet_id]
        for p in personas
        if p.character_sheet_id in sheet_to_account
    }


def playing_accounts_for_sheets(sheet_ids: Iterable[int]) -> dict[int, int]:
    """Map character sheet id -> the account playing that character, in one query (#4418).

    The tenure holder, except while a story NPC is lent: then the ACTIVE loan's
    borrower plays it, the same rule as ``Character.active_account``. Every "who
    wrote / who heard this" pin (``Interaction.writer_account``, a receiver's
    account, scene participation) reads it, so a Guide's whisper as a lent NPC is
    the Guide's, never the owner's, and the owner's again once the loan ends.
    Sheets with no current tenure are absent.
    """
    from world.roster.constants import NPCLoanStatus  # noqa: PLC0415
    from world.roster.models import NPCLoan, RosterTenure  # noqa: PLC0415

    borrower = NPCLoan.objects.filter(
        roster_entry_id=OuterRef("roster_entry_id"), status=NPCLoanStatus.ACTIVE
    ).values("borrower_id")[:1]
    return dict(
        RosterTenure.objects.filter(
            roster_entry__character_sheet_id__in=list(sheet_ids),
            end_date__isnull=True,
        )
        .annotate(
            playing_id=Coalesce(
                Subquery(borrower), F("player_data__account_id"), output_field=IntegerField()
            )
        )
        .values_list("roster_entry__character_sheet_id", "playing_id")
    )


def _get_account_for_character(character_id: int) -> int | None:
    """Get the account ID playing a character (see ``playing_accounts_for_sheets``)."""
    return playing_accounts_for_sheets([character_id]).get(character_id)


def scene_takes_pose_from(scene: Scene, *, sheet: CharacterSheet, account: AccountDB) -> bool:
    """Whether ``sheet``'s character, played by ``account``, may pose in ``scene`` now (#5695).

    A pose makes its writer a participant, and a participant reads the whole log, so the scene
    must be the one running in the character's room. A scene no room answers with (a battle's,
    or one held nowhere) takes poses only from those already in it. For a battle those are the
    characters who enlisted in it, the fallen included, and the GM's account, wherever they
    stand: a player who joined as one character does not bring another. For any other scene
    they are its participants.
    """
    room = sheet.character.location
    if get_active_scene(room) == scene:
        return True
    if not scene.is_active:
        return False
    from world.battles.models import Battle  # noqa: PLC0415 - battles imports scenes

    battle = Battle.objects.filter(scene=scene).first()
    if battle is not None:
        return scene.is_gm(account) or battle.participants.filter(character_sheet=sheet).exists()
    if scene.location_id is not None and (room is None or room.pk != scene.location_id):
        return False
    return any(part.account_id == account.pk for part in scene.participations_cached)


def ensure_scene_participation(scene: Scene, character: ObjectDB) -> None:
    """Add a character's account as a SceneParticipation if not already present.

    Membership only — no covenant side-effects. No-op when the character has no
    account. Caches known participant account IDs on the Scene to avoid a
    get_or_create per call.
    """
    from world.scenes.models import SceneParticipation  # noqa: PLC0415

    account_id = _get_account_for_character(character.pk)
    if account_id is None:
        return

    try:
        known_ids = scene._participant_account_ids  # noqa: SLF001
    except AttributeError:
        known_ids = set(
            SceneParticipation.objects.filter(scene=scene).values_list("account_id", flat=True)
        )
        scene._participant_account_ids = known_ids  # noqa: SLF001

    if account_id in known_ids:
        return

    SceneParticipation.objects.get_or_create(scene=scene, account_id=account_id)
    known_ids.add(account_id)


def _ensure_scene_participation(scene: Scene, character: ObjectDB) -> None:
    """Membership (see ensure_scene_participation) plus covenant engagement.

    Used by the interaction-recording path; combat uses the membership-only
    public function to avoid double-firing scene engagement.
    """
    ensure_scene_participation(scene, character)

    # Auto-engage covenant for the participant (Slice B §4.10). Fires even when
    # the character has no account yet, matching prior behavior.
    sheet = character.character_sheet
    room = scene.room
    if sheet is not None and room is not None:
        from world.covenants.services import evaluate_scene_engagement  # noqa: PLC0415

        evaluate_scene_engagement(character_sheet=sheet, room=room)


def mark_very_private(
    interaction: Interaction,
    account: AccountDB,
) -> bool:
    """Mark an interaction as very_private. One-way operation.

    The player who wrote the line and any player who was told it can escalate
    (``InteractionQuerySet.of_party``); a later player of the same character cannot (#5741).
    Returns whether the line is now very private by this player's word.

    TODO: Callers should mark whole conversation threads at once, not single
    interactions. A future ``mark_thread_very_private()`` should find all
    interactions in the same thread (same target_persona pairing in both
    directions within a time window) and mark them all. Thread detection
    logic deferred as a UX concern -- the per-interaction primitive is correct.
    """
    if not Interaction.objects.filter(pk=interaction.pk).of_party(account).exists():
        return False

    interaction.visibility = InteractionVisibility.VERY_PRIVATE
    interaction.save(update_fields=["visibility"])
    return True


def delete_interaction(
    interaction: Interaction,
    account: AccountDB,
) -> bool:
    """Hard-delete an interaction if this player wrote it, within the last 30 days.

    A later player of the same character did not write it (``written_by_player``, #5741).
    Returns True if deleted, False if not allowed.
    """
    if not Interaction.objects.filter(pk=interaction.pk).written_by_player(account).exists():
        return False

    age = timezone.now() - interaction.timestamp
    if age > timedelta(days=DELETION_WINDOW_DAYS):
        return False

    interaction.delete()
    return True


def resolve_audience(character: ObjectDB) -> list[Persona]:
    """Get the active personas of all other characters in the room.

    Returns empty list if the character is alone or has no location.
    Characters without a CharacterSheet/primary persona (NPCs) are skipped.
    """
    location = character.location
    if location is None:
        return []

    from world.scenes.constants import PersonaType  # noqa: PLC0415
    from world.scenes.models import Persona  # noqa: PLC0415

    other_pks = [obj.pk for obj in location.contents if obj != character]
    if not other_pks:
        return []

    return list(
        Persona.objects.filter(
            character_sheet__character_id__in=other_pks,
            persona_type=PersonaType.PRIMARY,
        )
    )


def resolve_characters_by_name(
    names: Iterable[str], location: ObjectDB, *, viewer: ObjectDB
) -> list[ObjectDB]:
    """Resolve bare character names against a room's contents (``someone_called``).

    A name is matched as ``viewer`` knows it (``matches_typed_name``, #5403): the face worn
    now, and a real name only where the viewer may know who is under that face. Only the
    ``people_here`` are asked, so the name of someone concealed from the viewer resolves to
    nobody, as the name of someone in another room does (#5703). Two names of one person
    resolve to that person once.

    Shared target-resolution semantics for directed communication: the telnet/WS
    ``@Name``-prefix parser (``commands.parsing.parse_targets_from_text``) and the
    REST submit-pose ``target_names`` field both resolve through this helper, so a
    directed pose behaves identically regardless of which surface sent it.
    Unresolvable names are silently skipped (not an error).
    """
    from world.scenes.name_search import people_here, someone_called  # noqa: PLC0415

    people = people_here(viewer, location)
    targets: list[ObjectDB] = []
    for name in names:
        character = someone_called(viewer, people, name)
        if character is not None and character not in targets:
            targets.append(character)
    return targets


def personas_for_characters(characters: Iterable[ObjectDB]) -> list[Persona] | None:
    """Resolve each character to the face it wears now, for communication targeting.

    Never the face underneath: a target row is read back by name (#981, #5403).

    Shared by the WS/telnet communication actions
    (``actions.definitions.communication._characters_to_active_personas``) and the
    REST submit-pose path, so both derive ``InteractionTargetPersona`` rows the same
    way. Returns ``None`` (not an empty list) when nothing resolves, matching
    ``create_interaction``/``record_interaction``'s "no explicit targets" contract.
    """
    from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

    personas: list[Persona] = []
    for character in characters:
        try:
            personas.append(active_persona_for_sheet(character.sheet_data))
        except (AttributeError, ObjectDoesNotExist):
            continue
    return personas or None


@dataclass
class IdempotentSubmissionResult:
    """Outcome of an idempotency-checked interaction submission."""

    interaction: Interaction | None
    replayed: bool
    conflict: bool


def _comparison_fields_match(
    stored: Interaction, comparison_fields: dict[str, object | Callable[[Interaction], bool]]
) -> bool:
    """True when every `comparison_fields` entry matches `stored` (#3760 review fix).

    A plain (non-callable) value is compared via `getattr(stored, field) == value` -- the
    original scalar-only behavior, unchanged; `SayAction` still uses this form only (directed-say
    idempotency is out of scope, see #3760). `submit_pose` now also uses the callable form below
    for target identity. A callable value is called with `stored` and its truthy/falsy
    return is the match result directly -- the caller closes over whatever "current" value
    it wants to compare against, since target/place identity isn't always a simple scalar
    attribute (`Interaction.target_personas` is M2M via `InteractionTargetPersona`, so
    `getattr(stored, "target_personas")` returns a manager, not a comparable value):

        comparison_fields={
            "content": text,
            "target": lambda stored: {p.pk for p in stored.target_personas.all()} == {pk},
        }

    Without this, a reused `client_request_id` against the same text but a genuinely
    different target/place was silently misclassified as a replay -- `replayed=True`,
    nothing (re-)delivered to the new intended audience, caller told it succeeded.
    """
    for field, value in comparison_fields.items():
        if callable(value):
            # `ty` can't narrow `object | Callable[[Interaction], bool]` from a bare
            # `callable()` check alone -- the cast asserts the concrete signature the
            # docstring above already documents as the contract.
            matcher = cast("Callable[[Interaction], bool]", value)
            if not matcher(stored):
                return False
        elif getattr(stored, field) != value:
            return False
    return True


def pose_already_submitted(persona: Persona, client_request_id: uuid.UUID | str) -> bool:
    """Whether ``persona`` already has a pose accepted under ``client_request_id`` (#3760).

    A caller that checks something about a request before posting (a reflection's target, for
    example) asks this first, so a retry of a pose that already landed is answered by
    ``idempotent_record_interaction`` as the replay it is instead of being refused by a check
    the first attempt already changed the answer to.
    """
    return PoseSubmission.objects.filter(
        persona=persona, client_request_id=client_request_id
    ).exists()


def idempotent_record_interaction(
    *,
    persona: Persona,
    client_request_id: uuid.UUID,
    comparison_fields: dict[str, object | Callable[[Interaction], bool]],
    record_fn: Callable[..., Interaction | None] | None = None,
    broadcast: Callable[[], None] | None = None,
    **record_kwargs: Any,
) -> IdempotentSubmissionResult:
    """Idempotency-checked wrapper around `record_interaction` (#3760).

    Looks up an existing `PoseSubmission` for (persona, client_request_id) first.
    Found + no `Interaction` stored (an ephemeral-scene acceptance - `record_interaction`
    returns `None` there, nothing is ever persisted to compare against): a clean replay,
    never a conflict - there is nothing to recompute either way. Found + `comparison_fields`
    match the stored Interaction (see `_comparison_fields_match`): return that Interaction,
    nothing recomputed (no re-roll, no duplicate row). Found + any field differs: a
    `payload_conflict` (the caller reused a request id for genuinely different content/target/
    place - a client bug, not a legitimate retry). Not found: run the real work via `record_fn`
    (default `record_interaction`) inside a transaction; a concurrent duplicate insert (two
    near-simultaneous retries) raises `IntegrityError`, which is caught by re-reading and
    returning the winner's row rather than erroring - this is what makes the check race-safe.

    **The `PoseSubmission` row is written via `record_fn`'s `on_before_push` hook, not after
    `record_fn` returns (#3783 fix)**: the ledger insert must land BEFORE any real-time push,
    inside the same transaction, so that a genuine race between two retries is decided by
    Postgres's unique-index insert ordering -- the loser's `IntegrityError` fires from inside
    `record_fn`, before it ever reaches its own push call, and unwinds the whole `atomic()`
    block (including the `Interaction` row `record_fn` may have already created). Writing the
    ledger row only after `record_fn` returned (the pre-#3783 shape) let both racing retries
    clear their own push before either's ledger insert could block the other -- the persisted
    row stayed unique (proven by a Postgres-tagged concurrency test), but a visible duplicate
    pose could still reach the room in that narrow window.

    ``record_fn`` (#3760 Task 5) lets a caller substitute a differently-shaped recorder for
    `record_interaction` -- e.g. `WhisperAction` passes `record_whisper_interaction`, whose
    ephemeral-scene branch scopes the real-time push to the writer + named target
    (`recipients=[character, target]`) instead of `record_interaction`'s room-wide broadcast;
    reusing `record_interaction` there would leak whisper content to the whole ephemeral scene.
    Any `record_fn` used here must accept `on_before_push` and invoke it immediately before its
    first delivery push, on every branch (ephemeral and persisted alike).

    ``broadcast`` tells the telnet listeners the line, on first acceptance only. It runs after
    the ledger row and before the row's own push, which carries the "This happened to you."
    mark, so the mark follows the line it is about.
    """
    record_fn = record_fn or record_interaction
    told: list[bool] = []
    existing = PoseSubmission.objects.filter(
        persona=persona, client_request_id=client_request_id
    ).first()
    if existing is not None:
        stored = existing.resolve_interaction()
        if stored is None:
            # Ephemeral-scene acceptance: nothing was persisted the first time either, so
            # there is nothing to compare against and nothing left to (re)execute - a clean
            # replay, never a conflict.
            return IdempotentSubmissionResult(interaction=None, replayed=True, conflict=False)
        if _comparison_fields_match(stored, comparison_fields):
            return IdempotentSubmissionResult(interaction=stored, replayed=True, conflict=False)
        return IdempotentSubmissionResult(interaction=None, replayed=False, conflict=True)

    def _write_ledger(interaction_for_ledger: Interaction | None) -> None:
        PoseSubmission.objects.create(
            persona=persona,
            client_request_id=client_request_id,
            interaction_id=(interaction_for_ledger.id if interaction_for_ledger else None),
            # Partitioned Interaction rows are identified by (id, timestamp).
            # Ephemeral acceptances intentionally keep both reference columns null.
            timestamp=(interaction_for_ledger.timestamp if interaction_for_ledger else None),
        )
        if broadcast is not None:
            told.append(True)
            broadcast()

    try:
        with transaction.atomic():
            interaction = record_fn(on_before_push=_write_ledger, **record_kwargs)
    except IntegrityError:
        winner = PoseSubmission.objects.get(persona=persona, client_request_id=client_request_id)
        return IdempotentSubmissionResult(
            interaction=winner.resolve_interaction(), replayed=True, conflict=False
        )
    if broadcast is not None and not told:
        # A speaker with no persona leaves no row; the listeners hear them all the same.
        broadcast()

    return IdempotentSubmissionResult(interaction=interaction, replayed=False, conflict=False)


def _resolve_recording_persona(character: ObjectDB, persona: Persona | None) -> Persona | None:
    """Use the active face when a recorder did not provide an explicit persona."""
    if persona is not None:
        return persona
    from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

    try:
        return active_persona_for_sheet(character.sheet_data)
    except ObjectDoesNotExist:
        return None


def _is_entrance(scene: Scene | None, persona: Persona, mode: str) -> bool:
    """Whether this line is the writer's first room-heard line in ``scene`` (#3867)."""
    from world.scenes.participation import ENTRANCE_MODES, has_entered  # noqa: PLC0415

    if scene is None or mode not in ENTRANCE_MODES:
        return False
    return not has_entered(scene, persona.character_sheet_id)


def _entrance_pose_kind(pose_kind: str, *, entrance: bool) -> str:
    """The server owns ENTRY (#3867): the first line is one whatever the client sent,
    and no later line is, whatever the client sent."""
    if entrance:
        return PoseKind.ENTRY
    if pose_kind == PoseKind.ENTRY:
        return PoseKind.STANDARD
    return pose_kind


def _open_entrance(interaction: Interaction, scene: Scene, *, entrance: bool) -> None:
    """An entrance is a reactable moment (#904) and clears the threshold mark (#3867).

    The window stays open until the scene closes. Every occupant gets a fresh
    ``room_state`` so the Here panel's mark leaves the entrant's row at once.
    """
    from world.scenes.constants import ReactionWindowKind  # noqa: PLC0415
    from world.scenes.reaction_services import _get_or_create_window  # noqa: PLC0415

    if not entrance:
        return
    # Not open_reaction_window: that announces a new window to the room, and this one is
    # created before the pose's own push, whose frame already carries it. An announcement
    # would only make every viewer refetch a pose they just received.
    _get_or_create_window(interaction=interaction, kind=ReactionWindowKind.ENTRANCE)
    room = scene.room
    if room is None:
        return

    def tell_room() -> None:
        # The room typeclass's own occupant refresh, as the speaker queue calls it; a
        # bare ObjectDB (a factory room in a test) has no such hook.
        with contextlib.suppress(AttributeError):
            room._broadcast_room_state()  # noqa: SLF001

    # After the commit: of two people entering at once, neither sees the other's line before.
    transaction.on_commit(tell_room)


def _record_ephemeral_interaction(  # noqa: PLR0913
    *,
    persona: Persona,
    content: str,
    mode: str,
    scene: Scene,
    attributed_companion: Companion | None,
    reply_to: ReplyTarget | None,
    on_before_push: Callable[[Interaction | None], None] | None,
    language: Language | None = None,
    place: Place | None = None,
    receivers: list[Persona] | None = None,
) -> None:
    """Push an ephemeral interaction without creating a database row.

    A line with receivers or a place goes to its writer and those people alone, as a stored
    one does (#5778).
    """
    if reply_to is not None:
        raise InteractionThreadError
    if on_before_push is not None:
        on_before_push(None)
    writer = persona.character_sheet.character
    heard_by = _effective_interaction_receivers(persona=persona, place=place, receivers=receivers)
    if heard_by is not None:
        push_ephemeral_interaction(
            persona=persona,
            content=content,
            mode=mode,
            scene=scene,
            recipients=[writer, *(heard.character_sheet.character for heard in heard_by)],
            place_id=place.pk if place is not None else None,
            place_name=place.name if place is not None else None,
            receiver_persona_ids=[heard.pk for heard in heard_by],
            attributed_companion=attributed_companion,
        )
        return
    location = writer.location
    render_for = (
        _speech_render_for(
            content=content,
            mode=mode,
            language=language,
            persona=persona,
            listeners=location.contents,
        )
        if location is not None
        else None
    )
    push_ephemeral_interaction(
        persona=persona,
        content=content,
        mode=mode,
        scene=scene,
        attributed_companion=attributed_companion,
        render_for=render_for,
    )


def record_interaction(  # noqa: PLR0913 - all fields needed for interaction creation
    *,
    character: ObjectDB,
    content: str,
    mode: str,
    scene: Scene | None = None,
    place: Place | None = None,
    receivers: list[Persona] | None = None,
    target_personas: list[Persona] | None = None,
    persona: Persona | None = None,
    pose_kind: str = PoseKind.STANDARD,
    language: Language | None = None,
    attributed_companion: Companion | None = None,
    reply_to: ReplyTarget | None = None,
    on_created: Callable[[Interaction], None] | None = None,
    on_before_push: Callable[[Interaction | None], None] | None = None,
) -> Interaction | None:
    """Record an IC interaction to the database.

    Attributes authorship to the character's **currently-worn face**
    (``active_persona_for_sheet`` — the active persona when set, else PRIMARY),
    unless an explicit ``persona`` override is supplied. Never defaults to
    ``primary_persona`` directly: a character presenting as an ESTABLISHED alt
    or TEMPORARY mask must be recorded as that face, or the permanent scene
    record unmasks the disguise (#981 alt-leak rule).
    Skips recording if no persona could be resolved either way.

    For public interactions (no place, no receivers), the interaction is
    created without receiver rows. For place-scoped or whispered interactions,
    receiver rows are created from the place presences or explicit list.

    ``pose_kind`` classifies the interaction (Spec C; only meaningful for POSE mode).
    ``language`` (#2993) stamps the spoken language; null = universal/untagged.
    When set and not universal, ``push_interaction`` renders a per-recipient
    comprehension view for the broadcast branch (writer + staff get ground truth).
    ``on_created``, if given, runs after the row is created and scene participation is
    recorded, but *before* the real-time push — the seam callers use to attach
    side effects that must exist before clients can react to the pushed payload
    (e.g. opening a reaction window, bulk-creating InteractionAction links).
    ``attributed_companion`` (#3294) stamps cosmetic pose attribution — ``persona``
    (resolved above) stays the actual writer/author for block/mute/consent purposes.

    After persisting, pushes the interaction payload to all objects in the
    room via WebSocket for real-time delivery. Ephemeral scenes never persist —
    they push in real-time and return None; ``on_created`` is never called in that
    branch (there is no row to attach anything to).
    ``on_before_push`` (#3783), if given, runs immediately before the FIRST real-time
    push on every branch — including the ephemeral-scene push and the thread-update
    push, both of which precede ``on_created``. It exists solely for
    ``idempotent_record_interaction`` to write its `PoseSubmission` ledger row inside
    this same call, before any content reaches a client: writing the ledger row only
    after this function returns let two genuinely concurrent retries each clear their
    own push before either's ledger insert could block the other, so a caller could
    see a duplicate pose even though the persisted row stayed unique.
    """
    persona = _resolve_recording_persona(character, persona)
    if persona is None:
        return None
    if scene is None:
        scene = get_active_scene(character.location)
    if scene is not None and scene.privacy_mode == ScenePrivacyMode.EPHEMERAL:
        _raise_if_social_control_excluded(
            initiator_persona=persona,
            target_personas=target_personas,
        )
        _record_ephemeral_interaction(
            persona=persona,
            content=content,
            mode=mode,
            scene=scene,
            attributed_companion=attributed_companion,
            reply_to=reply_to,
            on_before_push=on_before_push,
            language=language,
            place=place,
            receivers=receivers,
        )
        return None

    # The entrance is the first room-heard line (#3867): the server marks it,
    # whatever the client sent, and opens the acclaim window on it below.
    entrance = _is_entrance(scene, persona, mode)
    pose_kind = _entrance_pose_kind(pose_kind, entrance=entrance)
    interaction = create_interaction(
        persona=persona,
        content=content,
        mode=mode,
        scene=scene,
        place=place,
        room=room_profile_of(character.location) if scene is None and place is None else None,
        receivers=receivers,
        target_personas=target_personas,
        pose_kind=pose_kind,
        language=language,
        attributed_companion=attributed_companion,
        reply_to=reply_to,
    )
    if scene is not None:
        _ensure_scene_participation(scene, character)
        _open_entrance(interaction, scene, entrance=entrance)
    if on_before_push is not None:
        on_before_push(interaction)
    if on_created is not None:
        on_created(interaction)
    # Pass IDs we already know to avoid re-querying rows just created.
    if receivers is not None:
        receiver_ids = [p.pk for p in receivers]
        receiver_characters = [p.character_sheet.character for p in receivers]
    elif place is None:
        receiver_ids = []
        receiver_characters = []
    else:
        receiver_ids = None
        receiver_characters = None
    target_ids = [p.pk for p in target_personas] if target_personas else []
    push_interaction(
        interaction,
        receiver_persona_ids=receiver_ids,
        target_persona_ids=target_ids,
        receiver_characters=receiver_characters,
    )
    return interaction


def record_whisper_interaction(  # noqa: PLR0913 - on_before_push is the #3783 ledger seam
    *,
    character: ObjectDB,
    target: ObjectDB,
    content: str,
    language: Language | None = None,
    reply_to: ReplyTarget | None = None,
    on_before_push: Callable[[Interaction | None], None] | None = None,
) -> Interaction | None:
    """Record a whisper interaction with only the target as receiver.

    ``language`` (#2993) stamps the spoken language on the persisted row; the
    whisper text itself always stays full for its receiver-scoped audience
    (never garbled -- the speaker chose this listener).
    ``on_before_push`` (#3783) mirrors ``record_interaction``'s hook of the same name --
    called immediately before the FIRST real-time push on both branches, so
    ``idempotent_record_interaction`` can write its `PoseSubmission` ledger row before any
    content reaches a client. See ``record_interaction``'s docstring for the full rationale.
    """
    from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

    try:
        # The faces each wears now: a whisper's rows are read back by name (#981, #5403).
        persona = active_persona_for_sheet(character.sheet_data)
        target_persona = active_persona_for_sheet(target.sheet_data)
    except ObjectDoesNotExist:
        return None

    scene = get_active_scene(character.location)

    # Ephemeral scenes cannot persist or join threads.
    if scene is not None and scene.privacy_mode == ScenePrivacyMode.EPHEMERAL:
        _raise_if_social_control_excluded(
            initiator_persona=persona,
            target_personas=[target_persona],
        )
        if reply_to is not None:
            raise InteractionThreadError
        if on_before_push is not None:
            on_before_push(None)
        push_ephemeral_interaction(
            persona=persona,
            content=content,
            mode=InteractionMode.WHISPER,
            scene=scene,
            recipients=[character, target],
            receiver_persona_ids=[target_persona.pk],
            target_persona_ids=[target_persona.pk],
        )
        return None

    interaction = create_interaction(
        persona=persona,
        content=content,
        mode=InteractionMode.WHISPER,
        receivers=[target_persona],
        scene=scene,
        target_personas=[target_persona],
        language=language,
        reply_to=reply_to,
    )
    if on_before_push is not None:
        on_before_push(interaction)
    push_interaction(
        interaction,
        receiver_persona_ids=[target_persona.pk],
        target_persona_ids=[target_persona.pk],
        receiver_characters=[target_persona.character_sheet.character],
    )
    return interaction


# Rationale for the OBJECTDB_PARAM suppression below (kept above the def
# since the inline form pushes the signature past 100 chars): any character,
# PC or NPC-run, can be the one addressed here; the function just needs its
# .location, .msg and the sheet lookup.
def narrate_privately(
    character: ObjectDB, text: str, *, scene: Scene | None = None
) -> Interaction | None:  # noqa: OBJECTDB_PARAM
    """Narrator-authored line addressed to ONE character, on both channels (#3574).

    The single-recipient sibling of the room-wide combat narration
    (``world.combat.services._dual_dispatch_combat_narration``). Extracted from
    ``world.covenants.perks.services.announce_dormant_perks`` so every "tell
    this one player something only they should know" caller shares one body:

    - A Narrator-authored WHISPER-mode ``Interaction``, receiver-scoped to the
      recipient's PRIMARY persona (``receivers=[persona], target_personas=[persona]``,
      mirroring ``record_whisper_interaction``). Built via ``create_interaction``
      directly with ``persona=narrator`` rather than ``record_whisper_interaction``,
      which would attribute the line to the recipient whispering to themselves.
    - The WS payload goes ONLY to ``character`` via ``_send_to_objects``, never
      ``push_interaction`` (which resolves delivery off the WRITER persona's
      location, and the Narrator has none).
    - The same text to the character's telnet sessions (``send_text_to_non_web``),
      HARD telnet parity; web sessions read the pushed row instead.

    No-op when the character has no sheet or no primary persona.

    ``scene`` attaches the recorded interaction to a specific scene (e.g. a GM
    prompt's own ``prompt.scene``, #4101 fix round 1) instead of resolving one
    from ``character``'s CURRENT location — delivery to ``character`` itself is
    already location-independent (direct `.msg()`), but the interaction row's
    scene attribution should follow the event, not wherever the recipient has
    since wandered.
    """
    try:
        persona = character.sheet_data.primary_persona
    except (AttributeError, ObjectDoesNotExist):
        return None

    from world.scenes.narrator import get_or_create_narrator_persona  # noqa: PLC0415

    narrator = get_or_create_narrator_persona()
    if scene is None:
        scene = get_active_scene(character.location)
    interaction = create_interaction(
        persona=narrator,
        content=text,
        mode=InteractionMode.WHISPER,
        scene=scene,
        room=room_profile_of(character.location) if scene is None else None,
        receivers=[persona],
    )
    # ADR-0293 decision 3: this is a Narrator-authored system record, so its target
    # row goes through `write_target_personas` rather than `create_interaction`'s
    # validated kwarg. The whisper branch of `persona_can_receive` would happen to
    # accept (the recipient is their own receiver), but only by coincidence of shape:
    # the check anchors on the WRITER's location and the Narrator's character is
    # never physically placed, so no other shape here would survive it.
    write_target_personas(interaction, [persona])
    payload = _build_interaction_payload(
        interaction_id=interaction.pk,
        persona=narrator,
        content=interaction.content,
        mode=interaction.mode,
        timestamp=interaction.timestamp.isoformat(),
        scene_id=interaction.scene_id,
        receiver_persona_ids=[persona.pk],
        target_persona_ids=[persona.pk],
        interaction=interaction,
    )
    _send_to_objects([character], payload)
    # The web reads the pushed row; only telnet needs the line as text (#4418).
    send_text_to_non_web(character, text)
    return interaction


def mutter_fragment(text: str) -> str:
    """The room-audible fragment of a mutter (#905): random word leak.

    Delegates to the shared garbler (#2993) at the classic one-word-in-three
    ratio, nondeterministic (SystemRandom) - a fresh leak every mutter.
    """
    from world.species.language_services import garble_text  # noqa: PLC0415

    return garble_text(text, 1 / 3)


def record_mutter_interaction(  # noqa: PLR0913 - on_before_push is the #3783 ledger seam
    *,
    character: ObjectDB,
    receivers: list[ObjectDB],
    content: str,
    fragment: str,
    language: Language | None = None,
    reply_to: ReplyTarget | None = None,
    on_before_push: Callable[[Interaction | None], None] | None = None,
) -> tuple[Interaction | None, Interaction | None]:
    """Record a mutter as TWO interactions (#905): full + fragment.

    The full text persists receiver-scoped (exactly like a whisper); the
    fragment persists PUBLIC — because the fragment is what the room
    heard, and the log never shows more than the room heard (#900/#903).
    ``fragment`` is the ``mutter_fragment`` the caller tells the room, so the row and
    the telnet line hold the same words.
    Returns (full, fragment); ephemeral scenes push without persisting and
    return (None, None) exactly like the other recorders.

    ``language`` (#2993) stamps only the full-text interaction -- the
    fragment is already garbled by the mutter mechanic itself, so it stays
    untagged. ``on_before_push`` is ``record_interaction``'s, called for the full text.
    """
    receiver_personas = personas_for_characters(receivers) or []

    full = record_interaction(
        character=character,
        content=content,
        mode=InteractionMode.MUTTER,
        receivers=receiver_personas,
        target_personas=receiver_personas or None,
        language=language,
        reply_to=reply_to,
        on_before_push=on_before_push,
    )
    overheard = record_interaction(
        character=character,
        content=fragment,
        mode=InteractionMode.MUTTER,
    )
    return full, overheard


def render_challenge_outcome_narration(
    *,
    actor_label: str,
    challenge_name: str,
    approach_name: str,
    outcome_label: str,
    success_level: int,
) -> str:
    """Render a one-line, deterministic outcome narration for a resolved challenge.

    Pure function — no DB access, no randomness. The caller supplies primitives
    extracted from the ``ChallengeResolutionResult`` and the resolving participant,
    so this stays DB-free and unit-testable.

    Examples:
        "Kira attempts Scale the Wall (Athletics) and succeeds (Decisive Success)."
        "Kira attempts Scale the Wall (Athletics) and fails (Failure)."
    """
    verb = "succeeds" if success_level > 0 else "fails"
    return (
        f"{actor_label} attempts {challenge_name} ({approach_name}) and {verb} ({outcome_label})."
    )


def broadcast_scene_outcome(
    *,
    scene_round: SceneRound,
    narration: str,
) -> Interaction | None:
    """Persist a Narrator-authored OUTCOME interaction and broadcast it to the room.

    Scene-scoped analog of ``world.combat.interaction_services.broadcast_action_outcome``.
    Uses the scene_round's scene FK (nullable) for the scene log link and broadcasts
    to the room via the existing WebSocket delivery path.

    When the round's scene, or the room's active scene for a round that names none, is
    ephemeral, nothing is stored: the line is pushed to the room and sent to its telnet
    sessions.

    Returns the created Interaction, or None when narration is empty or nothing is stored.
    """
    if not narration:
        return None

    from world.scenes.narrator import get_or_create_narrator_persona  # noqa: PLC0415

    narrator = get_or_create_narrator_persona()
    room = scene_round.room.objectdb
    scene = scene_round.scene or get_active_scene(room)
    if scene is not None and scene.privacy_mode == ScenePrivacyMode.EPHEMERAL:
        from world.mechanics.reactions import tell_room_non_web  # noqa: PLC0415

        # The narrator stands in no room, so the room's contents are named.
        push_ephemeral_interaction(
            persona=narrator,
            content=narration,
            mode=InteractionMode.OUTCOME,
            scene=scene,
            recipients=list(room.contents),
        )
        tell_room_non_web(room, [narration])
        return None
    interaction = create_interaction(
        persona=narrator,
        content=narration,
        mode=InteractionMode.OUTCOME,
        scene=scene_round.scene,
    )

    payload = _build_interaction_payload(
        interaction_id=interaction.pk,
        persona=narrator,
        content=interaction.content,
        mode=interaction.mode,
        timestamp=interaction.timestamp.isoformat(),
        scene_id=interaction.scene_id,
        interaction=interaction,
    )
    _broadcast_to_location(room, payload)
    return interaction


def _break_lie_low_for_interaction(persona: Persona, scene: Scene | None) -> None:
    """End any active lie-low in the scene's area (#1826) and, at hunted tier,
    roll public-interaction guard pressure (#2378). Cheap no-op path."""
    location = scene.room if scene is not None else None
    if location is None:
        return
    from world.justice.constants import GuardTrigger  # noqa: PLC0415
    from world.justice.lifecycle import break_lie_low_for_ic_action  # noqa: PLC0415
    from world.justice.pipeline import maybe_guard_encounter  # noqa: PLC0415
    from world.justice.services import area_for_room  # noqa: PLC0415

    area = area_for_room(location)
    break_lie_low_for_ic_action(persona, area)
    from world.justice.pipeline import public_room_profile  # noqa: PLC0415

    if public_room_profile(location) is not None:
        maybe_guard_encounter(persona, area, GuardTrigger.PUBLIC_INTERACTION)
