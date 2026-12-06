"""Serializers for scene action requests."""

from __future__ import annotations

from dataclasses import asdict
from typing import TYPE_CHECKING, Any

from django.db.models.manager import BaseManager
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from actions.registry import get_action
from actions.serializers import CastPreviewSerializer, CastResonanceOptionSerializer
from world.checks.display import CheckCard, describe_check, pool_rows
from world.checks.serializers import CheckCardSerializer
from world.combat.cast_seed import encounter_requiring_risk_acknowledgement
from world.fatigue.constants import EffortLevel
from world.magic.constants import MAX_RESONANCE_BURN, PlaceCardStyle
from world.magic.models.techniques import Technique
from world.magic.serializers import (
    TechniqueEffectSummarySerializer,
    TechniqueFormSerializer,
)
from world.magic.services.cast_resonance_options import cast_resonance_options
from world.magic.services.hostility import is_technique_hostile
from world.magic.services.technique_forms import (
    available_technique_forms,
    base_technique_form,
)
from world.magic.services.technique_personalization import hold_display_name
from world.magic.specialization.services import ALT_RESONANCE_UNSET, SHEET_UNSET
from world.roster.services.npc_lending import current_player_ids
from world.scenes.action_constants import (
    ACTION_AIM_MAX_LENGTH,
    ActionDelivery,
    ActionRequestStatus,
    BoonKind,
    BoonSumTier,
    ConsentDecision,
    DifficultyChoice,
)
from world.scenes.action_models import SceneActionRequest, SceneActionTarget
from world.scenes.action_services import (
    _pc_resists,
    _social_check_contributions,
    _technique_modifier_collector,
    request_is_resist_only,
)
from world.worship.constants import FAVOR_INVOCATION_LINE_MAX_LENGTH

if TYPE_CHECKING:
    from world.scenes.models import Persona, Scene


def _action_display_name(action_key: str) -> str:
    """The registry's player-facing name for an action, the one its buttons show (#5363).

    An unregistered key (an authored social action) has no registry name and shows as sent.
    """
    action = get_action(action_key)
    return action.name if action is not None else action_key


def _cap_fury_by_provocation(attrs: dict) -> dict:
    """Reject a fury_commitment that exceeds the initiator's strength cap, or that
    a character with no engagement declares (Fury needs something at stake, #4738).

    Declaring Fury again while already Berserk is allowed: each declaration surrenders
    control again and buys again. Mirrors _cap_strain_by_anima for the fury lever.
    """
    from world.magic.models import FuryTier  # noqa: PLC0415
    from world.scenes.models import Persona  # noqa: PLC0415

    fury_commitment_id = attrs.get("fury_commitment_id")
    if not fury_commitment_id:
        return attrs

    # Fury is a technique-cast-only lever: reject if no technique is declared.
    # (SceneActionRequestCreateSerializer exposes technique_id; TechniqueCastCreateSerializer
    # always has technique_id — so the guard is the same for both callers.)
    if not attrs.get("technique_id"):
        raise serializers.ValidationError(
            {"fury_commitment_id": "Fury can only be declared on technique-enhanced actions."}
        )

    fury_resonance_id = attrs.get("fury_resonance_id")
    if not fury_resonance_id:
        raise serializers.ValidationError(
            {"fury_resonance_id": "fury_resonance is required when fury_commitment is declared."}
        )

    try:
        tier = FuryTier.objects.get(pk=fury_commitment_id)
    except FuryTier.DoesNotExist:
        raise serializers.ValidationError({"fury_commitment_id": "Unknown FuryTier."}) from None

    initiator_persona_id = attrs["initiator_persona"]
    try:
        persona = Persona.objects.select_related("character_sheet__character").get(
            pk=initiator_persona_id
        )
    except Persona.DoesNotExist:
        raise serializers.ValidationError(
            {"fury_commitment_id": "Initiator persona not found."}
        ) from None

    from world.magic.models import Resonance  # noqa: PLC0415

    try:
        resonance = Resonance.objects.get(pk=fury_resonance_id)
    except Resonance.DoesNotExist:
        raise serializers.ValidationError({"fury_resonance_id": "Resonance not found."}) from None

    character = persona.character_sheet.character

    from world.magic.services.fury import NO_ENGAGEMENT_MESSAGE, give_in_refusal  # noqa: PLC0415
    from world.mechanics.engagement import CharacterEngagement  # noqa: PLC0415

    # Fury's trade lands on the engagement (#4738): with nothing at stake there is
    # nothing to surrender control to.
    if not CharacterEngagement.objects.filter(character_id=persona.character_sheet_id).exists():
        raise serializers.ValidationError({"fury_commitment_id": NO_ENGAGEMENT_MESSAGE})

    refusal = give_in_refusal(character, resonance, tier)
    if refusal is not None:
        raise serializers.ValidationError({"fury_commitment_id": refusal})

    return attrs


def _cap_strain_by_anima(attrs: dict) -> dict:
    """Reject a strain_commitment that exceeds the initiator's available anima.

    Shared by the create + cast serializers. Looks up the
    Persona → CharacterSheet → character → CharacterAnima chain; a missing anima
    row means cap 0 (any non-zero strain rejects). Done in the serializer (not
    the view) per the validation-in-serializer rule.
    """
    from world.magic.models import CharacterAnima  # noqa: PLC0415
    from world.scenes.models import Persona  # noqa: PLC0415

    strain = attrs.get("strain_commitment", 0) or 0
    if strain <= 0:
        return attrs

    initiator_persona_id = attrs["initiator_persona"]
    try:
        persona = Persona.objects.select_related("character_sheet__character").get(
            pk=initiator_persona_id
        )
    except Persona.DoesNotExist:
        raise serializers.ValidationError(
            {"strain_commitment": "Initiator persona not found."}
        ) from None

    try:
        cap = CharacterAnima.objects.get(character=persona.character_sheet).current
    except CharacterAnima.DoesNotExist:
        cap = 0

    if strain > cap:
        raise serializers.ValidationError(
            {"strain_commitment": f"Strain commitment ({strain}) exceeds available anima ({cap})."}
        )

    return attrs


class CastPullRequestSerializer(serializers.Serializer):
    """Nested pull declaration on the cast endpoint (#854)."""

    tier = serializers.IntegerField(min_value=1, max_value=3)
    thread_ids = serializers.ListField(
        child=serializers.IntegerField(),
        allow_empty=False,
        max_length=20,
    )
    payers = serializers.DictField(
        child=serializers.IntegerField(),
        required=False,
        default=dict,
        help_text=(
            "Thread id -> the id of the resonance paying for that thread (#5123); a thread "
            "left out is paid by its leading resonance."
        ),
    )


class BurnPartRequestSerializer(serializers.Serializer):
    """One resonance she burns into a cast, and how many points of it (#5347)."""

    resonance_id = serializers.IntegerField()
    points = serializers.IntegerField(min_value=0, max_value=MAX_RESONANCE_BURN)


class CastPullWithBurnRequestSerializer(CastPullRequestSerializer):
    """The cast endpoint's pull, which may also burn resonance for strain (#4736, #5347).

    The burn lives inside the pull, so a burn without a pull cannot be sent. It is a list
    of parts, one per resonance, any resonance she holds, each named once.
    """

    burn = BurnPartRequestSerializer(many=True, required=False, default=list)


