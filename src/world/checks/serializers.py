"""Serializers for the checks API."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import TYPE_CHECKING, Any, cast

from django.db import models
from django.db.models import Prefetch
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from world.checks.catalog_invocation import catalog_queryset
from world.checks.constants import (
    BOTCH_SUCCESS_LEVEL_MAX,
    CRITICAL_SUCCESS_TIER_MIN_LEVEL,
    CombatRollKind,
    ModifierDirection,
)
from world.checks.display import (
    describe_check,
    difficulty_word,
    modifier_lines,
    visible_modifier_rows,
)
from world.checks.gm_words import gm_word_difficulty, measuring_level
from world.checks.models import CheckCallTarget, CheckType
from world.checks.modifier_values import ValueTable, load_value_table
from world.checks.outcome_models import ConsequenceOutcome
from world.progression.services.skill_development import get_character_path_level
from world.scenes.action_constants import DifficultyChoice
from world.scenes.models import Interaction, InteractionTargetPersona, Persona, Scene
from world.scenes.services import is_scene_gm_or_staff, sheet_is_in_scene

if TYPE_CHECKING:
    from world.character_sheets.models import CharacterSheet
    from world.checks.types import CheckResult
    from world.traits.models import CheckOutcome

# The most characters one call preview can name.
MAX_CALL_PREVIEW_TARGETS = 30


class CheckTypeSerializer(serializers.ModelSerializer):
    """Read-only catalog listing for the web GM check-invocation picker (#3070).

    Mirrors the shared catalog rendering (``check_type_summary``/
    ``format_catalog_row`` in ``world.checks.catalog_invocation``, #3295) so the
    web picker shows the same stat+skill trait pairing a GM sees via telnet
    ``gm check find``.
    """

    category_name = serializers.CharField(source="category.name", read_only=True)
    trait_summary = serializers.SerializerMethodField()

    class Meta:
        model = CheckType
        fields = ["id", "name", "category", "category_name", "description", "trait_summary"]
        read_only_fields = fields

    def get_trait_summary(self, obj: CheckType) -> str:
        # Reads the ViewSet's ``to_attr="cached_traits"`` Prefetch when present
        # (list/retrieve via CheckTypeViewSet); falls back to a live query
        # otherwise (e.g. a serializer used directly in a test).
        traits = getattr(obj, "cached_traits", None)  # noqa: GETATTR_LITERAL - Prefetch(to_attr=...) sets this
        if traits is None:
            traits = obj.traits.select_related("trait").order_by("-weight")
        names = [ctt.trait.name for ctt in traits]
        return " + ".join(names) if names else ""


class RollLineSerializer(serializers.Serializer):
    """One source row in a roll breakdown (#4858); read-only, schema shape."""

    label = serializers.CharField()
    value = serializers.CharField(allow_blank=True)
    detail = serializers.CharField(allow_blank=True)
    # A source that would have counted and did not (a lapsed style skill, #4884).
    lapsed = serializers.BooleanField()


class RollBreakdownSerializer(serializers.Serializer):
    """A roll laid out as a heading, source rows and a result line (#4858); read-only."""

    heading = serializers.CharField()
    lines = RollLineSerializer(many=True)
    result = serializers.CharField(allow_blank=True)
    result_note = serializers.CharField(allow_blank=True)


class CardOutcomeSerializer(serializers.Serializer):
    """One outcome inside a check card's result; read-only."""

    label = serializers.CharField(allow_null=True)
    hidden = serializers.BooleanField()
    can_kill = serializers.BooleanField()
    weight_percent = serializers.IntegerField()


class CardResultSerializer(serializers.Serializer):
    """One success level of a check card; read-only."""

    success_level = serializers.IntegerField()
    name = serializers.CharField()
    chance_percent = serializers.IntegerField(allow_null=True)
    can_kill = serializers.BooleanField()
    outcomes = CardOutcomeSerializer(many=True)


class ModifierLineSerializer(serializers.Serializer):
    """One modifier line of a check card: its label, size word and direction; read-only."""

    label = serializers.CharField()
    size = serializers.CharField(allow_blank=True)
    direction = serializers.ChoiceField(choices=ModifierDirection.choices)


class CheckCardSerializer(serializers.Serializer):
    """A check described before the roll (``world.checks.display.CheckCard``); read-only."""

    check_name = serializers.CharField()
    difficulty_word = serializers.CharField(allow_null=True)
    rank_gap = serializers.IntegerField(allow_null=True)
    can_kill = serializers.BooleanField()
    results = CardResultSerializer(many=True)
    modifiers = ModifierLineSerializer(many=True)


class CheckCallTargetSerializer(serializers.Serializer):
    """Read-only payload for one of the requesting player's pending check calls (#3295).

    Mirrors ``GMSummonOfferSerializer``'s shape: answer/decline dispatch through
    the generic REGISTRY action-dispatch endpoint (``answer_check_call``/
    ``decline_check_call``) rather than a DRF action here. ``check_card`` is the called
    check as the target's own character will roll it: the GM's word measured from the
    scene's story level, or from the character's own level when the story has none.
    """

    id = serializers.IntegerField(read_only=True)
    call_id = serializers.IntegerField(source="call.pk", read_only=True)
    check_type_name = serializers.CharField(source="call.check_type.public_name", read_only=True)
    check_card = serializers.SerializerMethodField()
    caller_display_name = serializers.CharField(source="call.caller_persona.name", read_only=True)
    scene_id = serializers.IntegerField(source="call.scene_id", read_only=True)
    created_at = serializers.DateTimeField(source="call.created_at", read_only=True)

    @extend_schema_field(CheckCardSerializer)
    def get_check_card(self, obj: CheckCallTarget) -> dict[str, object]:
        call = obj.call
        character = obj.target_sheet.character
        request = self.context.get("request")
        card = describe_check(
            character,
            call.check_type,
            gm_word_difficulty(call.band, measuring_level(call.scene, character)),
            scene=call.scene,
            viewer_is_staff=request is not None and request.user.is_staff,
        )
        return asdict(card)


class GMWordSerializer(serializers.Serializer):
    """One word a GM can pick: its stored key, the chart name at its gap and the gap."""

    key = serializers.CharField()
    word = serializers.CharField()
    rank_gap = serializers.IntegerField()


class CheckCallPreviewRollerSerializer(serializers.Serializer):
    """One roller of a called check: their level and the word and gap they will see."""

    sheet_id = serializers.IntegerField()
    name = serializers.CharField()
    level = serializers.IntegerField()
    difficulty_word = serializers.CharField(allow_null=True)
    rank_gap = serializers.IntegerField(allow_null=True)


class CheckCallPreviewSerializer(serializers.Serializer):
    """A called check as each named roller will see it (``gm_words.CheckCallPreview``)."""

    story_level = serializers.IntegerField(allow_null=True)
    rollers = CheckCallPreviewRollerSerializer(many=True)


class CheckCallPreviewQuerySerializer(serializers.Serializer):
    """The query of a call preview: a catalog check, a GM word, a scene and the targets.

    The scene must be one the requester runs (or the requester is staff), and each target a
    character in it. ``validated_data["targets"]`` holds the resolved character sheets.
    """

    check_type = serializers.PrimaryKeyRelatedField(queryset=catalog_queryset())
    difficulty = serializers.ChoiceField(choices=DifficultyChoice.choices)
    scene = serializers.PrimaryKeyRelatedField(queryset=Scene.objects.all())
    targets = serializers.ListField(
        child=serializers.IntegerField(), allow_empty=False, max_length=MAX_CALL_PREVIEW_TARGETS
    )

    def validate_scene(self, scene: Scene) -> Scene:
        if not is_scene_gm_or_staff(self.context["request"].user, scene):
            msg = "You do not run that scene."
            raise serializers.ValidationError(msg)
        return scene

    def validate(self, attrs: dict[str, object]) -> dict[str, object]:
        from world.character_sheets.models import CharacterSheet  # noqa: PLC0415

        scene = attrs["scene"]
        # Prefetched, never joined: a join writes the row it read onto the shared
        # character, undoing a move made meanwhile (#3771).
        sheets = {
            sheet.pk: sheet
            for sheet in CharacterSheet.objects.filter(pk__in=attrs["targets"]).prefetch_related(
                Prefetch("character")  # noqa: PREFETCH_STRING
            )
        }
        resolved: list[CharacterSheet] = []
        is_staff = self.context["request"].user.is_staff
        for sheet_id in dict.fromkeys(attrs["targets"]):
            sheet = sheets.get(sheet_id)
            if sheet is None or not (is_staff or sheet_is_in_scene(sheet, scene)):
                msg = "Name only characters in the scene."
                raise serializers.ValidationError({"targets": msg})
            resolved.append(sheet)
        attrs["targets"] = resolved
        return attrs


class CheckCardQuerySerializer(serializers.Serializer):
    """The query of a check card: a catalog check at a GM word for one of the requester's own
    characters, optionally in a scene the requester takes part in.

    ``validated_data`` holds the resolved ``check_type``, ``sheet`` and ``scene``.
    """

    check_type = serializers.IntegerField()
    difficulty = serializers.ChoiceField(choices=DifficultyChoice.choices)
    character_id = serializers.IntegerField()
    scene = serializers.PrimaryKeyRelatedField(queryset=Scene.objects.all(), required=False)

    def validate_character_id(self, character_id: int) -> int:
        if character_id not in self.context["request"].user.played_character_sheet_ids:
            msg = "That is not one of your characters."
            raise serializers.ValidationError(msg)
        return character_id

    def validate_scene(self, scene: Scene) -> Scene:
        user = self.context["request"].user
        if not (user.is_staff or scene.participations.filter(account=user).exists()):
            msg = "You are not in that scene."
            raise serializers.ValidationError(msg)
        return scene

    def validate(self, attrs: dict[str, object]) -> dict[str, object]:
        from world.character_sheets.models import CharacterSheet  # noqa: PLC0415

        # The character is read off the relation, never joined (#3771).
        sheet = CharacterSheet.objects.get(pk=attrs["character_id"])
        check_type = catalog_queryset(owner_sheet=sheet).filter(pk=attrs["check_type"]).first()
        if check_type is None:
            raise serializers.ValidationError({"check_type": "No such check."})
        attrs["sheet"] = sheet
        attrs["check_type"] = check_type
        return attrs


def combat_roll_breakdowns(rows: list[ConsequenceOutcome]) -> dict[int, object]:
    """Every combat roll among ``rows`` laid out as rows: a Strike's hit and damage rolls
    (#4858) and a PC's defense roll (#4884). The two builders claim disjoint rows."""
    from world.combat.services.declarations.strike import (  # noqa: PLC0415
        strike_roll_breakdowns,
    )
    from world.combat.services.npc.defense_roll import (  # noqa: PLC0415
        defense_roll_breakdowns,
    )

    return {**strike_roll_breakdowns(rows), **defense_roll_breakdowns(rows)}


def _recorded_faces(rows: list[ConsequenceOutcome]) -> dict[int, list[Persona]]:
    """The faces on each roll's own Interaction, by roll id: its writer, then its targets.

    Two queries for the whole list (the Interactions with their writers, then their targets),
    none when no roll is recorded against an Interaction.
    """
    recorded = {
        row.pk: interaction_id
        for row in rows
        if (interaction_id := row.combat_interaction_id or row.action_interaction_id) is not None
    }
    if not recorded:
        return {}
    ids = set(recorded.values())
    faces: dict[int, list[Persona]] = {
        interaction.pk: [interaction.persona]
        for interaction in Interaction.objects.filter(pk__in=ids).select_related("persona")
    }
    for target in InteractionTargetPersona.objects.filter(interaction_id__in=ids).select_related(
        "persona"
    ):
        faces.setdefault(target.interaction_id, []).append(target.persona)
    return {row_id: faces.get(interaction_id, []) for row_id, interaction_id in recorded.items()}


def roller_personas(
    rows: list[ConsequenceOutcome], interaction: Interaction | None = None
) -> dict[int, Persona | None]:
    """The face each roll was made under, by roll id, the same for everyone who reads it.

    A roll's character sheet is never sent to a reader: it would tie a mask to the same
    character's other faces. The face is the one the roll stored. A roll that stored none is
    named by the writer persona of the Interaction it is recorded against when its sheet is
    the roller, else a persona that Interaction targets whose sheet is the roller, else it
    has no name: the face its roller wears today never stands in for the one it was rolled
    under. A caller that already holds the Interaction passes it; otherwise the unnamed rows'
    Interactions are read once for the list. The stored faces cost one read for the list.
    """
    held = [] if interaction is None else [interaction.persona, *interaction.cached_target_personas]
    faces_by_id = {face.pk: face for face in held}
    missing = {row.roller_persona_id for row in rows} - set(faces_by_id) - {None}
    if missing:
        faces_by_id.update({face.pk: face for face in Persona.objects.filter(pk__in=missing)})
    unstored = [row for row in rows if row.roller_persona_id not in faces_by_id]
    if interaction is not None:
        recorded = {row.pk: held for row in unstored}
    else:
        recorded = _recorded_faces(unstored)
    found: dict[int, Persona | None] = {}
    for row in rows:
        stored = faces_by_id.get(row.roller_persona_id)
        found[row.pk] = stored or next(
            (
                face
                for face in recorded.get(row.pk, [])
                if face.character_sheet_id == row.character_id
            ),
            None,
        )
    return found


class CheckLineSerializer(serializers.ModelSerializer):
    """The public part of a recorded roll: its check, word, gap and result; read-only.

    Carries no modifier field and no character sheet id, so it is the same for everyone who
    receives it. The roller is named by the face the roll was made under. ``roller_personas``
    in the serializer context, built once per page by ``roller_personas``, holds that face;
    a line serialized alone builds it for its own row.
    """

    outcome_id = serializers.IntegerField(source="pk", read_only=True)
    roller_persona_id = serializers.SerializerMethodField()
    roller_name = serializers.SerializerMethodField()
    check_name = serializers.CharField(source="check_type.public_name", read_only=True)
    difficulty_word = serializers.SerializerMethodField()
    success_level = serializers.SerializerMethodField()
    success_level_name = serializers.SerializerMethodField()
    outcome_label = serializers.SerializerMethodField()
    can_kill = serializers.SerializerMethodField()
    is_critical = serializers.SerializerMethodField()

    class Meta:
        model = ConsequenceOutcome
        fields = [
            "outcome_id",
            "roller_persona_id",
            "roller_name",
            "check_name",
            "difficulty_word",
            "rank_gap",
            "success_level",
            "success_level_name",
            "outcome_label",
            "can_kill",
            "is_critical",
        ]
        read_only_fields = fields

    def _roller_persona(self, obj: ConsequenceOutcome) -> Persona | None:
        faces: dict[int, Persona | None] | None = self.context.get("roller_personas")
        if faces is None:
            faces = roller_personas([obj])
        return faces.get(obj.pk)

    @extend_schema_field(serializers.IntegerField(allow_null=True))
    def get_roller_persona_id(self, obj: ConsequenceOutcome) -> int | None:
        persona = self._roller_persona(obj)
        return None if persona is None else persona.pk

    @extend_schema_field(serializers.CharField())
    def get_roller_name(self, obj: ConsequenceOutcome) -> str:
        persona = self._roller_persona(obj)
        return "" if persona is None else str(persona.name)

    @extend_schema_field(serializers.CharField(allow_null=True))
    def get_difficulty_word(self, obj: ConsequenceOutcome) -> str | None:
        return None if obj.rank_gap is None else difficulty_word(obj.rank_gap)

    @extend_schema_field(serializers.IntegerField(allow_null=True))
    def get_success_level(self, obj: ConsequenceOutcome) -> int | None:
        return None if obj.outcome is None else int(obj.outcome.success_level)

    @extend_schema_field(serializers.CharField())
    def get_success_level_name(self, obj: ConsequenceOutcome) -> str:
        return "" if obj.outcome is None else str(obj.outcome.name)

    @extend_schema_field(serializers.CharField())
    def get_outcome_label(self, obj: ConsequenceOutcome) -> str:
        return "" if obj.selected_consequence is None else str(obj.selected_consequence.label)

    @extend_schema_field(serializers.BooleanField())
    def get_can_kill(self, obj: ConsequenceOutcome) -> bool:
        return obj.selected_consequence is not None and obj.selected_consequence.character_loss

    @extend_schema_field(serializers.BooleanField())
    def get_is_critical(self, obj: ConsequenceOutcome) -> bool:
        level = self.get_success_level(obj)
        if level is None:
            return False
        return level >= CRITICAL_SUCCESS_TIER_MIN_LEVEL or level <= BOTCH_SUCCESS_LEVEL_MAX


@dataclass(frozen=True)
class RolledLineRow:
    """The fields ``CheckLineSerializer`` reads, held by a roll that no stored row holds.

    Not a model instance: a ``ConsequenceOutcome`` built with an id goes through the
    identity map and returns the row cached under that id, so every line built from it
    would repeat the first one.
    """

    check_type: CheckType
    rank_gap: int | None
    outcome: CheckOutcome | None
    roller_persona_id: int | None
    character_id: int
    pk: int = 0
    selected_consequence: None = None


def rolled_check_line(result: CheckResult, roller: CharacterSheet) -> dict[str, Any]:
    """The check line of a roll that no stored row holds, as the feed would show it.

    A roll made outside a scene or a fight (a mission option's own roll, its favor roll)
    writes no Interaction, so it cannot be recorded. Its line goes back in the action's own
    response, built here through ``CheckLineSerializer`` over a plain ``RolledLineRow``
    (``outcome_id`` 0), so it has the feed line's fields and the same critical mark. The
    roller is named by the face they present now.
    """
    from world.checks.services import recorded_rank_gap, roll_face  # noqa: PLC0415

    persona = roll_face(roller, None)
    row = RolledLineRow(
        check_type=result.check_type,
        rank_gap=recorded_rank_gap(result),
        outcome=result.outcome,
        roller_persona_id=None if persona is None else persona.pk,
        character_id=roller.pk,
    )
    return cast(
        "dict[str, Any]",
        CheckLineSerializer(row, context={"roller_personas": {row.pk: persona}}).data,
    )


class ConsequenceOutcomeListSerializer(serializers.ListSerializer):
    """Builds every Strike roll breakdown on the page at once (#4858).

    The breakdowns go to the child serializer through ``context["roll_breakdowns"]``, an
    explicit argument built once for the page, so each row's field reads it with no query.
    The value table and each roller's level that the modifier lines read are built the same
    way, only when a row on the page has lines to show.
    """

    def to_representation(self, data: object) -> list:
        rows = list(data.all()) if isinstance(data, models.Manager) else list(data)
        child = self.child
        context = child.context
        context["roll_breakdowns"] = combat_roll_breakdowns(rows)
        context["roller_personas"] = roller_personas(rows)
        detailed = [row for row in rows if child.sees_roll_detail(row) and row.modifiers.all()]
        if detailed:
            context["modifier_table"] = load_value_table()
            context["roller_levels"] = {
                row.character_id: get_character_path_level(row.character.character)
                for row in detailed
            }
        return super().to_representation(rows)


class ConsequenceOutcomeSerializer(CheckLineSerializer):
    """Read serializer for ConsequenceOutcome: the check line plus the roller's detail.

    ``modifiers`` lists the roll's modifiers as size words for the roller and staff, and is
    empty for everyone else. Interaction sources are exposed as plain integer ids; the table
    is read only to name the face each roll was made under (``roller_personas``).
    """

    character = serializers.SerializerMethodField()
    modifiers = serializers.SerializerMethodField()
    combat_interaction_id = serializers.IntegerField(read_only=True)
    challenge_record_id = serializers.IntegerField(read_only=True)
    action_interaction_id = serializers.IntegerField(read_only=True, allow_null=True)
    roll_breakdown = serializers.SerializerMethodField()

    class Meta:
        model = ConsequenceOutcome
        fields = [
            *CheckLineSerializer.Meta.fields,
            "id",
            "character",
            "check_type",
            "pool",
            "selected_consequence",
            "summary",
            "modifiers",
            "combat_interaction_id",
            "challenge_record_id",
            "action_interaction_id",
            "roll_breakdown",
            "combat_round",
            "created_at",
        ]
        read_only_fields = fields
        list_serializer_class = ConsequenceOutcomeListSerializer

    @extend_schema_field(serializers.IntegerField(allow_null=True))
    def get_character(self, obj: ConsequenceOutcome) -> int | None:
        """The roller's character sheet id, for the roller and staff; null for anyone else."""
        return obj.character_id if self.sees_roll_detail(obj) else None

    @extend_schema_field(ModifierLineSerializer(many=True))
    def get_modifiers(self, obj: ConsequenceOutcome) -> list[dict[str, str]]:
        if not self.sees_roll_detail(obj):
            return []
        request = self.context.get("request")
        is_staff = request is not None and request.user.is_staff
        rows = visible_modifier_rows(list(obj.modifiers.all()), is_staff=is_staff, is_roller=True)
        if not rows:
            return []
        table: ValueTable | None = self.context.get("modifier_table")
        levels: dict[int, int] = self.context.get("roller_levels", {})
        level = levels.get(obj.character_id)
        if level is None:
            level = get_character_path_level(obj.character.character)
        return [asdict(line) for line in modifier_lines(rows, roller_level=level, table=table)]

    @extend_schema_field(RollBreakdownSerializer(allow_null=True))
    def get_roll_breakdown(self, obj: ConsequenceOutcome) -> dict[str, object] | None:
        """The roll as rows when its system lays it out (a Strike, #4858), else None."""
        if not self.sees_roll_detail(obj):
            # A roll's sources (the skill rating above all) are the roller's own; others
            # learn hidden numbers only through checks of their own.
            return None
        breakdown = self._combat_breakdowns(obj).get(obj.pk)
        if breakdown is None:
            return None
        return {
            "heading": breakdown.heading,
            "lines": [asdict(line) for line in breakdown.lines],
            "result": breakdown.result,
            "result_note": breakdown.result_note,
        }

    def _combat_breakdowns(self, obj: ConsequenceOutcome) -> dict[int, object]:
        """The page's combat roll breakdowns, or this row's alone outside a list."""
        breakdowns = self.context.get("roll_breakdowns")
        return breakdowns if breakdowns is not None else combat_roll_breakdowns([obj])

    def to_representation(self, instance: ConsequenceOutcome) -> dict[str, object]:
        """Withhold a defense roll's summary from anyone but its roller and staff (#4884).

        A defense row stays in another viewer's list, so the turn's rows still line up, but
        its summary says how much damage the defender took.
        """
        data = super().to_representation(instance)
        if instance.combat_roll_kind == CombatRollKind.DEFENSE and not self.sees_roll_detail(
            instance
        ):
            data["summary"] = ""
        return data

    def sees_roll_detail(self, obj: ConsequenceOutcome) -> bool:
        """Staff, or the account playing the roll's own character."""
        request = self.context.get("request")
        if request is None or not request.user.is_authenticated:
            return False
        user = request.user
        if user.is_staff:
            return True
        try:
            own = user.played_character_sheet_ids
        except AttributeError:
            return False
        return obj.character_id in own
