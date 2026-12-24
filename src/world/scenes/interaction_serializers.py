import re as _re
from typing import TYPE_CHECKING, Any, cast

from django.core.exceptions import ValidationError as DjangoValidationError
from django.utils import timezone
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from world.checks.serializers import CheckLineSerializer, roller_personas
from world.conditions.thumbnail_services import persona_face_url
from world.magic.serializers_reflection import (
    MoodFieldsMixin,
    ReachFieldsMixin,
    ReflectionFieldsMixin,
    SineatingFieldsMixin,
)
from world.magic.services.pose_marks import (
    PoseViewer,
    act_marks_payload,
    pending_picks_payload,
)
from world.quirks.constants import EntryKind
from world.scenes.constants import (
    FOLLOWED_BY_EAR_MODES,
    InteractionMode,
    PoseKind,
    ScenePrivacyMode,
)
from world.scenes.interaction_permissions import get_account_personas
from world.scenes.interaction_services import pose_already_submitted, scene_takes_pose_from
from world.scenes.line_rendering import render_line
from world.scenes.models import (
    Interaction,
    InteractionAction,
    InteractionFavorite,
    InteractionReaction,
    Persona,
    ReactionEmoji,
    Scene,
)
from world.scenes.persona_display import identity_revealed_to_viewer
from world.scenes.place_models import InteractionReceiver
from world.scenes.services import active_persona_for_sheet
from world.scenes.thread_services import thread_anchor_ids, thread_roots
from world.scenes.types import (
    ActMarkPayload,
    NarratedEventPayload,
    PendingActionPayload,
    PendingPickPayload,
    PersonaPayload,
    ReactionAggregation,
)

if TYPE_CHECKING:
    from collections.abc import Iterable

    from evennia_extensions.models import PlayerData
    from world.scenes.action_models import SceneActionRequest
    from world.species.language_constants import Fluency
    from world.species.models import Language

_MAX_POSE_LENGTH = 10_000


_DANGEROUS_LINK_RE = _re.compile(
    r"\[[^\]]*\]\((?!https?://)",
    _re.IGNORECASE,
)


TEMPORARY_AVAILABILITY = "temporary"
RETAINED_AVAILABILITY = "retained"


def conversation_for(scene_id: int | None) -> dict[str, str]:
    """The non-authorizing grouping identity of a row in ``scene_id`` (or in no scene).

    Shared by ``InteractionListSerializer`` and the live push (#4508), which has no row
    to hand the serializer for an ephemeral frame.
    """
    return {"kind": "room", "key": "room" if scene_id is None else f"scene:{scene_id}"}


def availability_for(scene: Scene | None) -> str:
    """``temporary`` for an ephemeral scene, ``retained`` otherwise (see ``conversation_for``)."""
    if scene is not None and scene.privacy_mode == ScenePrivacyMode.EPHEMERAL:
        return TEMPORARY_AVAILABILITY
    return RETAINED_AVAILABILITY


def _endorser_badges(endorsements: "Iterable[Any]") -> list[dict]:
    """One badge per endorsement, showing the face its endorser wore when endorsing (#5290).

    ``endorser_persona`` is that face, kept when the endorsement was made, so a mask stays a
    mask on a badge after the wearer takes it off. A row made before it was recorded has none
    and keeps the endorser's PRIMARY persona (``CharacterSheet.cached_primary_persona``);
    an endorser with no face at all is skipped.
    """
    badges = []
    for endorsement in endorsements:
        persona = endorsement.endorser_persona or next(
            iter(endorsement.endorser_sheet.cached_primary_persona), None
        )
        if persona is None:
            continue
        badges.append(
            {
                "persona_id": persona.pk,
                "persona_name": persona.name,
                "thumbnail_url": persona_face_url(persona),
                "resonance_id": endorsement.resonance_id,
            }
        )
    return badges


_UNKNOWN_REPLY_TARGET_FIELDS = "Unknown reply target fields."
_REPLY_TARGET_TIMEZONE_ERROR = "Reply target timestamp must include a timezone."
_RFC3339_OFFSET_RE = _re.compile(r"(?:Z|[+-]\d{2}:?\d{2})$")


class InlineActionInteractionSerializer(serializers.ModelSerializer):
    """Minimal serializer for an ACTION-mode Interaction embedded in an action-link chip."""

    class Meta:
        model = Interaction
        fields = ["id", "content", "mode", "timestamp"]


class InteractionActionLinkSerializer(serializers.ModelSerializer):
    """Serializes the InteractionAction bridge for the action_links field on a POSE."""

    action_interaction = InlineActionInteractionSerializer(read_only=True)
    has_critical_effect = serializers.SerializerMethodField()

    class Meta:
        model = InteractionAction
        fields = ["id", "ordering", "action_interaction", "has_critical_effect"]

    def get_has_critical_effect(self, obj: InteractionAction) -> bool:
        """Cheap critical signal for first-paint auto-expand (#996).

        ``True`` when this action's linked ``CombatRoundAction`` targeted an
        opponent that is now ``DEFEATED`` — the dominant load-bearing outcome the
        detail panel highlights. Reads ONLY prefetched data (the linked action's
        ``cached_round_actions`` + ``focused_opponent_target``); no condition or
        vitals queries, so it stays N+1-safe. The prefetch is set up in
        ``interaction_views`` as
        ``action_links__action_interaction__combat_round_actions`` with
        ``to_attr="cached_round_actions"`` and ``focused_opponent_target``
        select_related, so reading ``cached_round_actions`` never queries.
        """
        from world.combat.constants import OpponentStatus  # noqa: PLC0415

        action_interaction = obj.action_interaction
        if action_interaction is None:
            return False
        # cached_round_actions is now a PrunedCachedProperty on Interaction (#3816
        # Task 7) — it always exists and self-heals via related_cache_fields, so a
        # bare read replaces the old getattr-with-default guard.
        round_actions = action_interaction.cached_round_actions
        for round_action in round_actions:
            opponent = round_action.focused_opponent_target
            if opponent is not None and opponent.status == OpponentStatus.DEFEATED:
                return True
        return False


class InteractionReceiverSerializer(serializers.ModelSerializer):
    persona_name = serializers.CharField(source="persona.name", read_only=True)
    persona_id = serializers.IntegerField(source="persona.id", read_only=True)

    class Meta:
        model = InteractionReceiver
        fields = ["id", "persona_name", "persona_id"]


#: The shape of ``InteractionListSerializer.check_context`` (#5381), written out here so the
#: scenes serializers hold no import of the quirks package (FK direction: quirks depends on
#: scenes). It mirrors ``world.quirks.types.CheckContextPayload``.
CHECK_CONTEXT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "nullable": True,
    "properties": {
        "tagged_check_id": {"type": "integer", "nullable": True},
        "tags": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "entry_kind": {"type": "string", "enum": EntryKind.values},
                    "id": {"type": "integer"},
                    "name": {"type": "string"},
                },
                "required": ["entry_kind", "id", "name"],
            },
        },
        "reverie_spent": {"type": "boolean"},
    },
    "required": ["tagged_check_id", "tags", "reverie_spent"],
}


