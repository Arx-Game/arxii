from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from http import HTTPMethod
from typing import TYPE_CHECKING, Any, cast
from uuid import UUID

from django.db.models import Prefetch, QuerySet
from django_filters.rest_framework import DjangoFilterBackend
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.pagination import BasePagination, CursorPagination, PageNumberPagination
from rest_framework.permissions import AllowAny, BasePermission, IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.serializers import BaseSerializer

from actions.definitions.communication import broadcast_pose
from actions.definitions.sineating import run_pose_sineating
from actions.errors import InputRefused
from flows.scene_data_manager import SceneDataManager
from web.api.mixins import ActingPersonaMixin
from world.checks.outcome_models import ConsequenceOutcome
from world.magic.exceptions import MarkError, ReachError, ReflectionError, SoulTetherError
from world.magic.models import (
    CharacterResonance,
    PoseEndorsement,
    PoseResonanceReach,
    RecordedAct,
)
from world.magic.services.marking import pending_mark_from, record_pending_mark
from world.magic.services.moods import pending_mood_from, record_pending_mood
from world.magic.services.reach import pending_reach_from, record_pending_reach
from world.magic.services.reflection import (
    pending_reflection_from,
    record_pending_reflection,
    recorded_line,
)
from world.magic.services.sineating import (
    BOTH_REFLECTION_AND_SINEATING,
    pending_sineating_from,
)
from world.scenes.block_services import flag_blocked_contact_attempt
from world.scenes.constants import (
    InteractionMode,
    PersonaType,
    PoseKind,
)
from world.scenes.interaction_filters import (
    InteractionFavoriteFilter,
    InteractionFilter,
    InteractionReactionFilter,
)
from world.scenes.interaction_link_services import auto_link_pose_to_actions
from world.scenes.interaction_permissions import (
    IsInteractionWriter,
    get_account_personas,
    get_account_roster_entries,
)
from world.scenes.interaction_serializers import (
    InteractionDetailSerializer,
    InteractionFavoriteSerializer,
    InteractionListSerializer,
    InteractionReactionSerializer,
    PoseSubmitSerializer,
    ReactionEmojiSerializer,
)
from world.scenes.interaction_services import (
    delete_interaction,
    idempotent_record_interaction,
    mark_very_private,
    personas_for_characters,
    pose_already_submitted,
    resolve_characters_by_name,
    scene_entry_endorsements_for,
    scene_takes_pose_from,
)
from world.scenes.models import (
    Interaction,
    InteractionAction,
    InteractionFavorite,
    InteractionReaction,
    InteractionTargetPersona,
    Persona,
    ReactionEmoji,
    Scene,
)
from world.scenes.place_models import InteractionReceiver
from world.scenes.reachability import UnreachableError
from world.scenes.reaction_models import ReactionWindow, WindowReaction
from world.scenes.reaction_toggle_services import (
    toggle_interaction_favorite,
    toggle_interaction_reaction,
)
from world.scenes.services import active_persona_for_sheet
from world.scenes.thread_services import InteractionThreadError, ReplyTarget

if TYPE_CHECKING:
    from evennia.accounts.models import AccountDB

    from world.magic.types.kindling import PendingReach
    from world.magic.types.marking import PendingMark
    from world.magic.types.moods import PendingMood
    from world.magic.types.reflection import PendingReflection
    from world.magic.types.soul_tether import PendingSineating
    from world.quirks.types import CheckContext


def _duplicate_entrance(pose_kind: str, scene: Scene | None, persona: Persona) -> bool:
    """Only an entrance in a scene can duplicate an existing entrance."""
    if pose_kind != PoseKind.ENTRY or scene is None:
        return False
    from world.scenes.participation import has_entered  # noqa: PLC0415

    return has_entered(scene, persona.character_sheet_id)


def _refusal_response(*, code: str, field: str, detail: str, hint: str | None) -> Response:
    """Shared 400 body shape for a typed submit-pose refusal.

    Both ``InteractionThreadError`` (reply refusal) and ``UnreachableError``
    (#3787 Task 4 tagging refusal) translate through this one shape --
    ``hint`` is omitted rather than sent as ``null`` when the refusal carries
    none (``InteractionThreadError`` only sets it for the Place-to-Scene reply
    mismatch; every ``UnreachableError`` carries one).
    """
    body: dict[str, str] = {"code": code, "field": field, "detail": detail}
    if hint is not None:
        body["hint"] = hint
    return Response(body, status=status.HTTP_400_BAD_REQUEST)


def _link_explicit_action_ids(created: Interaction, action_link_ids: list[int]) -> None:
    """Explicit override for ``submit_pose``: create exactly the supplied links in
    order, skipping auto-link entirely (empty list = caller opted out).

    Appends the created rows onto ``created.cached_action_links`` (#3816) so the
    response serializes the real state without an extra query.

    Peeks at the existing cached list BEFORE the ``bulk_create`` instead of reading
    the property -- reading it (rather than peeking) would force a query on a cold
    cache (nothing in ``__dict__`` yet) on a freshly-created pose, and reading it
    AFTER the write would re-query the DB, which now includes the rows just
    inserted; appending them again would double the list, and (per
    ``SharedMemoryModelBase``'s identity map, plus Task 1's Prefetch freshness
    fix) that doubled list would stick for every later read of this same
    cached pk in this worker process. A cold cache is simply left alone -- there
    is nothing to double-count, and the next real read queries fresh.
    """
    existing = created.__dict__.get("cached_action_links")
    created_links = InteractionAction.objects.bulk_create(
        [
            InteractionAction(pose=created, action_interaction_id=aid, ordering=i)
            for i, aid in enumerate(action_link_ids)
        ]
    )
    if existing is not None:
        created.cached_action_links = [*existing, *created_links]