def _validate_pull_declaration(attrs: dict, *, hostile_check: bool = False) -> dict:
    """Resolve + validate a declared pull against the initiator's sheet.

    Attaches resolved instances to attrs["pull"]["threads"|"burn_parts"] so the
    view can build a CastPullDeclaration without re-querying. The threads may mix
    resonances; each is paid from its own (#5066). Affordability and
    anchor-involvement stay with spend_resonance_for_pull at charge time.

    Core ID→instance resolution is delegated to
    ``world.combat.pull_helpers.build_cast_pull_declaration`` (the single resolver)
    so there is no duplicate logic here.  The ``ValidationError`` mapping lives here
    at the serializer boundary (per the anti-reinvention rule: MagicError inside the
    helper; ValidationError only at the DRF surface).

    Args:
        attrs: The serializer attrs dict (must contain ``pull`` and
            ``initiator_persona``; ``technique_id`` when ``hostile_check``).
        hostile_check: When True (cast path), reject hostile techniques and
            require ``technique_id``. When False (social path), skip both.

    Raises:
        serializers.ValidationError: On an ownership mismatch, a burn naming an unknown
            or repeated resonance, unknown technique, hostile technique (cast path only), or
            unknown persona.
    """
    from world.combat.pull_helpers import build_cast_pull_declaration  # noqa: PLC0415
    from world.magic.exceptions import (  # noqa: PLC0415
        InvalidImbueAmount,
        ResonanceBurnInvalid,
    )
    from world.scenes.models import Persona  # noqa: PLC0415

    pull = attrs["pull"]

    if hostile_check:
        try:
            technique = Technique.objects.select_related("effect_type").get(
                pk=attrs["technique_id"]
            )
        except Technique.DoesNotExist:
            raise serializers.ValidationError({"technique_id": "Unknown technique."}) from None
        if is_technique_hostile(technique):
            msg = "Pulls cannot be declared on hostile casts — combat owns that flow."
            raise serializers.ValidationError({"pull": msg})

    try:
        persona = Persona.objects.get(pk=attrs["initiator_persona"])
    except Persona.DoesNotExist:
        raise serializers.ValidationError({"initiator_persona": "Unknown persona."}) from None

    try:
        declaration = build_cast_pull_declaration(
            persona.character_sheet_id,
            tier=pull["tier"],
            thread_ids=pull["thread_ids"],
            burn=tuple((part["resonance_id"], part["points"]) for part in pull.get("burn", ())),
            payer_ids=pull.get("payers"),
        )
    except (InvalidImbueAmount, ResonanceBurnInvalid) as exc:
        raise serializers.ValidationError({"pull": exc.user_message}) from exc

    pull["threads"] = list(declaration.threads)
    pull["payer_map"] = dict(declaration.payers)
    pull["burn_parts"] = declaration.burn_parts
    return attrs


def _validate_cast_pull(attrs: dict) -> dict:
    """Cast-specific wrapper: validates the pull with the hostile-technique check.

    Delegates to ``_validate_pull_declaration(hostile_check=True)``.
    """
    return _validate_pull_declaration(attrs, hostile_check=True)


class TechniqueCastCreateSerializer(serializers.Serializer):
    """Validate input for the standalone technique cast endpoint."""

    scene = serializers.IntegerField()
    initiator_persona = serializers.IntegerField()
    technique_id = serializers.IntegerField()
    target_persona = serializers.IntegerField(required=False, allow_null=True)
    # FILTERED_GROUP casts supply an explicit subset of target persona IDs.
    # The intersection with the technique's eligible scene-set is computed server-side
    # by resolve_targets. Omit for SELF / SINGLE / AREA techniques.
    target_persona_ids = serializers.ListField(
        child=serializers.IntegerField(),
        required=False,
        allow_null=True,
        allow_empty=False,
    )
    strain_commitment = serializers.IntegerField(min_value=0, required=False, default=0)
    fury_commitment_id = serializers.IntegerField(required=False, allow_null=True, default=None)
    fury_resonance_id = serializers.IntegerField(required=False, allow_null=True, default=None)
    pull = CastPullWithBurnRequestSerializer(required=False, allow_null=True)
    use_base_form = serializers.BooleanField(required=False, default=False)
    # #2901: telnet has offered `variant=<resonance>` since #1619, but the web
    # request carried only `use_base_form` — so a multi-resonance caster could
    # reach the base form or the default form from a browser and nothing else.
    # The Action kwarg already existed (actions/definitions/cast.py); this is the
    # wire field that was missing, and the cast list's `forms` payload is
    # unusable without it.
    preferred_resonance_id = serializers.IntegerField(required=False, allow_null=True, default=None)
    cast_openly = serializers.BooleanField(required=False, default=False)
    # #3573: the caster's explicit consent to hold a ward-bearing cast's protective
    # condition alive past zero anima via Soulfray. Defaults False (unconsented) -
    # request_technique_cast's own confirm_soulfray_risk defaults True on the web
    # path (the telnet-only soulfray halt/accept flow must not block web casts), so
    # without this field every web-cast ward was silently stamped consented. The
    # view passes this explicitly into request_technique_cast's soulfray_consented
    # kwarg so it no longer derives from confirm_soulfray_risk on the web path.
    soulfray_consented = serializers.BooleanField(required=False, default=False)
    # #5381: what the caster says this cast is about, and a reverie to spend on it: the
    # same three fields as every roll path.
    tag_goal_id = serializers.IntegerField(required=False, allow_null=True, default=None)
    tag_quirk_id = serializers.IntegerField(required=False, allow_null=True, default=None)
    spend_reverie = serializers.BooleanField(required=False, default=False)

    def validate(self, attrs: dict) -> dict:
        """Cap strain by anima; cap fury by provocation; validate pull (#854)."""
        attrs = _cap_strain_by_anima(attrs)
        attrs = _cap_fury_by_provocation(attrs)
        if attrs.get("pull"):
            attrs = _validate_cast_pull(attrs)
        return attrs


