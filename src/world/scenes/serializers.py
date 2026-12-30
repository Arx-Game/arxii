from typing import TYPE_CHECKING, Any, cast

from django.core.exceptions import ObjectDoesNotExist
from django.core.files.uploadedfile import UploadedFile
from django.core.validators import FileExtensionValidator
from django.db.models import Min
from django.db.models.manager import BaseManager
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from evennia_extensions.models import Media, PlayerData, RoomProfile
from world.areas.positioning.serializers import (
    PersonaPositionSerializer,
    PositionAdjacencyItemSerializer,
    PositionEdgeSerializer,
    PositionNodeSerializer,
    PositionSummarySerializer,
)
from world.conditions.thumbnail_services import persona_face_url
from world.justice.constants import HUMILIATION_MARK_EXPLANATION
from world.justice.serializers import HumiliationMarkSerializer
from world.missions.serializers import GroupBallotStateSerializer, GroupBeatResultSerializer
from world.roster.serializers.media import (
    ACCEPTED_IMAGE_EXTENSIONS,
    validate_player_image_file,
)
from world.scenes.constants import (
    PlayedByRole,
    ScenePrivacyMode,
    SceneRoundMode,
    SceneRoundStartReason,
)
from world.scenes.face_services import MAX_FACE_DESCRIPTION_CHARS, pickable_portrait_media
from world.scenes.models import (
    Interaction,
    Persona,
    PersonaType,
    Scene,
    SceneClock,
    SceneParticipation,
    SceneRound,
    SceneSummaryRevision,
)
from world.scenes.persona_display import identity_revealed_to_viewer, mask_description
from world.scenes.types import SceneLog
from world.societies.constants import RenownRisk
from world.societies.houses.constants import NameDegree, TitleSuffixMode

if TYPE_CHECKING:
    from web.api.mixins import ActingPersonaMixin


def _sheet_linked_persona_ids(personas: list[Persona], context: dict[str, Any]) -> frozenset[int]:
    """The personas whose character this viewer may see linked to them (#4888, #5403).

    Whether a viewer may tie a face to its character is ``identity_revealed_to_viewer``:
    a PRIMARY face for everyone, a named alter ego or a mask for staff, its own character
    and, for a mask, a viewer holding a ``PersonaDiscovery``. The account that plays the
    character and the GM of the scene being listed (``context["scene"]``; the same viewers
    combat gives a fighter's sheet id, #4802) see it too. The viewer's discoveries are
    read once, from their sheet's cache.
    """
    everyone = frozenset(persona.pk for persona in personas)
    hiding = [p for p in personas if not identity_revealed_to_viewer(p, viewer_sheet=None)]
    if not hiding:
        return everyone
    request = context.get("request")
    user = request.user if request is not None else None
    if user is None or not user.is_authenticated:
        return everyone - {persona.pk for persona in hiding}
    scene = context.get("scene")
    if user.is_staff or (scene is not None and scene.is_gm(user)):
        return everyone
    try:
        played = user.played_character_sheet_ids
    except AttributeError:
        played = frozenset()
    persona = cast("ActingPersonaMixin", context["view"]).acting_persona
    viewer_sheet = persona.character_sheet if persona is not None else None
    hidden = {
        persona.pk
        for persona in hiding
        if persona.character_sheet_id not in played
        and not identity_revealed_to_viewer(persona, viewer_sheet=viewer_sheet)
    }
    return everyone - hidden


def _persona_position_row(persona: Persona, *, stands: bool) -> dict[str, Any]:
    """One ``persona_positions`` row: where the persona's character stands, when ``stands``.

    A face that is not the one its character presents now (``stands=False``) gets a null
    position and square (#4888).
    """
    from world.areas.positioning.services import position_of, square_of  # noqa: PLC0415

    position = None
    square = None
    character = persona.character_sheet.character if stands else None
    if character is not None:
        pos = position_of(character)
        if pos is not None:
            position = PositionSummarySerializer(pos).data
            square = square_of(character)
    return {
        "persona_id": persona.pk,
        "position": position,
        "square_x": square[0] if square else None,
        "square_y": square[1] if square else None,
    }


class _PersonaListSerializer(serializers.ListSerializer):
    """Resolves which listed faces may show their character, once for the list (#4888)."""

    def to_representation(self, data: Any) -> list[Any]:
        personas = list(data.all() if isinstance(data, BaseManager) else data)
        self.context["sheet_linked_persona_ids"] = _sheet_linked_persona_ids(personas, self.context)
        return super().to_representation(personas)