def _seed_fresh_pose_caches(
    interaction: Interaction, *, target_personas: list[Persona] | None, replayed: bool
) -> None:
    """Seed ``submit_pose``'s response interaction with its cached_* defaults.

    The interaction has not been through ``get_queryset()``'s Prefetch pipeline —
    freshly created, or (on replay) fetched via ``idempotent_record_interaction``'s
    bare ``select_related`` lookup — so the ``cached_*`` to_attr attributes used by
    ``InteractionListSerializer`` do not exist yet.

    On a genuine (non-replayed) creation this call path (``submit_pose`` never
    passes ``receivers=``/``place=``) guarantees a brand-new interaction has no
    receivers, favorites, reactions, endorsements, dramatic-moment tags, or
    dramatic-moment suggestions yet, so seeding ``[]`` is correct and avoids a
    live query on serialization (dramatic-moment tags/suggestions require a
    technique-entrance cast or the GM tag endpoint — an entirely separate
    pipeline `_on_created` below never touches). ``cached_action_links`` is
    the one exception even here: ``_on_created`` already populated it via direct
    write-site mutation (#3816) with whatever ``InteractionAction`` rows were
    just linked — stomping it would silently drop them from the response even
    though the rows are in the database.

    On a REPLAY, ``interaction`` is the OLD row fetched from the ledger — it may
    have accumulated real favorites/reactions/receivers/action-links/endorsements/
    dramatic-moment tags/suggestions from other requests since it was first
    created, so stamping any of them to ``[]`` here would be a permanent lie:
    ``PrunedCachedProperty`` treats an assigned value (``[]`` included) as
    already fetched, so every later read of this identity-mapped instance in
    this worker process would report zero forever. ``del`` instead, so the next
    real read recomputes fresh from the DB (``PrunedCachedProperty.__delete__``
    pops the entry and is a no-op if it was never set).

    ``cached_reaction_windows`` gets ``del`` in BOTH branches, unlike its five
    siblings above: an ENTRY pose's ``_on_created`` callback opens a
    ``ReactionWindow`` on ``interaction`` (see ``open_reaction_window``) before
    this function ever runs, and at that point the window's own write-site
    mutation finds nothing cached yet on a brand-new interaction (this call
    path never prefetches reaction windows) — so the mutation is skipped and
    the freshly-opened window is never appended to any cached list here.
    Stamping ``[]`` for a non-replayed ENTRY pose would therefore silently
    drop that just-opened window from the response even though the row is in
    the database — the same bug the docstring above calls out for
    ``cached_action_links``. ``del`` (recompute fresh from the DB) is correct
    for every pose kind, not just ENTRY: a STANDARD pose has no window either
    way, so the recompute is a cheap empty-list query. (#3816 Task 5 — this
    used to be an unconditional ``interaction.cached_reaction_windows = None``
    outside the branching, which crashed ``PrunedCachedProperty.__get__``'s
    ``all(row.pk for row in rows)`` the first time this code path ran after
    the property conversion, since ``None`` is not iterable.)
    """
    if replayed:
        del interaction.cached_receivers
        del interaction.cached_favorites
        del interaction.cached_reactions
        del interaction.cached_action_links
        del interaction.cached_endorsements
        del interaction.cached_resonance_reaches
        del interaction.cached_act_marks
        del interaction.cached_tagged_checks
        del interaction.cached_reaction_windows
        del interaction.cached_dramatic_moment_tags
        del interaction.cached_prompt_narrations
        del interaction.cached_combat_check_outcomes
        del interaction.cached_action_check_outcomes
    else:
        interaction.cached_receivers = []
        interaction.cached_favorites = []
        interaction.cached_reactions = []
        # cached_action_links already populated by `_on_created` -- see above.
        interaction.cached_endorsements = []
        # A reach recorded with this pose has already set its own cache (``record_pending_reach``);
        # a pose that reached for nothing has none.
        interaction.__dict__.setdefault("cached_resonance_reaches", [])
        # A mark is paid after the pose is down (``record_pending_mark``, which clears this
        # again), so a fresh pose reads its marks from the database when it is next asked.
        del interaction.cached_act_marks
        del interaction.cached_reaction_windows
        # Neither dramatic-moment tags nor prompt narrations are ever created by
        # `_on_created` above -- both require a technique-entrance cast / GM tag
        # endpoint or a GM narrate dispatch, an entirely separate pipeline from
        # plain pose submission -- so a brand-new interaction genuinely has none yet.
        interaction.cached_dramatic_moment_tags = []
        interaction.cached_prompt_narrations = []
        # A pose records no roll against itself.
        interaction.cached_combat_check_outcomes = []
        interaction.cached_action_check_outcomes = []
    # The replay-matching `comparison_fields["target"]` check guarantees the
    # freshly-resolved `target_personas` here is identical to the stored row's
    # real set on a replay too, so this assignment is safe in both branches.
    interaction.cached_target_personas = target_personas or []


class InteractionCursorPagination(CursorPagination):
    page_size = 50
    ordering = "-timestamp"
    cursor_query_param = "cursor"
    cursor_query_description = "The pagination cursor value."


def _refresh_impulses_after_pose(persona: Persona, character: Any, scene: Scene | None) -> None:
    """A pose in a scene is when what the character carries pulls at them (#5177)."""
    from world.magic.services.impulses import (  # noqa: PLC0415
        safe_refresh_impulses,
        safe_refresh_impulses_for_character,
    )

    if scene is None:
        safe_refresh_impulses_for_character(character)
    else:
        safe_refresh_impulses(persona.character_sheet, scene)