class InteractionListSerializer(serializers.ModelSerializer):
    persona = serializers.SerializerMethodField()
    is_favorited = serializers.SerializerMethodField()
    reactions = serializers.SerializerMethodField()
    reaction_windows = serializers.SerializerMethodField()
    receiver_persona_ids = serializers.SerializerMethodField()
    place_name = serializers.SerializerMethodField()
    target_persona_ids = serializers.SerializerMethodField()
    action_links = InteractionActionLinkSerializer(
        many=True,
        read_only=True,
        source="cached_action_links",
    )
    dramatic_moment_tags = serializers.SerializerMethodField()
    check_lines = serializers.SerializerMethodField()
    narrates = serializers.SerializerMethodField()
    endorsee_sheet_id = serializers.SerializerMethodField()
    endorsable_resonances = serializers.SerializerMethodField()
    act_marks = serializers.SerializerMethodField()
    pending_picks = serializers.SerializerMethodField()
    pending_actions = serializers.SerializerMethodField()
    check_context = serializers.SerializerMethodField()
    reached_resonance = serializers.SerializerMethodField()
    pose_endorsers = serializers.SerializerMethodField()
    my_pose_endorsement = serializers.SerializerMethodField()
    entry_endorsers = serializers.SerializerMethodField()
    entry_endorsed_by_me = serializers.SerializerMethodField()
    content = serializers.SerializerMethodField()
    is_muted = serializers.SerializerMethodField()
    language_id = serializers.IntegerField(read_only=True, allow_null=True)
    language_name = serializers.SerializerMethodField()
    attributed_companion = serializers.SerializerMethodField()
    line = serializers.SerializerMethodField()
    # Additive narrative-play contract fields. Unthreaded rows deliberately expose
    # no inferred parent; play readers keep their existing holder fallback.
    thread_id = serializers.SerializerMethodField()
    root_thread_id = serializers.SerializerMethodField()
    reply_to = serializers.SerializerMethodField()
    conversation = serializers.SerializerMethodField()
    availability = serializers.SerializerMethodField()
    is_unread = serializers.SerializerMethodField()

    class Meta:
        model = Interaction
        fields = [
            "id",
            "thread_id",
            "root_thread_id",
            "reply_to",
            "conversation",
            "availability",
            "is_unread",
            "persona",
            "scene",
            "place",
            "room",
            "content",
            "line",
            "mode",
            "visibility",
            "timestamp",
            "pose_kind",
            "is_muted",
            "language_id",
            "language_name",
            "attributed_companion",
            "endorsee_sheet_id",
            "is_favorited",
            "reactions",
            "reaction_windows",
            "receiver_persona_ids",
            "place_name",
            "target_persona_ids",
            "action_links",
            "dramatic_moment_tags",
            "check_lines",
            "narrates",
            "endorsable_resonances",
            "act_marks",
            "pending_picks",
            "pending_actions",
            "check_context",
            "reached_resonance",
            "pose_endorsers",
            "my_pose_endorsement",
            "entry_endorsers",
            "entry_endorsed_by_me",
        ]

    def get_thread_id(self, obj: Interaction) -> str | None:
        """Return only explicit topology; unthreaded rows remain standalone."""
        try:
            value = obj.thread_id
        except AttributeError:
            return None
        return None if value is None else str(value)

    def get_root_thread_id(self, obj: Interaction) -> str | None:
        """The top of the nesting tree this row's exchange belongs to (#3787).

        A row's ``thread_id`` is what it ANSWERS, so a back-and-forth is several
        nested threads by construction. This is the one key every row of a single
        exchange shares, so a reader groups the whole of it into one card without
        walking parents. Null when the row's own thread IS the root, and for a row
        that answers nothing: the reader falls back to ``thread_id`` there, exactly
        as ``InteractionThread.root`` is null on a root thread. Costs no query -
        ``get_queryset`` joins ``thread`` in for the parent chip already.
        """
        thread = obj.thread
        if thread is None:
            return None
        root_id = self._thread_roots().get(thread.pk)
        if root_id is None or root_id == thread.pk:
            return None
        return str(root_id)

    def get_reply_to(self, obj: Interaction) -> dict[str, Any] | None:
        """The interaction this one answered, when the viewer may also read it.

        Gated on the PARENT's own visibility, not on this row's membership: a reply
        stays readable to everyone who can see it, but its chip appears only for a
        viewer who could already read what it answered. Never infers a parent from
        neighboring interactions.
        """
        parent_id = self._parent_id_for(obj)
        if parent_id is None:
            return None
        timestamp = self._visible_parents().get(parent_id)
        if timestamp is None:
            return None
        return {"id": str(parent_id), "timestamp": timestamp.isoformat()}

    def _parent_id_for(self, obj: Interaction) -> int | None:
        """Which interaction ``obj`` answered, before any visibility gate (#3787).

        A thread's ANCHOR is its first member, and every later member answers it.
        The anchor itself answers whatever the thread was split off from, which is
        the anchor of ``thread.parent`` - null on a root thread, whose anchor is an
        opening pose that answers nothing.
        """
        thread = obj.thread
        if thread is None:
            return None
        anchors = self._thread_anchors()
        anchor_id = anchors.get(thread.pk)
        if anchor_id is None:
            return None
        if obj.pk != anchor_id:
            return anchor_id
        if thread.parent_id is None:
            return None
        return anchors.get(thread.parent_id)

    def _page_rows(self) -> list[Interaction]:
        """The rows this serializer is rendering, list or single instance alike."""
        if self.parent is not None:
            return list(self.parent.instance or [])
        if self.instance is not None:
            return [self.instance]
        return []

    def _thread_anchors(self) -> dict[object, int]:
        """Anchor id per thread on this page, plus each thread's parent (#3787).

        One query for the whole page, cached on the shared serializer context the
        way ``_read_interaction_ids`` below caches its own batch. The parent threads
        are resolved in the same pass because a row that IS its thread's anchor
        needs its parent thread's anchor to name what it answered.

        ``thread`` itself costs nothing to read: ``InteractionViewSet.get_queryset``
        joins it in with ``select_related``.
        """
        cache_key = "_thread_anchors_cache"
        if cache_key not in self.context:
            thread_ids: set[object] = set()
            for row in self._page_rows():
                thread = row.thread
                if thread is None:
                    continue
                thread_ids.add(thread.pk)
                if thread.parent_id is not None:
                    thread_ids.add(thread.parent_id)
            self.context[cache_key] = thread_anchor_ids(thread_ids)
        return self.context[cache_key]

    def _thread_roots(self) -> dict[object, object]:
        """Top-of-tree per thread on this page, derived and cached once (#3787).

        ``root`` is not a column; it is a walk up ``parent``. Resolved for the whole
        page in one pass per nesting level (see ``thread_services.thread_roots``),
        cached on the shared serializer context the way the batches around it are.
        """
        cache_key = "_thread_roots_cache"
        if cache_key not in self.context:
            thread_ids = {row.thread_id for row in self._page_rows() if row.thread_id}
            self.context[cache_key] = thread_roots(thread_ids)
        return self.context[cache_key]

    def _visible_parents(self) -> dict[int, Any]:
        """Reply-parent id -> timestamp, for the parents this viewer may read.

        One query per page, not per row. Fails closed: a parent the viewer cannot
        read is simply absent, so its chip is withheld while the reply itself still
        serializes. Returns the timestamp too, so the chip's ``{id, timestamp}``
        payload needs no second lookup.
        """
        cache_key = "_visible_parents_cache"
        if cache_key not in self.context:
            request = self.context.get("request")
            user = request.user if request is not None else None
            parent_ids = {
                parent_id
                for row in self._page_rows()
                if (parent_id := self._parent_id_for(row)) is not None
            }
            if parent_ids:
                # The same gate the page's own rows came through (``readable_by``, with
                # the viewer's persona ids), so a parent the list hides from this viewer,
                # a blocked face's pose above all, never leaks as a chip.
                self.context[cache_key] = dict(
                    Interaction.objects.readable_by(
                        user, persona_ids=list(self.context.get("persona_ids", ()))
                    )
                    .filter(pk__in=parent_ids)
                    .values_list("pk", "timestamp")
                )
            else:
                self.context[cache_key] = {}
        return self.context[cache_key]

    def get_conversation(self, obj: Interaction) -> dict[str, str]:
        """Expose a non-authorizing context identity for reader grouping."""
        return conversation_for(obj.scene_id)

    def get_availability(self, obj: Interaction) -> str:
        """Classify temporary scene rows without changing retention behavior."""
        try:
            return availability_for(obj.scene)
        except AttributeError:
            return RETAINED_AVAILABILITY

    def get_is_unread(self, obj: Interaction) -> bool:
        """True when no exact ``(id, timestamp)`` receipt exists (#3947)."""
        return (obj.id, obj.timestamp) not in self._read_interaction_pairs()

    def _read_interaction_pairs(self) -> set[tuple[int, Any]]:
        """Batch-resolve exact timestamp-aware receipts for this page."""
        cache_key = "_read_interaction_pairs_cache"
        if cache_key not in self.context:
            from world.scenes.read_state_services import has_read_pairs  # noqa: PLC0415

            request = self.context.get("request")
            user = request.user if request is not None else None
            if self.parent is not None:
                rows = list(self.parent.instance or [])
            elif self.instance is not None:
                rows = [self.instance]
            else:
                rows = []
            poses = [(row.id, row.timestamp) for row in rows if row is not None]
            if user and user.is_authenticated and poses:
                self.context[cache_key] = has_read_pairs(account=user, poses=poses)
            else:
                self.context[cache_key] = set()
        return self.context[cache_key]

    def get_persona(self, obj: Interaction) -> PersonaPayload:
        # Per-viewer name resolution (#1109): own faces and named-public faces render real;
        # discovered anonymous faces reveal "<mask> (<real>)"; undiscovered anonymous faces
        # render a composed sdesc. Resolved once for the whole page (see _persona_display_map).
        name, _is_discovered, _reveal_allowed = self._persona_display_map().get(
            obj.persona_id,
            (obj.persona.name, False, identity_revealed_to_viewer(obj.persona, viewer_sheet=None)),
        )
        return PersonaPayload(
            id=obj.persona_id,
            name=name,
            thumbnail_url=persona_face_url(obj.persona),
        )

    def get_endorsee_sheet_id(self, obj: Interaction) -> int | None:
        """The endorsee's character_sheet id — ONLY when the viewer may know their identity.

        A disguised persona (``Persona.is_fake_name=True``) unconditionally exposing its
        ``character_sheet_id`` let any client correlate a masked persona with the same
        character's barefaced personas (both personas share one sheet id), bypassing the
        per-viewer name-masking in ``get_persona`` entirely (#2378). Reuses the same batched
        ``reveal_allowed`` predicate from ``_persona_display_map`` (own face, staff, discovered
        via ``PersonaDiscovery``, or a barefaced persona) — never a per-row query.
        """
        _name, _is_discovered, reveal_allowed = self._persona_display_map().get(
            obj.persona_id,
            (obj.persona.name, False, identity_revealed_to_viewer(obj.persona, viewer_sheet=None)),
        )
        if not reveal_allowed:
            return None
        return obj.persona.character_sheet_id

    def _persona_display_map(self) -> dict[int, tuple[str, bool, bool]]:
        """Cache the page's persona-display resolution on the shared context (O(1) queries).

        Includes each row's narrated-event subject persona (#4101 fix round 3,
        ruling R9-3) alongside the writer personas -- a disguised/undiscovered
        subject must read exactly as the rest of the feed shows that same
        persona, through the SAME one discovery query, not a parallel
        resolution. ``narrated_event_subject_persona`` peeks the warm
        ``cached_prompt_narrations`` link (select_related on the view's
        Prefetch) and never queries.
        """
        cached = self.context.get("_persona_display_map")
        if cached is not None:
            return cached
        from world.gm.prompt_services import narrated_event_subject_persona  # noqa: PLC0415
        from world.scenes.persona_display import build_persona_display_map  # noqa: PLC0415

        if self.parent is not None:
            rows = list(self.parent.instance or [])
        elif self.instance is not None:
            rows = [self.instance]
        else:
            rows = []
        personas = [row.persona for row in rows]
        for row in rows:
            subject = narrated_event_subject_persona(row)
            if subject is not None:
                personas.append(subject)
        display_map = build_persona_display_map(
            personas,
            viewer_sheet=self.context.get("viewer_sheet"),
            is_staff=bool(self.context.get("is_staff", False)),
        )
        self.context["_persona_display_map"] = display_map
        return display_map

    def get_receiver_persona_ids(self, obj: Interaction) -> list[int]:
        return [r.persona_id for r in obj.cached_receivers]

    def get_place_name(self, obj: Interaction) -> str | None:
        return obj.place.name if obj.place_id else None

    def get_target_persona_ids(self, obj: Interaction) -> list[int]:
        return [p.pk for p in obj.cached_target_personas]

    def _muted_persona_ids(self) -> set[int]:
        """Lazily compute muted persona IDs, cached on the serializer context (#2087)."""
        cache_key = "_muted_persona_ids_cache"
        if cache_key not in self.context:
            from world.scenes.mute_services import muted_persona_ids_for_viewer  # noqa: PLC0415

            request = self.context.get("request")
            user = request.user if request is not None else None
            if user and user.is_authenticated:
                self.context[cache_key] = muted_persona_ids_for_viewer(viewer_account=user)
            else:
                self.context[cache_key] = set()
        return self.context[cache_key]

    def get_is_muted(self, obj: Interaction) -> bool:
        """True when this interaction's persona is muted by the viewer (#2087).

        Muted interactions stay in the feed with content blanked — the action
        still shows, just without the text. The frontend renders a "N hidden"
        divider for consecutive muted rows.
        """
        return obj.persona_id in self._muted_persona_ids()

    def get_content(self, obj: Interaction) -> str:
        """The interaction's content, blanked when the persona is muted (#2087).

        Muted personas' interactions stay visible (so the scene stays coherent)
        but their text is redacted. The viewer can click-to-expand to fetch the
        full content via the detail endpoint.
        """
        if obj.persona_id in self._muted_persona_ids():
            return ""
        return self._comprehended_content(obj)

    def _comprehended_content(self, obj: Interaction) -> str:
        """Per-viewer language comprehension (#2993). Ground truth for the
        writer's own sheets, staff, and a viewer who was a direct receiver of
        this interaction (whisper target / mutter receiver / escalated
        visibility) -- the speaker chose that audience, so it never garbles on
        reread, mirroring ``push_interaction``'s ``receiver_scoped`` live rule
        (#2993 I1). Everyone else reads through their best comprehension (trained
        fluency plus active-condition bonuses, #4090) across ONLY the sheets that
        participated in this interaction's SCENE
        (#2993 C1) -- ``SceneParticipation`` (world/scenes/models.py) is
        account-scoped, not persona-scoped, so it can't discriminate between
        two concurrently-active characters on the same account (the exact
        cross-character leak C1 flags); presence is instead derived from
        writer/receiver authorship within the scene itself, via
        ``_scene_participant_sheet_id_map``. An interaction with no scene
        (ephemeral broadcast, pre-#2993 row) has no participant evidence to
        check, so a non-writer/non-receiver always garbles. Deterministic
        seed - matches what the room heard live.
        """
        language = obj.language if obj.language_id else None
        tagged = language is not None and not language.is_universal
        # What is said is followed by ear (#5350); a pose or an emit is read.
        followed_by_ear = obj.mode in FOLLOWED_BY_EAR_MODES
        if not tagged and not followed_by_ear:
            return obj.content
        if bool(self.context.get("is_staff", False)):
            return obj.content
        viewer_sheet_ids: set[int] = set(self.context.get("viewer_sheet_ids", set()))
        if obj.persona.character_sheet_id in viewer_sheet_ids:
            return obj.content
        viewer_persona_ids: set[int] = set(self.context.get("persona_ids", set()))
        receiver_persona_ids = {r.persona_id for r in obj.cached_receivers}
        from world.species.language_constants import Fluency, fluency_band  # noqa: PLC0415
        from world.species.language_services import render_speech  # noqa: PLC0415

        if viewer_persona_ids & receiver_persona_ids:
            # The speaker chose her, so the language never garbles it; her hearing still
            # grades it (#5350).
            if not followed_by_ear:
                return obj.content
            return render_speech(
                obj.content,
                language=None,
                speaker_band=Fluency.FLUENT,
                listener_value=0,
                speech_band=self._speech_band_for_viewer(set()),
            )

        if obj.scene_id is None:
            participant_sheet_ids: set[int] = set()
        else:
            participant_sheet_ids = self._scene_participant_sheet_id_map().get(obj.scene_id, set())
        speech_band = (
            self._speech_band_for_viewer(participant_sheet_ids)
            if followed_by_ear
            else Fluency.FLUENT
        )
        if not tagged or language is None:
            return render_speech(
                obj.content,
                language=language,
                speaker_band=Fluency.FLUENT,
                listener_value=0,
                speech_band=speech_band,
            )
        speaker_band = fluency_band(
            self._fluency_for_sheet(obj.persona.character_sheet_id, language)
        )
        listener_value = max(
            (self._comprehension_for_sheet(sid, language) for sid in participant_sheet_ids),
            default=0,
        )
        return render_speech(
            obj.content,
            language=language,
            speaker_band=speaker_band,
            listener_value=listener_value,
            speech_band=speech_band,
        )

    def _speech_band_for_viewer(self, participant_sheet_ids: set[int]) -> "Fluency | None":
        """How well this viewer follows speech at all (#5350).

        By the character she is playing (``viewer_sheet``, the account's durable selection),
        so a hearing character of hers never gives a deaf one the words. With no such
        character, by her best sheet that took part in the scene, or all of hers when none
        did. Read once for the page, in one batch, and kept on the shared context; empty when
        nobody's hearing can be lowered, which is a full reading for every sheet.
        """
        from world.character_sheets.models import CharacterSheet  # noqa: PLC0415
        from world.species.language_constants import Fluency  # noqa: PLC0415
        from world.species.language_services import highest_band, speech_bands  # noqa: PLC0415

        viewer_sheet_ids: set[int] = set(self.context.get("viewer_sheet_ids", set()))
        playing = self.context.get("viewer_sheet")
        if "_speech_bands_cache" not in self.context:
            known = viewer_sheet_ids | ({playing.pk} if playing is not None else set())
            self.context["_speech_bands_cache"] = speech_bands(
                CharacterSheet.objects.filter(pk__in=known)
            )
        bands: dict[int, Fluency | None] = self.context["_speech_bands_cache"]
        if playing is not None:
            heard_as = {playing.pk}
        else:
            heard_as = participant_sheet_ids & viewer_sheet_ids or viewer_sheet_ids
        if not heard_as:
            return Fluency.FLUENT
        return highest_band(bands.get(sheet_id, Fluency.FLUENT) for sheet_id in heard_as)

    def _scene_participant_sheet_id_map(self) -> dict[int, set[int]]:
        """Context-cached scene_id -> set of viewer sheet_ids that PARTICIPATED
        in that scene (#2993 C1), for the language-comprehension gate.

        "Participated" means the sheet's Persona wrote or received at least one
        Interaction within that scene -- the precise per-character signal
        ``SceneParticipation`` can't provide (it's account-scoped). Batched
        page-wide in two queries total (writer authorship + receiver rows across
        every scene on the page), never one query per row.
        """
        cache_key = "_scene_participant_sheet_ids_cache"
        if cache_key in self.context:
            return self.context[cache_key]

        if self.parent is not None:
            rows = list(self.parent.instance or [])
        elif self.instance is not None:
            rows = [self.instance]
        else:
            rows = []
        scene_ids = {row.scene_id for row in rows if row.scene_id is not None}
        viewer_sheet_ids: set[int] = set(self.context.get("viewer_sheet_ids", set()))

        result: dict[int, set[int]] = {}
        if scene_ids and viewer_sheet_ids:
            writer_rows = Interaction.objects.filter(
                scene_id__in=scene_ids,
                persona__character_sheet_id__in=viewer_sheet_ids,
            ).values_list("scene_id", "persona__character_sheet_id")
            for scene_id, sheet_id in writer_rows:
                result.setdefault(scene_id, set()).add(sheet_id)

            receiver_rows = InteractionReceiver.objects.filter(
                interaction__scene_id__in=scene_ids,
                persona__character_sheet_id__in=viewer_sheet_ids,
            ).values_list("interaction__scene_id", "persona__character_sheet_id")
            for scene_id, sheet_id in receiver_rows:
                result.setdefault(scene_id, set()).add(sheet_id)

        self.context[cache_key] = result
        return result

    def _fluency_map(self, language: "Language") -> dict[int, int]:
        """Context-cached sheet_id -> fluency value for one language (#2993).

        One query per (page, language): covers every writer sheet on the page
        plus the viewer's own sheets, so ``_fluency_for_sheet`` never queries
        per-row. Cached on the shared context, mirroring ``_muted_persona_ids``.
        """
        cache: dict[int, dict[int, int]] = self.context.setdefault("_fluency_map_cache", {})
        if language.pk in cache:
            return cache[language.pk]
        if language.trait_id is None:
            cache[language.pk] = {}
            return cache[language.pk]

        from world.traits.models import CharacterTraitValue  # noqa: PLC0415

        if self.parent is not None:
            rows = list(self.parent.instance or [])
        elif self.instance is not None:
            rows = [self.instance]
        else:
            rows = []
        writer_sheet_ids = {row.persona.character_sheet_id for row in rows}
        viewer_sheet_ids: set[int] = set(self.context.get("viewer_sheet_ids", set()))
        sheet_ids = writer_sheet_ids | viewer_sheet_ids
        fluency_map: dict[int, int] = dict(
            CharacterTraitValue.objects.filter(
                trait_id=language.trait_id, character_id__in=sheet_ids
            ).values_list("character_id", "value")
        )
        cache[language.pk] = fluency_map
        return fluency_map

    def _fluency_for_sheet(self, sheet_id: int | None, language: "Language") -> int:
        if sheet_id is None:
            return 0
        return self._fluency_map(language).get(sheet_id, 0)

    def _comprehension_map(self, language: "Language") -> dict[int, int]:
        """Context-cached viewer sheet_id -> comprehension for one language (#4090).

        Delegates to ``comprehension_values`` (language_services.py) -- the SAME rule
        the live say path uses, never a parallel re-derivation (Controller ruling F2) --
        passing this page's already-batched ``_fluency_map`` as ``trained_by_sheet`` so
        the shared function skips its own trait-value query and the whole call stays at
        most two extra queries per (page, language) via ``condition_modifier_totals_by_sheet``,
        never one per row. Only viewer sheets are folded; the speaker's band stays on
        trained fluency (Decision 3).
        """
        cache: dict[int, dict[int, int]] = self.context.setdefault("_comprehension_map_cache", {})
        if language.pk in cache:
            return cache[language.pk]
        from world.species.language_services import comprehension_values  # noqa: PLC0415

        viewer_sheet_ids: set[int] = set(self.context.get("viewer_sheet_ids", set()))
        result = comprehension_values(
            viewer_sheet_ids, language, trained_by_sheet=self._fluency_map(language)
        )
        cache[language.pk] = result
        return result

    def _comprehension_for_sheet(self, sheet_id: int | None, language: "Language") -> int:
        if sheet_id is None:
            return 0
        return self._comprehension_map(language).get(sheet_id, 0)

    def get_language_name(self, obj: Interaction) -> str | None:
        return obj.language.name if obj.language_id else None

    def get_line(self, obj: Interaction) -> str:
        """The whole sentence this viewer reads (#3858): the actor in the line.

        Rendered at display time from the same per-viewer name ``get_persona``
        resolves (a mask stays a mask, #1109), the same per-viewer content
        ``get_content`` produces (a muted row stays blank, a comprehension-graded
        read stays graded), and the mode. A companion pose reads as the companion
        (#3294). Never stored: ``content`` stays what was typed.
        """
        content = self.get_content(obj)
        if not content:
            return ""
        if obj.attributed_companion_id is not None:
            name = obj.attributed_companion.name
        else:
            name = self.get_persona(obj)["name"]
        return render_line(
            name,
            obj.mode,
            content,
            language_name=self.get_language_name(obj),
            place_name=self.get_place_name(obj),
        )

    def get_attributed_companion(self, obj: Interaction) -> dict | None:
        """Cosmetic companion pose attribution (#3294): ``{id, name}`` or ``None``.

        Authorship stays entirely on ``persona`` — already resolved above with the
        full per-viewer display/mask/discovery treatment via ``_persona_display_map``.
        The frontend builds the owner tell ("via <owner>") from that same resolved
        ``persona`` field rather than a second identity-resolution path here, so a
        masked owner's companion pose correctly shows the mask, never the real name.
        """
        if obj.attributed_companion_id is None:
            return None
        return {"id": obj.attributed_companion_id, "name": obj.attributed_companion.name}

    def get_is_favorited(self, obj: Interaction) -> bool:
        roster_entry_ids: set[int] = self.context.get("roster_entry_ids", set())
        if not roster_entry_ids:
            return False
        return any(f.roster_entry_id in roster_entry_ids for f in obj.cached_favorites)

    def _account_player_for_persona(self, persona: Persona | None) -> "PlayerData | None":
        """Resolve + memoize a persona's current player (#2996), cached per request.

        Mirrors ``world.scenes.block_services.persona_player``'s walk. Memoized on the
        serializer context (keyed by persona id) so a reactor who appears on several poses
        in one page is only resolved once.
        """
        if persona is None:
            return None
        cache = self.context.setdefault("_account_player_cache", {})
        if persona.pk in cache:
            return cache[persona.pk]

        from django.core.exceptions import ObjectDoesNotExist  # noqa: PLC0415

        player = None
        try:
            roster_entry = persona.character_sheet.roster_entry
        except ObjectDoesNotExist:
            roster_entry = None
        if roster_entry is not None:
            current = roster_entry.current_tenure
            player = current.player_data if current is not None else None
        cache[persona.pk] = player
        return player

    def _viewer_player(self) -> "PlayerData | None":
        """The requesting account's PlayerData, or None (#2996)."""
        request = self.context.get("request")
        user = request.user if request is not None else None
        if user is None or not user.is_authenticated:
            return None
        try:
            return user.player_data
        except AttributeError:
            return None

    def _visible_reaction_rows(self, rows: list, *, target_persona: Persona | None) -> list:
        """Drop reactor rows the viewer's block/mute hides (#2996 Decision 2).

        Write path (``react_to_window``/``react_to_interaction``) is unmodified — a reactor's
        own create response is always the normal success. This is the read-side filter only:
        - **block**: symmetric, but only suppresses a reactor when the VIEWER is the pose's own
          author (the "target" of the reaction) — anyone else's read is unaffected.
        - **mute**: one-way, applies to every viewer's own read regardless of whose pose it is.
        """
        viewer_player = self._viewer_player()
        if viewer_player is None:
            return rows

        from world.scenes.block_services import account_block_active  # noqa: PLC0415
        from world.scenes.mute_services import account_muted  # noqa: PLC0415

        target_player = self._account_player_for_persona(target_persona)
        viewer_is_target = target_player is not None and viewer_player.pk == target_player.pk

        visible = []
        for row in rows:
            reactor_player = self._account_player_for_persona(row.reactor_persona)
            if reactor_player is None:
                visible.append(row)
                continue
            if viewer_is_target and account_block_active(
                player_a=viewer_player, player_b=reactor_player
            ):
                continue
            if account_muted(viewer_player=viewer_player, target_player=reactor_player):
                continue
            visible.append(row)
        return visible

    def get_reaction_windows(self, obj: Interaction) -> list[dict]:
        """Reaction windows on this event (#904): choices, reactions, my_reaction.

        ``my_reaction`` is per-viewer and flows through serializer context
        (``persona_ids``) — never a Prefetch(to_attr) on the shared instance.
        """
        from world.scenes.reaction_services import get_reaction_kind  # noqa: PLC0415

        windows = obj.cached_reaction_windows
        if not windows:
            return []

        viewer_persona_ids: set[int] = self.context.get("persona_ids", set())
        payloads: list[dict] = []
        for window in windows:
            rows = window.cached_reaction_rows
            try:
                config = get_reaction_kind(window.kind)
            except DjangoValidationError:
                continue  # consumer app gone; render nothing rather than 500
            my_reaction = next(
                (r.choice for r in rows if r.reactor_persona_id in viewer_persona_ids),
                None,
            )
            rows = self._visible_reaction_rows(rows, target_persona=obj.persona)
            if config.public:
                reactions = [
                    {
                        "persona_id": r.reactor_persona_id,
                        "persona_name": r.reactor_persona.name,
                        "choice": r.choice,
                    }
                    for r in rows
                ]
            else:
                reactions = []
            counts: dict[str, int] = {}
            for r in rows:
                counts[r.choice] = counts.get(r.choice, 0) + 1
            payloads.append(
                {
                    "id": window.pk,
                    "kind": window.kind,
                    "is_open": window.is_open,
                    "public": config.public,
                    "choices": [
                        {"slug": c.slug, "label": c.label} for c in config.choices_for(window)
                    ],
                    "reactions": reactions,
                    "counts": counts,
                    "my_reaction": my_reaction,
                }
            )
        return payloads

    def get_reactions(self, obj: Interaction) -> list[ReactionAggregation]:
        """Aggregate emoji counts with reacted-by-current-user flag."""
        reaction_list = obj.cached_reactions

        counts: dict[str, int] = {}
        user_reacted: set[str] = set()
        request = self.context.get("request")
        user_id = request.user.pk if request and request.user.is_authenticated else None

        for reaction in reaction_list:
            emoji = reaction.emoji
            counts[emoji] = counts.get(emoji, 0) + 1
            if reaction.account_id == user_id:
                user_reacted.add(emoji)

        return [
            ReactionAggregation(emoji=emoji, count=count, reacted=emoji in user_reacted)
            for emoji, count in counts.items()
        ]

    @extend_schema_field(CheckLineSerializer(many=True))
    def get_check_lines(self, obj: Interaction) -> list[dict[str, Any]]:
        """The rolls recorded against this row, as their public check lines.

        Built with no viewer and sent to everyone the row reaches, so it holds the check line
        fields only. A roller is named by a face on this row, its writer or a persona it
        targets, never by a character sheet id (#2378).
        """
        rows = sorted(
            [*obj.cached_combat_check_outcomes, *obj.cached_action_check_outcomes],
            key=lambda row: row.pk,
        )
        if not rows:
            return []
        context = {"roller_personas": roller_personas(rows, obj)}
        return cast(
            "list[dict[str, Any]]", CheckLineSerializer(rows, many=True, context=context).data
        )

    def get_dramatic_moment_tags(self, obj: Interaction) -> list[dict]:
        """Dramatic-moment badges: label always public, ``character_sheet_id`` gated (#2378).

        ``DramaticMomentTag.character_sheet`` is a real-identity FK — unlike
        ``endorsee_sheet_id`` (gated by the tagged pose's OWN persona), a tag's sheet can
        belong to any participant, not necessarily this pose's author, so it can't reuse
        that per-row flag. Exposed iff the viewer is staff, the sheet is one of the
        viewer's own, or the sheet has at least one persona on this page whose identity is
        already revealed (``_revealed_sheet_ids``, batched off the shared display map) —
        otherwise ``character_sheet_id`` is ``None`` and the row (moment_type_label + tag)
        still renders, since the moment itself is public.
        """
        tags = obj.cached_dramatic_moment_tags
        is_staff = bool(self.context.get("is_staff", False))
        viewer_sheet_ids: set[int] = set(self.context.get("viewer_sheet_ids", set()))
        revealed_sheet_ids = self._revealed_sheet_ids()
        result = []
        for t in tags:
            sheet_id = t.character_sheet_id
            visible = is_staff or sheet_id in viewer_sheet_ids or sheet_id in revealed_sheet_ids
            result.append(
                {
                    "moment_type_label": t.moment_type.label,
                    "character_sheet_id": sheet_id if visible else None,
                }
            )
        return result

    def _revealed_sheet_ids(self) -> set[int]:
        """Context-cached set of character_sheet ids revealed to this viewer (#2378).

        Derived from the SAME rows and display map ``_persona_display_map`` already
        builds for the page (no extra queries): a sheet is in the set when at least one of
        its personas appearing on this page has ``reveal_allowed`` True (own face, staff,
        barefaced, or discovered). A sheet with no persona on this page never lands in the
        set — conservative by design, per ``get_dramatic_moment_tags``.
        """
        cache_key = "_revealed_sheet_ids_cache"
        cached = self.context.get(cache_key)
        if cached is not None:
            return cached
        display_map = self._persona_display_map()
        if self.parent is not None:
            rows = list(self.parent.instance or [])
        elif self.instance is not None:
            rows = [self.instance]
        else:
            rows = []
        revealed: set[int] = set()
        seen_persona_ids: set[int] = set()
        for row in rows:
            persona = row.persona
            if persona.pk in seen_persona_ids:
                continue
            seen_persona_ids.add(persona.pk)
            _name, _is_discovered, reveal_allowed = display_map.get(
                persona.pk,
                (persona.name, False, identity_revealed_to_viewer(persona, viewer_sheet=None)),
            )
            if reveal_allowed:
                revealed.add(persona.character_sheet_id)
        self.context[cache_key] = revealed
        return revealed

    def get_narrates(self, obj: Interaction) -> NarratedEventPayload | None:
        """The event this row narrates (#4101), e.g. "part of X's Crossing".

        Not GM-gated (unlike the retired per-pose suggestion embed): a
        narration row is a GM's own authored line, already delivered to
        whoever the audience was; tagging it with the event it narrates is
        plain feed metadata, not a spoiler. Reads from the Prefetch
        (``cached_prompt_narrations``) only -- see ``narrated_event_payload``'s
        own docstring for why it must never query.

        ``subject_name`` is overridden here with the page's per-viewer display
        map (#4101 fix round 3, ruling R9-3) -- ``narrated_event_payload``'s own
        value is the subject's FROZEN persona's raw name (correct for the
        live WebSocket push, which has no per-viewer concept at all), but the
        REST feed must show is_fake_name/undiscovered faces exactly as the rest
        of this page shows that same persona -- a disguised subject's line
        must never unmask them just because this field resolves differently
        from ``get_persona``. ``_persona_display_map`` already folded this
        row's subject persona into its one page-wide discovery query.
        """
        from world.gm.prompt_services import narrated_event_payload  # noqa: PLC0415

        payload = narrated_event_payload(obj)
        if payload is None or "subject_persona_id" not in payload:  # noqa: STRING_LITERAL
            return payload
        resolved = self._persona_display_map().get(payload["subject_persona_id"])
        if resolved is None:
            # Fail closed: a subject this page did not resolve gets no name,
            # never the frozen persona's raw one.
            payload.pop("subject_name", None)
            payload.pop("subject_persona_id", None)
            return payload
        payload["subject_name"] = resolved[0]
        return payload

    # Reads `CharacterSheet.cached_resonances` (a `PrunedCachedProperty`,
    # #3816 Task 3) -- fed by the prefetched
    # `persona__character_sheet__resonances` path (set up in
    # `interaction_views.get_queryset`) when available, and a live query on
    # first read otherwise (e.g. serializer used outside the view's
    # queryset pipeline). The property always exists now, so there is no
    # fallback branch to maintain here.
    def get_endorsable_resonances(self, obj: Interaction) -> list[dict]:
        """The resonances an endorsement of this pose can pay.

        A pose that reached for a resonance (#5308) is endorsed for that one alone. Otherwise
        the endorser picks from the resonances claimed by the endorsee (pose author).
        """
        reached = obj.cached_resonance_reach
        if reached is not None:
            return [{"id": reached.resonance_id, "name": reached.resonance.name}]
        sheet = obj.persona.character_sheet
        if sheet is None:
            return []
        return [
            {"id": cr.resonance_id, "name": cr.resonance.name} for cr in sheet.cached_resonances
        ]

    def _pose_viewer(self) -> PoseViewer | None:
        """Who is reading this feed (#5327), or None without a signed-in requester."""
        request = self.context.get("request")
        user = request.user if request is not None else None
        if user is None or not user.is_authenticated:
            return None
        return PoseViewer(
            account=user,
            sheet_ids=frozenset(self.context.get("character_sheet_ids", ())),
            is_staff=bool(self.context.get("is_staff", user.is_staff)),
            sheet=self.context.get("viewer_sheet"),
        )

    def get_act_marks(self, obj: Interaction) -> list[ActMarkPayload]:
        """The marks this pose carries (#5327), from the one builder the live frame shares."""
        return act_marks_payload(obj, self._pose_viewer())

    def get_pending_picks(self, obj: Interaction) -> list[PendingPickPayload]:
        """The picks waiting for the poser, shown only to the endorser, the poser, the scene's
        GM and staff (#5327), from the one builder the live frame shares."""
        return pending_picks_payload(obj, self._pose_viewer())

    def _pending_requests_by_interaction(self) -> "dict[int, list[SceneActionRequest]]":
        """The pending action requests the rows of this page show, resolved once for the page."""
        cache_key = "_pending_requests_by_interaction_cache"
        if cache_key not in self.context:
            from world.scenes.pending_actions import (  # noqa: PLC0415
                pending_requests_by_interaction,
            )

            if self.parent is not None:
                rows = list(self.parent.instance or [])
            elif self.instance is not None:
                rows = [self.instance]
            else:
                rows = []
            self.context[cache_key] = pending_requests_by_interaction(
                [row for row in rows if row is not None]
            )
        return self.context[cache_key]

    def get_pending_actions(self, obj: Interaction) -> list[PendingActionPayload]:
        """The actions this row's writer is trying on someone, still unanswered (#5381).

        One sentence each, "<Actor> is trying to <act> <target>[ <aim>].", with the target
        named as this viewer knows them and the actor as this row names them. It carries
        the act, the target and the initiator's aim, and nothing else of the request.
        The requests are the ones stored with this row (the pose, say, whisper or table
        talk they were sent with), so whoever can read the row reads the line and nobody
        else does; a reader who is not signed in gets none. One builder decides
        (``world.scenes.pending_actions``).
        """
        viewer = self._pose_viewer()
        if viewer is None:
            return []
        requests = self._pending_requests_by_interaction().get(obj.pk)
        if not requests:
            return []
        from world.scenes.pending_actions import pending_actions_payload  # noqa: PLC0415

        return pending_actions_payload(requests, viewer, actor_name=self.get_persona(obj)["name"])

    @extend_schema_field(CHECK_CONTEXT_SCHEMA)
    def get_check_context(self, obj: Interaction) -> dict[str, Any] | None:
        """What this viewer reads of the row's check context (#5381), or None.

        The goal and the like or struggle the row, or a roll on it, is about are sent to
        their own player and to staff; that a reverie was spent is sent to the roller,
        the scene's GM and staff; a very private row's record is its player's alone.
        Everyone else, and the room-wide live frame, gets None. One builder decides
        (``world.quirks.readers.check_context_payload``); never read
        ``cached_tagged_checks`` into a payload anywhere else.
        """
        from world.quirks.readers import check_context_payload  # noqa: PLC0415

        return cast("dict[str, Any] | None", check_context_payload(obj, self._pose_viewer()))

    def get_reached_resonance(self, obj: Interaction) -> dict | None:
        """The resonance the poser said this pose reaches for (#5308), or None."""
        reached = obj.cached_resonance_reach
        if reached is None:
            return None
        return {"id": reached.resonance_id, "name": reached.resonance.name}

    # Reads `Interaction.cached_endorsements` (a `PrunedCachedProperty`,
    # #3816 Task 4) -- fed by the view queryset's Prefetch when available,
    # and a live query on first read otherwise. Each badge shows the face the
    # endorser wore when endorsing (#5290), read through `_endorser_badges`.
    def get_pose_endorsers(self, obj: Interaction) -> list[dict]:
        """List of peers who endorsed this pose, with persona info."""
        return _endorser_badges(
            row for row in obj.cached_endorsements if not row.awaiting_acceptance
        )

    def get_my_pose_endorsement(self, obj: Interaction) -> dict | None:
        """Return the viewer's own endorsement for this pose, or None.

        Checks ``character_sheet_ids`` from context (viewer's sheet PKs) against
        each cached endorsement's ``endorser_sheet_id``.
        """
        sheet_ids: set[int] = self.context.get("character_sheet_ids", set())
        for e in obj.cached_endorsements:
            if e.endorser_sheet_id in sheet_ids:
                return {
                    "id": e.pk,
                    "resonance_id": e.resonance_id,
                    "settled": e.settled_at is not None,
                    "awaiting_acceptance": e.awaiting_acceptance,
                }
        return None

    def _entry_rows(self, obj: Interaction) -> list:
        """Return scene-entry endorsement rows for ENTRY poses only."""
        if obj.pose_kind != PoseKind.ENTRY:
            return []
        sheet_id = obj.persona.character_sheet_id
        return self.context.get("scene_entry_endorsements", {}).get(sheet_id, [])

    def get_entry_endorsers(self, obj: Interaction) -> list[dict]:
        """List of peers who gave this character a scene-entry endorsement.

        Only non-empty for ENTRY poses. Reads ``scene_entry_endorsements`` from
        context (populated by the view's ``get_serializer_context``).
        """
        return _endorser_badges(self._entry_rows(obj))

    def get_entry_endorsed_by_me(self, obj: Interaction) -> bool:
        """True when the viewer has given this character a scene-entry endorsement."""
        sheet_ids: set[int] = self.context.get("character_sheet_ids", set())
        return any(r.endorser_sheet_id in sheet_ids for r in self._entry_rows(obj))