class PersonaSerializer(serializers.ModelSerializer):
    """A persona as a list or a profile shows it."""

    # ``character_sheet`` and ``roster_entry`` name the character behind the face, so for a
    # disguise they reach only the viewers ``_sheet_linked_persona_ids`` allows and are null
    # for everyone else (#4888). Pass the request (and, for a scene's list, the scene) in
    # context; without a request a disguise is never linked.

    character_sheet = serializers.PrimaryKeyRelatedField(
        read_only=True,
        allow_null=True,
        help_text=(
            "The character behind this face. Null for a disguise the viewer has not "
            "uncovered, unless they play it, are staff or GM the scene."
        ),
    )
    roster_entry = serializers.SerializerMethodField()
    thumbnail_media_url = serializers.SerializerMethodField()
    # The face's portrait from its text copy, or the placeholder for a face that is not the
    # PRIMARY one (#4889): the same answer every pose and combat row reads.
    thumbnail_url = serializers.SerializerMethodField()
    # #4033 — the mask's own prose; empty for the PRIMARY face and for a mask with none.
    description = serializers.SerializerMethodField()
    # Whether the face holds a picture of its own, so the editor offers "Remove portrait"
    # only then (#4889). The portrait itself is already in ``thumbnail_url``.
    has_portrait = serializers.SerializerMethodField()
    # #3261 — the particled composed name at this persona's preferred degree.
    display_name = serializers.SerializerMethodField()
    # #1682 — the guise's fabricated bio (null profile → empty strings), so the
    # web authoring dialog can prefill and blank-clears stay safe.
    guise_concept = serializers.SerializerMethodField()
    guise_quote = serializers.SerializerMethodField()
    guise_background = serializers.SerializerMethodField()
    # #2378 follow-up (ruling 5) — the fading reputational layer atop a
    # permanent, provenance-free brand; None once HUMILIATION_TERM_DAYS passes.
    humiliation_mark = serializers.SerializerMethodField()

    class Meta:
        model = Persona
        list_serializer_class = _PersonaListSerializer
        fields = [
            "id",
            "character_sheet",
            "name",
            "display_name",
            "name_degree",
            "title_suffix",
            "is_fake_name",
            "believed_deceased",
            "persona_type",
            "thumbnail_url",
            "thumbnail_media_url",
            "description",
            "has_portrait",
            "roster_entry",
            "guise_concept",
            "guise_quote",
            "guise_background",
            "humiliation_mark",
        ]
        read_only_fields = [
            "roster_entry",
            "display_name",
            "believed_deceased",
        ]

    def to_representation(self, instance: Persona) -> dict[str, Any]:
        data = super().to_representation(instance)
        linked = self.context.get("sheet_linked_persona_ids")
        if linked is None:
            linked = _sheet_linked_persona_ids([instance], self.context)
        if instance.pk not in linked:
            data["character_sheet"] = None
            data["roster_entry"] = None
        return data

    def get_display_name(self, obj: Persona) -> str:
        """The particled name at the persona's preferred degree (#3261).

        Only the PRIMARY persona derives from the kinship graph; disguises and
        alternate faces present their claimed name bare, so the née segment
        can never leak the true birth family through a mask.
        """
        from world.societies.houses.services import full_display_name  # noqa: PLC0415

        if obj.persona_type != PersonaType.PRIMARY:
            return obj.name
        try:
            person = obj.character_sheet.kinsperson
        except (AttributeError, ObjectDoesNotExist):
            return obj.name
        if person is None:
            return obj.name
        return full_display_name(person, degree=obj.name_degree, title_suffix=obj.title_suffix)

    def get_guise_concept(self, obj: Persona) -> str:
        return obj.profile.concept if obj.profile_id else ""

    def get_guise_quote(self, obj: Persona) -> str:
        return obj.profile.quote if obj.profile_id else ""

    def get_guise_background(self, obj: Persona) -> str:
        return obj.profile.background if obj.profile_id else ""

    def get_thumbnail_url(self, obj: Persona) -> str:
        return persona_face_url(obj)

    def get_description(self, obj: Persona) -> str:
        return mask_description(obj)

    def get_has_portrait(self, obj: Persona) -> bool:
        return obj.thumbnail_id is not None or bool(obj.thumbnail_url)

    def get_thumbnail_media_url(self, obj: Persona) -> str | None:
        from world.conditions.thumbnail_services import resolve_thumbnail  # noqa: PLC0415

        try:
            character = obj.character_sheet.character
        except AttributeError:
            return None
        return resolve_thumbnail(character, persona=obj)

    def get_roster_entry(self, obj: Persona) -> dict[str, int | str] | None:
        try:
            entry = obj.character_sheet.roster_entry
        except AttributeError:
            entry = None
        if entry:
            return {"id": entry.id, "name": entry.character_sheet.character.db_key}
        return None

    @extend_schema_field(HumiliationMarkSerializer(allow_null=True))
    def get_humiliation_mark(self, obj: Persona) -> dict[str, str] | None:
        """The fading half of a #2378-follow-up humiliation, or None (ruling 5).

        Neutral PLACEHOLDER copy only — never what the humiliation was, mirroring
        ``apply_humiliation``'s own rule. Disappears at ``HUMILIATION_TERM_DAYS``
        (prestige restored the same tick); the persona's permanent brand is
        unaffected either way — this field is examine/profile-only, not the brand.
        """
        from world.justice.sentences import active_humiliation_mark  # noqa: PLC0415

        mark = active_humiliation_mark(obj)
        if mark is None:
            return None
        return HumiliationMarkSerializer(
            {"kind": mark.kind, "until": mark.until, "explanation": HUMILIATION_MARK_EXPLANATION}
        ).data


class SceneParticipantSerializer(serializers.ModelSerializer):
    """Simplified participant representation for scene lists"""

    roster_entry = serializers.SerializerMethodField()
    dramatic_moment_count = serializers.SerializerMethodField()

    class Meta:
        model = Persona
        fields = ["id", "name", "roster_entry", "dramatic_moment_count"]

    def get_roster_entry(self, obj):
        if obj.pk not in self.context["linked_ids"]:
            return None
        try:
            entry = obj.character_sheet.roster_entry
        except AttributeError:
            entry = None
        if entry:
            return {"id": entry.id, "name": entry.character_sheet.character.db_key}
        return None

    def get_dramatic_moment_count(self, obj) -> int:
        sheet = obj.character_sheet
        if sheet is None:
            return 0
        # The tally belongs to the character. Two faces of one character listed side by
        # side must not show the same tally to a viewer who may not link them (#5403).
        if obj.pk not in self.context["linked_ids"] and sheet.pk in self.context["two_faced"]:
            return 0
        count_map: dict[int, int] = self.context.get("dramatic_moment_counts", {})
        return count_map.get(sheet.pk, 0)