def _pose_deed_fields(  # noqa: PLR0913
    persona: Persona,
    character: Any,
    *,
    replayed: bool,
    reflection: PendingReflection | None,
    sineating: PendingSineating | None,
    reach: PendingReach | None = None,
    mark: PendingMark | None = None,
    mood: PendingMood | None = None,
    writing: Interaction | None,
) -> dict[str, object]:
    """The reflection, Sineating and mark lines a new pose answers with (#5124, #5177, #5327),
    and the reach it records (#5308).

    Each is carried out once the pose is down, on first acceptance only. A reflection or mark
    that cannot be recorded does not undo the pose: the writer is told why. A mark in an
    ephemeral scene (no ``writing``) pays nothing and says so.
    """
    if replayed:
        return {}
    if reach is not None and writing is not None:
        # Only the pose's author gets here, with the pose they have just posted.
        record_pending_reach(writing, reach)
    fields: dict[str, object] = {}
    if mark is not None:
        fields = _recorded_mark_fields(persona, mark, writing)
    if reflection is not None:
        reflection_line = None
        reflection_recorded = True
        try:
            reflection_line = recorded_line(
                record_pending_reflection(persona.character_sheet, reflection, writing=writing)
            )
        except ReflectionError as exc:
            # The pose cannot be un-posted, so it stands and the writer is told why the
            # reflection was not recorded.
            reflection_recorded = False
            reflection_line = (
                f"Your pose was posted, but your reflection was not recorded: {exc.user_message}"
            )
        if reflection_line:
            fields = {
                **fields,
                "reflection_line": reflection_line,
                "reflection_recorded": reflection_recorded,
            }
    if sineating is not None:
        sineating_line, sineating_recorded = run_pose_sineating(character, sineating)
        fields = {
            **fields,
            "sineating_line": sineating_line,
            "sineating_recorded": sineating_recorded,
        }
    if mood is not None:
        fields = {**fields, **_declared_mood_fields(persona, mood)}
    return fields


def _declared_mood_fields(persona: Persona, mood: PendingMood) -> dict[str, object]:
    """Declare the mood a new pose carried (#5614). Only the writer's own response says
    anything, and only when it could not land: the pose stands and the shared refusal line says
    so. Nothing about the mood is stored on the pose or sent to the room."""
    try:
        record_pending_mood(persona.character_sheet, mood)
    except InputRefused as refusal:
        return {"mood_line": refusal.user_message, "mood_recorded": False}
    return {}


def _recorded_mark_fields(
    persona: Persona, mark: PendingMark, writing: Interaction | None
) -> dict[str, object]:
    """Record the mark a new pose carried (#5327): the line its writer reads and whether it paid.

    A mark that cannot pay leaves the pose standing and says why; the act stays pointable.
    """
    try:
        result = record_pending_mark(persona.character_sheet, mark, interaction=writing)
    except MarkError as exc:
        return {"mark_line": exc.user_message, "mark_recorded": False}
    return {"mark_line": result.line, "mark_recorded": result.paid}


def _record_submitted_pose(  # noqa: PLR0913
    *,
    persona: Persona,
    character: Any,
    client_request_id: UUID,
    content: str,
    pose_kind: str,
    scene: Scene | None,
    target_personas: list[Persona] | None,
    reply_target: ReplyTarget | None,
    on_created: Callable[[Interaction], None] | None,
    serializer_context: dict[str, object],
    reflection: PendingReflection | None = None,
    sineating: PendingSineating | None = None,
    reach: PendingReach | None = None,
    mark: PendingMark | None = None,
    mood: PendingMood | None = None,
) -> Response:
    """Record, broadcast, and serialize a submitted pose.

    ``reflection`` (#5124) is recorded against the new row on first acceptance only. It is
    never broadcast: the room gets the pose text and the writer's response carries the line.
    ``sineating`` (#5177) is carried out once the pose is down, on first acceptance only; the
    response carries ``sineating_line`` and ``sineating_recorded``. ``reach`` (#5308) is the
    resonance the pose reaches for, written against the new row on first acceptance only.
    ``mark`` (#5327) is the act and resonance the pose marks, paid on first acceptance only; the
    response carries ``mark_line`` and ``mark_recorded``. ``mood`` (#5614) is declared once the
    pose is down, on first acceptance only; it is never stored on the row or broadcast, and the
    response says something only when the declaration could not land (``mood_line``,
    ``mood_recorded``).
    """
    target_pks = frozenset(p.pk for p in target_personas) if target_personas else frozenset()
    try:
        result = idempotent_record_interaction(
            persona=persona,
            client_request_id=client_request_id,
            # `pose_kind` is deliberately not compared (#3867): the server owns ENTRY
            # (a first line is one whatever the client sent), so a retry of a
            # standard-marked first pose must replay against its ENTRY row, not conflict.
            comparison_fields={
                "content": content,
                "scene_id": scene.pk if scene is not None else None,
                "target": lambda stored: frozenset(p.pk for p in stored.target_personas.all())
                == target_pks,
            },
            character=character,
            content=content,
            mode=InteractionMode.POSE,
            scene=scene,
            pose_kind=pose_kind,
            target_personas=target_personas,
            reply_to=reply_target,
            on_created=on_created,
        )
    except InteractionThreadError as exc:
        return _refusal_response(
            code=exc.code, field="reply_to", detail=exc.detail, hint=exc.venue_hint
        )
    except UnreachableError as exc:
        return _refusal_response(
            code=exc.code, field="target_names", detail=exc.detail, hint=exc.venue_hint
        )
    if result.conflict:
        return Response(
            {"detail": "This request id was already used for different content."},
            status=status.HTTP_409_CONFLICT,
        )
    if not result.replayed:
        caller_state = SceneDataManager().initialize_state_for_object(character)
        # Tagged as the pose's echo (#4418 bug E): telnet prints it, and the web
        # client drops it because the Interaction pushed above is the render.
        # Untagged, every web viewer in the room got the pose twice.
        broadcast_pose(character, caller_state, content)
    response_status = status.HTTP_200_OK if result.replayed else status.HTTP_201_CREATED
    interaction = result.interaction
    extra = _pose_deed_fields(
        persona,
        character,
        replayed=result.replayed,
        reflection=reflection,
        sineating=sineating,
        reach=reach,
        mark=mark,
        mood=mood,
        writing=interaction,
    )
    if not result.replayed:
        # Last, so a failure here can never skip the reflection or the Sineating above it.
        _refresh_impulses_after_pose(persona, character, scene)
    if interaction is None:
        return Response(
            {"ephemeral": True, "replayed": result.replayed, **extra}, status=response_status
        )
    _seed_fresh_pose_caches(interaction, target_personas=target_personas, replayed=result.replayed)
    output = InteractionListSerializer(interaction, context=serializer_context)
    return Response({**output.data, "replayed": result.replayed, **extra}, status=response_status)