class CastableTechniqueSerializer(serializers.Serializer):
    """Serializes a Technique for the castable-techniques list endpoint.

    Takes ``Technique`` rows — which is what ``castable_technique_links_for_sheet``,
    its only source, returns. ``get_hostile`` and ``get_target_spec`` used to
    carry a ``CharacterTechnique`` branch as well, but neither could ever run:
    the declared ``name`` / ``anima_cost`` / ``tier`` fields raise on a link long
    before a method field is reached. Dropped rather than left claiming support
    that was never there (#2898).
    """

    id = serializers.IntegerField()
    # #4099: the owner's own name for the technique, else the catalog's.
    name = serializers.SerializerMethodField()
    # #4099: the catalog ``Technique.name`` — the only lookup key, shown so the
    # owner can tell their own name apart from what everyone else calls it.
    catalog_name = serializers.CharField(source="name")
    # #2898: this list dropped the description entirely, so the same technique a
    # player chose by its prose was unrecognisable in the cast list.
    # #4099 fix round 1: the owner's own description, else the catalog's — telnet
    # already showed the custom one (``_castable_listing``), this closed the gap.
    description = serializers.SerializerMethodField()
    anima_cost = serializers.IntegerField()
    tier = serializers.IntegerField()
    intensity = serializers.IntegerField()
    control = serializers.IntegerField()
    hostile = serializers.SerializerMethodField()
    target_type = serializers.CharField()
    reach = serializers.CharField()
    target_spec = serializers.SerializerMethodField()
    effect_summary = serializers.SerializerMethodField()
    forms = serializers.SerializerMethodField()
    # #5231: the resonances a cast may be worked in, beside (never inside) the forms.
    resonance_options = serializers.SerializerMethodField()
    # #3573: flat reactive anima fee of the technique's protective condition, or
    # None when the technique carries no protective reactive-trigger handler.
    # Lets the standalone-cast UI offer a Soulfray consent toggle up front, the
    # same fee PlayerAction.reactive_anima_cost exposes for the Guard panel.
    reactive_anima_cost = serializers.SerializerMethodField()
    # #5018: what the cast costs here, with any call-up of her gift's substance, and the
    # surroundings lines (call-up, power, unmet restriction), priced by the cast's own
    # cost function so the panel agrees with the charge.
    cast_preview = serializers.SerializerMethodField()

    @extend_schema_field(CastPreviewSerializer(allow_null=True))
    def get_cast_preview(self, obj: Technique) -> dict | None:
        """The cast as it would run here and now (#5018), or None with no character."""
        from actions.player_interface import _cast_preview  # noqa: PLC0415

        character = self.context.get("character")
        if character is None:
            return None
        # A standalone scene cast is never lethal (cast_services: lethal=False), so the
        # card prices it the same way: capped at her anima, as the charge is.
        preview = _cast_preview(
            character,
            obj,
            lethal=False,
            lines_cache=self.context.get("substance_lines"),
            # The sheet and worn alternate self the view read once for every technique.
            sheet=self.context.get("character_sheet", SHEET_UNSET),
            alt_resonance=self.context.get("cast_alt_resonance", ALT_RESONANCE_UNSET),
        )
        return CastPreviewSerializer(preview).data

    def get_name(self, obj: Technique) -> str:
        """The owner's own name for this technique, or the catalog's (#4099)."""
        hold = self.context.get("character_techniques", {}).get(obj.pk)
        return hold_display_name(hold, fallback=obj.name)

    def get_description(self, obj: Technique) -> str:
        """The owner's own description for this technique, or the catalog's (#4099)."""
        hold = self.context.get("character_techniques", {}).get(obj.pk)
        if hold is not None and hold.custom_description:
            return hold.custom_description
        return obj.description

    @extend_schema_field(TechniqueEffectSummarySerializer)
    def get_effect_summary(self, obj: Technique) -> dict:
        """The shared effect block (#2898) — same shape as CG, magic API, and sheet."""
        return TechniqueEffectSummarySerializer(obj.cached_effect_summary).data

    @extend_schema_field(TechniqueFormSerializer(many=True))
    def get_forms(self, obj: Technique) -> list[dict]:
        """The forms this caster can work right now (#2901).

        Locked forms are filtered out here: the scene shows what you can do, the
        sheet shows what you are becoming. Returns just the base form when the
        serializer has no character in context (the schema-generation path), so
        the field is never absent.
        """
        character = self.context.get("character")
        if character is None:
            return list(TechniqueFormSerializer(base_technique_form(obj), many=True).data)
        forms = available_technique_forms(
            character,
            obj,
            character_technique=self.context.get("character_techniques", {}).get(obj.pk),
            sheet=self.context.get("character_sheet"),
        )
        return list(
            TechniqueFormSerializer(
                [form for form in forms if not form["is_locked"]], many=True
            ).data
        )

    @extend_schema_field(CastResonanceOptionSerializer(many=True))
    def get_resonance_options(self, obj: Technique) -> list[dict]:
        """The resonances this caster may work the cast in, leading first (#5231).

        Empty with no character in context (the schema-generation path), so the field is
        never absent. The scene panel shows the list when it has two or more entries.
        """
        character = self.context.get("character")
        if character is None:
            return []
        options = cast_resonance_options(
            character,
            obj,
            sheet=self.context.get("character_sheet"),
            kindling=self.context.get("cast_kindling"),
            # Her worn alternate self's resonance, when the view read it once for every technique.
            alt_resonance=self.context.get("cast_alt_resonance", ALT_RESONANCE_UNSET),
            lines_cache=self.context.get("substance_lines"),
        )
        return list(CastResonanceOptionSerializer(options, many=True).data)

    def get_hostile(self, obj: Technique) -> bool:
        # Read off the same summary the block ships, so the two can never disagree.
        return obj.cached_effect_summary["hostile"]

    def get_reactive_anima_cost(self, obj: Technique) -> int | None:
        """Flat reactive anima fee of *obj*'s protective condition, or None (#3573).

        One protective_condition_and_flavor call per row - same traversal
        actions.player_interface uses for PlayerAction.reactive_anima_cost, no new
        authored field.
        """
        from world.magic.services.targeting import protective_condition_and_flavor  # noqa: PLC0415

        resolved = protective_condition_and_flavor(obj)
        return resolved[0].reactive_anima_cost if resolved is not None else None

    def get_target_spec(self, obj: Technique) -> dict | None:
        """Derive and serialize the TargetSpec for this technique.

        Returns None for SELF-targeting techniques (no picker needed). For other
        cardinalities, returns the same shape as actions.serializers.TargetSpecSerializer.
        """
        from actions.player_interface import _target_spec_for_technique_action  # noqa: PLC0415

        spec = _target_spec_for_technique_action(obj.pk)
        if spec is None:
            return None
        return {
            "kind": spec.kind,
            "cardinality": spec.cardinality,
            "filters": {
                "in_same_scene": spec.filters.in_same_scene,
                "exclude_self": spec.filters.exclude_self,
                "must_be_conscious": spec.filters.must_be_conscious,
            },
        }


def _stakes_summaries_for_scene(scene: Scene) -> list[dict] | None:
    """Stakes-summary payloads for a scene's staked UNSATISFIED beats (#1770 PR4).

    One stakes-summary dict per staked beat, or None when the scene carries
    none. Uncached — callers memoize per serializer instance.
    """
    from world.combat.beat_wiring import staked_unsatisfied_beats_for_scene  # noqa: PLC0415
    from world.stories.serializers import stakes_summary_for_beat  # noqa: PLC0415

    beats = staked_unsatisfied_beats_for_scene(scene)
    if not beats:
        return None
    return [stakes_summary_for_beat(beat) for beat in beats]


#: Context key: each listed request's initiator sheet id to the account id playing it now.
INITIATOR_PLAYER_IDS_KEY = "initiator_player_ids"


def _initiator_player_id(context: dict[str, Any], action_request: SceneActionRequest) -> int | None:
    """The account id playing the request's initiator now, or None when nobody does.

    The one answer for every field only the initiator's player reads. It is
    ``current_player_of``'s rule read from the tenure and loan rows
    (``current_player_ids``), taken from the list's single read when the context holds it.
    """
    sheet_id = action_request.initiator_persona.character_sheet_id
    player_ids = context.get(INITIATOR_PLAYER_IDS_KEY, {})
    if sheet_id not in player_ids:
        player_ids = current_player_ids([sheet_id])
    return player_ids[sheet_id]