def _load_scene_logs(scenes: list[Scene]) -> dict[int, SceneLog]:
    """Read each scene's writers and moment tags, in three queries for any number of scenes.

    The rows go to the serializer context and never onto the ``Scene``: the identity map
    hands the same instance to later requests, and Django skips a ``to_attr`` prefetch
    that the instance already holds, so an early empty read lasted until a restart
    (ADR-0263).
    """
    from world.magic.models.dramatic_moment import DramaticMomentTag  # noqa: PLC0415

    logs = {scene.pk: SceneLog() for scene in scenes}
    writers = list(
        Interaction.objects.filter(scene_id__in=logs)
        .values("scene_id", "persona_id")
        .annotate(first_pose=Min("id"))
        .order_by("first_pose")
    )
    personas = Persona.objects.select_related(
        "character_sheet__character",
        "character_sheet__roster_entry",
        "thumbnail",
    ).in_bulk({row["persona_id"] for row in writers})
    for row in writers:
        logs[row["scene_id"]].personas.append(personas[row["persona_id"]])
    tags = DramaticMomentTag.objects.filter(scene_id__in=logs)
    for scene_id, sheet_id in tags.values_list("scene_id", "character_sheet_id"):
        counts = logs[scene_id].dramatic_moment_counts
        counts[sheet_id] = counts.get(sheet_id, 0) + 1
    return logs


def _read_scene_logs(context: dict[str, Any], scenes: list[Scene]) -> None:
    """Load the scenes' logs and which of their writers this viewer may link, once each."""
    logs = _load_scene_logs(scenes)
    context["scene_logs"] = logs
    writers = {persona.pk: persona for log in logs.values() for persona in log.personas}
    context["linked_writer_ids"] = _sheet_linked_persona_ids(
        list(writers.values()), {"request": context.get("request"), "view": context.get("view")}
    )


class _SceneListListSerializer(serializers.ListSerializer):
    """Loads the scene logs once for the whole list."""

    def to_representation(self, data: Any) -> list[Any]:
        scenes = list(data.all() if isinstance(data, BaseManager) else data)
        _read_scene_logs(self.context, scenes)
        return super().to_representation(scenes)


class SceneListSerializer(serializers.ModelSerializer):
    """Simplified scene representation for lists"""

    participants = serializers.SerializerMethodField()
    location = serializers.SerializerMethodField()
    location_id = serializers.PrimaryKeyRelatedField(
        queryset=RoomProfile.objects.all(),
        write_only=True,
        required=False,
        allow_null=True,
        source="location",
    )
    is_owner = serializers.SerializerMethodField()
    viewer_can_gm = serializers.SerializerMethodField()
    viewer_can_name_tag_resonance = serializers.SerializerMethodField()
    running_beat = serializers.SerializerMethodField()

    class Meta:
        model = Scene
        list_serializer_class = _SceneListListSerializer
        fields = [
            "id",
            "name",
            "description",
            "date_started",
            "location",
            "location_id",
            "participants",
            "is_owner",
            "viewer_can_gm",
            "viewer_can_name_tag_resonance",
            "running_beat",
        ]

    def to_representation(self, instance: Scene) -> dict[str, Any]:
        if not isinstance(self.parent, _SceneListListSerializer):
            _read_scene_logs(self.context, [instance])
        return super().to_representation(instance)

    def get_location(self, obj):
        room = obj.room
        if room is not None:
            return {"id": room.id, "name": room.db_key}
        return None

    def get_participants(self, obj: Scene) -> list[dict]:
        personas = self._personas(obj, only_real_names=True)
        sheet_ids = [persona.character_sheet_id for persona in personas]
        return SceneParticipantSerializer(
            personas,
            many=True,
            context={
                "scene": obj,
                "dramatic_moment_counts": self.context["scene_logs"][obj.pk].dramatic_moment_counts,
                "linked_ids": self._linked_ids(obj, personas),
                "two_faced": {pk for pk in sheet_ids if sheet_ids.count(pk) > 1},
            },
        ).data

    def _linked_ids(self, scene: Scene, personas: list[Persona]) -> frozenset[int]:
        """The scene's writers this viewer may link; its GM may link them all."""
        request = self.context.get("request")
        user = request.user if request is not None else None
        if user is not None and user.is_authenticated and scene.is_gm(user):
            return frozenset(persona.pk for persona in personas)
        return self.context["linked_writer_ids"]

    def _personas(self, obj: Scene, *, only_real_names: bool) -> list[Persona]:
        """The faces that have written in the scene, from the loaded scene log."""
        personas = self.context["scene_logs"][obj.pk].personas
        if only_real_names:
            return [persona for persona in personas if not persona.is_fake_name]
        return personas

    def validate(self, attrs: dict) -> dict:
        attrs = super().validate(attrs)
        privacy_mode = attrs.get("privacy_mode") or (
            self.instance.privacy_mode if self.instance is not None else None
        )
        location = attrs.get("location") or (
            self.instance.location if self.instance is not None else None
        )
        if (
            location is not None
            and privacy_mode is not None
            and privacy_mode != ScenePrivacyMode.PUBLIC
        ):
            from evennia_extensions.models import room_is_publicly_listed  # noqa: PLC0415

            if room_is_publicly_listed(location.objectdb):
                raise serializers.ValidationError(
                    {
                        "privacy_mode": (
                            "A non-public scene cannot be created in a publicly-listed room."
                        )
                    }
                )
        return attrs

    def get_is_owner(self, obj):
        request = self.context.get("request")
        if request and request.user.is_authenticated:
            return obj.is_owner(request.user)
        return False

    def get_viewer_can_gm(self, obj: Scene) -> bool:
        request = self.context.get("request")
        if not (request and request.user and request.user.is_authenticated):
            return False
        user = request.user
        return bool(user.is_staff or obj.is_gm(user) or obj.is_owner(user))

    def get_viewer_can_name_tag_resonance(self, obj: Scene) -> bool:
        """Whether the viewer may choose the resonance a dramatic-moment tag pays (#5327).

        The scene's GM and staff only, by ``is_scene_gm_or_staff``: a scene owner who is not
        the GM still sees ``viewer_can_gm`` and may tag, but with the moment type's resonance
        or one the character already has, so the tag dialog offers her no picker.
        """
        from world.scenes.services import is_scene_gm_or_staff  # noqa: PLC0415

        request = self.context.get("request")
        if not (request and request.user and request.user.is_authenticated):
            return False
        return is_scene_gm_or_staff(request.user, obj)

    def get_running_beat(self, obj: Scene) -> dict[str, object] | None:
        """The Beat this scene is currently running (#3425), GM/staff viewers only.

        Only id, risk tier and authored clock size -- beat internals
        (internal_description, player hints, etc.) never ride this payload
        (see the #3425 spec's leak table); #3433 decides the separate
        player-visible slice.
        """
        if obj.running_beat_id is None:
            return None
        if not self.get_viewer_can_gm(obj):
            return None
        return {
            "id": obj.running_beat_id,
            "risk": obj.running_beat.risk,
            "clock_size": obj.running_beat.clock_size,
        }