def _checked_pose_deeds(
    persona: Persona, data: Mapping[str, Any], *, landed: bool
) -> tuple[
    PendingReflection | None,
    PendingSineating | None,
    PendingReach | None,
    PendingMark | None,
    Response | None,
]:
    """Check a pose's reflection, Sineating, reach and mark before anything posts (#5124, #5177,
    #5308, #5327).

    A refused one costs the writer nothing: the refusal is returned as the response. A retry
    of a pose that already landed is the replay it is, and its deeds were carried out the
    first time, so nothing is checked again.
    """
    if landed:
        return None, None, None, None, None
    try:
        reflection = pending_reflection_from(persona.character_sheet, data)
    except ReflectionError as exc:
        return None, None, None, None, _bad_request(exc.user_message)
    try:
        sineating = pending_sineating_from(persona.character_sheet, data)
    except SoulTetherError as exc:
        return None, None, None, None, _bad_request(exc.user_message)
    if sineating is not None and reflection is not None:
        return None, None, None, None, _bad_request(BOTH_REFLECTION_AND_SINEATING)
    try:
        reach = pending_reach_from(data)
        mark = pending_mark_from(persona.character_sheet, data)
    except (ReachError, MarkError) as exc:
        return None, None, None, None, _bad_request(exc.user_message)
    return reflection, sineating, reach, mark, None


def _checked_pose_mood(
    persona: Persona, data: Mapping[str, Any], *, landed: bool
) -> tuple[PendingMood | None, Response | None]:
    """Check a pose's declared mood before anything posts (#5614). A refused one costs the
    writer nothing; a retry of a pose that already landed asks for no check."""
    if landed:
        return None, None
    try:
        return pending_mood_from(persona.character_sheet, data), None
    except InputRefused as refusal:
        return None, _bad_request(refusal.user_message)


def _pose_scene_or_refusal(
    persona: Persona, data: Mapping[str, Any], account: AccountDB
) -> tuple[Scene | None, Response | None]:
    """The scene the browser says a pose belongs to, once it may go there (#2156, #5695).

    A scene that does not exist gets the same refusal as one the character may not pose in. A
    retry of a pose that already landed is not checked again: the scene may have ended since,
    and the retry records nothing. Only somebody who took part in the scene hears that it has
    ended or has not started (#5034).
    """
    if not data.get("scene_id"):
        return None, None
    scene = Scene.objects.filter(pk=data["scene_id"]).first()
    if scene is not None and (
        pose_already_submitted(persona, data["client_request_id"])
        or scene_takes_pose_from(scene, sheet=persona.character_sheet, account=account)
    ):
        return scene, None
    if (
        scene is not None
        and not scene.is_active
        and any(part.account_id == account.pk for part in scene.participations_cached)
    ):
        return None, _bad_request(
            "That scene has ended." if scene.is_finished else "That scene has not started."
        )
    return None, _bad_request(
        "A pose can only go to the scene running in the room your character is in "
        "or to a battle your character has joined."
    )


def _bad_request(detail: str) -> Response:
    return Response({"detail": detail}, status=status.HTTP_400_BAD_REQUEST)


def _spent_voice_refusal(persona: Persona, *, landed: bool) -> Response | None:
    """The refusal the ``pose`` action gives a character who may not pose now (#5778).

    A scene pose does not go through the action, so it asks the action's own check: a dead
    character poses only while one of the ghost windows is open. A retry of a pose that already
    landed is the replay it is.
    """
    from actions.definitions.communication import PoseAction  # noqa: PLC0415

    if landed:
        return None
    availability = PoseAction().check_availability(persona.character_sheet.character)
    return None if availability.available else _bad_request("; ".join(availability.reasons))


