"""Serializers for the checks API."""

from __future__ import annotations

from dataclasses import asdict

from django.db import models
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from world.checks.constants import (
    BOTCH_SUCCESS_LEVEL_MAX,
    CRITICAL_SUCCESS_TIER_MIN_LEVEL,
    CombatRollKind,
    ModifierDirection,
)
from world.checks.display import difficulty_word, modifier_lines, visible_modifier_rows
from world.checks.models import CheckCallTarget, CheckType
from world.checks.modifier_values import ValueTable, load_value_table
from world.checks.outcome_models import ConsequenceOutcome
from world.progression.services.skill_development import get_character_path_level
from world.scenes.action_constants import DifficultyChoice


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


class CheckCallTargetSerializer(serializers.Serializer):
    """Read-only payload for one of the requesting player's pending check calls (#3295).

    Mirrors ``GMSummonOfferSerializer``'s shape: answer/decline dispatch through
    the generic REGISTRY action-dispatch endpoint (``answer_check_call``/
    ``decline_check_call``) rather than a DRF action here.
    """

    id = serializers.IntegerField(read_only=True)
    call_id = serializers.IntegerField(source="call.pk", read_only=True)
    check_type_name = serializers.CharField(source="call.check_type.name", read_only=True)
    band = serializers.CharField(source="call.band", read_only=True)
    band_label = serializers.SerializerMethodField()
    caller_display_name = serializers.CharField(source="call.caller_persona.name", read_only=True)
    scene_id = serializers.IntegerField(source="call.scene_id", read_only=True)
    created_at = serializers.DateTimeField(source="call.created_at", read_only=True)

    def get_band_label(self, obj: CheckCallTarget) -> str:
        return DifficultyChoice(obj.call.band).label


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


class CheckLineSerializer(serializers.ModelSerializer):
    """The public part of a recorded roll: its check, word, gap and result; read-only.

    Carries no modifier field, so it is the same for everyone who receives it.
    """

    outcome_id = serializers.IntegerField(source="pk", read_only=True)
    roller_sheet_id = serializers.IntegerField(source="character_id", read_only=True)
    check_name = serializers.CharField(source="check_type.name", read_only=True)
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
            "roller_sheet_id",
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
    empty for everyone else. Interaction sources are exposed as plain integer ids to avoid
    touching the range-partitioned arxii_interaction table at serialization time.
    """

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