class SceneClockSerializer(serializers.ModelSerializer):
    """The player-visible scene clock (#3567): size and fill, nothing about the beat."""

    class Meta:
        model = SceneClock
        fields = ["size", "filled"]


class SceneRoundSerializer(serializers.ModelSerializer):
    """Read-only view of a scene's active round, for the round-settings control (#1467)."""

    is_danger = serializers.SerializerMethodField()

    class Meta:
        model = SceneRound
        fields = [
            "mode",
            "advance_quorum_pct",
            "max_actions_per_round",
            "per_target_repeat_lock",
            "status",
            "round_number",
            "is_danger",
        ]

    def get_is_danger(self, obj: SceneRound) -> bool:
        return obj.start_reason == SceneRoundStartReason.DANGER


class SceneDetailSerializer(SceneListSerializer):
    """Full scene representation with personas"""

    personas = serializers.SerializerMethodField()
    positions = serializers.SerializerMethodField()
    position_adjacency = serializers.SerializerMethodField()
    position_nodes = serializers.SerializerMethodField()
    position_edges = serializers.SerializerMethodField()
    persona_positions = serializers.SerializerMethodField()
    active_round = serializers.SerializerMethodField()
    declared_risk = serializers.SerializerMethodField()
    clock = serializers.SerializerMethodField()
    art_url = serializers.SerializerMethodField()
    is_ephemeral = serializers.BooleanField(read_only=True)
    beat_level = serializers.SerializerMethodField()
    viewer_can_set_level = serializers.SerializerMethodField()
    has_unseen_presence = serializers.SerializerMethodField()

    class Meta(SceneListSerializer.Meta):
        model = Scene
        fields = [
            *SceneListSerializer.Meta.fields,
            "date_finished",
            "is_active",
            "privacy_mode",
            "is_ephemeral",
            "personas",
            "positions",
            "position_adjacency",
            "position_nodes",
            "position_edges",
            "persona_positions",
            "active_round",
            "declared_risk",
            "clock",
            "art_url",
            "level",
            "beat_level",
            "viewer_can_set_level",
            "has_unseen_presence",
        ]
        extra_kwargs = {"name": {"required": False}}

    def to_representation(self, instance: Scene) -> dict:
        """A viewer who may not set the level reads no number: players see words (#5405)."""
        data = super().to_representation(instance)
        if not self._may_set_level(instance):
            data["level"] = None
        return data

    def get_has_unseen_presence(self, obj: Scene) -> bool:
        """Whether someone in the scene's room is hidden from this viewer now (#5534).

        The same marker the room panel and telnet show, never who, so the scene page never
        lets anyone watch unannounced. The viewer is the account's own character in the
        room when it has one (a hider is not told of himself); an account with no character
        there has detected nobody. A finished scene has nobody watching it live.
        """
        from world.conditions.services import has_unseen_presence  # noqa: PLC0415

        if not obj.is_active or obj.room is None:
            return False
        request = self.context.get("request")
        account = request.user if request is not None else None
        played = (
            account.played_character_sheet_ids
            if account is not None and account.is_authenticated
            else frozenset()
        )
        viewer = next((o for o in obj.room.contents if o.pk in played), None)
        return has_unseen_presence(obj.room, viewer)

    def get_viewer_can_set_level(self, obj: Scene) -> bool:
        """Staff, or an account that GMs this scene and holds a GM rank (#5405)."""
        return self._may_set_level(obj)

    def _may_set_level(self, scene: Scene | None) -> bool:
        from world.gm.models import GMProfile  # noqa: PLC0415

        request = self.context.get("request")
        if not (request and request.user and request.user.is_authenticated):
            return False
        user = request.user
        if user.is_staff:
            return True
        if scene is None or not scene.is_gm(user):
            return False
        try:
            user.gm_profile  # noqa: B018 - the access raises when there is no GM rank
        except GMProfile.DoesNotExist:
            return False
        return True

    def get_beat_level(self, obj: Scene) -> int | None:
        """The running beat's target level, used while the scene has none of its own (#5405).

        A beat internal, so only a viewer who may set the level reads it.
        """
        from world.scenes.beat_selectors import running_beat_for_scene  # noqa: PLC0415

        if not self._may_set_level(obj):
            return None
        beat = running_beat_for_scene(obj)
        if beat is None or not beat.target_level:
            return None
        return beat.target_level

    def validate_level(self, value: int | None) -> int | None:
        """Only a GM of the scene or staff sets its level, up to their rank's limit."""
        from world.gm.services import check_level_refusal  # noqa: PLC0415

        if not self._may_set_level(self.instance):
            msg = "Only a GM or staff can set a scene's level."
            raise serializers.ValidationError(msg)
        refusal = check_level_refusal(self.context["request"].user, value)
        if refusal:
            raise serializers.ValidationError(refusal)
        return value

    def get_personas(self, obj: Scene) -> list[dict]:
        personas = self._personas(obj, only_real_names=False)
        context = {
            "request": self.context.get("request"),
            "view": self.context.get("view"),
            "scene": obj,
        }
        return PersonaSerializer(personas, many=True, context=context).data

    def get_participants(self, obj):
        return super().get_participants(obj)

    @extend_schema_field(PositionSummarySerializer(many=True))
    def get_positions(self, obj: Scene) -> list[dict]:
        """Return all positions in the scene's room as [{id, name}].

        Returns an empty list when the scene has no location.
        """
        if obj.location is None:
            return []
        from world.areas.positioning.models import Position  # noqa: PLC0415

        positions = Position.objects.filter(room_id=obj.location_id)
        return PositionSummarySerializer(positions, many=True).data  # type: ignore[return-value]

    @extend_schema_field(PositionAdjacencyItemSerializer(many=True))
    def get_position_adjacency(self, obj: Scene) -> list[dict]:
        """Return ADJACENT-reach position adjacency for the scene's room.

        Each entry is ``{position_id: int, adjacent_position_ids: [int]}``.
        Returns an empty list when the scene has no location.
        """
        if obj.location is None:
            return []
        from world.areas.positioning.services import room_position_adjacency  # noqa: PLC0415

        entries = room_position_adjacency(obj.room)
        return PositionAdjacencyItemSerializer(entries, many=True).data  # type: ignore[return-value]

    @extend_schema_field(PositionNodeSerializer(many=True))
    def get_position_nodes(self, obj: Scene) -> list[dict]:
        """Return the full position-node list for the scene's room (#2006).

        Unlike ``positions`` (id+name only), carries kind/elevation/layout for
        spatial rendering. Empty list when the scene has no location.
        """
        if obj.location is None:
            return []
        from world.areas.positioning.services import position_graph  # noqa: PLC0415

        graph = position_graph(obj.room)
        return PositionNodeSerializer(graph.nodes, many=True).data  # type: ignore[return-value]

    @extend_schema_field(PositionEdgeSerializer(many=True))
    def get_position_edges(self, obj: Scene) -> list[dict]:
        """Return every edge (obstacle/gate visibility) for the scene's room (#2006).

        Unlike ``position_adjacency`` (the reach graph), carries every edge
        with is_passable/flight_ward_level/gating_challenge_name. Empty list when
        the scene has no location.
        """
        if obj.location is None:
            return []
        from world.areas.positioning.services import position_graph  # noqa: PLC0415

        graph = position_graph(obj.room)
        return PositionEdgeSerializer(graph.edges, many=True).data  # type: ignore[return-value]

    @extend_schema_field(PersonaPositionSerializer(many=True))
    def get_persona_positions(self, obj: Scene) -> list[dict]:
        """Return [{persona_id, position: {id, name} | null}] for each persona in the scene.

        Resolves position via persona.character_sheet.character → position_of(character).
        Only the face the character presents now stands anywhere; its other scene faces get
        null, so a mask and the face behind it never share a square (#4888). A sheet with no
        presented face at all (no active and no PRIMARY persona) keeps every face positioned.
        Returns an empty list when the scene has no location.
        """
        if obj.location is None:
            return []
        from world.scenes.services import personas_for_sheets  # noqa: PLC0415

        personas = self._personas(obj, only_real_names=False)
        presented = personas_for_sheets({persona.character_sheet_id for persona in personas})
        result = []
        for persona in personas:
            face = presented.get(persona.character_sheet_id)
            stands = face is None or face.pk == persona.pk
            result.append(_persona_position_row(persona, stands=stands))
        return result

    @extend_schema_field(SceneRoundSerializer(allow_null=True))
    def get_active_round(self, obj: Scene) -> dict | None:
        if obj.location is None:
            return None
        from world.scenes.round_services import active_round_for_room  # noqa: PLC0415

        rnd = active_round_for_room(obj.room)
        return SceneRoundSerializer(rnd).data if rnd is not None else None

    @extend_schema_field(SceneClockSerializer(allow_null=True))
    def get_clock(self, obj: Scene) -> dict | None:
        """The running beat's open clock, visible to every viewer (#3567 Decision 4)."""
        from world.scenes.beat_selectors import running_beat_for_scene  # noqa: PLC0415
        from world.scenes.clock_services import open_clock_for_beat  # noqa: PLC0415

        beat = running_beat_for_scene(obj)
        if beat is None:
            return None
        clock = open_clock_for_beat(beat)
        return SceneClockSerializer(clock).data if clock is not None else None

    def get_declared_risk(self, obj: Scene) -> str | None:
        """Player-visible declared risk tier for the scene header badge (#3433).

        Precedence: ``scene.running_beat.risk`` (#3425) -> the active (not-yet-
        completed) combat encounter's ``story_beat.risk`` -> the scene's PENDING
        ``DecisiveCheckMarker``'s beat risk -> ``None``. Reads
        ``story_beat.risk`` (``RenownRisk``, the narrative stakes tier) --
        NEVER ``CombatEncounter.risk_level`` (the combat ``RiskLevel`` enum
        that drives the acknowledgement gate; a different field one hop away).
        Returns the tier string only -- never the beat's id/name/internals,
        which stay on the GM/staff-gated ``running_beat`` field above.
        ``RenownRisk.NONE`` renders nothing: undeclared risk is not "safe".
        """
        risk = self._resolve_declared_risk(obj)
        if risk is None or risk == RenownRisk.NONE:
            return None
        return risk

    @extend_schema_field(serializers.CharField(allow_null=True))
    def get_art_url(self, obj: Scene) -> str | None:
        """The scene's room art (#3556): room thumbnail, then area-art cascade.

        Delegates to ``world.locations.services.resolve_area_art`` -- the same
        read side the world-builder uses (#3477). No separate authoring surface;
        the cascade already resolves the image. Returns ``None`` when the scene
        has no location or neither the room nor any ancestor area designates art.
        """
        if obj.location is None:
            return None
        from world.locations.services import resolve_area_art  # noqa: PLC0415

        return resolve_area_art(obj.location)

    @staticmethod
    def _resolve_declared_risk(obj: Scene) -> str | None:
        """Delegates the precedence chain to ``world.scenes.beat_selectors``.

        Extracted in #3463 because Legend settlement must resolve the SAME beat
        this badge reports. Two copies would drift, and the drift would mean the
        badge telling a player what they are risking while settlement paid them
        for something else.
        """
        from world.scenes.beat_selectors import running_beat_for_scene  # noqa: PLC0415

        beat = running_beat_for_scene(obj)
        return beat.risk if beat is not None else None