class _ActionRequestListSerializer(serializers.ListSerializer):
    """Reads who plays every listed request's initiator at once, into the context."""

    def to_representation(self, data: Any) -> list[Any]:  # type: ignore[invalid-method-override]
        rows = list(data.all() if isinstance(data, BaseManager) else data)
        self.context[INITIATOR_PLAYER_IDS_KEY] = current_player_ids(
            row.initiator_persona.character_sheet_id for row in rows
        )
        return super().to_representation(rows)


class _CombatStakesCacheMixin:
    """Per-instance memoization for the consent-prompt risk/stakes fields (#1770 PR4).

    With ``many=True`` DRF reuses ONE child serializer instance for every
    row, so these caches make N rows cost one gating-encounter lookup per
    row (shared by combat_risk_level AND combat_stakes) and one
    stakes-discovery + summary pass per scene.
    """

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._gating_risk_by_pk: dict[int, str | None] = {}
        self._stakes_by_scene_id: dict[int, list[dict] | None] = {}

    def _resist_subject(self, obj: Any) -> tuple[SceneActionRequest, Persona | None]:
        """The request a row shows, and the one target it is for (None: every target)."""
        msg = "Subclasses must implement _resist_subject."
        raise NotImplementedError(msg)

    def _resist(self, obj: Any) -> tuple[bool, str | None]:
        """Whether the row is resist-only, and the check the PC rolls, computed per row.

        The check is the template's resist check, not the NPC's own check (#4418).
        """
        request, target_persona = self._resist_subject(obj)
        resist_only = request_is_resist_only(request, target_persona)
        template = request.action_template
        check_name = (
            template.resist_check_type.name
            if resist_only and template is not None and template.resist_check_type_id
            else None
        )
        return resist_only, check_name

    def get_resist_only(self, obj: Any) -> bool:
        return self._resist(obj)[0]

    def get_resist_check_name(self, obj: Any) -> str | None:
        return self._resist(obj)[1]

    def _compute_gating_risk(self, obj: Any) -> str | None:
        msg = "Subclasses must implement _compute_gating_risk."
        raise NotImplementedError(msg)

    def _gating_risk(self, obj: Any) -> str | None:
        """The row's gating-encounter risk level, computed once per row."""
        if obj.pk not in self._gating_risk_by_pk:
            self._gating_risk_by_pk[obj.pk] = self._compute_gating_risk(obj)
        return self._gating_risk_by_pk[obj.pk]

    def _stakes_for_scene(self, scene: Scene) -> list[dict] | None:
        """The scene's stakes summaries, computed once per scene."""
        if scene.pk not in self._stakes_by_scene_id:
            self._stakes_by_scene_id[scene.pk] = _stakes_summaries_for_scene(scene)
        return self._stakes_by_scene_id[scene.pk]


def _initiator_check_card(
    action_request: SceneActionRequest, *, viewer_is_staff: bool
) -> CheckCard | None:
    """The card for the roll an action request's initiator makes, or None when they make none.

    The request has no card without an action template. A player character resisting a story
    NPC's action rolls instead of the NPC, so the NPC's request has none either. The roll's
    modifiers are the ones ``_resolve_action_against_persona`` gathers: the plain branch
    reads the directed relationship and allegiance contributions through
    ``_social_check_contributions`` (the declared favor rolls once at resolution, so it is
    not read here) and the technique branch reads the roll's own collector, with the
    technique's skill term. The social fatigue penalty counts as the roll counts it. The
    difficulty is the request's resolved difficulty, None while it is unanswered.
    """
    from actions.constants import ActionCategory  # noqa: PLC0415
    from actions.services import gate_consequences  # noqa: PLC0415
    from world.fatigue.services import get_fatigue_penalty  # noqa: PLC0415
    from world.magic.services.magic_skills import technique_skill_term  # noqa: PLC0415

    template = action_request.action_template
    if template is None or template.check_type_id is None:
        return None
    target_persona = action_request.target_persona
    if target_persona is not None and _pc_resists(action_request, target_persona):
        return None
    sheet = action_request.initiator_persona.character_sheet
    character = sheet.character
    check_type = template.check_type
    extra_traits = ()
    breakdown = None
    extra_contributions = None
    # Only a gathered breakdown reads the scene; the technique's own collector has it already.
    scene = action_request.scene
    if action_request.technique is not None:
        scene = None
        skill_term = technique_skill_term(character, action_request.technique)
        extra_traits = (skill_term,) if skill_term is not None else ()
        breakdown = _technique_modifier_collector(action_request, check_type, extra_traits)()
    elif target_persona is not None:
        extra_contributions = _social_check_contributions(
            action_request,
            target_persona,
            None,
            settles_allegiance=template.settles_allegiance,
        )
    return describe_check(
        character,
        check_type,
        action_request.resolved_difficulty,
        pool_rows(template.consequence_pool),
        earlier_rows=gate_consequences(template),
        extra_modifiers=get_fatigue_penalty(sheet, ActionCategory.SOCIAL),
        effort_level=action_request.effort_level or None,
        scene=scene,
        extra_contributions=extra_contributions,
        extra_traits=extra_traits,
        breakdown=breakdown,
        viewer_is_staff=viewer_is_staff,
    )