class InteractionDetailSerializer(InteractionListSerializer):
    receivers = InteractionReceiverSerializer(
        many=True,
        read_only=True,
        source="cached_receivers",
    )

    class Meta(InteractionListSerializer.Meta):
        fields = [
            *InteractionListSerializer.Meta.fields,
            "receivers",
        ]

    def get_content(self, obj: Interaction) -> str:
        """Detail endpoint always returns full content (#2087 — opt-in backfill).

        The list endpoint blanks content for muted personas; the detail endpoint
        is the reveal path — a viewer who clicks 'expand' fetches the full content
        here. Still subject to per-viewer language comprehension (#2993) — the
        mute reveal is not a comprehension bypass.
        """
        return self._comprehended_content(obj)


class ReadableInteractionField(serializers.PrimaryKeyRelatedField):
    """A line the signed-in player may read (#5695).

    Any other line is answered as one that does not exist, so the answer never says it is there.
    The gate is ``visible_to``, not ``readable_by``: a player who has been blocked still marks
    the blocker's line, because a refusal would tell them of the block (#2996).
    """

    def to_internal_value(self, data: Any) -> Interaction:
        line = super().to_internal_value(data)
        request = self.context["request"]
        rows = Interaction.objects.filter(pk=line.pk)
        may_read = rows.visible_to(  # noqa: VISIBLE_TO - a write; a refusal reveals the block
            request.user,
            persona_ids=get_account_personas(request),
            # The line's own time, so one older than the feed's 90 days is still found.
            since=line.timestamp.isoformat(),
            in_scenes=Scene.objects.filter(pk=line.scene_id) if line.scene_id else None,
        ).exists()
        if not may_read:
            self.fail("does_not_exist", pk_value=data)
        return line