#: Fields a scene takes when it starts and never in an edit.
_START_ONLY_FIELDS = frozenset({"location_id"})


class SceneUpdateSerializer(SceneDetailSerializer):
    """An edit of a scene: its name, its description and its level (#5695).

    Who reads a scene, where it was held and whether it is over are never edited: the room or
    the event sets the privacy when the scene starts, and changing it or finishing the scene is
    an action of its own.
    """

    location_id = None

    class Meta(SceneDetailSerializer.Meta):
        fields = [
            name for name in SceneDetailSerializer.Meta.fields if name not in _START_ONLY_FIELDS
        ]
        read_only_fields = ["date_finished", "is_active", "privacy_mode"]


class ScenesSpotlightSerializer(serializers.Serializer):
    """
    Serializer for the spotlight endpoint that matches frontend expectations
    """

    in_progress = SceneListSerializer(many=True, source="active_scenes")
    recent = SceneListSerializer(many=True, source="recent_scenes")


class HighlightReelFeaturedSerializer(serializers.Serializer):
    """The single featured moment of a scene's highlight reel (#1241, #2161).

    The collapsed featured card is *fully sealed* — it shows no pose content, type, or
    participants until the viewer expands it, at which point the frontend fetches the
    pose through the existing interaction-detail endpoint (which re-checks visibility).
    Sending pose content here would defeat the seal, but ``reaction_count`` (#2161)
    is exposed so the frontend can badge the sealed card. Nominations (#3738) rank
    the reel but are never counted out loud: a nomination is invisible.
    """

    interaction_id = serializers.IntegerField()
    reaction_count = serializers.IntegerField()