class SceneActionRequestSerializer(_CombatStakesCacheMixin, serializers.ModelSerializer):
    initiator_name = serializers.CharField(source="initiator_persona.name", read_only=True)
    target_name = serializers.CharField(source="target_persona.name", read_only=True)
    action_name = serializers.SerializerMethodField()
    technique_name = serializers.SerializerMethodField()
    combat_risk_level = serializers.SerializerMethodField()
    combat_stakes = serializers.SerializerMethodField()
    boon = serializers.SerializerMethodField()
    # Resist-only is decided once per row by the mixin's ``_resist`` (#4418).
    resist_only = serializers.SerializerMethodField()
    resist_check_name = serializers.SerializerMethodField()
    ritual_partner_effect = serializers.SerializerMethodField()
    check_card = serializers.SerializerMethodField()
    attempt_line = serializers.SerializerMethodField()

    def _resist_subject(self, obj: SceneActionRequest) -> tuple[SceneActionRequest, None]:
        return obj, None

    def get_attempt_line(self, obj: SceneActionRequest) -> str:
        """The sentence saying what the initiator is trying, with their aim (#5381).

        "Sharlotte is trying to seduce Ser Aldric into leaving with her." The consent
        prompt shows it where the target decides the difficulty or refuses. The same
        builder writes the line a reader of the interaction sees; a request is sent only
        to its initiator and its target, so both are named by the request's own personas.
        Blank for a request with no action template or no target (a cast, an area action).
        The target's pronouns are the ones the reader may read: the initiator's player reads
        them as the initiator, anyone else this serializer is shown to as the target.
        """
        from world.scenes.pending_actions import attempt_line  # noqa: PLC0415

        if obj.action_template_id is None or obj.target_persona_id is None:
            return ""
        request = self.context.get("request")
        user = request.user if request is not None else None
        viewer_sheet = None
        if user is not None and user.is_authenticated:
            reader = (
                obj.initiator_persona
                if _initiator_player_id(self.context, obj) == user.pk
                else obj.target_persona
            )
            viewer_sheet = reader.character_sheet
        return attempt_line(
            obj,
            actor_name=obj.initiator_persona.name,
            target_name=obj.target_persona.name,
            viewer_sheet=viewer_sheet,
            is_staff=bool(user is not None and user.is_staff),
        )

    @extend_schema_field(CheckCardSerializer(allow_null=True))
    def get_check_card(self, obj: SceneActionRequest) -> dict[str, Any] | None:
        """The action's check as its initiator will roll it; None for any other reader.

        Built from the request's own action template: its check type and the outcomes of
        its consequence pool. While the target has not answered, no difficulty is known
        and the card shows the check and its outcomes with no word and no chances. Once
        the request has a resolved difficulty, the card reads at it.
        """
        request = self.context.get("request")
        if request is None or not request.user.is_authenticated:
            return None
        if _initiator_player_id(self.context, obj) != request.user.pk:
            return None
        card = _initiator_check_card(obj, viewer_is_staff=request.user.is_staff)
        return asdict(card) if card is not None else None

    def get_ritual_partner_effect(self, obj: SceneActionRequest) -> str:
        """What an Anima ritual will do to the partner's fatigue, in one sentence the consent
        prompt shows before they agree (#5181); blank for any other request, and for a ritual
        that does nothing to the partner."""
        from world.magic.services.anima_ritual_action import (  # noqa: PLC0415
            ritual_consent_sentence,
        )

        return ritual_consent_sentence(obj)

    def get_action_name(self, obj: SceneActionRequest) -> str:
        """Player-facing name of the action (the consent prompt's "wants to use X")."""
        return _action_display_name(obj.action_key)

    def get_technique_name(self, obj: SceneActionRequest) -> str | None:
        """Human label for the enhancing technique (#892 — ConsentPrompt display)."""
        return obj.technique.name if obj.technique_id else None

    def get_boon(self, obj: SceneActionRequest) -> dict | None:
        """The structured ask riding this request (#2540) — what the defender is asked for.

        The specified-up-front payload is what lets a piloted target gauge whether it's
        an easy "just no": kind, the sum tier + frozen coppers for money, the item's
        display name, the deed text, or (MATERIAL, #2540 slice 3) the category name +
        tier — ``amount`` stays 0 for MATERIAL, same as the other non-money kinds; no
        computed value is ever shown for it (deliberate money asymmetry).
        """
        from world.scenes.boon_models import Boon  # noqa: PLC0415

        try:
            row = obj.boon
        except Boon.DoesNotExist:
            return None
        return {
            "kind": row.kind,
            "sum_tier": row.sum_tier,
            "amount": row.amount,
            "item_name": str(row.item_instance) if row.item_instance_id else None,
            "deed_text": row.deed_text,
            "material_category_name": (
                row.material_category.name if row.material_category_id else None
            ),
        }

    def _compute_gating_risk(self, obj: SceneActionRequest) -> str | None:
        if obj.status != ActionRequestStatus.PENDING or not obj.is_standalone_cast:
            return None
        if obj.target_persona is None or not is_technique_hostile(obj.technique):
            return None
        encounter = encounter_requiring_risk_acknowledgement(
            obj.scene, obj.target_persona.character_sheet
        )
        return encounter.risk_level if encounter is not None else None

    def get_combat_risk_level(self, obj: SceneActionRequest) -> str | None:
        """Risk level of the encounter a PENDING hostile cast would pull the target into (#777)."""
        return self._gating_risk(obj)

    def get_combat_stakes(self, obj: SceneActionRequest) -> list[dict] | None:
        """Stakes summaries for staked beats behind the gating encounter (#1770 pillar 9).

        Non-None only when the same #777 gate that drives combat_risk_level is
        active AND the scene carries staked, still-open beats — the consent
        prompt is the target's commit moment, so they see what is wagered.
        Same shape as the BeatViewSet stakes-summary payload (one entry per
        staked beat); branch contents are never included.
        """
        if self._gating_risk(obj) is None:
            return None
        return self._stakes_for_scene(obj.scene)

    class Meta:
        list_serializer_class = _ActionRequestListSerializer
        model = SceneActionRequest
        fields = [
            "id",
            "scene",
            "initiator_persona",
            "initiator_name",
            "target_persona",
            "target_name",
            "action_key",
            "action_name",
            "action_template",
            "technique",
            "technique_name",
            "delivery",
            "status",
            "difficulty_choice",
            "result_interaction",
            "action_interaction",
            "strain_commitment",
            "combat_risk_level",
            "combat_stakes",
            "boon",
            "resist_only",
            "resist_check_name",
            "ritual_partner_effect",
            "check_card",
            "aim",
            "attempt_line",
            "created_at",
            "resolved_at",
        ]
        read_only_fields = [
            "aim",
            "attempt_line",
            "id",
            "status",
            "combat_risk_level",
            "combat_stakes",
            "boon",
            "resist_only",
            "resist_check_name",
            "check_card",
            "result_interaction",
            "action_interaction",
            "created_at",
            "resolved_at",
        ]


class BoonSumOptionSerializer(serializers.Serializer):
    """One money-sum option against a specific target (#2540 — 'Fair (200g)')."""

    tier = serializers.ChoiceField(choices=BoonSumTier.choices)
    label = serializers.CharField()
    coppers = serializers.IntegerField()


class BoonMaterialCategorySerializer(serializers.Serializer):
    """One entry of the STATIC public material-category picker (#2540 slice 3).

    Deliberately NEVER filtered by the target's actual holdings (that would leak
    wealth OOC — the controller ruling accepts the honest-refusal reveal at ask time
    instead, see ``BoonUnavailable``).
    """

    id = serializers.IntegerField()
    name = serializers.CharField()


class BoonPointerItemSerializer(serializers.Serializer):
    """One of the asker's pointer-known items relevant to a target (#2540 slice 3).

    Computed server-side from the asker's OWN pointers (clues/codex/secrets) — NEVER
    a browse of the target's actual holdings; ``source`` distinguishes an item the
    target physically holds from one sitting in a vault the target can withdraw from.
    """

    item_instance_id = serializers.IntegerField()
    name = serializers.CharField()
    source = serializers.ChoiceField(choices=["held", "vault"])


class BoonOptionsSerializer(serializers.Serializer):
    """Schema shape for the boon-options read (empty ``sum_tiers`` = no money option shown)."""

    sum_tiers = BoonSumOptionSerializer(many=True)
    material_categories = BoonMaterialCategorySerializer(many=True)
    pointer_items = BoonPointerItemSerializer(many=True)


class BoonAskSerializer(serializers.Serializer):
    """The structured-ask payload on a `boon` dispatch (#2540).

    MONEY asks carry a ``sum_tier`` (never a raw amount — the concrete coppers derive
    from the target's purse server-side); item asks name an ``item_instance_id``; DEED
    asks carry the deed text; MATERIAL asks (#2540 slice 3) carry both a
    ``material_category_id`` and a ``sum_tier`` (reusing money's MINOR/FAIR/GREAT
    labels — no computed value is ever shown, unlike money's frozen coppers).
    Eligibility itself is validated by ``validate_boon_ask`` inside
    ``create_action_request`` — this serializer only shapes the payload.
    """

    kind = serializers.ChoiceField(choices=BoonKind.choices)
    sum_tier = serializers.ChoiceField(
        choices=BoonSumTier.choices, required=False, allow_blank=True, default=""
    )
    item_instance_id = serializers.IntegerField(required=False, allow_null=True, default=None)
    deed_text = serializers.CharField(required=False, allow_blank=True, default="", max_length=2000)
    material_category_id = serializers.IntegerField(required=False, allow_null=True, default=None)