class InteractionFavoriteSerializer(serializers.ModelSerializer):
    serializer_related_field = ReadableInteractionField

    class Meta:
        model = InteractionFavorite
        fields = ["id", "interaction", "created_at"]
        read_only_fields = ["created_at"]


class InteractionReactionSerializer(serializers.ModelSerializer):
    serializer_related_field = ReadableInteractionField

    class Meta:
        model = InteractionReaction
        fields = ["id", "interaction", "emoji", "created_at"]
        read_only_fields = ["created_at"]


class ReactionEmojiSerializer(serializers.ModelSerializer):
    """Read serializer for the active reaction-emoji catalog (#1699)."""

    class Meta:
        model = ReactionEmoji
        fields = ["emoji", "valence", "sort_order"]


class ReplyTargetSerializer(serializers.Serializer):
    """Write-only interaction reference used to select a flat thread."""

    id = serializers.IntegerField(min_value=1)
    timestamp = serializers.DateTimeField()

    def to_internal_value(self, data: Any) -> dict[str, Any]:
        """Reject unknown members and naive timestamps before DRF normalizes them."""
        if not isinstance(data, dict):
            raise serializers.ValidationError(_UNKNOWN_REPLY_TARGET_FIELDS)
        unknown = set(data) - {"id", "timestamp"}
        if unknown:
            raise serializers.ValidationError(_UNKNOWN_REPLY_TARGET_FIELDS)
        raw_timestamp = data.get("timestamp")
        if not isinstance(raw_timestamp, str) or not _RFC3339_OFFSET_RE.search(raw_timestamp):
            raise serializers.ValidationError(_REPLY_TARGET_TIMEZONE_ERROR)
        return super().to_internal_value(data)

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        """Require the normalized timestamp to remain timezone-aware."""
        if not timezone.is_aware(attrs["timestamp"]):
            raise serializers.ValidationError(_REPLY_TARGET_TIMEZONE_ERROR)
        return attrs