class HighlightReelEntrySerializer(serializers.Serializer):
    """One sealed entry in the ranked index below the featured moment (#1241, #2161)."""

    interaction_id = serializers.IntegerField()
    rank = serializers.IntegerField()
    reaction_count = serializers.IntegerField()


class HighlightReelSerializer(serializers.Serializer):
    """A scene's highlight reel: a sealed featured moment + a ranked index (#1241, #2161).

    ``featured`` is null when the scene has no GM-tagged moments AND no voted-or-reacted
    poses (an empty reel — the frontend hides the collapsible section).
    """

    featured = HighlightReelFeaturedSerializer(allow_null=True)
    index = HighlightReelEntrySerializer(many=True)


class CastListEntrySerializer(serializers.Serializer):
    """One row of a scene's cast list (#4418): a named NPC or a crowd, and who plays it.

    Serializes ``world.scenes.cast_list_services.CastListEntry``. ``played_by`` is a
    character name, never an account name; blank for a crowd nobody voices yet.
    ``count`` is the crowd's bodies (null for a named NPC); ``tier`` is the crowd's
    opponent tier. ``roster_entry_id``/``persona_id`` are null for an unvoiced crowd.
    ``opponent_ids`` are the crowd's ``CombatOpponent`` rows (what ``voice_crowd``
    takes); empty for a named NPC.
    """

    kind = serializers.ChoiceField(choices=["npc", "crowd"])
    name = serializers.CharField()
    roster_entry_id = serializers.IntegerField(allow_null=True)
    persona_id = serializers.IntegerField(allow_null=True)
    thumbnail_url = serializers.CharField(allow_blank=True)
    played_by = serializers.CharField(allow_blank=True)
    # The role the player plays in (``PlayedByRole``): staff, GM or Guide, from their
    # standing, so a GM who borrowed from the roster is not shown as a Guide. Null
    # for nobody, or an account with none of those standings.
    played_by_role = serializers.ChoiceField(choices=PlayedByRole.choices, allow_null=True)
    loan_id = serializers.IntegerField(allow_null=True)
    loan_status = serializers.CharField(allow_null=True)
    tier = serializers.CharField(allow_null=True)
    count = serializers.IntegerField(allow_null=True)
    description = serializers.CharField(allow_blank=True)
    opponent_ids = serializers.ListField(child=serializers.IntegerField())