class SceneActionRequestCreateSerializer(serializers.Serializer):
    scene = serializers.IntegerField()
    # Not required at the field level: the entrance-technique branch resolves the
    # actor's own puppet instead of trusting a client-supplied persona id (see
    # SceneActionRequestViewSet._create_technique_entrance). The view still 400s
    # when it's missing on every OTHER action_key, so this is a behavior-preserving
    # relaxation of this one field, not a broadening of the generic path (#2183).
    initiator_persona = serializers.IntegerField(required=False, allow_null=True)
    target_persona = serializers.IntegerField(required=False)
    target_persona_ids = serializers.ListField(
        child=serializers.IntegerField(), required=False, allow_empty=False
    )
    action_key = serializers.CharField(max_length=100)
    effort_level = serializers.ChoiceField(
        choices=EffortLevel.choices, required=False, default="medium"
    )
    technique_id = serializers.IntegerField(required=False, allow_null=True)
    # Technique-driven combat entrance (#2183): the freshly-created ENTRY pose
    # Interaction id, so EntranceAction can anchor the entrance to the pose that
    # announced it. Only meaningful when action_key == "entrance" and technique_id
    # is set — see EntranceAction._execute_technique_entrance.
    entry_interaction_id = serializers.IntegerField(required=False, allow_null=True)
    strain_commitment = serializers.IntegerField(min_value=0, required=False, default=0)
    fury_commitment_id = serializers.IntegerField(required=False, allow_null=True, default=None)
    fury_resonance_id = serializers.IntegerField(required=False, allow_null=True, default=None)
    delivery = serializers.ChoiceField(
        choices=ActionDelivery.choices, required=False, allow_blank=True, default=""
    )
    delivery_receiver_ids = serializers.ListField(
        child=serializers.IntegerField(), required=False, allow_empty=True, default=list
    )
    # Treatment consent flow (#1486): only meaningful when action_key ==
    # "treat_condition". Cardinality/relationship validation lives in the view
    # (it needs DB lookups + the candidate query); do NOT add these to validate().
    treatment_id = serializers.IntegerField(required=False, allow_null=True)
    target_condition_instance_id = serializers.IntegerField(required=False, allow_null=True)
    target_pending_alteration_id = serializers.IntegerField(required=False, allow_null=True)
    bond_thread_id = serializers.IntegerField(required=False, allow_null=True)
    # #1919: Optional thread-pull declaration on social actions. Validated via
    # _validate_pull_declaration (social path — no hostile-technique check).
    pull = CastPullRequestSerializer(required=False, allow_null=True)
    # #2540: the structured-ask payload — only meaningful when action_key == "boon".
    # Eligibility (dial 1) is validated by create_action_request before any row exists.
    boon = BoonAskSerializer(required=False, allow_null=True)
    # #4333: call on a being's favor before this action's check. Eligibility (favor
    # above zero, a use left this week) is checked by create_action_request.
    invoke_being_id = serializers.IntegerField(required=False, allow_null=True, default=None)
    invoke_line = serializers.CharField(
        max_length=FAVOR_INVOCATION_LINE_MAX_LENGTH, required=False, allow_blank=True, default=""
    )
    # #5381: what the initiator says this action's roll is about, and a reverie to spend
    # on it. The same three fields on every roll path; the view checks the entries are the
    # initiator's own and active, and nothing is taken until the roll happens.
    tag_goal_id = serializers.IntegerField(required=False, allow_null=True, default=None)
    tag_quirk_id = serializers.IntegerField(required=False, allow_null=True, default=None)
    spend_reverie = serializers.BooleanField(required=False, default=False)
    # #5381: what the initiator says the action is for, the tail of "<Actor> is trying to
    # <act> ...". Optional, one line. Only an action on someone takes one.
    aim = serializers.CharField(
        max_length=ACTION_AIM_MAX_LENGTH, required=False, allow_blank=True, default=""
    )
    # #5381: the ``client_request_id`` of the pose, say, whisper or table talk this action
    # was sent with. The view finds the initiator's own submission under it and stores
    # that interaction on the request; its readers then read that the action is being
    # tried. Omitted for an action sent with nothing.
    interaction_request_id = serializers.UUIDField(required=False, allow_null=True, default=None)

    def validate_aim(self, value: str) -> str:
        """One line of at most ``ACTION_AIM_MAX_LENGTH`` characters, stripped."""
        from django.core.exceptions import ValidationError as DjangoValidationError  # noqa: PLC0415

        from world.scenes.pending_actions import clean_aim  # noqa: PLC0415

        try:
            return clean_aim(value)
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.messages) from exc

    def validate(self, attrs: dict) -> dict:
        """Normalize target fields into ``target_ids``; cap strain and fury.

        ``target_persona_ids`` is authoritative when present (deduped, order
        preserved).  When only ``target_persona`` is given it is wrapped into a
        single-element list.  When both are sent, ``target_persona`` must equal
        ``target_persona_ids[0]``.  The normalised list is written to
        ``attrs["target_ids"]``; cardinality enforcement is the view's job.
        Strain is capped by anima and fury by the provocation cap.
        """
        ids = attrs.get("target_persona_ids")
        primary = attrs.get("target_persona")
        if ids:
            deduped = list(dict.fromkeys(ids))  # preserve order, drop duplicates
            if primary is not None and primary != deduped[0]:
                raise serializers.ValidationError(
                    {"target_persona": "Must equal target_persona_ids[0] when both are sent."}
                )
            attrs["target_ids"] = deduped
        elif primary is not None:
            attrs["target_ids"] = [primary]
        else:
            attrs["target_ids"] = []
        attrs = _cap_strain_by_anima(attrs)
        attrs = _cap_fury_by_provocation(attrs)
        if attrs.get("pull"):
            attrs = _validate_pull_declaration(attrs, hostile_check=False)
        return attrs


class ConsentResponseSerializer(serializers.Serializer):
    decision = serializers.ChoiceField(choices=ConsentDecision.choices)
    target_persona_id = serializers.IntegerField(required=False)
    difficulty = serializers.ChoiceField(choices=DifficultyChoice.choices, required=False)
    resist_effort = serializers.ChoiceField(
        choices=EffortLevel.choices, required=False, allow_blank=True, default=""
    )
    # On DENY, also add the initiator to this defender's antagonism blacklist for the
    # action's category (#1698). Ignored on ACCEPT / when the action has no category.
    blacklist_actor = serializers.BooleanField(required=False, default=False)


class StepResultSerializer(serializers.Serializer):
    step_label = serializers.CharField()
    check_outcome = serializers.SerializerMethodField()
    consequence_id = serializers.IntegerField(allow_null=True)

    def get_check_outcome(self, obj: object) -> str | None:
        from actions.types import StepResult  # noqa: PLC0415

        if not isinstance(obj, StepResult):
            return None
        return obj.check_result.outcome_name


class ActionResolutionSerializer(serializers.Serializer):
    current_phase = serializers.CharField()
    main_result = StepResultSerializer(allow_null=True)
    gate_results = StepResultSerializer(many=True)


class SubstanceCallUpSerializer(serializers.Serializer):
    """What a cast's call-up of her gift's substance spent (#5018)."""

    label = serializers.CharField()
    anima = serializers.IntegerField()
    blocked = serializers.CharField(help_text="Why nothing was called up: no_place, or blank.")