def _pose_tag_or_refusal(
    persona: Persona, data: Mapping[str, Any], *, landed: bool
) -> tuple[CheckContext | None, Response | None]:
    """The goal and the like or struggle a pose with no roll says it is about (#5381 call 95).

    Checked before anything posts, like the pose's other riders: an entry that is not the
    writer's own, or is not active, is the refusal returned. A retry of a pose that already
    landed carried its tag the first time, so nothing is checked again.
    """
    if landed:
        return None, None
    from world.quirks.check_context import check_context_from_ids  # noqa: PLC0415
    from world.quirks.types import QuirkError  # noqa: PLC0415

    try:
        context = check_context_from_ids(
            persona.character_sheet,
            goal_id=data.get("tag_goal_id"),
            quirk_id=data.get("tag_quirk_id"),
        )
    except QuirkError as exc:
        return None, _bad_request(exc.user_message)
    return context, None


def _tag_posted_pose(persona: Persona, context: CheckContext | None, pose: Interaction) -> None:
    """Record a posted pose's tag (#5381): one ``TaggedCheck`` with no roll, on first
    acceptance only. Nothing is written for a pose with no tag, or in an ephemeral scene."""
    if context is None:
        return
    from world.quirks.check_context import tag_interaction  # noqa: PLC0415

    tag_interaction(persona.character_sheet, context, pose)