class SceneSummaryRevisionSerializer(serializers.ModelSerializer):
    persona_name = serializers.CharField(source="persona.name", read_only=True)

    class Meta:
        model = SceneSummaryRevision
        fields = ["id", "scene", "persona", "persona_name", "content", "action", "timestamp"]
        read_only_fields = ["timestamp"]

    def _validate_persona_is_the_requester(self, persona: Persona) -> None:
        """The revision must be signed with a face the requesting account actually wears."""
        request = self.context.get("request")
        if not request or not request.user.is_authenticated:
            return
        roster_entry = persona.character_sheet.roster_entry_or_none
        if roster_entry is None:
            raise serializers.ValidationError(
                {"persona": "Persona's character has no roster entry."}
            )
        from world.roster.models import RosterTenure  # noqa: PLC0415

        owns_character = RosterTenure.objects.filter(
            roster_entry=roster_entry,
            player_data__account=request.user,
            end_date__isnull=True,
        ).exists()
        if not owns_character:
            raise serializers.ValidationError(
                {"persona": "You can only submit revisions as your own persona."}
            )

    def _validate_persona_was_there(self, scene: Scene, persona: Persona) -> None:
        """The signing persona's account must be a participant of the scene being summarized.

        A persona with no roster entry, or whose character has no active tenure,
        has no account to check against and is left to the ownership check above.
        """
        from world.roster.models import RosterTenure  # noqa: PLC0415

        # Audit fix (was getattr(...character, "roster_entry", None)): the reverse
        # OneToOne lives on the SHEET — the old receiver was the ObjectDB character,
        # so this always resolved None and the participant check silently never ran.
        roster_entry = persona.character_sheet.roster_entry_or_none
        if not roster_entry:
            return
        active_tenure = (
            RosterTenure.objects.filter(
                roster_entry=roster_entry,
                end_date__isnull=True,
            )
            .select_related("player_data")
            .first()
        )
        if not active_tenure:
            return
        is_participant = SceneParticipation.objects.filter(
            scene=scene,
            account=active_tenure.player_data.account,
        ).exists()
        if not is_participant:
            raise serializers.ValidationError(
                {"persona": "Persona must belong to a participant of this scene."}
            )

    def validate(self, attrs: dict) -> dict:
        scene = attrs.get("scene")
        persona = attrs.get("persona")

        if scene and scene.privacy_mode != ScenePrivacyMode.EPHEMERAL:
            raise serializers.ValidationError(
                {"scene": "Summary revisions can only be submitted for ephemeral scenes."}
            )
        if persona:
            self._validate_persona_is_the_requester(persona)
        if scene and persona:
            self._validate_persona_was_there(scene, persona)
        return attrs


class SetActivePersonaRequestSerializer(serializers.Serializer):
    """POST body for the #981 set-active-persona endpoint."""

    persona_id = serializers.IntegerField(min_value=1)


class SetNameDisplayRequestSerializer(serializers.Serializer):
    """POST body for the #3261 set-name-display endpoint (degree + titles)."""

    name_degree = serializers.ChoiceField(choices=NameDegree.choices)
    title_suffix = serializers.ChoiceField(choices=TitleSuffixMode.choices)


class ActivePersonaResultSerializer(serializers.Serializer):
    """Result of the #981 set-active-persona endpoint — the now-worn face id."""

    active_persona_id = serializers.IntegerField(read_only=True)


class CreateEstablishedPersonaRequestSerializer(serializers.Serializer):
    """POST body for the #1127 create-established-persona endpoint."""

    name = serializers.CharField(max_length=255)


class CreateMaskRequestSerializer(serializers.Serializer):
    """POST body for the #1127 create-mask endpoint — a temporary anonymous face."""

    name = serializers.CharField(max_length=255)


class SetPersonaProfileRequestSerializer(serializers.Serializer):
    """POST body for the #1682 set-profile endpoint — author a guise's bio.

    Every bio field is optional and None-preserving: an ABSENT field leaves the
    stored value untouched (the ``set_persona_profile`` contract, so partial
    edits are safe), while a PRESENT-but-blank field explicitly clears it.
    """

    persona_id = serializers.IntegerField(min_value=1)
    concept = serializers.CharField(required=False, allow_blank=True, max_length=255)
    quote = serializers.CharField(required=False, allow_blank=True)
    background = serializers.CharField(required=False, allow_blank=True)


class SetFaceDescriptionRequestSerializer(serializers.Serializer):
    """POST body for set-description: a mask's own prose (#4033). Blank clears it."""

    persona_id = serializers.IntegerField(min_value=1)
    description = serializers.CharField(
        allow_blank=True, max_length=MAX_FACE_DESCRIPTION_CHARS, trim_whitespace=False
    )