class PowerPartSerializer(serializers.Serializer):
    """One row of a finished cast's power: the part's name and the power it added (#5347)."""

    label = serializers.CharField()
    value = serializers.IntegerField()


class PlaceLineSerializer(serializers.Serializer):
    """One line a caster reads about a place, and how the cast card draws it (#3771)."""

    text = serializers.CharField()
    card_style = serializers.ChoiceField(choices=PlaceCardStyle.choices)


class TechniqueResultSerializer(serializers.Serializer):
    confirmed = serializers.BooleanField()
    anima_spent = serializers.SerializerMethodField()
    soulfray_stage = serializers.SerializerMethodField()
    mishap_label = serializers.SerializerMethodField()
    # #5018: what calling up her gift's substance took on this cast, if anything (null for
    # anyone but the caster's player).
    substance_call_up = serializers.SerializerMethodField()
    # #5123: the sentences an unsettled caster is told about her focus on this cast, the
    # same ones telnet prints (empty when she was settled, and for anyone but her player).
    focus_lines = serializers.SerializerMethodField()
    # #3771: the sentences the caster is told about her resist of a place that tests this
    # cast, the same ones telnet prints, each with its card style (empty when nothing tested
    # it, and for anyone but the caster's player).
    place_lines = serializers.SerializerMethodField()
    # #5308: the sentence telling the caster what their affinity check made the cast worth, the
    # same one telnet prints (empty when every worth is 100, and for anyone but the caster's
    # player).
    worth_line = serializers.SerializerMethodField()
    # #5347: the sentences about the Abyss past the safe amount, the same ones telnet prints
    # (empty when the cast had no surplus, and for anyone but the caster's own player).
    containment_lines = serializers.SerializerMethodField()
    # #5347: the outcome tier the containment roll landed in ("Partial Success"), empty when
    # the cast made no containment roll and for anyone but the caster's own player; telnet
    # prints it as "Containment roll: <tier>."
    containment_outcome = serializers.SerializerMethodField()
    # #5347: the cast's power as rows ("Technique 18", "Pull +4", "Burned Cruelty +10",
    # "Abyssal edge +3") and their total, empty for anyone but the caster's own player; telnet
    # prints one line for each with the containment sentences.
    power_parts = serializers.SerializerMethodField()
    power_total = serializers.SerializerMethodField()

    @extend_schema_field(PowerPartSerializer(many=True))
    def get_power_parts(self, obj: object) -> list[dict[str, Any]]:
        from world.magic.types import TechniqueUseResult  # noqa: PLC0415

        if not isinstance(obj, TechniqueUseResult) or not self._reads_as_caster():
            return []
        return [PowerPartSerializer(part).data for part in obj.power_parts]

    @extend_schema_field(serializers.IntegerField())
    def get_power_total(self, obj: object) -> int:
        from world.magic.types import TechniqueUseResult  # noqa: PLC0415

        if not isinstance(obj, TechniqueUseResult) or not self._reads_as_caster():
            return 0
        return obj.power_total

    @extend_schema_field(serializers.CharField())
    def get_containment_outcome(self, obj: object) -> str:
        from world.magic.types import TechniqueUseResult  # noqa: PLC0415

        if not isinstance(obj, TechniqueUseResult) or not self._reads_as_caster():
            return ""
        return obj.containment_outcome

    @extend_schema_field(serializers.ListField(child=serializers.CharField()))
    def get_containment_lines(self, obj: object) -> list[str]:
        from world.magic.types import TechniqueUseResult  # noqa: PLC0415

        if not isinstance(obj, TechniqueUseResult) or not self._reads_as_caster():
            return []
        return list(obj.containment_lines)

    @extend_schema_field(serializers.CharField())
    def get_worth_line(self, obj: object) -> str:
        from world.magic.services.resonance_checks import worth_clause  # noqa: PLC0415
        from world.magic.types import TechniqueUseResult  # noqa: PLC0415

        if not isinstance(obj, TechniqueUseResult) or not self._reads_as_caster():
            return ""
        return worth_clause(obj.worth_by_affinity)

    @extend_schema_field(serializers.ListField(child=serializers.CharField()))
    def get_focus_lines(self, obj: object) -> list[str]:
        from world.magic.types import TechniqueUseResult  # noqa: PLC0415

        if not isinstance(obj, TechniqueUseResult) or obj.focus is None:
            return []
        if not self._reads_as_caster():
            return []
        return list(obj.focus.lines)

    @extend_schema_field(PlaceLineSerializer(many=True))
    def get_place_lines(self, obj: object) -> list[dict]:
        from world.magic.types import TechniqueUseResult  # noqa: PLC0415

        if not isinstance(obj, TechniqueUseResult) or not self._reads_as_caster():
            return []
        lines = [line for resisted in obj.place_resists for line in resisted.toned_lines]
        return [PlaceLineSerializer(line).data for line in lines]

    def _reads_as_caster(self) -> bool:
        """Whether this payload goes to the caster's own player (#3771, #5347).

        The one caster check for every caster-only field (place lines, worth, focus, the
        Abyss's containment and the power rows). A cast another character accepts resolves
        on their request and carries the ``action_request``: only the initiator's player,
        read through the roster tenure, reads what the caster is told. With no
        ``action_request`` in the context the payload answers the caster's own cast.
        """
        action_request = self.context.get("action_request")
        if action_request is None:
            return True
        request = self.context.get("request")
        if request is None:
            return False
        player_id = _initiator_player_id(self.context, action_request)
        return player_id is not None and request.user.pk == player_id

    @extend_schema_field(SubstanceCallUpSerializer(allow_null=True))
    def get_substance_call_up(self, obj: object) -> dict | None:
        from world.magic.types import TechniqueUseResult  # noqa: PLC0415

        if not isinstance(obj, TechniqueUseResult) or obj.substance_call_up is None:
            return None
        if not self._reads_as_caster():
            return None
        return SubstanceCallUpSerializer(obj.substance_call_up).data

    def get_anima_spent(self, obj: object) -> int | None:
        from world.magic.types import TechniqueUseResult  # noqa: PLC0415

        if not isinstance(obj, TechniqueUseResult):
            return None
        return obj.anima_cost.effective_cost

    def get_soulfray_stage(self, obj: object) -> str | None:
        from world.magic.types import TechniqueUseResult  # noqa: PLC0415

        if not isinstance(obj, TechniqueUseResult):
            return None
        if obj.soulfray_result and obj.soulfray_result.stage_name:
            return obj.soulfray_result.stage_name
        return None

    def get_mishap_label(self, obj: object) -> str | None:
        from world.magic.types import TechniqueUseResult  # noqa: PLC0415

        if not isinstance(obj, TechniqueUseResult):
            return None
        if obj.mishap:
            return obj.mishap.consequence_label
        return None


class AnimaRecoverySerializer(serializers.Serializer):
    """Recovery values from an accepted anima_ritual action, visible to initiator only."""

    recovered = serializers.IntegerField()
    soulfray_reduced = serializers.IntegerField()
    new_pool = serializers.IntegerField()
    patron_bonus = serializers.IntegerField(default=0)
    patron_name = serializers.CharField(default="", allow_blank=True)


