"""DRF serializers for the missions authoring API (Phase D).

D1 ships ``MissionTemplateSerializer`` (list + detail browse). Editor
CRUD serializers for nodes / options / routes / candidates / rewards
land in D2; giver-library serializers in D3; predicate-tree in D5.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from django.core.exceptions import ObjectDoesNotExist, ValidationError as DjangoValidationError
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from world.checks.serializers import CheckCardSerializer, CheckLineSerializer
from world.missions.constants import (
    DeedRewardSink,
    GroupAnswer,
    MissionStatus,
    MissionVisibility,
    NodeLocationMode,
    ReportStyle,
)
from world.missions.models import (
    MissionCategory,
    MissionGiver,
    MissionInstance,
    MissionNode,
    MissionOption,
    MissionOptionOpponentLine,
    MissionOptionRoute,
    MissionOptionRouteCandidate,
    MissionOptionRouteReward,
    MissionTemplate,
)
from world.missions.services.renown_emission import run_face
from world.standoffs.serializers import (
    PlacementFieldsMixin,
    pop_placement_rows,
    save_placement_rows,
)
from world.traits.models import CheckOutcome
from world.worship.constants import FAVOR_INVOCATION_LINE_MAX_LENGTH

if TYPE_CHECKING:
    from world.missions.types import SupportMove
    from world.worship.types import InvocationChoice

_ERR_TARGET_AREA_ONLY_AREA = "target_area is only valid when location_mode is AREA."
_ERR_AREA_REQUIRES_TARGET_AREA = "AREA location mode requires a target area."


def _validate_name_unique_on_update(
    instance: object,
    queryset: object,
    value: str,
    label: str,
) -> str:
    """On UPDATE: reject names already taken by another row of the same model.

    On CREATE (instance is None): no-op. The serializer's create() override
    auto-suffixes collisions via next_available_name, so the CREATE path
    must let the value through unchanged.
    """
    if instance is None:
        return value
    if queryset.exclude(pk=instance.pk).filter(name=value).exists():  # type: ignore[union-attr]
        msg = f"A {label} with this name already exists."
        raise serializers.ValidationError(msg)
    return value


class MissionTemplateSerializer(serializers.ModelSerializer):
    """List + detail serializer for MissionTemplate browse.

    Read-only fields cover the authoring footprint: name, summary,
    epilogue, level band, risk tier, weighting, era association, scope,
    cooldown, reward-group rule, active flag, visibility, categories,
    availability rule.

    The visibility flip is a straight write (#870): there is no
    "publish to nobody" failure mode to guard against — a RESTRICTED
    template whose rule admits no PC simply IS staff-only, a valid
    emergent state. ``availability_rule`` IS validated (well-formedness;
    a malformed tree would crash every later availability check).

    ``story_id`` (#3565) is read-only: null for a catalog template, the
    owning Story's pk when this template is a GM's StoryScenario. Non-staff
    writers are additionally bounded in ``validate()`` - a JUNIOR/GM-level
    author can never author above their GM level's risk ceiling, flip
    ``visibility`` to OPEN, set a non-empty ``availability_rule``, or draw
    weight into the front door (``base_weight``): a scenario is reached only
    through its beat, never the quest board.
    """

    story_id = serializers.SerializerMethodField(read_only=True)

    class Meta:
        model = MissionTemplate
        fields = [
            "id",
            "name",
            "summary",
            "epilogue",
            "level_band_min",
            "level_band_max",
            "risk_tier",
            "scope",
            "base_weight",
            "created_in_era",
            "arc_scope",
            "percent_replace",
            "cooldown",
            "reward_group_rule",
            "is_active",
            "visibility",
            "categories",
            "availability_rule",
            "story_id",
        ]
        read_only_fields = ["id"]
        # Suppress DRF's auto-generated UniqueValidator on ``name``.
        # The create() override calls next_available_name() to resolve
        # collisions via auto-suffix before the DB write, so a
        # UniqueValidator firing before create() would block that logic.
        extra_kwargs = {"name": {"validators": []}}

    def get_story_id(self, obj: MissionTemplate) -> int | None:
        try:
            return obj.story_scenario.story_id
        except ObjectDoesNotExist:
            return None

    def validate_name(self, value: str) -> str:
        """On UPDATE: reject names already taken by another template.

        On CREATE: ``create()`` calls ``next_available_name`` to auto-suffix
        collisions, so this validator returns the value unchanged. We can't
        use DRF's default ``UniqueValidator`` here because it runs before
        ``create()`` and would block the auto-suffix path. PATCH renames
        are intentionally strict — deliberate user choices deserve explicit
        feedback when they conflict.
        """
        return _validate_name_unique_on_update(
            self.instance, MissionTemplate.objects.all(), value, "mission"
        )

    def validate_reward_group_rule(self, value: str) -> str:
        """Refuse a rule the payout cannot split by yet, so no mission is saved that cannot end.

        Runs only when the field is sent, so a PATCH of another field still saves a row
        that already holds an unbuilt rule.
        """
        try:
            return MissionTemplate.validate_reward_group_rule_is_built(value)
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.messages) from exc

    def validate(self, attrs: dict) -> dict:
        """Run ``MissionTemplate._validate_invariants()`` so cross-field rules surface as DRF 400.

        DRF doesn't call ``Model.clean()`` automatically. Both this method and
        ``MissionTemplate.clean()`` delegate to ``_validate_invariants``, which
        is the single source of truth — adding a new invariant there covers both
        paths automatically (the explicit kwargs list makes a missing field a
        NameError at the call site rather than a silent bypass).
        """
        attrs = super().validate(attrs)

        def field(name: str, default: object) -> object:
            if name in attrs:
                return attrs[name]
            if self.instance is not None:
                return getattr(self.instance, name, default)
            return default

        try:
            MissionTemplate.validate_invariants(
                level_band_min=int(field("level_band_min", 0)),
                level_band_max=int(field("level_band_max", 0)),
                percent_replace=int(field("percent_replace", 0)),
            )
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.message_dict) from exc

        request = self.context.get("request")
        user = request.user if request is not None else None
        if user is not None and user.is_authenticated and not user.is_staff:
            self._validate_non_staff_bounds(field, user)
        return attrs

    _ERR_RISK_TIER_CEILING = "Your GM level does not permit this risk tier."
    _ERR_VISIBILITY_OPEN = "Non-staff authors may not set visibility to open."
    _ERR_AVAILABILITY_RULE = "Non-staff authors may not set an availability rule."
    _ERR_BASE_WEIGHT = "Non-staff authors may not set a nonzero base_weight."

    def _story_scope_problem(self, scope: str) -> str | None:
        """A mission's scope is never wider than the scope of the story it belongs to (#4599)."""
        from world.societies.constants import impact_tier_rank  # noqa: PLC0415
        from world.stories.models import StoryScenario  # noqa: PLC0415

        if self.instance is None:
            return None
        stories = StoryScenario.objects.filter(template=self.instance).select_related("story")
        for link in stories:
            story_scope = link.story.scope
            if impact_tier_rank(scope) > impact_tier_rank(story_scope):
                return f"A mission cannot be wider than its story's scope, which is {story_scope}."
        return None

    def _validate_non_staff_bounds(
        self, field: Callable[[str, object], object], user: object
    ) -> None:
        """Cap a non-staff (GM-authored scenario) write at the safe defaults (#3565).

        A scenario is reached only through its beat, never the quest board --
        so a non-staff writer may never raise risk above their GM level's
        ceiling, flip visibility to OPEN, set a non-empty availability_rule,
        or draw front-door weight.
        """
        from world.gm.services import check_level_refusal, gm_max_impact_tier  # noqa: PLC0415
        from world.missions.permissions import max_risk_tier_for  # noqa: PLC0415
        from world.societies.constants import impact_tier_rank  # noqa: PLC0415

        errors: dict[str, str] = {}
        # Only a scope the writer sent is checked: an unchanged one is not theirs to answer for.
        sent_scope = self.initial_data.get("scope")
        if sent_scope is not None:
            scope = str(sent_scope)
            scope_cap = gm_max_impact_tier(user)
            if impact_tier_rank(scope) > impact_tier_rank(scope_cap):
                errors["scope"] = (
                    f"A GM's level does not permit missions wider than {scope_cap}. "
                    f"Missions up to {scope_cap} are allowed."
                )
            else:
                story_problem = self._story_scope_problem(scope)
                if story_problem:
                    errors["scope"] = story_problem
        risk_tier = int(field("risk_tier", 1))
        if risk_tier > max_risk_tier_for(user):
            errors["risk_tier"] = self._ERR_RISK_TIER_CEILING
        level_refusal = check_level_refusal(user, int(field("level_band_min", 0)))
        if level_refusal:
            errors["level_band_min"] = level_refusal
        if field("visibility", MissionVisibility.RESTRICTED) == MissionVisibility.OPEN:
            errors["visibility"] = self._ERR_VISIBILITY_OPEN
        if field("availability_rule", {}):
            errors["availability_rule"] = self._ERR_AVAILABILITY_RULE
        if field("base_weight", 0):
            errors["base_weight"] = self._ERR_BASE_WEIGHT
        if errors:
            raise serializers.ValidationError(errors)

    def validate_availability_rule(self, value: dict) -> dict:
        """Reject malformed predicate trees at author time (#870).

        Under visibility=eligibility the rule IS the audience gate, and a
        malformed tree (unknown leaf, missing/mistyped param, bad shape)
        doesn't fail at save — it crashes every later availability check
        that evaluates it. ``validate_predicate_tree`` ports the FE
        builder's checks server-side, plus param type checks against the
        same introspected leaf catalog the builder renders from.
        """
        from world.predicates.validation import validate_predicate_tree  # noqa: PLC0415

        errors = validate_predicate_tree(value)
        if errors:
            raise serializers.ValidationError(errors)
        return value

    def create(self, validated_data: dict) -> MissionTemplate:  # type: ignore[override]
        from django.db import IntegrityError, transaction  # noqa: PLC0415

        from world.missions.services.naming import next_available_name  # noqa: PLC0415

        original_name = validated_data["name"]
        validated_data["name"] = next_available_name(original_name, MissionTemplate.objects.all())
        try:
            # Wrap in a savepoint so that if the INSERT fails with
            # IntegrityError, any enclosing @transaction.atomic caller's
            # transaction is NOT poisoned ("current transaction is aborted").
            with transaction.atomic():
                return super().create(validated_data)  # type: ignore[return-value]
        except IntegrityError:
            # Concurrent create with the same name beat us between the
            # next_available_name SELECT and our INSERT. Recompute the
            # suffix (now seeing the just-committed row) and retry once.
            validated_data["name"] = next_available_name(
                original_name, MissionTemplate.objects.all()
            )
            return super().create(validated_data)  # type: ignore[return-value]


class _ActiveInstanceSerializer(serializers.Serializer):
    """One row in the template-detail footprint's ``active_instances`` list.

    Pure serialization — no model bound. Built by the detail view from
    the MissionInstance queryset; carries the bits the authoring tool
    needs at a glance (instance id, where the run sits, who's holding
    the contract). Not a ModelSerializer because the response shape is
    flattened across MissionInstance + MissionParticipant + ObjectDB.
    """

    instance_id = serializers.IntegerField()
    current_node_key = serializers.CharField(allow_null=True)
    contract_holder = serializers.CharField(allow_null=True)


class MissionTemplateDetailSerializer(MissionTemplateSerializer):
    """Detail response: list fields + §5 footprint.

    Adds:
    - ``lifetime_completions`` — count of MissionInstance rows in
      COMPLETE status for this template.
    - ``active_instances`` — list of currently-ACTIVE runs with their
      current node key + contract holder name.

    The authoring tool surfaces these so authors can see at a glance
    how their template is being consumed.
    """

    lifetime_completions = serializers.SerializerMethodField()
    active_instances = serializers.SerializerMethodField()

    class Meta(MissionTemplateSerializer.Meta):
        fields = [
            *MissionTemplateSerializer.Meta.fields,
            "lifetime_completions",
            "active_instances",
        ]

    def get_lifetime_completions(self, obj: MissionTemplate) -> int:
        return MissionInstance.objects.filter(template=obj, status=MissionStatus.COMPLETE).count()

    def get_active_instances(self, obj: MissionTemplate) -> list[dict]:
        """Flatten ACTIVE runs into the response — one row per instance.

        SharedMemoryModel identity map keeps current_node + participants
        FK-cached after the prefetch; the in-Python walk fires no extra
        queries beyond the prefetched ones.
        """
        from django.db.models import Prefetch  # noqa: PLC0415

        from world.missions.models import MissionParticipant  # noqa: PLC0415

        rows: list[dict] = []
        instances = (
            MissionInstance.objects.filter(template=obj, status=MissionStatus.ACTIVE)
            .select_related("current_node")
            .prefetch_related(
                Prefetch(
                    "participants",
                    queryset=MissionParticipant.objects.select_related("character"),
                    to_attr="cached_participants",
                ),
            )
            .order_by("pk")
        )
        for instance in instances:
            current_node_key = instance.current_node.key if instance.current_node else None
            contract_holder = None
            for participant in instance.cached_participants:
                if participant.is_contract_holder:
                    face = run_face(instance, participant.character, participant)
                    contract_holder = face.name if face is not None else None
                    break
            rows.append(
                {
                    "instance_id": instance.pk,
                    "current_node_key": current_node_key,
                    "contract_holder": contract_holder,
                }
            )
        return rows


# ---------------------------------------------------------------------------
# D2 editor CRUD serializers — one per nested model. ModelSerializer with
# all editable fields (plus the parent FK so create works through nested
# routes). Validation that depends on the WHOLE GRAPH (entry-node
# uniqueness, route-set completeness) lives in dedicated validate/
# actions (D2.validate) — these serializers only enforce single-row
# invariants the model's clean() already covers.
# ---------------------------------------------------------------------------


def _node_clean_fields(instance: MissionNode) -> dict:
    """Current persisted values ``MissionNode.clean()`` reads (#3568 partial-update probe)."""
    return {
        "template": instance.template,
        "is_entry": instance.is_entry,
        "conflict_mode": instance.conflict_mode,
        "joint_combine": instance.joint_combine,
        "joint_count": instance.joint_count,
        "location_mode": instance.location_mode,
        "target_area": instance.target_area,
        "track_successes": instance.track_successes,
        "track_failures": instance.track_failures,
        "track_success_target": instance.track_success_target,
        "track_failure_target": instance.track_failure_target,
        "track_success_beat_outcome": instance.track_success_beat_outcome,
        "track_failure_beat_outcome": instance.track_failure_beat_outcome,
    }


class MissionNodeSerializer(serializers.ModelSerializer):
    """Editor CRUD for MissionNode rows.

    ``allowed_riders`` exposes the consequence M2M as a list of PKs (the
    authoring UI passes them through unchanged). Editor layout fields
    (editor_x / editor_y) round-trip; flavor_text and its needs_rewrite
    sibling are both editable. ``location_mode``/``locations``/``target_area``
    round-trip the node's location gate (#885, #888). ``track_successes``/
    ``track_failures``/``track_success_target``/``track_failure_target``/
    ``track_success_beat_outcome``/``track_failure_beat_outcome`` author a
    progress track (#3568): 0/0 = not a track.
    """

    class Meta:
        model = MissionNode
        fields = [
            "id",
            "template",
            "key",
            "is_entry",
            "conflict_mode",
            "joint_combine",
            "joint_count",
            "allowed_riders",
            "deny_all_riders",
            "editor_x",
            "editor_y",
            "flavor_text",
            "flavor_text_needs_rewrite",
            "location_mode",
            "locations",
            "target_area",
            "track_successes",
            "track_failures",
            "track_success_target",
            "track_failure_target",
            "track_success_beat_outcome",
            "track_failure_beat_outcome",
        ]
        read_only_fields = ["id"]

    def validate_target_area(self, value: object) -> object:
        """target_area is only valid when location_mode is AREA."""
        location_mode = self._effective_location_mode()
        if value is not None and location_mode != NodeLocationMode.AREA:
            raise serializers.ValidationError(_ERR_TARGET_AREA_ONLY_AREA)
        return value

    def validate(self, attrs: dict) -> dict:
        """AREA mode requires a target_area; #3568 mirrors the rest of MissionNode.clean()
        (entry-uniqueness, JOINT coupling, track invariants) via a probe instance so a bad
        row surfaces as a 400 (``MissionGiverSerializer`` precedent) instead of the
        ``ValidationError`` ``MissionNode.save()`` raises going uncaught.
        """
        attrs = super().validate(attrs)
        location_mode = attrs.get("location_mode")
        if location_mode is None and self.instance is not None:
            location_mode = self.instance.location_mode
        if location_mode == NodeLocationMode.AREA and not attrs.get("target_area"):
            raise serializers.ValidationError({"target_area": _ERR_AREA_REQUIRES_TARGET_AREA})

        merged = {**({} if self.instance is None else _node_clean_fields(self.instance)), **attrs}
        probe = MissionNode(
            pk=self.instance.pk if self.instance is not None else None,
            template=merged.get("template"),
            is_entry=merged.get("is_entry", False),
            conflict_mode=merged.get("conflict_mode", ""),
            joint_combine=merged.get("joint_combine"),
            joint_count=merged.get("joint_count"),
            location_mode=merged.get("location_mode", NodeLocationMode.ANYWHERE),
            target_area=merged.get("target_area"),
            track_successes=merged.get("track_successes", 0),
            track_failures=merged.get("track_failures", 0),
            track_success_target=merged.get("track_success_target"),
            track_failure_target=merged.get("track_failure_target"),
            track_success_beat_outcome=merged.get("track_success_beat_outcome", ""),
            track_failure_beat_outcome=merged.get("track_failure_beat_outcome", ""),
        )
        try:
            probe.clean()
        except DjangoValidationError as exc:
            detail = exc.message_dict if hasattr(exc, "message_dict") else exc.messages
            raise serializers.ValidationError(detail) from exc
        return attrs

    def _effective_location_mode(self) -> str | None:
        """The location_mode in play, falling back to the instance on partial updates."""
        mode = self.initial_data.get("location_mode")
        if mode is None and self.instance is not None:
            return self.instance.location_mode
        return mode


class MissionOptionOpponentLineSerializer(PlacementFieldsMixin, serializers.ModelSerializer):
    """One authored opponent line on an ENCOUNTER option (#3565).

    ``id`` is writable-but-optional so ``MissionOptionSerializer.update()``
    can diff incoming rows against the option's existing lines by id --
    mirrors ``BeatOpponentLineSerializer`` (stories/serializers.py).
    """

    id = serializers.IntegerField(required=False)

    class Meta:
        model = MissionOptionOpponentLine
        fields = [
            "id",
            "creature_template",
            "count",
            "position_name",
            "order",
            "cause_override",
            "cause_margin_override",
            "organization",
            "organization_name",
            "drive_edits",
            "suppressed_faction_rules",
        ]


def _option_clean_fields(instance: MissionOption) -> dict:
    """Current persisted values ``MissionOption.clean()`` reads (#3568 partial-update probe)."""
    return {
        "node": instance.node,
        "option_kind": instance.option_kind,
        "source_kind": instance.source_kind,
        "encounter_risk_level": instance.encounter_risk_level,
        "opens_as_standoff": instance.opens_as_standoff,
        "authored_check_type": instance.authored_check_type,
        "authored_base_risk": instance.authored_base_risk,
        "authored_ic_framing": instance.authored_ic_framing,
        "branch_target": instance.branch_target,
        "challenge": instance.challenge,
        "required_act": instance.required_act,
        "opposition_sheet": instance.opposition_sheet,
        "opposition_check_type": instance.opposition_check_type,
    }


class MissionOptionSerializer(serializers.ModelSerializer):
    """Editor CRUD for MissionOption rows (authored or challenge-sourced).

    Both source_kind values are editable; consumer code distinguishes via
    the kind field (BRANCH vs CHECK). visibility_rule is a JSONField that
    rides through; the predicate-tree builder API (D5) is what authors
    actually use to write it. ``key`` is the stable per-node authoring key
    (#3565: also read by ``BeatSerializer.scenario.option_keys``).
    ``encounter_risk_level`` is required for ENCOUNTER options (model
    ``clean()`` enforces this). ``opponent_lines`` is a nested read-write
    child list -- create()/update() diff-sync it against the option's
    existing rows by id (add/edit/delete), same pattern as
    ``BeatSerializer.opponent_lines`` (stories/serializers.py:1011-1300).
    ``opposition_sheet``/``opposition_check_type`` (#3568) are CONTEST-only:
    the authored opposition whose passive rating is the difficulty.
    ``difficulty_word`` is read at the mission's level for an AUTHORED CHECK (#5405).
    """

    opponent_lines = MissionOptionOpponentLineSerializer(many=True, required=False)

    class Meta:
        model = MissionOption
        fields = [
            "id",
            "node",
            "order",
            "key",
            "option_kind",
            "source_kind",
            "encounter_risk_level",
            "opens_as_standoff",
            "visibility_rule",
            "authored_check_type",
            "authored_base_risk",
            "difficulty_word",
            "authored_ic_framing",
            "authored_ic_framing_needs_rewrite",
            "branch_target",
            "challenge",
            "opponent_lines",
            "opposition_sheet",
            "opposition_check_type",
            "required_act",
        ]
        read_only_fields = ["id"]

    def validate(self, attrs: dict) -> dict:
        """Mirror ``MissionOption.clean()`` (#3568 ruling 12 precedent; see
        ``MissionGiverSerializer``/``MissionNodeSerializer``): DRF's
        ModelSerializer skips ``clean()`` on ``save()``, so kind-pairing
        invariants (ENCOUNTER's risk level, CONTEST's opposition fields, a
        track node refusing ENCOUNTER/EXTERNAL_ACT, ...) would otherwise raise
        out of ``save()`` as an unhandled 500 instead of a 400.
        """
        attrs = super().validate(attrs)
        merged = {**({} if self.instance is None else _option_clean_fields(self.instance)), **attrs}
        probe = MissionOption(
            node=merged.get("node"),
            option_kind=merged.get("option_kind", ""),
            source_kind=merged.get("source_kind", ""),
            encounter_risk_level=merged.get("encounter_risk_level", ""),
            opens_as_standoff=merged.get("opens_as_standoff", False),
            authored_check_type=merged.get("authored_check_type"),
            authored_base_risk=merged.get("authored_base_risk", 0),
            authored_ic_framing=merged.get("authored_ic_framing", ""),
            branch_target=merged.get("branch_target"),
            challenge=merged.get("challenge"),
            required_act=merged.get("required_act", ""),
            opposition_sheet=merged.get("opposition_sheet"),
            opposition_check_type=merged.get("opposition_check_type"),
        )
        try:
            probe.clean()
        except DjangoValidationError as exc:
            detail = exc.message_dict if hasattr(exc, "message_dict") else exc.messages
            raise serializers.ValidationError(detail) from exc
        return attrs

    def create(self, validated_data: dict) -> MissionOption:  # type: ignore[override]
        opponent_lines_data = validated_data.pop("opponent_lines", [])
        option = super().create(validated_data)
        self._sync_opponent_lines(option, opponent_lines_data)
        return option

    def update(  # type: ignore[override]
        self, instance: MissionOption, validated_data: dict
    ) -> MissionOption:
        opponent_lines_data = validated_data.pop("opponent_lines", None)
        option = super().update(instance, validated_data)
        if opponent_lines_data is not None:
            self._sync_opponent_lines(option, opponent_lines_data)
        return option

    @staticmethod
    def _sync_opponent_lines(option: MissionOption, rows: list[dict]) -> None:
        """Diff *rows* against ``option``'s existing opponent lines by id.

        Same replace-by-diff semantics as ``BeatSerializer._sync_children``:
        a row carrying an id matching an existing child updates it in
        place; a row with no id (or an unrecognized one) creates a new row;
        any existing child whose id is absent from *rows* is deleted.
        """
        existing = {obj.pk: obj for obj in option.opponent_lines.all()}
        seen_ids: set[int] = set()
        for raw_row in rows:
            row = dict(raw_row)
            row_id = row.pop("id", None)
            placement = pop_placement_rows(row)
            child = existing.get(row_id) if row_id is not None else None
            if child is not None:
                for field_name, value in row.items():
                    setattr(child, field_name, value)
                child.save()
                seen_ids.add(row_id)
            else:
                child = MissionOptionOpponentLine.objects.create(option=option, **row)
            save_placement_rows(child, placement)
        stale_ids = set(existing) - seen_ids
        if stale_ids:
            MissionOptionOpponentLine.objects.filter(pk__in=stale_ids).delete()


_OUTCOME_TEXT_FIELD = "outcome_text"
_OUTCOME_TEXT_NEEDS_REWRITE_FIELD = "outcome_text_needs_rewrite"


class _ClearOutcomeRewriteOnEditMixin:
    """Auto-clear ``outcome_text_needs_rewrite`` when the text is rewritten (#941).

    The copy service flags cloned outcome text as needing a rewrite; that flag
    must clear once an author actually rewrites it (otherwise copied missions
    stay flagged forever). When an edit changes ``outcome_text`` and does NOT
    set the flag explicitly, we clear it. An explicit flag value is respected.
    """

    def update(self, instance, validated_data):
        if (
            _OUTCOME_TEXT_FIELD in validated_data
            and _OUTCOME_TEXT_NEEDS_REWRITE_FIELD not in self.initial_data
        ):
            validated_data[_OUTCOME_TEXT_NEEDS_REWRITE_FIELD] = False
        return super().update(instance, validated_data)


def _route_clean_fields(instance: MissionOptionRoute) -> dict:
    """Current persisted values ``MissionOptionRoute.clean()`` reads (#3568 probe)."""
    return {
        "option": instance.option,
        "target_node": instance.target_node,
        "is_random_set": instance.is_random_set,
        "beat_outcome": instance.beat_outcome,
    }


class MissionOptionRouteSerializer(_ClearOutcomeRewriteOnEditMixin, serializers.ModelSerializer):
    """Editor CRUD for MissionOptionRoute rows (one per outcome tier per option).

    ``beat_outcome`` (#3560, #3565) is terminal-routes-only: what a linked
    story beat records when the run ends here. Without it in this field
    list the Studio API could author a terminal route but never actually set
    the field ``world.missions.services.beat.beat_outcome_for_route`` reads --
    an authored FAILURE terminal (e.g. a BRANCH "fight" ending) would
    silently fall back to the tier-less-terminal default of SUCCESS.
    """

    class Meta:
        model = MissionOptionRoute
        fields = [
            "id",
            "option",
            "outcome_tier",
            "target_node",
            "is_random_set",
            "consequence",
            "outcome_text",
            "outcome_text_needs_rewrite",
            "beat_outcome",
        ]
        read_only_fields = ["id"]

    def validate(self, attrs: dict) -> dict:
        """Mirror ``MissionOptionRoute.clean()`` (#3568 ruling 12): unlike
        ``MissionNode``/``MissionOption``, ``MissionOptionRoute.save()`` never calls
        ``clean()`` at all, so without this both the pre-existing beat_outcome
        terminal-only rule (#3560/#3565) and the new track-route rule pass silently
        through the API instead of surfacing as a 400.
        """
        attrs = super().validate(attrs)
        merged = {**({} if self.instance is None else _route_clean_fields(self.instance)), **attrs}
        probe = MissionOptionRoute(
            option=merged.get("option"),
            target_node=merged.get("target_node"),
            is_random_set=merged.get("is_random_set", False),
            beat_outcome=merged.get("beat_outcome", ""),
        )
        try:
            probe.clean()
        except DjangoValidationError as exc:
            detail = exc.message_dict if hasattr(exc, "message_dict") else exc.messages
            raise serializers.ValidationError(detail) from exc
        return attrs


class MissionOptionRouteCandidateSerializer(
    _ClearOutcomeRewriteOnEditMixin, serializers.ModelSerializer
):
    """Editor CRUD for MissionOptionRouteCandidate (random-set rolls)."""

    class Meta:
        model = MissionOptionRouteCandidate
        fields = [
            "id",
            "route",
            "target_node",
            "weight",
            "consequence",
            "outcome_text",
            "outcome_text_needs_rewrite",
        ]
        read_only_fields = ["id"]


class MissionOptionRouteRewardSerializer(serializers.ModelSerializer):
    """Editor CRUD for reward lines attached to a route OR a candidate (XOR).

    Model-level CheckConstraint + clean() both enforce exactly-one-parent.
    DRF's ModelSerializer skips clean() by default, so we mirror the XOR
    check here as ``validate()`` to surface a clean 400 instead of letting
    the DB constraint raise IntegrityError → 500.
    """

    class Meta:
        model = MissionOptionRouteReward
        fields = [
            "id",
            "route",
            "candidate",
            "kind",
            "sink",
            "amount",
            "followon_offer",
            "followon_message",
            "followon_expiry_hours",
            "contract_holder_only",
        ]
        read_only_fields = ["id"]

    # Module-level constants for the XOR validation messages — avoid
    # inline string literals in raise statements (TRY003/EM101).
    _ERR_BOTH_NULL = "Exactly one of route or candidate must be set; both are null."
    _ERR_BOTH_SET = "Cannot set both route and candidate — pick one."
    _ERR_SUMMONS_NO_OFFER = "Required when sink=FOLLOW_ON_SUMMONS."
    _ERR_OFFER_WRONG_SINK = "May only be set when sink=FOLLOW_ON_SUMMONS."
    _ERR_NON_STAFF_SINK = (
        "Non-staff authors may only grant money, resonance, or legend point rewards."
    )
    _NON_STAFF_ALLOWED_SINKS = frozenset(
        {DeedRewardSink.MONEY, DeedRewardSink.RESONANCE, DeedRewardSink.LEGEND_POINTS}
    )

    def _patched(self, attrs: dict, field: str):
        """Read a field the way PATCH means it: what was sent, else what is stored."""
        value = attrs.get(field)
        if value is None and self.instance is not None:
            return getattr(self.instance, field)
        return value

    def _check_exactly_one_target(self, attrs: dict) -> None:
        """A reward hangs off a route or a candidate, never both and never neither."""
        route = self._patched(attrs, "route")
        candidate = self._patched(attrs, "candidate")
        if route is None and candidate is None:
            raise serializers.ValidationError(self._ERR_BOTH_NULL)
        if route is not None and candidate is not None:
            raise serializers.ValidationError(self._ERR_BOTH_SET)

    def _check_offer_matches_sink(self, attrs: dict, sink) -> None:
        """Mirror the model's clean() sink<->FK check, which DRF skips."""
        followon_offer = attrs.get(
            "followon_offer", self.instance.followon_offer_id if self.instance else None
        )
        if sink == DeedRewardSink.FOLLOW_ON_SUMMONS.value and followon_offer is None:
            raise serializers.ValidationError({"followon_offer": self._ERR_SUMMONS_NO_OFFER})
        if sink != DeedRewardSink.FOLLOW_ON_SUMMONS.value and followon_offer is not None:
            raise serializers.ValidationError({"followon_offer": self._ERR_OFFER_WRONG_SINK})

    def _check_sink_allowed(self, sink) -> None:
        """Non-staff authors may only reach the sinks on the allow-list."""
        request = self.context.get("request")
        user = request.user if request is not None else None
        is_non_staff = user is not None and user.is_authenticated and not user.is_staff
        if is_non_staff and sink not in self._NON_STAFF_ALLOWED_SINKS:
            raise serializers.ValidationError({"sink": self._ERR_NON_STAFF_SINK})

    def validate(self, attrs: dict) -> dict:
        self._check_exactly_one_target(attrs)
        sink = attrs.get("sink", self.instance.sink if self.instance else None)
        self._check_offer_matches_sink(attrs, sink)
        self._check_sink_allowed(sink)
        return attrs


# Mission giver editor surfaces moved to world.npc_services.* per #686.
# Trigger-based mission givers (ROOM_TRIGGER / ENVIRONMENTAL_DETAIL) still
# use MissionGiver; their editor will land with the trigger followup.


class MissionInstanceSerializer(serializers.ModelSerializer):
    """Staff-side serializer for MissionInstance (assign + remove surfaces).

    Read-only for the common fields; the staff-assign action wraps the
    `staff_assign_mission` service to populate these (so authors don't
    POST to this endpoint to create instances — assign is a deliberate
    operator gesture).
    """

    class Meta:
        model = MissionInstance
        fields = [
            "id",
            "template",
            "current_node",
            "status",
            "is_paused",
            "started_at",
            "completed_at",
            "source_beat",
            "target_project",
        ]
        read_only_fields = ["id", "started_at"]


class MissionCategorySerializer(serializers.ModelSerializer):
    """List + detail serializer for MissionCategory browse.

    Read-only resource exposed via MissionCategoryViewSet; categories
    are seeded via fixture/admin, not authored through the API.
    """

    class Meta:
        model = MissionCategory
        fields = ["id", "name", "description", "display_order"]
        read_only_fields = ["id"]


class OutcomeTierSerializer(serializers.ModelSerializer):
    """A check outcome tier an authored route can key on (read-only, #4558).

    ``rolled_by_checks`` is true when a result chart names the tier, so a CHECK or
    CONTEST roll can land on it; a tier only an encounter mapping names is false.
    """

    rolled_by_checks = serializers.BooleanField(read_only=True)

    class Meta:
        model = CheckOutcome
        fields = ["id", "name", "success_level", "rolled_by_checks"]
        read_only_fields = fields


class GraphProblemSerializer(serializers.Serializer):
    """One graph-check problem; ``node``/``option``/``route`` are ids or null."""

    kind = serializers.CharField()
    message = serializers.CharField()
    node = serializers.IntegerField(source="node_id", allow_null=True)
    option = serializers.IntegerField(source="option_id", allow_null=True)
    route = serializers.IntegerField(source="route_id", allow_null=True)
    missing_tiers = serializers.ListField(child=serializers.CharField())


class GraphCheckSerializer(serializers.Serializer):
    """Response shape of ``GET templates/<pk>/graph-check/``."""

    problems = GraphProblemSerializer(many=True)


class MissionGiverSerializer(serializers.ModelSerializer):
    """Staff CRUD for trigger-based MissionGiver rows (#729).

    Covers the two surviving GiverKind variants (ROOM_TRIGGER,
    ENVIRONMENTAL_DETAIL). ``templates`` is a flat M2M draw pool — each
    template self-gates at draw time via its own ``availability_rule``
    (Option A), so there are no per-attachment overrides here.
    """

    is_publishable = serializers.BooleanField(read_only=True)

    class Meta:
        model = MissionGiver
        fields = [
            "id",
            "name",
            "giver_kind",
            "target",
            "org",
            "is_active",
            "templates",
            "is_publishable",
        ]
        read_only_fields = ["id", "is_publishable"]

    def validate(self, attrs: dict) -> dict:
        """Run the model's (kind, target) typeclass check so a bad pairing is a
        400, not a 500 raised from ``save()``."""
        merged = {**({} if self.instance is None else _instance_attrs(self.instance)), **attrs}
        probe = MissionGiver(
            name=merged.get("name", ""),
            giver_kind=merged.get("giver_kind", ""),
            target=merged.get("target"),
            org=merged.get("org"),
            is_active=merged.get("is_active", True),
        )
        try:
            probe.clean()
        except DjangoValidationError as exc:
            detail = exc.message_dict if hasattr(exc, "message_dict") else exc.messages
            raise serializers.ValidationError(detail) from exc
        return attrs


def _instance_attrs(instance: MissionGiver) -> dict:
    """Current persisted field values for a partial-update clean() probe."""
    return {
        "name": instance.name,
        "giver_kind": instance.giver_kind,
        "target": instance.target,
        "org": instance.org,
        "is_active": instance.is_active,
    }


# ---------------------------------------------------------------------------
# #885 player journal/beat surface — read-only serializers over the frozen
# dataclasses from services.journal / services.play (never model-bound; the
# service layer owns the shapes).
# ---------------------------------------------------------------------------


class JournalDeedSerializer(serializers.Serializer):
    """Read-only mirror of :class:`world.missions.types.JournalDeed`."""

    node_key = serializers.CharField()
    option_id = serializers.IntegerField()
    outcome_name = serializers.CharField(allow_null=True)
    applied_at = serializers.DateTimeField()


class PendingMissionInviteSerializer(serializers.Serializer):
    """A pending mission invite addressed to the viewer's persona (#2049)."""

    invite_id = serializers.IntegerField()
    instance_id = serializers.IntegerField()
    template_name = serializers.CharField()
    invited_as = serializers.CharField()


class JournalEntrySerializer(serializers.Serializer):
    """Read-only mirror of :class:`world.missions.types.JournalEntry`."""

    instance_id = serializers.IntegerField()
    template_name = serializers.CharField()
    status = serializers.CharField()
    current_node_key = serializers.CharField(allow_null=True)
    is_contract_holder = serializers.BooleanField()
    deeds = JournalDeedSerializer(many=True)
    summary = serializers.CharField(allow_blank=True)
    epilogue = serializers.CharField(allow_blank=True)
    current_node_flavor = serializers.CharField(allow_blank=True)
    compass_rooms = serializers.ListField(child=serializers.CharField())
    compass_anywhere = serializers.BooleanField()
    pending_invites = serializers.SerializerMethodField()
    participant_count = serializers.IntegerField()
    tale = serializers.CharField(allow_null=True)
    can_tell_tale = serializers.BooleanField()
    last_unseen_count = serializers.IntegerField(read_only=True)
    report_to = serializers.ListField(child=serializers.CharField())

    @extend_schema_field(PendingMissionInviteSerializer(many=True))
    def get_pending_invites(self, obj: object) -> list[dict]:
        invites = obj.pending_invites  # type: ignore[attr-defined]
        return PendingMissionInviteSerializer(invites, many=True).data if invites else []


class KindledFeedSerializer(serializers.Serializer):
    """Read-only mirror of :class:`world.missions.types.KindledFeed` (#5124)."""

    resonance_name = serializers.CharField()
    strength_name = serializers.CharField()
    reason = serializers.CharField()


class BeatOptionSerializer(serializers.Serializer):
    """Read-only mirror of :class:`world.missions.types.BeatOption`."""

    option_id = serializers.IntegerField()
    approach_id = serializers.IntegerField(allow_null=True)
    label = serializers.CharField()
    kind = serializers.CharField()
    check_type_name = serializers.CharField(allow_null=True)
    base_risk = serializers.IntegerField()
    reasons = serializers.ListField(child=serializers.CharField(), read_only=True)
    # #4333: the option rolls a check, so a being's favor may be invoked on it.
    rolls_check = serializers.BooleanField()
    # #5124: the kindled resonances taking this option would feed (the viewer's own options).
    feeds = KindledFeedSerializer(many=True, read_only=True)
    # #5373: the option's check as its roller will roll it; null when nothing rolls.
    check_card = CheckCardSerializer(allow_null=True)


class TrackViewSerializer(serializers.Serializer):
    """Read-only mirror of :class:`world.missions.types.TrackView` (#3568).

    Counts only - no opposition sheet, no check type, no difficulty number
    reaches the player payload (the leak boundary is enforced upstream in
    ``services.play._track_view``, not here).
    """

    successes = serializers.IntegerField()
    needed = serializers.IntegerField()
    failures = serializers.IntegerField()
    allowed = serializers.IntegerField()


class BeatViewSerializer(serializers.Serializer):
    """Read-only mirror of :class:`world.missions.types.BeatView`."""

    instance_id = serializers.IntegerField()
    template_name = serializers.CharField()
    node_key = serializers.CharField()
    flavor_text = serializers.CharField(allow_blank=True)
    options = BeatOptionSerializer(many=True)
    is_paused = serializers.BooleanField()
    track = TrackViewSerializer(allow_null=True)
    # Always sent; optional in the schema, where a missing value reads as False.
    waits_for_act = serializers.BooleanField(required=False)
    act_asked = serializers.CharField(required=False, allow_blank=True)


class BeatInvocationSerializer(serializers.Serializer):
    """Read-only mirror of :class:`world.missions.types.BeatInvocation` (#4333).

    The acting player's own view: their call line, the outcome line, the bonus's size word and the
    favor roll's check line (the fields of ``CheckLineSerializer``). Never the d100 roll.
    """

    call_line = serializers.CharField()
    outcome_line = serializers.CharField()
    bonus_size = serializers.CharField(allow_blank=True)
    bonus_label = serializers.CharField(allow_blank=True)
    check_line = serializers.SerializerMethodField()

    @extend_schema_field(CheckLineSerializer())
    def get_check_line(self, obj: object) -> dict:
        return obj.check_line  # type: ignore[attr-defined]


class ResolvedBeatSerializer(serializers.Serializer):
    """Read-only mirror of :class:`world.missions.types.ResolvedBeat`."""

    instance_id = serializers.IntegerField()
    outcome_name = serializers.CharField(allow_null=True)
    story_text = serializers.CharField()
    is_terminal = serializers.BooleanField()
    # SerializerMethodField rather than a nested allow_null serializer —
    # DRF nested to_representation does not accept None.
    next_beat = serializers.SerializerMethodField()
    epilogue = serializers.CharField(allow_blank=True)
    invocation = serializers.SerializerMethodField()
    check_line = serializers.SerializerMethodField()

    @extend_schema_field(CheckLineSerializer(allow_null=True))
    def get_check_line(self, obj: object) -> dict | None:
        return obj.check_line  # type: ignore[attr-defined]

    @extend_schema_field(BeatViewSerializer(allow_null=True))
    def get_next_beat(self, obj: object) -> dict | None:
        beat = obj.next_beat  # type: ignore[attr-defined]
        return BeatViewSerializer(beat).data if beat is not None else None

    @extend_schema_field(BeatInvocationSerializer(allow_null=True))
    def get_invocation(self, obj: object) -> dict | None:
        invocation = obj.invocation  # type: ignore[attr-defined]
        return BeatInvocationSerializer(invocation).data if invocation is not None else None


class InvokeRequestFields(serializers.Serializer):
    """The optional Call on favor choice a check request carries (#4333).

    Eligibility (favor above zero, a use left this week) is checked by the play
    service, which answers with the reason.
    """

    invoke_being_id = serializers.IntegerField(
        required=False, allow_null=True, min_value=1, default=None
    )
    invoke_line = serializers.CharField(
        max_length=FAVOR_INVOCATION_LINE_MAX_LENGTH, required=False, allow_blank=True, default=""
    )

    def invoke_choice(self) -> InvocationChoice | None:
        """The validated choice, or None when no being was named."""
        from world.worship.types import InvocationChoice  # noqa: PLC0415

        being_id = self.validated_data.get("invoke_being_id")
        if being_id is None:
            return None
        return InvocationChoice(being_id=being_id, player_line=self.validated_data["invoke_line"])


class BeatResolveRequestSerializer(InvokeRequestFields):
    """POST body for the #885 resolve endpoint."""

    option_id = serializers.IntegerField(min_value=1)
    approach_id = serializers.IntegerField(required=False, allow_null=True, min_value=1)
    # #5381: what the character says this step's roll is about, and a reverie to spend on
    # it: the same three fields as every roll path. The view checks the entries are the
    # character's own and active.
    tag_goal_id = serializers.IntegerField(required=False, allow_null=True, default=None)
    tag_quirk_id = serializers.IntegerField(required=False, allow_null=True, default=None)
    spend_reverie = serializers.BooleanField(required=False, default=False)


class MissionAbandonResultSerializer(serializers.Serializer):
    """Result of the #1023 abandon endpoint — the run's id and new status."""

    id = serializers.IntegerField(read_only=True)
    status = serializers.CharField(read_only=True)


class MissionReportRequestSerializer(serializers.Serializer):
    """POST body for the #1753 report endpoint (#3040 — was unvalidated raw dict access)."""

    style = serializers.ChoiceField(choices=ReportStyle.choices)


class MissionReportResultSerializer(serializers.Serializer):
    """Result of the #1753 report endpoint — run id/status, chosen style, check outcomes."""

    id = serializers.IntegerField(read_only=True)
    status = serializers.CharField(read_only=True)
    style = serializers.CharField(read_only=True)
    embellish_success = serializers.BooleanField(read_only=True, allow_null=True)
    dodge_success = serializers.BooleanField(read_only=True, allow_null=True)
    money = serializers.IntegerField(read_only=True)


class GroupBallotStateSerializer(serializers.Serializer):
    """Read-only mirror of :class:`world.missions.types.GroupBallotState` (#1036)."""

    participant_id = serializers.IntegerField()
    character_name = serializers.CharField()
    picked_option_id = serializers.IntegerField(allow_null=True)
    voted_option_id = serializers.IntegerField(allow_null=True)


class GroupMemberStateSerializer(serializers.Serializer):
    """Read-only mirror of :class:`world.missions.types.GroupMemberState` (#5786)."""

    participant_id = serializers.IntegerField()
    character_name = serializers.CharField()
    answer = serializers.ChoiceField(choices=GroupAnswer.choices)


class SupportMoveSerializer(serializers.Serializer):
    """One way to help at a group beat (#5786).

    A move that is only a rumor to the reader is sent as its ``rumor_text`` and no other field:
    they do not qualify for it, so what it is and what it rolls stay unknown. Any other move
    has every field but ``rumor_text``.
    """

    source_kind = serializers.CharField(required=False)
    source_id = serializers.IntegerField(required=False)
    label = serializers.CharField(required=False)
    flavor = serializers.CharField(required=False, allow_blank=True)
    check_card = CheckCardSerializer(required=False)
    casts = serializers.CharField(required=False, allow_blank=True)
    rumor_text = serializers.CharField(required=False)

    def to_representation(self, instance: SupportMove) -> dict[str, Any]:
        if instance.rumored:
            return {"rumor_text": instance.rumor_text}
        data = super().to_representation(instance)
        data.pop("rumor_text", None)
        return data


class SupportDeclarationSerializer(serializers.Serializer):
    """Help given at this visit of the beat, as the whole group reads it (#5786)."""

    participant_id = serializers.IntegerField()
    character_name = serializers.CharField()
    label = serializers.CharField()
    outcome_name = serializers.CharField(allow_null=True)


class GroupBeatViewSerializer(serializers.Serializer):
    """Read-only mirror of :class:`world.missions.types.GroupBeatView` (#1036)."""

    instance_id = serializers.IntegerField()
    node_key = serializers.CharField()
    flavor_text = serializers.CharField(allow_blank=True)
    conflict_mode = serializers.CharField()
    phase = serializers.CharField()
    options = BeatOptionSerializer(many=True)
    members = GroupMemberStateSerializer(many=True)
    asks_reader = serializers.BooleanField()
    support_moves = SupportMoveSerializer(many=True)
    declared_supports = SupportDeclarationSerializer(many=True)
    expires_at = serializers.CharField(allow_null=True)
    is_paused = serializers.BooleanField()
    track = TrackViewSerializer(allow_null=True)
    # Always sent; optional in the schema, where a missing value reads as False.
    waits_for_act = serializers.BooleanField(required=False)
    act_asked = serializers.CharField(required=False, allow_blank=True)


class GroupBeatResultSerializer(serializers.Serializer):
    """Mirror of :class:`world.missions.types.GroupBeatResult` (#1036).

    Exactly one of ``group_beat`` / ``resolved`` is set. Both use a
    SerializerMethodField because DRF nested ``to_representation`` rejects None.
    """

    group_beat = serializers.SerializerMethodField()
    resolved = serializers.SerializerMethodField()

    @extend_schema_field(GroupBeatViewSerializer(allow_null=True))
    def get_group_beat(self, obj: object) -> dict | None:
        view = obj.group_beat  # type: ignore[attr-defined]
        return GroupBeatViewSerializer(view).data if view is not None else None

    @extend_schema_field(ResolvedBeatSerializer(allow_null=True))
    def get_resolved(self, obj: object) -> dict | None:
        resolved = obj.resolved  # type: ignore[attr-defined]
        return ResolvedBeatSerializer(resolved).data if resolved is not None else None


class GroupPickRequestSerializer(InvokeRequestFields):
    """POST body for the #1036 group-pick endpoint."""

    option_id = serializers.IntegerField(min_value=1)
    approach_id = serializers.IntegerField(required=False, allow_null=True, min_value=1)


class GroupVoteRequestSerializer(serializers.Serializer):
    """POST body for the #1036 group-vote endpoint."""

    option_id = serializers.IntegerField(min_value=1)


class SupportDeclareRequestSerializer(serializers.Serializer):
    """POST body for the #2046 support-declare endpoint."""

    source_kind = serializers.ChoiceField(choices=["pattern", "gem"])
    source_id = serializers.IntegerField(min_value=1)


class MissionInviteRequestSerializer(serializers.Serializer):
    """POST body for the #887 invite endpoint.

    The invitee is named by ``invitee_persona_id``, the face in the room, or by
    ``invitee_character_id``, which does not reach a character showing a face other than
    their primary one unless the inviter knows who that is (#5403). The face wins when
    both are sent.
    """

    invitee_character_id = serializers.IntegerField(min_value=1, required=False)
    invitee_persona_id = serializers.IntegerField(min_value=1, required=False)


class MissionInviteRespondSerializer(serializers.Serializer):
    """POST body for the #887 respond endpoint.

    ``invite_id`` is the ``MissionInvite`` pk; ``response`` is the literal
    ``"accept"`` or ``"decline"``.
    """

    invite_id = serializers.IntegerField(min_value=1)
    response = serializers.ChoiceField(choices=["accept", "decline"])


class MissionInviteResultSerializer(serializers.Serializer):
    """Result of the #887 invite/respond endpoints."""

    invite_id = serializers.IntegerField(read_only=True)
    response = serializers.CharField(read_only=True)
    instance_id = serializers.IntegerField(read_only=True)


class TaleRequestSerializer(serializers.Serializer):
    """POST body for the tale endpoint (#2047)."""

    text = serializers.CharField(allow_blank=False, max_length=5000)


# ---------------------------------------------------------------------------
# #2044 board postings + take — player-scoped serializers over the frozen
# BoardPosting dataclass from services.boards.
# ---------------------------------------------------------------------------


class BoardPostingSerializer(serializers.Serializer):
    """One eligible posting on a board (preview row)."""

    template_id = serializers.IntegerField(read_only=True)
    name = serializers.CharField(read_only=True)
    summary = serializers.CharField(allow_blank=True, read_only=True)


class BoardTakeRequestSerializer(serializers.Serializer):
    """POST body for the board take endpoint."""

    template_id = serializers.IntegerField(min_value=1)


class OpportunityRowSerializer(serializers.Serializer):
    """One discovery row — name, summary, pointer, source flavor."""

    name = serializers.CharField(read_only=True)
    summary = serializers.CharField(allow_blank=True, read_only=True)
    pointer = serializers.CharField(read_only=True)
    source_flavor = serializers.CharField(read_only=True)


class OpportunitiesSerializer(serializers.Serializer):
    """The three-group discovery view (here/nearby/your-organizations)."""

    here = OpportunityRowSerializer(many=True, read_only=True)
    nearby = OpportunityRowSerializer(many=True, read_only=True)
    your_organizations = OpportunityRowSerializer(many=True, read_only=True)