class PoseSubmitSerializer(
    ReflectionFieldsMixin, SineatingFieldsMixin, ReachFieldsMixin, MoodFieldsMixin
):
    """Write serializer for submitting a POSE-mode Interaction from the web frontend.

    Validates persona ownership and action_link_ids integrity before the view
    creates the Interaction and wires the auto-link service.
    """

    reply_to = ReplyTargetSerializer(required=False, allow_null=True, write_only=True)

    persona_id = serializers.IntegerField(
        help_text="PK of the Persona the requesting user is posing as.",
    )
    scene_id = serializers.IntegerField(
        required=False,
        allow_null=True,
        help_text="PK of the Scene this pose belongs to. Null for scene-less poses.",
    )
    content = serializers.CharField(
        help_text="The written text of the pose.",
    )
    action_link_ids = serializers.ListField(
        child=serializers.IntegerField(),
        required=False,
        allow_empty=True,
        help_text=(
            "Optional explicit action-link override. When provided, auto-link "
            "is skipped and InteractionAction bridges are created for exactly "
            "these ACTION Interaction ids in order. An empty list explicitly "
            "requests no links (caller opted out of auto-link this pose)."
        ),
    )

    pose_kind = serializers.ChoiceField(
        choices=PoseKind.choices,
        required=False,
        default=PoseKind.STANDARD,
        help_text=(
            "Classifies the pose (Spec C). ENTRY opens a Make-an-Entrance "
            "reaction window (#904) when the pose belongs to a scene."
        ),
    )
    # #5381 (call 95): what the writer says this pose is about, with no roll. The same
    # field names as every roll path; the view checks the entries are the writer's own and
    # active. It earns nothing and costs nothing, so there is no reverie field here.
    tag_goal_id = serializers.IntegerField(required=False, allow_null=True, default=None)
    tag_quirk_id = serializers.IntegerField(required=False, allow_null=True, default=None)

    target_names = serializers.ListField(
        child=serializers.CharField(),
        required=False,
        allow_empty=True,
        help_text=(
            "Optional composer-mode @Name targets (#2156). Resolved against the "
            "writer's room with the same case-insensitive exact-match semantics as "
            "the WS/telnet '@Name' prefix parser — an unresolvable name is silently "
            "skipped, not an error."
        ),
    )

    client_request_id = serializers.UUIDField(
        help_text=(
            "Client-minted id for this send attempt. Reused verbatim on retry of "
            "the same content/context; a content change gets a new id."
        ),
    )

    def validate_persona_id(self, value: int) -> int:
        """Confirm the persona exists and belongs to the requesting user."""
        request = self.context.get("request")
        if request is None:
            msg = "Request context unavailable."
            raise serializers.ValidationError(msg)
        try:
            persona = Persona.objects.get(pk=value)
        except Persona.DoesNotExist:
            msg = "Persona not found."
            raise serializers.ValidationError(msg) from None

        owned_persona_ids = get_account_personas(request)
        if persona.pk not in owned_persona_ids:
            msg = "You do not own this persona."
            raise serializers.ValidationError(msg)

        return value

    def validate_scene_id(self, value: int | None) -> int | None:
        if value is None:
            return None
        if not Scene.objects.filter(pk=value).exists():
            msg = "Scene not found."
            raise serializers.ValidationError(msg)
        return value

    def validate_content(self, value: str) -> str:
        if not value.strip():
            msg = "Pose content cannot be blank."
            raise serializers.ValidationError(msg)
        if len(value) > _MAX_POSE_LENGTH:
            msg = f"Pose content exceeds the maximum length of {_MAX_POSE_LENGTH} characters."
            raise serializers.ValidationError(msg)
        if "\x00" in value:
            msg = "Pose content contains invalid characters."
            raise serializers.ValidationError(msg)
        if _DANGEROUS_LINK_RE.search(value):
            msg = "Links must use http:// or https:// URLs."
            raise serializers.ValidationError(msg)
        return value

    def validate_action_link_ids(self, value: list[int]) -> list[int]:
        """Confirm all supplied IDs reference ACTION-mode Interactions."""
        if not value:
            return value
        valid_pks = set(
            Interaction.objects.filter(
                pk__in=value,
                mode=InteractionMode.ACTION,
            ).values_list("pk", flat=True)
        )
        invalid = set(value) - valid_pks
        if invalid:
            msg = f"These IDs are not valid ACTION-mode Interactions: {sorted(invalid)}"
            raise serializers.ValidationError(msg)
        return value

    def validate(self, attrs: dict) -> dict:
        """Cross-field: persona must own the action_link_ids (same character);

        the scene must take a pose from the persona's character (#2156, #5695).
        """
        self._validate_action_link_ownership(attrs)
        self._validate_scene_takes_pose(attrs)
        return attrs

    def _validate_action_link_ownership(self, attrs: dict) -> None:
        """All action_link_ids must belong to the same persona as this pose."""
        action_link_ids = attrs.get("action_link_ids")
        persona_id = attrs.get("persona_id")
        if not action_link_ids or persona_id is None:
            return
        try:
            persona = Persona.objects.get(pk=persona_id)
        except Persona.DoesNotExist:
            return  # surfaced by validate_persona_id
        wrong_persona = Interaction.objects.filter(pk__in=action_link_ids).exclude(persona=persona)
        if wrong_persona.exists():
            raise serializers.ValidationError(
                {
                    "action_link_ids": (
                        "All action_link_ids must belong to the same persona as the pose."
                    )
                }
            )

    def _validate_scene_takes_pose(self, attrs: dict) -> None:
        """The scene must take a pose from the persona's character now (#2156, #5695).

        A retry of a pose that already landed is not checked again: the scene may have ended
        since, and the retry is answered as the replay it is without recording anything.
        """
        scene_id = attrs.get("scene_id")
        persona_id = attrs.get("persona_id")
        if scene_id is None or persona_id is None:
            return
        # Field validators (validate_scene_id / validate_persona_id) already guarantee
        # these rows exist by the time cross-field validation runs.
        scene = Scene.objects.get(pk=scene_id)
        sheet = Persona.objects.get(pk=persona_id).character_sheet
        if pose_already_submitted(active_persona_for_sheet(sheet), attrs["client_request_id"]):
            return
        if not scene_takes_pose_from(scene, sheet=sheet, account=self.context["request"].user):
            raise serializers.ValidationError(
                {
                    "scene_id": (
                        "A pose can only go to the scene running in the room your character is in."
                    )
                }
            )