class PowerLedgerEntrySerializer(serializers.Serializer):
    """Serializes a single PowerLedgerEntry for the API payload."""

    stage = serializers.CharField()
    source_label = serializers.CharField()
    op = serializers.CharField()
    amount = serializers.IntegerField()
    running_total = serializers.IntegerField()


class PowerLedgerSerializer(serializers.Serializer):
    """Serializes a PowerLedger (entries + total) for the cast result payload."""

    entries = PowerLedgerEntrySerializer(many=True)
    total = serializers.IntegerField()


class EnhancedSceneActionResultSerializer(serializers.Serializer):
    action_key = serializers.CharField()
    action_resolution = ActionResolutionSerializer()
    technique_result = TechniqueResultSerializer(allow_null=True)
    anima_recovery = serializers.SerializerMethodField()
    power_ledger = serializers.SerializerMethodField()
    fizzle_note = serializers.CharField(allow_null=True, required=False)
    disposition_message = serializers.CharField(allow_null=True, required=False)

    @extend_schema_field(PowerLedgerSerializer)
    def get_power_ledger(self, obj: object) -> dict | None:
        """Return the power ledger attached to the result object, if present."""
        from world.scenes.types import EnhancedSceneActionResult  # noqa: PLC0415

        if not isinstance(obj, EnhancedSceneActionResult):
            return None
        ledger = obj.power_ledger
        if ledger is None:
            return None
        return PowerLedgerSerializer(ledger).data

    def get_anima_recovery(self, obj: object) -> dict | None:
        """Return anima recovery payload for the initiator of an anima_ritual action.

        Populated only when:
        - action_key is "anima_ritual"
        - the request was accepted (resolver attached payload to action_request)
        - the requesting user is the player of the initiator's character, read through the
          roster tenure (disguise: target sees nothing)

        The payload is attached to action_request as a transient attribute by
        ``_resolve_anima_ritual`` to avoid a second DB query.
        """
        from world.scenes.types import EnhancedSceneActionResult  # noqa: PLC0415

        if not isinstance(obj, EnhancedSceneActionResult):
            return None
        if obj.action_key != "anima_ritual":  # noqa: STRING_LITERAL
            return None
        action_request = self.context.get("action_request")
        request = self.context.get("request")
        if action_request is None or request is None:
            return None
        # The initiator's player is whoever holds her roster tenure: an unpuppeted character has
        # no account on her (Evennia clears it), and her player still sees her own recovery.
        player_id = _initiator_player_id(self.context, action_request)
        if player_id is None or request.user.pk != player_id:
            return None
        # Suppression justified: transient side-channel stash from the anima resolver.
        payload = getattr(action_request, "_anima_recovery_payload", None)  # noqa: GETATTR_LITERAL
        return AnimaRecoverySerializer(payload).data if payload is not None else None


class SceneActionTargetSerializer(_CombatStakesCacheMixin, serializers.ModelSerializer):
    """Flat read payload for a pending additional-target consent row (#1177)."""

    action_target_id = serializers.IntegerField(source="id", read_only=True)
    action_request_id = serializers.IntegerField(read_only=True)
    target_persona_id = serializers.IntegerField(read_only=True)
    initiator_persona = serializers.IntegerField(
        source="action_request.initiator_persona_id", read_only=True
    )
    initiator_name = serializers.CharField(
        source="action_request.initiator_persona.name", read_only=True
    )
    scene = serializers.IntegerField(source="action_request.scene_id", read_only=True)
    action_key = serializers.CharField(source="action_request.action_key", read_only=True)
    action_name = serializers.SerializerMethodField()
    action_template = serializers.IntegerField(
        source="action_request.action_template_id", read_only=True, allow_null=True
    )
    technique = serializers.IntegerField(
        source="action_request.technique_id", read_only=True, allow_null=True
    )
    technique_name = serializers.SerializerMethodField()
    combat_risk_level = serializers.SerializerMethodField()
    combat_stakes = serializers.SerializerMethodField()
    pose_text = serializers.CharField(source="action_request.pose_text", read_only=True)
    strain_commitment = serializers.IntegerField(
        source="action_request.strain_commitment", read_only=True
    )
    created_at = serializers.DateTimeField(source="action_request.created_at", read_only=True)
    # Resist-only is decided once per row by the mixin's ``_resist`` (#4418).
    resist_only = serializers.SerializerMethodField()
    resist_check_name = serializers.SerializerMethodField()
    ritual_partner_effect = serializers.SerializerMethodField()

    def get_ritual_partner_effect(self, obj: SceneActionTarget) -> str:
        """The consent sentence about the partner's fatigue (#5181); see the request serializer."""
        from world.magic.services.anima_ritual_action import (  # noqa: PLC0415
            ritual_consent_sentence,
        )

        return ritual_consent_sentence(obj.action_request)

    def _resist_subject(self, obj: SceneActionTarget) -> tuple[SceneActionRequest, Persona | None]:
        return obj.action_request, obj.target_persona

    def get_action_name(self, obj: SceneActionTarget) -> str:
        """Player-facing name of the action (mirrors the request serializer)."""
        return _action_display_name(obj.action_request.action_key)

    def get_technique_name(self, obj: SceneActionTarget) -> str | None:
        """Human label for the enhancing technique (mirrors the request serializer)."""
        technique = obj.action_request.technique
        return technique.name if technique is not None else None

    def _compute_gating_risk(self, obj: SceneActionTarget) -> str | None:
        request = obj.action_request
        if obj.status != ActionRequestStatus.PENDING or not request.is_standalone_cast:
            return None
        if request.technique is None or not is_technique_hostile(request.technique):
            return None
        encounter = encounter_requiring_risk_acknowledgement(
            request.scene, obj.target_persona.character_sheet
        )
        return encounter.risk_level if encounter is not None else None

    def get_combat_risk_level(self, obj: SceneActionTarget) -> str | None:
        """Risk level of the encounter this additional target would be pulled into (#1259).

        Mirrors SceneActionRequestSerializer.get_combat_risk_level, re-keyed on the
        row's own target_persona so each additional target of a hostile AOE cast gets
        its own informed-consent warning.
        """
        return self._gating_risk(obj)

    def get_combat_stakes(self, obj: SceneActionTarget) -> list[dict] | None:
        """Stakes summaries for this target's gating encounter (#1770 pillar 9).

        Mirrors SceneActionRequestSerializer.get_combat_stakes for each
        additional target of a hostile AOE cast.
        """
        if self._gating_risk(obj) is None:
            return None
        return self._stakes_for_scene(obj.action_request.scene)

    class Meta:
        model = SceneActionTarget
        fields = [
            "action_target_id",
            "action_request_id",
            "target_persona_id",
            "status",
            "initiator_persona",
            "initiator_name",
            "scene",
            "action_key",
            "action_name",
            "action_template",
            "technique",
            "technique_name",
            "combat_risk_level",
            "combat_stakes",
            "pose_text",
            "strain_commitment",
            "created_at",
            "resist_only",
            "resist_check_name",
            "ritual_partner_effect",
        ]
        read_only_fields = [
            "action_target_id",
            "action_request_id",
            "target_persona_id",
            "status",
            "initiator_persona",
            "initiator_name",
            "scene",
            "action_key",
            "action_name",
            "action_template",
            "technique",
            "technique_name",
            "combat_risk_level",
            "combat_stakes",
            "pose_text",
            "strain_commitment",
            "created_at",
        ]