class FacePortraitBodySerializer(serializers.Serializer):
    """A face's portrait change (#4889): pick one of the player's pictures, upload a new
    one, or remove it. Exactly one of ``media_id``, ``image_file`` and ``clear``.

    ``media_id`` is checked against the requester's own pickable pictures, so another
    player's picture, an NSFW one and an unknown id fail the same way.
    """

    media_id = serializers.PrimaryKeyRelatedField(
        source="media",
        queryset=Media.objects.none(),
        required=False,
        error_messages={
            "does_not_exist": "That is not one of your pictures.",
            "incorrect_type": "That is not one of your pictures.",
        },
    )
    image_file = serializers.FileField(
        required=False,
        validators=[FileExtensionValidator(allowed_extensions=ACCEPTED_IMAGE_EXTENSIONS)],
    )
    clear = serializers.BooleanField(required=False, default=False)

    def get_fields(self) -> dict[str, serializers.Field]:
        fields = super().get_fields()
        request = self.context.get("request")
        # The schema generator builds this with an anonymous request; it has no pictures.
        signed_in = request is not None and request.user.is_authenticated
        player_data = PlayerData.objects.filter(account=request.user).first() if signed_in else None
        fields["media_id"].queryset = pickable_portrait_media(player_data)
        return fields

    def validate_image_file(self, value: UploadedFile) -> UploadedFile:
        request = self.context.get("request")
        is_staff = request is not None and request.user.is_staff
        return validate_player_image_file(value, is_staff=is_staff)

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        # Request field names, not discriminators.
        chosen = [
            attrs.get("media") is not None,
            "image_file" in attrs,  # noqa: STRING_LITERAL
            attrs["clear"],
        ]
        if sum(chosen) != 1:
            msg = "Choose a picture, upload one, or remove the portrait."
            raise serializers.ValidationError(msg)
        return attrs


class SetFacePortraitRequestSerializer(FacePortraitBodySerializer):
    """POST body for a persona's set-portrait: the face, then the change (#4889)."""

    persona_id = serializers.IntegerField(min_value=1)


class FacePortraitChoiceSerializer(serializers.Serializer):
    """One of the player's own pictures in the portrait picker (#4889)."""

    id = serializers.IntegerField()
    url = serializers.CharField(source="cloudinary_url")
    title = serializers.CharField()
    file_size_bytes = serializers.IntegerField(allow_null=True)


class SetRoundModeRequestSerializer(serializers.Serializer):
    """POST body for the #1445 set-round-mode endpoint.

    All fields are optional — callers may change the mode, one or more knobs, or any
    combination. At least one field should be provided (the action will succeed with
    a generic message if none are, because the service is a no-op update).
    """

    mode = serializers.ChoiceField(choices=SceneRoundMode.choices, required=False)
    advance_quorum_pct = serializers.IntegerField(min_value=0, max_value=100, required=False)
    max_actions_per_round = serializers.IntegerField(min_value=0, required=False)
    per_target_repeat_lock = serializers.BooleanField(required=False)


class TruncatePrecaptureRequestSerializer(serializers.Serializer):
    """POST body for the #3069 truncate-precapture endpoint.

    ``interaction_id`` is the row the starter clicked "start from here" on — every
    pre-scene-captured pose before it (oldest-first) gets detached.
    """

    interaction_id = serializers.IntegerField()


class SceneScenarioLastDeedSerializer(serializers.Serializer):
    """The GM scenario view's most recent deed - ``{option_key, outcome_name}`` (#3565)."""

    option_key = serializers.CharField()
    outcome_name = serializers.CharField(allow_null=True)


class SceneScenarioGMSerializer(serializers.Serializer):
    """The GM-only scenario view: current node, every ballot, the last deed (#3565).

    Mirror of ``world.scenes.scenario_services._gm_payload``'s dict shape - staff or
    viewers with standing on the running story only (see
    ``world.scenes.scenario_services.build_scene_scenario_payload``).
    """

    node_key = serializers.CharField(allow_blank=True)
    flavor_text = serializers.CharField(allow_blank=True)
    conflict_mode = serializers.CharField(allow_blank=True)
    phase = serializers.CharField()
    is_paused = serializers.BooleanField()
    ballots = GroupBallotStateSerializer(many=True)
    last_deed = serializers.SerializerMethodField()
    beat_outcome = serializers.CharField()
    beat_outcome_key = serializers.CharField(allow_blank=True)

    @extend_schema_field(SceneScenarioLastDeedSerializer(allow_null=True))
    def get_last_deed(self, obj: dict) -> dict | None:
        return obj["last_deed"] if isinstance(obj, dict) else obj.last_deed


class SceneScenarioSerializer(serializers.Serializer):
    """Mirror of ``world.scenes.scenario_services.build_scene_scenario_payload`` (#3565).

    ``group_beat``/``gm`` use ``SerializerMethodField`` because DRF nested
    ``to_representation`` rejects None (see ``GroupBeatResultSerializer``).
    """

    instance_id = serializers.IntegerField(allow_null=True)
    is_paused = serializers.BooleanField()
    viewer_is_participant = serializers.BooleanField()
    group_beat = serializers.SerializerMethodField()
    gm = serializers.SerializerMethodField()

    @extend_schema_field(GroupBeatResultSerializer(allow_null=True))
    def get_group_beat(self, obj: dict) -> dict | None:
        result = obj["group_beat"] if isinstance(obj, dict) else obj.group_beat
        return GroupBeatResultSerializer(result).data if result is not None else None

    @extend_schema_field(SceneScenarioGMSerializer(allow_null=True))
    def get_gm(self, obj: dict) -> dict | None:
        gm = obj["gm"] if isinstance(obj, dict) else obj.gm
        return SceneScenarioGMSerializer(gm).data if gm is not None else None