class InteractionViewSet(
    ActingPersonaMixin,
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.DestroyModelMixin,
    viewsets.GenericViewSet,
):
    """ViewSet for browsing interactions with destroy and mark_private actions."""

    filter_backends = [DjangoFilterBackend]
    filterset_class = InteractionFilter
    pagination_class = InteractionCursorPagination
    permission_classes = [IsAuthenticated]

    def get_serializer_context(self) -> dict[str, Any]:
        context = super().get_serializer_context()
        entries = get_account_roster_entries(self.request)
        # A favorite is one character's: the tab's own (#5593).
        acting = self.acting_persona
        context["roster_entry_ids"] = (
            set() if acting is None else {acting.character_sheet.roster_entry.pk}
        )
        # The viewer's own character sheets — who their PersonaDiscovery rows belong to,
        # for per-viewer persona-name resolution (#1109).
        context["viewer_sheet_ids"] = {e.character_sheet_id for e in entries} if entries else set()
        # The reveal rule's viewer is ONE character (#4413): the one the request acts as.
        # Masks the account's other characters discovered or see through stay masks here.
        persona = self.acting_persona
        context["viewer_sheet"] = persona.character_sheet if persona is not None else None
        # #1279 — staff are universal discoverers: they see real identities behind masks
        # everywhere, not just in the report detail serializer.
        context["is_staff"] = self.request.user.is_staff
        # Per-viewer my_reaction on reaction windows (#904) — context, never
        # Prefetch(to_attr) on the shared instances.
        context["persona_ids"] = set(get_account_personas(self.request))
        # Viewer's character sheet PKs — used for my_pose_endorsement and
        # entry_endorsed_by_me (#1138).
        context["character_sheet_ids"] = (
            {e.character_sheet_id for e in entries} if entries else set()
        )
        # Scene-entry endorsements indexed by endorsee_sheet_id — loaded once
        # per list request, keyed by the scene query param (#1138).
        scene_id = self.request.query_params.get("scene")  # noqa: USE_FILTERSET
        entry_map: dict[int, list] = {}
        if scene_id:
            entry_map = scene_entry_endorsements_for(int(scene_id))
        context["scene_entry_endorsements"] = entry_map
        return context

    def retrieve(self, request: Request, *args: object, **kwargs: object) -> Response:
        # One row. The refetch a live frame triggers names no ``?scene=`` (#4508), so the
        # row's own scene says whose entrance endorsers to load. A comment, not a
        # docstring: a docstring becomes the OpenAPI description and drifts api.d.ts.
        instance = self.get_object()
        context = self.get_serializer_context()
        if instance.scene_id is not None and not request.query_params.get("scene"):  # noqa: USE_FILTERSET
            context["scene_entry_endorsements"] = scene_entry_endorsements_for(instance.scene_id)
        return Response(self.get_serializer_class()(instance, context=context).data)

    def get_queryset(self) -> QuerySet[Interaction]:
        # Deferred: world.combat imports world.scenes at module scope elsewhere;
        # importing CombatRoundAction lazily keeps this view free of an import cycle.
        from world.combat.models import CombatRoundAction  # noqa: PLC0415
        from world.gm.models import GMPromptNarration  # noqa: PLC0415
        from world.magic.models.dramatic_moment import DramaticMomentTag  # noqa: PLC0415
        from world.quirks.models import TaggedCheck  # noqa: PLC0415

        base_qs = Interaction.objects.select_related(
            "persona__character_sheet",
            "persona__character_sheet__roster_entry",
            # #4889: ``persona_face_url`` asks which alternate self a presented face wears.
            "persona__character_sheet__active_alternate_self__alternate_self",
            "persona__character_sheet__form_state__active_fake_overlay",
            "persona",
            "scene",
            "place",
            "language",  # #2993: read-time comprehension needs is_universal/trait_id inline
            "attributed_companion",  # #3294: N+1-safe companion-attribution rendering
            # #3787: the thread IS the reply parent edge (it is anchored on the row it
            # answers), so joining it here serves get_reply_to for the whole page with
            # no extra query and no per-row handler.
            "thread",
        ).prefetch_related(
            Prefetch(
                "persona__character_sheet__resonances",
                queryset=CharacterResonance.objects.select_related("resonance"),
                to_attr="cached_resonances",
            ),
            Prefetch(
                "endorsements",
                queryset=PoseEndorsement.objects.select_related(
                    "endorser_sheet",
                    "endorser_sheet__active_alternate_self__alternate_self",  # #4889
                    "endorser_sheet__form_state__active_fake_overlay",
                    # #5290: the face the endorser wore; persona_face_url reads its sheet's
                    # presented face and worn alternate self.
                    "endorser_persona__character_sheet__active_alternate_self__alternate_self",
                    "endorser_persona__character_sheet__form_state__active_fake_overlay",
                    "resonance",
                ).prefetch_related(
                    Prefetch(
                        "endorser_sheet__personas",
                        queryset=Persona.objects.filter(persona_type=PersonaType.PRIMARY),
                        to_attr="cached_primary_persona",
                    )
                ),
                to_attr="cached_endorsements",
            ),
            Prefetch(
                "resonance_reaches",
                queryset=PoseResonanceReach.objects.select_related("resonance"),
                to_attr="cached_resonance_reaches",
            ),
            Prefetch(
                "marked_acts",
                queryset=RecordedAct.objects.select_related(
                    "marked_grant__resonance", "marked_grant__nullified_by", "target_persona"
                ),
                to_attr="cached_act_marks",
            ),
            # #5381: the tagged checks recorded on each row, with the entries they name, so
            # the per-viewer check context costs no query per row.
            Prefetch(
                "tagged_checks",
                queryset=TaggedCheck.objects.select_related("goal", "quirk").order_by("pk"),
                to_attr="cached_tagged_checks",
            ),
            Prefetch(
                "interaction_targets",
                queryset=InteractionTargetPersona.objects.select_related("persona"),
                to_attr="cached_interaction_targets",
            ),
            Prefetch(
                "favorites",
                queryset=InteractionFavorite.objects.all(),
                to_attr="cached_favorites",
            ),
            Prefetch(
                "receivers",
                queryset=InteractionReceiver.objects.select_related("persona"),
                to_attr="cached_receivers",
            ),
            Prefetch(
                "reactions",
                queryset=InteractionReaction.objects.all(),
                to_attr="cached_reactions",
            ),
            Prefetch(
                "action_links",
                queryset=InteractionAction.objects.select_related("action_interaction"),
                to_attr="cached_action_links",
            ),
            # has_critical_effect (#996): attach each linked ACTION's
            # CombatRoundAction(s) + focused opponent to the action_interaction
            # instances as `cached_round_actions`. A separate top-level path
            # prefetch (not nested inside the to_attr queryset above, where a
            # two-hop prefetch through the select_related forward FK fails to
            # attach). SharedMemoryModel shares instances by pk, so this lands on
            # the very same action_interaction objects cached_action_links exposes.
            Prefetch(
                "action_links__action_interaction__combat_round_actions",
                queryset=CombatRoundAction.objects.select_related("focused_opponent_target"),
                to_attr="cached_round_actions",
            ),
            Prefetch(
                "reaction_windows",
                queryset=ReactionWindow.objects.prefetch_related(
                    Prefetch(
                        "reactions",
                        queryset=WindowReaction.objects.select_related("reactor_persona"),
                        to_attr="cached_reaction_rows",
                    )
                ),
                to_attr="cached_reaction_windows",
            ),
            # Recorded rolls linked to each row by either relation (combat outcome or scene
            # action), with what the check line reads, so the field costs no query per row.
            Prefetch(
                "consequence_outcomes",
                queryset=ConsequenceOutcome.objects.select_related(
                    "check_type", "outcome", "selected_consequence"
                ).order_by("pk"),
                to_attr="cached_combat_check_outcomes",
            ),
            Prefetch(
                "action_consequence_outcomes",
                queryset=ConsequenceOutcome.objects.select_related(
                    "check_type", "outcome", "selected_consequence"
                ).order_by("pk"),
                to_attr="cached_action_check_outcomes",
            ),
            Prefetch(
                "dramatic_moment_tags",
                queryset=DramaticMomentTag.objects.select_related("moment_type"),
                to_attr="cached_dramatic_moment_tags",
            ),
            Prefetch(
                "prompt_narrations",
                # #4101: the per-pose dramatic-moment-suggestion embed is retired in
                # favor of the GMPromptViewSet queue -- this feeds the feed's
                # "part of X's Crossing" narration tag instead (see get_narrates).
                # R9-3 (#4101 fix round 3): the subject's face is FROZEN at event
                # time on GMPrompt.subject_persona itself now (never re-derived from
                # the character's current active/primary face), so this just
                # select_relateds it -- the serializer's own display-map lookup
                # (_persona_display_map) handles per-viewer masking from there,
                # with no further query.
                queryset=GMPromptNarration.objects.select_related("prompt__subject_persona"),
                to_attr="cached_prompt_narrations",
            ),
        )

        # Read-visibility lives on the Interaction queryset so the scene highlight reel
        # (#1241) and a reply's parent chip share the exact same gate -- no parallel privacy
        # implementation. ``readable_by`` also drops the faces the viewer's blocks hide
        # (#1278, staff bypass); muted personas (#2087) are NOT excluded -- their
        # interactions stay in the feed with content blanked by the serializer ("actions
        # still show without text").
        user = self.request.user
        persona_ids = get_account_personas(self.request) if user.is_authenticated else []
        since = self.request.query_params.get("since") or self.request.query_params.get("from")  # noqa: USE_FILTERSET
        return base_qs.readable_by(user, persona_ids=persona_ids, since=since)

    # Behaviorally equivalent to the inherited `mixins.ListModelMixin.list()` --
    # same filtering, pagination, and permission behavior (materializes the
    # queryset into a concrete list on the unpaginated path instead of passing
    # it through unevaluated, but the serialized output is identical either
    # way). Originally added (#3816 Task 12) to host a nested-relation batch
    # fetch; that fetch was removed once investigation found no consumer of the
    # relation it warmed (see that commit's message). Left as an explicit
    # override rather than reverted, since it is behavior-neutral and this
    # class had no `list()` of its own before. A docstring here would win over
    # the class docstring as this operation's public API description
    # (drf-spectacular resolves `action_doc or view_doc`) and leak this
    # internal changelog into the published OpenAPI schema -- keep this
    # explanation as a comment, never a docstring, on this method.
    def list(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        queryset = self.filter_queryset(self.get_queryset())
        page = self.paginate_queryset(queryset)
        interactions = page if page is not None else list(queryset)
        serializer = self.get_serializer(interactions, many=True)
        if page is not None:
            return self.get_paginated_response(serializer.data)
        return Response(serializer.data)

    def get_serializer_class(
        self,
    ) -> type[BaseSerializer[Interaction]]:
        if self.action == "retrieve":
            return InteractionDetailSerializer
        return InteractionListSerializer

    def get_permissions(self) -> Sequence[BasePermission]:
        # Sequence, not list: this class also defines a `list()` action method
        # (above), and a bare `list[...]` annotation elsewhere in the same class
        # body resolves against that method rather than the builtin.
        if self.action == "list":
            # Public shop-window read (#3305): landing-page scene excerpt.
            # Scoping lives in InteractionQuerySet.visible_to's anonymous
            # branch (public-room-heard only, 90-day bound).
            return [AllowAny()]
        if self.action == "destroy":
            return [IsAuthenticated(), IsInteractionWriter()]
        # No object permission on retrieve: ``get_queryset`` (``readable_by``) is the one
        # read gate, so the detail opens exactly the rows the list, search and context
        # show this viewer and never more (#3751).
        return [permission() for permission in self.permission_classes]

    @property
    def paginator(self) -> BasePagination | None:
        pager = super().paginator
        if pager is not None and not self.request.user.is_authenticated:
            pager.page_size = 5  # landing page needs ~2; no throttling exists (#3305)
        return pager

    def destroy(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        interaction = self.get_object()
        deleted = delete_interaction(interaction, cast("AccountDB", request.user))
        if not deleted:
            return Response(
                {"detail": "Cannot delete this interaction (too old or not yours)."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(detail=True, methods=[HTTPMethod.POST], url_path="mark-private")
    def mark_private(self, request: Request, pk: int | None = None) -> Response:
        interaction = self.get_object()
        if not mark_very_private(interaction, cast("AccountDB", request.user)):
            return Response(
                {"detail": "This line is not yours to make very private."},
                status=status.HTTP_403_FORBIDDEN,
            )
        serializer = self.get_serializer(interaction)
        return Response(serializer.data)

    @action(detail=False, methods=[HTTPMethod.POST], url_path="submit-pose")
    def submit_pose(self, request: Request) -> Response:
        """Create a POSE Interaction with full WS-pose-path parity (#2156).

        Accepts ``action_link_ids`` for an explicit override:
        - Absent (key missing): auto-link is run.
        - Present as a list (even empty): exact links are created; auto-link skipped.

        Mirrors ``actions.definitions.communication.PoseAction.execute``: broadcasts
        the named line via ``broadcast_pose`` (telnet visibility), records through the
        shared ``record_interaction`` seam (ephemeral-scene gate, SceneParticipation +
        covenant engagement), and flags blocked-contact attempts for any resolved
        directed-pose targets. ``target_names`` (composer-mode ``@Name`` targets) are
        resolved with the same semantics as the WS ``@Name``-prefix parser.
        """
        serializer = PoseSubmitSerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        # The submitted persona_id (ownership-validated) only SELECTS the acting
        # character; authorship is always the character's currently-worn face
        # (#981 active persona), derived server-side so a client passing the
        # primary persona can never unmask a worn ESTABLISHED alt or mask.
        selected = Persona.objects.get(pk=data["persona_id"])
        persona = active_persona_for_sheet(selected.character_sheet)
        scene, scene_refusal = _pose_scene_or_refusal(
            persona, data, cast("AccountDB", request.user)
        )
        if scene_refusal is not None:
            return scene_refusal
        character = persona.character_sheet.character
        pose_kind = data.get("pose_kind", PoseKind.STANDARD)
        content = data["content"]

        # A reflection (#5124) is checked before anything is posted, so a refused one costs
        # the writer nothing.
        # A retry of a pose that already landed is the replay it is, and its reflection was
        # recorded the first time: it is not checked again (the deed it names is now taken).
        landed = pose_already_submitted(persona, data["client_request_id"])
        reflection, sineating, reach, mark, refusal = _checked_pose_deeds(
            persona, data, landed=landed
        )
        mood, mood_refusal = _checked_pose_mood(persona, data, landed=landed)
        pose_tag, tag_refusal = _pose_tag_or_refusal(persona, data, landed=landed)
        refusal = (
            _spent_voice_refusal(persona, landed=landed) or refusal or mood_refusal or tag_refusal
        )
        if refusal is not None:
            return refusal

        target_names: list[str] = data.get("target_names") or []
        target_characters = (
            resolve_characters_by_name(target_names, character.location, viewer=character)
            if target_names and character.location is not None
            else []
        )
        target_personas = personas_for_characters(target_characters) if target_characters else None

        # #1278/#2088 — flag circumvention: a blocked player directing a pose at the
        # blocker via another identity. Mirrors PoseAction.execute's directed-pose gate.
        for target_persona in target_personas or []:
            flag_blocked_contact_attempt(
                initiator_persona=persona,
                target_persona=target_persona,
                scene=scene,
            )

        action_link_ids: list[int] | None = data.get("action_link_ids")

        # The entrance is the first line (#3867): the service marks it and opens its
        # window; a client asking for a second one is refused.
        if _duplicate_entrance(pose_kind, scene, persona):
            return Response(
                {"detail": "You have already made your entrance in this scene."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        def _on_created(created: Interaction) -> None:
            if action_link_ids is not None:
                _link_explicit_action_ids(created, action_link_ids)
            else:
                auto_link_pose_to_actions(created)
            _tag_posted_pose(persona, pose_tag, created)

        client_request_id = data["client_request_id"]
        reply_data = data.get("reply_to")
        reply_target = (
            ReplyTarget(
                interaction_id=reply_data["id"],
                timestamp=reply_data["timestamp"],
            )
            if reply_data is not None
            else None
        )
        return _record_submitted_pose(
            persona=persona,
            character=character,
            client_request_id=client_request_id,
            content=content,
            pose_kind=pose_kind,
            scene=scene,
            target_personas=target_personas,
            reply_target=reply_target,
            on_created=_on_created,
            serializer_context=self.get_serializer_context(),
            reflection=reflection,
            sineating=sineating,
            reach=reach,
            mark=mark,
            mood=mood,
        )


class InteractionFavoritePagination(PageNumberPagination):
    page_size = 50


class InteractionFavoriteViewSet(ActingPersonaMixin, viewsets.ModelViewSet):
    """ViewSet for toggling the favorites of the character the tab plays (#5593)."""

    serializer_class = InteractionFavoriteSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = InteractionFavoritePagination
    filter_backends = [DjangoFilterBackend]
    filterset_class = InteractionFavoriteFilter
    http_method_names = ["post", "delete", "get"]

    def get_queryset(self) -> QuerySet[InteractionFavorite]:
        persona = self.acting_persona
        if persona is None:
            return InteractionFavorite.objects.none()
        return InteractionFavorite.objects.filter(
            roster_entry__character_sheet=persona.character_sheet
        ).order_by("-timestamp")

    def create(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        """Toggle a favorite on or off for the authenticated user."""
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        interaction = serializer.validated_data["interaction"]
        persona = self.acting_persona
        if persona is None:
            return Response(
                {"detail": "Select a character first."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        created, favorite = toggle_interaction_favorite(
            interaction=interaction,
            roster_entry=persona.character_sheet.roster_entry,
        )
        if not created:
            return Response(
                {"detail": "Favorite removed."},
                status=status.HTTP_200_OK,
            )
        return Response(
            InteractionFavoriteSerializer(favorite).data,
            status=status.HTTP_201_CREATED,
        )


class InteractionReactionViewSet(ActingPersonaMixin, viewsets.ModelViewSet):
    """Toggle emoji reactions on interactions.

    A cataloged emoji with nonzero valence additionally fires an ambient
    relationship bump at the pose's author (#1699). The chip toggle is the
    primary behavior — a failed/deduped bump never blocks the reaction, and
    un-reacting never reverts a bump (the per-interaction unique constraint
    prevents re-farming).
    """

    serializer_class = InteractionReactionSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = InteractionFavoritePagination
    filter_backends = [DjangoFilterBackend]
    filterset_class = InteractionReactionFilter
    http_method_names = ["post", "delete"]

    def get_queryset(self) -> QuerySet[InteractionReaction]:
        return InteractionReaction.objects.filter(account=self.request.user).order_by("-pk")

    def create(self, request: Request, *args: Any, **kwargs: Any) -> Response:
        """Toggle: delete if exists, create if not."""
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        interaction = serializer.validated_data["interaction"]
        emoji = serializer.validated_data["emoji"]
        created, reaction = toggle_interaction_reaction(
            interaction=interaction,
            account=request.user,  # type: ignore[invalid-argument-type]
            emoji=emoji,
        )
        if not created:
            return Response(status=status.HTTP_204_NO_CONTENT)
        bump_applied, bump_message = self._maybe_apply_bump(interaction, emoji)
        return Response(
            {
                **InteractionReactionSerializer(reaction).data,
                "bump_applied": bump_applied,
                "bump_message": bump_message,
            },
            status=status.HTTP_201_CREATED,
        )

    def _maybe_apply_bump(self, interaction: Any, emoji: str) -> tuple[bool, str | None]:
        """Fire the relationship bump for a valenced catalog emoji; never raise."""
        from actions.definitions.relationships import RelationshipBumpAction  # noqa: PLC0415

        catalog_entry = ReactionEmoji.objects.filter(emoji=emoji, is_active=True).first()
        if catalog_entry is None or catalog_entry.valence == 0:
            return False, None
        acting = self.acting_persona
        if acting is None:
            return False, None
        actor = acting.character_sheet.character
        author_persona = interaction.persona
        if author_persona is None or author_persona.character_sheet is None:
            return False, None
        result = RelationshipBumpAction().run(
            actor=actor,
            target_persona=author_persona,
            valence=catalog_entry.valence,
            interaction=interaction,
            source_emoji=catalog_entry,
        )
        return result.success, (result.message if result.success else None)


class ReactionEmojiViewSet(viewsets.ReadOnlyModelViewSet):
    """The active reaction-emoji catalog the scene footer renders (#1699)."""

    serializer_class = ReactionEmojiSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = InteractionFavoritePagination
    filter_backends = [DjangoFilterBackend]
    filterset_fields = ["valence"]
    http_method_names = ["get"]

    def get_queryset(self) -> QuerySet[ReactionEmoji]:
        return ReactionEmoji.objects.filter(is_active=True)
