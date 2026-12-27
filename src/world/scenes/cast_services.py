"""Service functions for standalone technique casts.

``request_technique_cast`` is the central routing service for a cast made
outside an enhanced base action. It dispatches three ways per the feature
matrix:

- Self / room / no-target (or the caster's own persona) → resolve immediately
  through the technique pipeline, persist a RESOLVED ``SceneActionRequest``, and
  author a Narrator OUTCOME pose.
- Benign technique at another PC → resolve immediately, the same way. A
  behaviour-changing condition it carries does not hold the cast: it lands held on
  the target until she answers (#5347, ``world.conditions.consent``).
- Hostile technique at another PC → seed (or feed) a combat encounter and return
  it — unless the target has not acknowledged a high-risk encounter (#777), in
  which case a PENDING ``SceneActionRequest`` is created and the encounter feed
  is deferred to acceptance.
"""

from __future__ import annotations

from datetime import datetime
from functools import partial
from typing import TYPE_CHECKING

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Prefetch
from django.utils import timezone

from actions.constants import CANNOT_SEE_THEM_MESSAGE, ActionTargetType
from actions.errors import NOT_ABLE_MESSAGE, InputRefused
from actions.services import spend_or_defer_condition_uses, start_action_resolution
from world.checks.types import ResolutionContext
from world.combat.cast_seed import (
    encounter_requiring_risk_acknowledgement,
    refuse_cast_into_a_duel,
    refuse_caster_removed_by_gm,
    seat_caster_for_benign_intervention,
    seed_or_feed_encounter_from_cast,
    share_a_fight,
)
from world.combat.services import acknowledge_encounter_risk
from world.conditions.sight import is_sight
from world.magic.exceptions import MagicError, TechniqueNotCastable
from world.magic.models.techniques import CharacterTechnique, ConditionTargetKind
from world.magic.narration import render_cast_outcome_narration
from world.magic.services.capability_requirements import (
    technique_performable,
    unmet_requirements,
)
from world.magic.services.condition_application import (
    apply_technique_conditions,
    apply_technique_treatments,
    heal_roll_inputs,
    remove_technique_conditions,
)
from world.magic.services.healing import CastRoll, HealRollInputs
from world.magic.services.hostility import is_allegiance_renewal, is_technique_hostile
from world.magic.services.magic_skills import resolve_cast_check
from world.magic.services.perk_casts import apply_perk_conditions
from world.magic.services.place_conditions import tell_deferred_place_resists
from world.magic.services.targeting import (
    InvalidCastTarget,
    derive_target_relationship,
    personas_out_of_view,
    resolve_targets,
    validate_cast_target,
)
from world.mechanics.effect_targets import TechniqueConditionBonus
from world.scenes.action_constants import (
    CAST_ACTION_KEY,
    CAST_DIFFICULTY_BANDS,
    ActionRequestStatus,
)
from world.scenes.action_models import SceneActionRequest
from world.scenes.block_services import closed_request_targets
from world.scenes.constants import InteractionMode, InteractionVisibility
from world.scenes.interaction_services import (
    create_interaction,
    deliver_outcome_interaction,
    write_target_personas,
)
from world.scenes.narrator import get_or_create_narrator_persona
from world.scenes.request_prompts import tell_waiting_target
from world.scenes.round_services import _present_character_sheets
from world.scenes.types import CastResult, EnhancedSceneActionResult

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    from evennia.objects.models import ObjectDB

    from actions.types import PendingActionResolution
    from world.character_sheets.models import CharacterSheet
    from world.conditions.types import AppliedConditionResult, CastApplied
    from world.covenants.types import FiredVowEffect
    from world.magic.models import FuryTier, Resonance, Technique
    from world.magic.services.cast_observation import CastAudience
    from world.magic.services.fury import FuryResolution
    from world.magic.types.power_ledger import PowerLedger
    from world.magic.types.pull import CastPullDeclaration
    from world.quirks.types import CheckContext, OpenedCheckContext
    from world.scenes.models import Interaction, Persona, Scene
    from world.vitals.models import Wound

HOSTILE_AREA_MESSAGE = "A spell that harms everybody in a room can only be cast in a fight."


def _somebody_else_in_the_room(initiator_persona: Persona) -> bool:
    """Whether anyone but the caster is in their room, the hidden ones included.

    A caster who is nowhere counts as in company, so no harm is let through unasked.
    """
    room = initiator_persona.character_sheet.character.location
    if room is None:
        return True
    return any(
        sheet.pk != initiator_persona.character_sheet_id
        for sheet in _present_character_sheets(room)
    )


def _supplied_or_single(
    supplied_personas: list[Persona] | None, target_persona: Persona | None
) -> list[Persona]:
    """The caller's explicit list when given, else the single target, else nothing."""
    if supplied_personas is not None:
        return supplied_personas
    return [target_persona] if target_persona is not None else []


def castable_technique_links_for_sheet(character_sheet_id: int) -> list[CharacterTechnique]:
    """``CharacterTechnique`` links for what *character_sheet_id* can cast standalone.

    Known (a ``CharacterTechnique`` link) and castable (an ``action_template``),
    by technique name. Shared by the web castable-techniques endpoint and the
    telnet cast list so the two faces of "what can I cast" cannot drift (#2898) —
    the drift between four independently-built technique payloads is what that
    issue exists to close.

    The payload tables are prefetched onto the cached_property names the effect
    summary reads, so rendering the whole list costs a fixed handful of queries
    rather than one per technique per table.

    The *link* rather than the bare technique, because the caster's form list
    needs it (#2901): a role-granted technique (``CharacterTechnique
    .role_source``) specializes by the covenant vow's depth rather than the
    personal gift's (#2022). Callers wanting only the techniques use
    ``castable_techniques_for_sheet``; callers wanting both read this once and
    derive, rather than paying for the same rows twice.
    """
    from world.magic.services.technique_effects import (  # noqa: PLC0415
        technique_payload_prefetches,
    )
    from world.magic.specialization.models import TechniqueVariant  # noqa: PLC0415

    char_techniques = (
        CharacterTechnique.objects.filter(
            character_id=character_sheet_id,
            technique__action_template__isnull=False,
        )
        .select_related(
            "technique", "technique__action_template", "technique__effect_type", "price"
        )
        .prefetch_related(
            # Every payload table the effect summary reads, in one shared
            # definition (#3682) — a surface that misses one pays a query per
            # technique for it.
            *technique_payload_prefetches(prefix="technique__"),
            # #2901: the caster's form list walks each technique's variants.
            # select_related("resonance") because the resonance name is the token
            # a player passes to `cast ... variant=<resonance>`.
            Prefetch(
                "technique__variants",
                queryset=TechniqueVariant.objects.select_related("resonance"),
                to_attr="cached_variants",
            ),
        )
        .select_related("role_source")
        .order_by("technique__name")
    )
    return list(char_techniques)


def derive_cast_difficulty(technique: Technique) -> int:
    """Difficulty for a standalone cast, sourced from the technique's authored intensity."""
    intensity = technique.intensity or 1
    for ceiling, difficulty in CAST_DIFFICULTY_BANDS:
        if intensity <= ceiling:
            return difficulty
    return CAST_DIFFICULTY_BANDS[-1][1]


def _resolve_cast(  # noqa: PLR0913 - cohesive cast-resolution params
    *,
    technique: Technique,
    character: ObjectDB,  # noqa: OBJECTDB_PARAM — mirrors _resolve_enhanced_action
    target: ObjectDB | None,  # noqa: OBJECTDB_PARAM
    difficulty: int,
    scene: Scene | None = None,
    character_sheet: CharacterSheet | None = None,
    fury_commitment: FuryTier | None = None,
    fury_resonance: Resonance | None = None,
    cast_pull: CastPullDeclaration | None = None,
    confirm_soulfray_risk: bool = True,
    apply_variant: bool = True,
    preferred_resonance: Resonance | None = None,
    after_roll: Callable[[PendingActionResolution, PowerLedger], None] | None = None,
    heal: HealRollInputs | None = None,
    context_modifiers: int = 0,
    outcome_lift: int = 0,
) -> tuple[EnhancedSceneActionResult | None, PowerLedger | None, FuryResolution | None]:
    """Resolve a standalone cast through use_technique + start_action_resolution.

    Mirrors ``action_services._resolve_enhanced_action`` so anima deduction,
    Soulfray accumulation, and control-mishap evaluation all wrap the standard
    action pipeline. Differs only in sourcing the template from the technique
    itself (``technique.action_template``) and the difficulty from
    ``derive_cast_difficulty`` rather than a base-action difficulty choice.

    Args:
        difficulty: Pre-computed cast difficulty (from ``derive_cast_difficulty``);
            passed in so the caller only computes it once and reuses it for
            ``resolved_difficulty`` on the ``SceneActionRequest``.
        fury_commitment: Optional FuryTier the player declared.
        fury_resonance: the kindled Resonance she gives in to (its strength caps the tier).
        after_roll: Run with the resolved roll and the power ledger inside ``use_technique``'s
            resolution, so what it does is part of the one cast (#5363).
        heal: What the technique's heal rows add to the roll (#5424): the hardest wound
            raises its difficulty, the bond bonus and the Magical treatment skills ride it.
        context_modifiers: Points the caster's check context adds to the roll (#5381): the
            bonus of the goal she says the cast is about. 0 with no context.
        outcome_lift: Tiers the roll's result is lifted (#5381): 1 when she spent a reverie
            on this cast. Passed to ``start_action_resolution``.

    Returns the ``EnhancedSceneActionResult`` (``None`` when ``use_technique``
    returns ``confirmed=False`` — soulfray gate not confirmed), the cast-level
    ``PowerLedger`` (BASE + ENVIRONMENT stages), and the ``FuryResolution`` (None
    if no fury).
    """
    from world.magic.services import use_technique  # noqa: PLC0415
    from world.magic.services.cast_threads import applicable_threads_for_cast  # noqa: PLC0415

    action_template = technique.action_template
    context = ResolutionContext(character=character, target=target, technique=technique)

    # A caster with a Path rolls the shared "Magic Check" type with the Path's stats
    # as terms, and one with no Path falls back to the template's own check — the
    # shared rule every cast path uses (#5394) — plus the technique's skill term,
    # when one resolves (#4450).
    cast_check = resolve_cast_check(character, technique)

    # Fold condition / rollmod / scene / equipment / fashion modifiers into the
    # cast's check roll through the shared seam — the same one combat
    # (world/combat/services.py) and plain social actions
    # (world/scenes/action_services.py) already use. Without this, conditions
    # are structurally invisible to standalone casts (#2697).
    #
    # Gathered inside _resolve_fn, after use_technique's focus check against carried
    # drift (#4732), so a conflict that check applies reaches this same roll.
    from world.checks.services import collect_check_modifiers  # noqa: PLC0415
    from world.magic.services.fury import fury_cast_for  # noqa: PLC0415

    applicable_threads = applicable_threads_for_cast(
        character, technique, cast_pull=cast_pull, cast_check=cast_check
    )

    # Thread perks (#4458): the flat intensity deltas of the active perks on the technique's
    # thread fold into the cast's power derivation (0 when the thread holds none).
    from world.magic.services.perk_casts import perk_intensity_delta  # noqa: PLC0415

    perk_delta = perk_intensity_delta(character, technique)

    # Runs inside use_technique, after its gates, so only a cast that goes off pays (#4738).
    fury = fury_cast_for(
        character=character,
        fury_commitment=fury_commitment,
        fury_resonance=fury_resonance,
        source_technique=technique,
    )

    captured: dict[str, PowerLedger] = {}

    def _resolve_fn(
        *,
        power: int,  # noqa: ARG001 — power unused; ledger is what the cast pipeline captures
        ledger: PowerLedger,
        extra_modifiers: int = 0,
    ) -> PendingActionResolution:
        captured["ledger"] = ledger
        check_modifier_total = 0
        cast_breakdown = None
        if cast_check is not None and character_sheet is not None:
            from world.magic.services.surroundings import (  # noqa: PLC0415
                surroundings_contributions,
            )

            cast_breakdown = collect_check_modifiers(
                character_sheet,
                cast_check.check_type,
                scene=scene,
                extra_traits=cast_check.extra_traits,
                # #5018: a surroundings restriction the room fails is a named penalty.
                extra_contributions=surroundings_contributions(character, technique),
            )
            check_modifier_total = cast_breakdown.extra_modifiers_total
        heal_inputs = heal or HealRollInputs()
        resolution = start_action_resolution(
            character=character,
            template=action_template,
            target_difficulty=max(difficulty, heal_inputs.difficulty_points),
            context=context,
            check_type=cast_check.check_type if cast_check is not None else None,
            extra_modifiers=(
                extra_modifiers
                + check_modifier_total
                + heal_inputs.extra_modifiers
                + context_modifiers
            ),
            extra_traits=(cast_check.extra_traits if cast_check is not None else ())
            + heal_inputs.extra_traits,
            outcome_lift=outcome_lift,
        )
        # Settled here, not after use_technique: a gate (the Soulfray confirmation) can stop
        # the cast before this closure runs, and then nothing was rolled (#4584).
        if cast_breakdown is not None:
            spend_or_defer_condition_uses(resolution, cast_breakdown)
        # What the cast does to its targets runs here, inside the cast's resolution, as a
        # fight cast's does: a treatment's anima then joins the cast's one Soulfray accrual.
        if after_roll is not None:
            after_roll(resolution, ledger)
        return resolution

    technique_result = use_technique(
        character=character,
        technique=technique,
        resolve_fn=_resolve_fn,
        confirm_soulfray_risk=confirm_soulfray_risk,
        applicable_threads=applicable_threads,
        cast_pull=cast_pull,
        pull_target=target,
        cast_check=cast_check,
        fury=fury,
        power_intensity_bonus=perk_delta,
        apply_variant=apply_variant,
        preferred_resonance=preferred_resonance,
        # Soulfray kills only in combat encounters (#4098 fix round 2) — a
        # standalone scene cast is never a CombatEncounter, so a character_loss
        # Soulfray consequence can never be selected here.
        lethal=False,
        # #3771: sent by _resolve_and_pose_cast, after the cast's own line.
        defer_place_lines=True,
    )

    # Soulfray gate: use_technique returned without resolving — propagate None result.
    fury_res = fury.resolution if fury is not None else None
    if not technique_result.confirmed:
        return None, None, fury_res

    resolution_result: PendingActionResolution = technique_result.resolution_result  # type: ignore[assignment]
    power_ledger = captured.get("ledger")
    result = EnhancedSceneActionResult(
        action_resolution=resolution_result,
        action_key=CAST_ACTION_KEY,
        technique_result=technique_result,
        power_ledger=power_ledger,
        fury_committed=fury.realized_tier if fury else None,
    )
    return result, power_ledger, fury_res


def create_cast_outcome_pose(  # noqa: PLR0913 - all params describe one pose; cohesive
    *,
    scene: Scene,
    caster_persona: Persona,
    target_persona: Persona | None,
    technique: Technique,
    result: EnhancedSceneActionResult,
    audience: CastAudience,
    power_ledger: PowerLedger | None = None,
    fizzle_note: str | None = None,
    technique_name: str | None = None,
) -> Interaction:
    """Author the Narrator OUTCOME pose(s) describing a resolved standalone cast (#2710).

    Returns the **attributed** pose — the one the caller wires to
    ``SceneActionRequest.result_interaction``. A concealed cast additionally mints one
    pose per lower attribution tier (#2734); those are scene-linked but deliberately
    unlinked from any per-request FK, since ``result_interaction`` is a ``OneToOne`` and
    can only ever point at one row. Combat's broadcast poses work the same way.

    Only the attributed pose carries ``target_personas``: that FK drives "this pose is
    about you" surfacing, and naming the target alongside an unattributed line re-opens
    the attribution the lower tiers exist to withhold.

    Those target rows are attached with ``write_target_personas`` AFTER the pose is
    created, never through ``create_interaction``'s own validated ``target_personas``
    kwarg. ADR-0293 decision 3: a system-authored row records what happened, and only a
    player-authored row that addresses someone is governed by reachability. This is a
    Narrator-authored OUTCOME record of a resolved cast, the exact sibling of combat's
    ``broadcast_action_outcome`` (``world/combat/interaction_services.py``), which routes
    its own targets the same way and for the same reason. Concretely, the validated kwarg
    would refuse on both branches here: the unconcealed pose is room-heard and anchored on
    the WRITER's location, and the Narrator's character is never physically placed, so
    there is no room to test presence against; and the concealed pose's ``receivers`` are
    ``audience.full``, which is who could attribute the CASTER -- a hostile target who
    failed the detection roll lands in ``effect_only`` instead and would be refused every
    time concealment works as designed.

    Args:
        audience: Who perceived this cast, from ``resolve_cast_audience``. When
            ``audience.concealed`` is False, behavior is byte-identical to before
            #2710 — a single DEFAULT-visibility, room-heard pose.
        fizzle_note: Optional explanatory note appended to the narration when a
            declared pull could not be charged (e.g. resonance drained mid-consent).
        technique_name: Optional display name override. When provided (e.g. a
            gift-technique's unlocked-variant name from #1581), uses this in the
            narration instead of ``technique.name``.

    Every row this function creates -- the unconcealed pose, the concealed
    attributed pose, and each lower attribution tier from ``_emit_tier`` -- is
    delivered live on commit (#3807) via ``deliver_outcome_interaction``.
    """
    main_result = result.action_resolution.main_result
    check_result = main_result.check_result if main_result is not None else None
    outcome_label = check_result.outcome_name if check_result is not None else "Unknown"
    success_level = check_result.success_level if check_result is not None else 0

    # Price clause (#4099): the authored cast-narration line of the price THIS cast
    # paid (use_technique's one decision), never the hold's price — a cast that
    # lacked the price's component narrates no cost.
    from world.magic.services.technique_personalization import (  # noqa: PLC0415
        paid_price_snippet,
    )

    technique_result = result.technique_result
    price_snippet = paid_price_snippet(
        technique_result.price_paid if technique_result is not None else None
    )

    narration = render_cast_outcome_narration(
        actor_label=caster_persona.name,
        technique_name=technique_name if technique_name is not None else technique.name,
        target_label=target_persona.name if target_persona is not None else None,
        outcome_label=outcome_label,
        success_level=success_level,
        power_ledger=power_ledger,
        fizzle_note=fizzle_note,
        price_snippet=price_snippet,
    )

    # #3807: every row this function creates was persisted and delivered to
    # nobody live. Location comes from the scene, not the writer -- the Narrator
    # persona is never physically placed (a receiver-scoped row below still
    # reaches its receivers regardless; only a room-heard row needs this).
    location = scene.room

    if not audience.concealed:
        unconcealed_pose = create_interaction(
            persona=get_or_create_narrator_persona(),
            content=narration,
            mode=InteractionMode.OUTCOME,
            scene=scene,
        )
        if target_persona is not None:
            write_target_personas(unconcealed_pose, [target_persona])
        deliver_outcome_interaction(unconcealed_pose, location=location)
        return unconcealed_pose

    from world.magic.narration import (  # noqa: PLC0415
        render_unattributed_cast_narration,
        render_vague_cast_narration,
    )

    pose = create_interaction(
        persona=get_or_create_narrator_persona(),
        content=narration,
        mode=InteractionMode.OUTCOME,
        scene=scene,
        receivers=audience.full,
        visibility=InteractionVisibility.PERCEIVED_ONLY,
    )
    if target_persona is not None:
        write_target_personas(pose, [target_persona])
    deliver_outcome_interaction(pose, location=location)

    # Empty when the technique has no perceptible effect, which is also exactly when
    # resolve_cast_audience leaves effect_only empty — the two agree by construction.
    unattributed = render_unattributed_cast_narration(
        target_persona.name if target_persona is not None else None
    )

    def _emit_tier(recipients: list[Persona], content: str) -> None:
        if not recipients or not content:
            return
        tier_interaction = create_interaction(
            persona=get_or_create_narrator_persona(),
            content=content,
            mode=InteractionMode.OUTCOME,
            scene=scene,
            receivers=recipients,
            visibility=InteractionVisibility.PERCEIVED_ONLY,
        )
        deliver_outcome_interaction(tier_interaction, location=location)

    _emit_tier(audience.vague, render_vague_cast_narration(unattributed))
    _emit_tier(audience.effect_only, unattributed)

    return pose


def _conceal_action_interaction(action_interaction: Interaction, audience: CastAudience) -> None:
    """Thin alias kept for this module's callers; the implementation moved to
    ``world.magic.services.cast_observation`` in #2734 so combat can share it."""
    from world.magic.services.cast_observation import (  # noqa: PLC0415
        conceal_action_interaction,
    )

    conceal_action_interaction(action_interaction, audience)


def _cast_display_form(
    caster_persona: Persona,
    technique: Technique,
    use_base_form: bool,
    preferred_resonance: Resonance | None,
) -> tuple[str, int]:
    """Resolve the cast form's display name and base intensity."""
    character = caster_persona.character_sheet.character
    # #1581: pose and cost reflect the gift-technique's unlocked variant by default.
    # When use_base_form=True, bypass variant resolution and use the raw technique.
    # #2022: when the technique was role-granted, resolve the variant by the
    # COVENANT_ROLE thread level, not the GIFT thread level.
    if use_base_form:
        resolved_name = technique.name
        resolved_intensity = technique.intensity
        form_applies = False
    else:
        from world.magic.specialization.services import resolve_specialized_variant  # noqa: PLC0415

        # Look up the CharacterTechnique to check for role_source provenance.
        char_technique = CharacterTechnique.objects.filter(
            character_id=caster_persona.character_sheet_id,
            technique=technique,
        ).first()
        resolved = resolve_specialized_variant(
            entity=technique,
            character=character,
            character_technique=char_technique,
            preferred_resonance=preferred_resonance,
        )
        resolved_name = resolved.name
        resolved_intensity = resolved.intensity
        # ``resolve_specialized_variant`` returns the bare ``Technique`` unchanged
        # (no ``.variant`` attribute) when nothing covers it — a sheetless caster
        # or no GIFT thread on this technique's gift — so only a resolved value
        # exposing a non-None ``.variant`` counts as "a form applies".
        try:
            form_applies = resolved.variant is not None
        except AttributeError:
            form_applies = False

    # #4099 fix (#4110 CI round): a custom name personalizes the technique, but a
    # specialized FORM describes what actually happened in THIS cast — so the
    # form's own name wins whenever one applies, and the caster's own name is
    # used only for the base form (ADR-4099/docs/systems/magic.md are silent on
    # this interaction; ruled here). Skip ``technique_display_name`` entirely
    # when a form applies so a custom name never masks which form was cast.
    if not form_applies:
        from world.magic.services.technique_personalization import (  # noqa: PLC0415
            technique_display_name,
        )

        resolved_name = technique_display_name(character, technique, fallback=resolved_name)

    return resolved_name, resolved_intensity


def _take_part_by_casting(scene: Scene, character: ObjectDB) -> None:  # noqa: OBJECTDB_PARAM
    """Join the caster's account to the scene they cast in, as posing and fighting do (#3771).

    Without it a character who has only cast is outside the scene to the cast's own
    treatments. Only a caster standing in the scene's room joins: a request that waited for
    consent resolves after its caster may have left, and membership opens a private scene's log.
    """
    from world.scenes.interaction_services import ensure_scene_participation  # noqa: PLC0415

    if scene.location_id is not None and scene.location_id == character.db_location_id:
        ensure_scene_participation(scene, character)


def _cast_targets_by_kind(
    *,
    technique: Technique,
    caster_persona: Persona,
    target_persona: Persona | None,
    supplied_personas: list[Persona] | None,
) -> dict[str, list]:
    """The characters a scene cast's conditions land on, keyed by the technique's relationship."""
    relationship = derive_target_relationship(technique)
    if relationship == ConditionTargetKind.SELF:
        # A SELF technique's effect always lands on the caster, independent of the
        # technique's target_type cardinality — mirrors combat's _resolve_condition_target,
        # where SELF resolves to caster_od unconditionally. resolve_targets is
        # cardinality-driven (SINGLE + no supplied target → []), so a self-cast with
        # the default SINGLE cardinality would otherwise resolve to no targets and
        # silently drop the condition.
        return {relationship: [caster_persona.character_sheet.character]}
    # Use the caller-supplied list when provided (FILTERED_GROUP picks a subset);
    # fall back to the single-target form for SELF/SINGLE/AREA paths.
    resolved_personas = resolve_targets(
        technique=technique,
        initiator_persona=caster_persona,
        supplied_personas=_supplied_or_single(supplied_personas, target_persona),
    )
    return {relationship: [p.character_sheet.character for p in resolved_personas]}


def _heal_cast_roll(
    resolution: PendingActionResolution,
    *,
    technique: Technique,
    resonance: Resonance | None,
    ledger: PowerLedger,
) -> CastRoll | None:
    """The scene cast's own roll as a heal reads it (#5424), or None when nothing was rolled."""
    from world.magic.types.magic_skills import CastCheck  # noqa: PLC0415
    from world.mechanics.level_terms import LevelTermContext  # noqa: PLC0415

    main_result = resolution.main_result
    if main_result is None:
        return None
    result = main_result.check_result
    return CastRoll(
        result=result,
        extra_traits=tuple(resolution.extra_traits),
        context=LevelTermContext(
            technique=technique,
            cast_resonance=resonance,
            power_ledger=ledger,
            cast_check=CastCheck(
                check_type=result.check_type, extra_traits=resolution.extra_traits
            ),
        ),
    )


def _apply_cast_effects(  # noqa: PLR0913 - one cast's effects, bound once by its caller
    resolution: PendingActionResolution,
    ledger: PowerLedger,
    *,
    scene: Scene,
    character: ObjectDB,  # noqa: OBJECTDB_PARAM - the caster's character, as use_technique takes it
    caster_persona: Persona,
    target_persona: Persona | None,
    technique: Technique,
    preferred_resonance: Resonance | None,
    position_params: dict[str, int] | None,
    soulfray_consented: bool,
    resolved_intensity: int,
    applied: list[AppliedConditionResult],
    targets_by_kind: dict[str, list],
    vow_effects: list[FiredVowEffect],
    chosen_wounds: Mapping[int, Wound] | None = None,
) -> None:
    """What the cast does to its targets, run as the roll settles.

    Inside ``use_technique``'s resolution, as a fight cast's effects are, so a treatment's
    anima joins the cast's one Soulfray accrual and the caster reads one reveal (#5363).
    Every condition row's outcome is added to ``applied``.
    """
    _take_part_by_casting(scene, character)

    # #5124: a cast on a person earns what it feeds, scaled by the cast's own roll. This one
    # seam covers every cast that resolves in the scene.
    if resolution.main_result is not None:
        from world.magic.services.kindling import award_scene_act  # noqa: PLC0415

        award_scene_act(
            caster_persona.character_sheet,
            target_persona.character_sheet if target_persona is not None else None,
            technique,
            resolution.main_result.check_result.outcome,
            check_type=resolution.main_result.check_result.check_type,
            # #5394: a magic check carries its Path's stats as terms of the roll.
            extra_traits=resolution.extra_traits,
        )

    # Apply technique-authored conditions to resolved targets.
    main_result = resolution.main_result
    success_level = main_result.check_result.success_level if main_result is not None else 0
    effective_power = ledger.total if ledger is not None else resolved_intensity
    # The caster's condition severity and duration modifiers (#4822), worked out per target so
    # an opponent scope reads who each condition lands on (#4823), ride the technique's own
    # rows only; the signature and vow rows below keep their own sources.
    from world.magic.specialization.services import cast_resonance_for  # noqa: PLC0415

    cast_resonance = cast_resonance_for(
        character, technique, preferred_resonance, refuse_off_thread=False
    )
    condition_bonus = TechniqueConditionBonus.for_cast(
        caster_persona.character_sheet, technique, cast_resonance=cast_resonance
    )
    # #5403: one record for the whole cast, so a perk or vow row never counts as a later
    # cast of a sight the technique's own row just applied.
    cast_applied: CastApplied = set()
    applied.extend(
        apply_technique_conditions(
            technique=technique,
            success_level=success_level,
            effective_power=effective_power,
            targets_by_kind=targets_by_kind,
            source_character=character,
            position_params=position_params,
            soulfray_consented=soulfray_consented,
            target_bonus=condition_bonus.for_target,
            cast_applied=cast_applied,
        )
    )
    # Thread perks (#4458): apply every active perk's cast conditions through the SAME
    # shared seam, over the same resolved targets. No-op when the thread holds no active perk
    # or none carries a condition row.
    applied.extend(
        apply_perk_conditions(
            character=character,
            technique=technique,
            success_level=success_level,
            effective_power=effective_power,
            targets_by_kind=targets_by_kind,
            source_character=character,
            soulfray_consented=soulfray_consented,
            cast_applied=cast_applied,
        )
    )
    # Technique treatment (#2668): perform bounded-mend treatments on resolved
    # targets. Fires BEFORE remove_technique_conditions so the wound condition
    # is still present when the treatment looks for it. No-op when the technique
    # has no treatment rows.
    # A heal rides the cast's own roll (#5424): its grade and roll set the amount healed.
    cast_roll = _heal_cast_roll(
        resolution, technique=technique, resonance=cast_resonance, ledger=ledger
    )
    apply_technique_treatments(
        technique=technique,
        success_level=success_level,
        effective_power=effective_power,
        targets_by_kind=targets_by_kind,
        source_character=character,
        scene=scene,
        cast_roll=cast_roll,
        chosen_wounds=chosen_wounds,
    )
    # Covenant vow added effects (#4581): the staff-authored payload the caster's own
    # vow, or a co-present covenant ally's, adds to this cast. Same resolved targets
    # and same seams as the technique's own payload. Read only for a cast that landed
    # (success level 1+), the same gate combat spends a limited row on, so a row
    # authored at minimum_success_level 0 never lands on a sub-success cast. No ledger
    # write: out of combat no once-per-round or once-per-fight row can fire. After the
    # technique's treatments and before its removals: the seam runs every vow treatment
    # before any vow removal, so all treatments precede all removals.
    if success_level >= 1:
        from world.covenants.added_effects import apply_vow_effect_payloads  # noqa: PLC0415

        vow_applied, _removed = apply_vow_effect_payloads(
            vow_effects,
            technique=technique,
            success_level=success_level,
            effective_power=effective_power,
            targets_by_kind=targets_by_kind,
            source_character=character,
            scene=scene,
            soulfray_consented=soulfray_consented,
            cast_applied=cast_applied,
            cast_roll=cast_roll,
        )
        applied.extend(vow_applied)
    # Dispel/cleanse sibling (#1585): strip technique-authored conditions from the
    # same resolved targets. Independent of the apply call — a technique may apply
    # some conditions and remove others. No-op when the technique has no
    # removed_conditions rows.
    remove_technique_conditions(
        technique=technique,
        success_level=success_level,
        effective_power=effective_power,
        targets_by_kind=targets_by_kind,
        source_character=character,
    )


def _settle_or_release_check_context(
    opened: OpenedCheckContext,
    request: SceneActionRequest,
    result: EnhancedSceneActionResult,
    pose: Interaction,
) -> None:
    """Settle the opened check context on the cast's roll, or release it when the cast made none.

    The record hangs on the cast's attributed pose. A cast stores no roll of its own, so the
    record keeps the result tier itself.
    """
    from world.quirks.check_context import (  # noqa: PLC0415
        release_check_context,
        settle_check_context,
    )

    main = result.action_resolution.main_result
    if main is None:
        release_check_context(opened, scene_action_request=request)
        return
    settle_check_context(opened, main.check_result, interaction=pose)


def _chosen_wounds_by_sheet(
    target_persona: Persona | None, chosen_wound: Wound | None
) -> dict[int, Wound] | None:
    """The wound a heal was aimed at, keyed by the target's sheet, or None for no choice."""
    if chosen_wound is None or target_persona is None:
        return None
    return {target_persona.character_sheet_id: chosen_wound}


def _resolve_and_pose_cast(  # noqa: PLR0913 - one cohesive cast resolution
    *,
    request: SceneActionRequest,
    scene: Scene,
    caster_persona: Persona,
    target_persona: Persona | None,
    technique: Technique,
    fury_commitment: FuryTier | None = None,
    fury_resonance: Resonance | None = None,
    cast_pull: CastPullDeclaration | None = None,
    supplied_personas: list[Persona] | None = None,
    confirm_soulfray_risk: bool = True,
    soulfray_consented: bool | None = None,
    use_base_form: bool = False,
    position_params: dict[str, int] | None = None,
    preferred_resonance: Resonance | None = None,
    chosen_wound: Wound | None = None,
) -> tuple[EnhancedSceneActionResult | None, PowerLedger | None, Interaction | None]:
    """Resolve a persisted standalone-cast request, mark it RESOLVED, author the OUTCOME pose.

    Called by the immediate path on the request it just created. The caller MUST wrap this
    in ``transaction.atomic()``.

    Args:
        supplied_personas: For FILTERED_GROUP techniques, the player-picked subset of
            targets already resolved from ``target_persona_ids``. Passed directly to
            ``resolve_targets`` as ``supplied_personas``. If ``None``, falls back to
            ``[target_persona]`` (the pre-existing single-target path).
        soulfray_consented: The caster's Soulfray consent (#3573) to stamp on any
            condition minted by this cast. When ``None`` (the default, used by the
            immediate path), derived from ``confirm_soulfray_risk`` - that flag
            means "the caster confirmed this cast" on the immediate path, so it
            doubles as consent there.
        chosen_wound: The wound a heal at ``target_persona`` was aimed at (#5436), or ``None``
            to mend the target's most healable wound.
    """
    soulfray_consented = confirm_soulfray_risk if soulfray_consented is None else soulfray_consented
    character = caster_persona.character_sheet.character
    target = target_persona.character_sheet.character if target_persona is not None else None

    resolved_name, resolved_intensity = _cast_display_form(
        caster_persona, technique, use_base_form, preferred_resonance
    )

    difficulty = derive_cast_difficulty(technique)
    # Worked out before the roll: a heal's wounds set its difficulty (#5424).
    targets_by_kind = _cast_targets_by_kind(
        technique=technique,
        caster_persona=caster_persona,
        target_persona=target_persona,
        supplied_personas=supplied_personas,
    )
    from world.covenants.added_effects import vow_added_effects_for_cast  # noqa: PLC0415

    # Out of combat no row is spent and none depends on the roll but the success gate, so the
    # vow effects riding the cast are known before it (a vow's mend rides the heal's roll too).
    vow_effects = vow_added_effects_for_cast(
        caster_persona.character_sheet,
        technique,
        resolution=None,
        target=target_persona.character_sheet if target_persona is not None else None,
    )
    chosen_wounds = _chosen_wounds_by_sheet(target_persona, chosen_wound)
    heal = heal_roll_inputs(
        technique=technique,
        targets_by_kind=targets_by_kind,
        source_character=character,
        vow_effects=vow_effects,
        chosen_wounds=chosen_wounds,
    )

    applied: list[AppliedConditionResult] = []

    # #5381: what the caster says this cast is about, opened as the roll happens. The
    # request was made a moment ago in this transaction, so "stored" is only how the
    # context travels; None for a cast that carries none.
    from world.quirks.check_context import (  # noqa: PLC0415
        open_stored_check_context,
        release_check_context,
    )

    opened = open_stored_check_context(
        caster_persona.character_sheet,
        check_type=technique.action_template.check_type,
        scene_action_request=request,
    )

    from world.magic.services.cast_observation import CastNotice, noticing_cast  # noqa: PLC0415

    # Who noticed is rolled once: a vow's line, sent while the cast resolves, reads the same
    # answer as the pose below (#5659).
    notice = CastNotice(character, technique, cast_openly=request.cast_openly)
    with noticing_cast(notice):
        result, power_ledger, fury_res = _resolve_cast(
            technique=technique,
            character=character,
            target=target,
            difficulty=difficulty + (opened.difficulty_shift if opened is not None else 0),
            context_modifiers=opened.extra_modifiers if opened is not None else 0,
            outcome_lift=opened.outcome_lift if opened is not None else 0,
            scene=scene,
            character_sheet=caster_persona.character_sheet,
            fury_commitment=fury_commitment,
            fury_resonance=fury_resonance,
            cast_pull=cast_pull,
            confirm_soulfray_risk=confirm_soulfray_risk,
            apply_variant=not use_base_form,
            preferred_resonance=preferred_resonance,
            heal=heal,
            after_roll=partial(
                _apply_cast_effects,
                scene=scene,
                character=character,
                caster_persona=caster_persona,
                target_persona=target_persona,
                technique=technique,
                preferred_resonance=preferred_resonance,
                position_params=position_params,
                soulfray_consented=soulfray_consented,
                resolved_intensity=resolved_intensity,
                applied=applied,
                targets_by_kind=targets_by_kind,
                vow_effects=vow_effects,
                chosen_wounds=chosen_wounds,
            ),
        )

    # Soulfray gate: use_technique returned unconfirmed — propagate without resolving.
    if result is None:
        if opened is not None:
            release_check_context(opened, scene_action_request=request)
        return None, None, None
    # #5403: read off the apply's own results, so a window that waits on a sight is told
    # whether this cast put one up.
    result.sight_applied = any(
        row.success and row.target.pk == character.pk and is_sight(row.condition) for row in applied
    )

    request.status = ActionRequestStatus.RESOLVED
    request.resolved_at = timezone.now()
    request.resolved_difficulty = difficulty
    request.save(update_fields=["status", "resolved_at", "resolved_difficulty"])

    audience = notice.audience
    pose = create_cast_outcome_pose(
        scene=scene,
        caster_persona=caster_persona,
        target_persona=target_persona,
        technique=technique,
        result=result,
        audience=audience,
        power_ledger=power_ledger,
        technique_name=resolved_name,
    )
    request.result_interaction = pose.stored
    request.save(update_fields=["result_interaction"])
    if opened is not None:
        _settle_or_release_check_context(opened, request, result, pose)
    # #5403: after the pose, so a sight holder reads the cast first.
    from world.magic.services.perk_casts import tell_perk_sights_of_cast  # noqa: PLC0415

    tell_perk_sights_of_cast(
        caster_persona=caster_persona,
        technique=technique,
        audience=audience,
        location=scene.room,
        scene=scene,
    )
    # #5618: a spectacle reaches those who noticed the cast, resolved above.
    _kindle_scene_cast_spectacle(result, audience, scene.room or character.location)
    # #3771: after the pose, which was registered to go out on commit first.
    tell_deferred_place_resists(character, result.technique_result)

    from world.scenes.interaction_services import create_action_interaction_core  # noqa: PLC0415
    from world.scenes.power_ledger_services import persist_cast_power  # noqa: PLC0415

    action_interaction = create_action_interaction_core(
        persona=caster_persona,
        scene=scene,
        summary_label=f"{resolved_name}",
        fury_committed=fury_res.realized_tier if fury_res else None,
    )
    if audience.concealed:
        _conceal_action_interaction(action_interaction, audience)
    persist_cast_power(
        interaction=action_interaction,
        ledger=power_ledger,
        parts=result.technique_result.power_parts if result.technique_result else (),
    )
    request.action_interaction = action_interaction.stored
    request.save(update_fields=["action_interaction"])

    # #2646: an out-of-combat perception cast by a ground-preparing role
    # holder rides this resolved cast to record/refresh a PreparedGround. Pure
    # rider — no-op unless every condition holds (see the service docstring).
    from world.covenants.perks.services import (  # noqa: PLC0415
        record_ground_preparation_from_cast,
    )

    record_ground_preparation_from_cast(
        caster_persona.character_sheet, technique, character.location
    )

    return result, power_ledger, pose


def _kindle_scene_cast_spectacle(
    result: EnhancedSceneActionResult,
    audience: CastAudience,
    room: ObjectDB | None,  # noqa: OBJECTDB_PARAM - the room the pose is heard in
) -> None:
    """A botch, a critical against the odds or magic got away: those who noticed the cast
    are kindled (#5618)."""
    from world.magic.services.kindling_moments import (  # noqa: PLC0415
        kindle_cast_spectacle,
        sheets_who_noticed,
    )

    main_result = result.action_resolution.main_result
    technique_result = result.technique_result
    kindle_cast_spectacle(
        partial(sheets_who_noticed, audience, room),
        main_result.check_result if main_result is not None else None,
        was_mishap=technique_result is not None and technique_result.was_mishap,
    )


def _resolve_hostile_accepted_cast(
    action_request: SceneActionRequest,
    initiator: Persona,
    target: Persona,
    technique: Technique,
) -> None:
    """Resolve a PENDING hostile cast on consent acceptance into combat.

    Seeds (or feeds) the combat encounter, records the target's risk
    acknowledgement, marks the request RESOLVED, and — for entrance-sourced
    casts — fires flourish-only entrance success hooks (the real success level
    becomes known later at combat round resolution, #2183).
    """
    # A resonance the thread has lost since the request was made falls back to the default:
    # the fight's round action records the resonance the declared cast is worked in.
    held = _stored_cast_resonance_still_held(action_request)
    with transaction.atomic():
        encounter = seed_or_feed_encounter_from_cast(
            caster_sheet=initiator.character_sheet,
            target_sheet=target.character_sheet,
            technique=technique,
            scene=action_request.scene,
            room=action_request.scene.room,
            from_entrance=action_request.originated_as_entrance,
            cast_resonance=held,
        )
        acknowledge_encounter_risk(encounter, target.character_sheet)
        action_request.status = ActionRequestStatus.RESOLVED
        action_request.resolved_at = timezone.now()
        action_request.save(update_fields=["status", "resolved_at"])
    if action_request.originated_as_entrance:
        from actions.definitions.social import run_entrance_success_hooks  # noqa: PLC0415

        run_entrance_success_hooks(
            initiator.character_sheet.character,
            action_request.scene,
            success_level=None,
            target_persona_id=target.pk,
            technique=technique,
        )


def _stored_cast_resonance_still_held(action_request: SceneActionRequest) -> Resonance | None:
    """The resonance stored on a pending cast, or None when it is no longer usable (#5231).

    Time passes between a risk-gated request and its acceptance, and the Gift's thread
    can lose that resonance in between. The cast then resolves in the default resonance:
    a player is never left unable to cast.
    """
    from world.magic.specialization.services import resonance_on_gift_thread  # noqa: PLC0415

    return resonance_on_gift_thread(
        action_request.initiator_persona.character_sheet.character,
        action_request.technique,
        action_request.cast_resonance,
    )


def resolve_accepted_cast(action_request: SceneActionRequest) -> None:
    """Resolve a PENDING standalone cast on the target's acceptance, into combat.

    The only standalone cast that waits for its target is a hostile one that would pull an
    unacknowledged target into a high-risk encounter (#777). Accepting it seeds or feeds
    the combat encounter and records her risk acknowledgement; combat state carries the
    outcome, so nothing is returned. No cast waits because it carries a behaviour-changing
    condition (#5347): that condition is held on its bearer instead
    (``world.conditions.consent``), so a benign cast never reaches here.

    Args:
        action_request: A PENDING SceneActionRequest with ``is_standalone_cast`` True.

    Raises:
        ValueError: The request is not a hostile cast at another character, so it is not
            waiting on a risk acknowledgement.
    """
    initiator = action_request.initiator_persona
    target = action_request.target_persona
    technique = action_request.technique
    if (
        target is None
        or target.character_sheet_id == initiator.character_sheet_id
        or not is_technique_hostile(technique)
    ):
        # A benign request written before #5347 is never turned into a fight. ValueError is
        # what the consent seams refuse cleanly (the web respond view answers it with a 400).
        msg = "That cast is not waiting for anyone's answer."
        raise ValueError(msg)
    _resolve_hostile_accepted_cast(action_request, initiator, target, technique)


def _route_filtered_group_cast(  # noqa: PLR0913
    *,
    scene: Scene,
    initiator_persona: Persona,
    technique: Technique,
    fury_commitment: FuryTier | None,
    fury_resonance: Resonance | None,
    cast_pull: CastPullDeclaration | None,
    supplied_personas: list[Persona],
    confirm_soulfray_risk: bool = True,
    soulfray_consented: bool | None = None,
    use_base_form: bool = False,
    position_params: dict[str, int] | None = None,
    preferred_resonance: Resonance | None = None,
    cast_openly: bool = False,
    check_context: CheckContext | None = None,
) -> CastResult:
    """Route a FILTERED_GROUP cast that has a player-supplied persona list.

    Raises InvalidCastTarget for a hostile cast (a deferred path). A behaviour-changing
    condition among its effects resolves at once and is held on each player character it
    lands on (#5347), so it needs no refusal here.
    """
    if is_technique_hostile(technique):
        # TODO(#1321 follow-up): multi-target hostile FILTERED_GROUP needs
        # per-target combat seeds; not yet supported.
        msg = "You can't cast a hostile technique on several chosen targets outside a fight."
        raise InvalidCastTarget(msg)
    return _route_immediate_cast(
        scene=scene,
        initiator_persona=initiator_persona,
        target_persona=None,  # no single primary target; resolve_targets uses supplied_personas
        technique=technique,
        fury_commitment=fury_commitment,
        fury_resonance=fury_resonance,
        cast_pull=cast_pull,
        supplied_personas=supplied_personas,
        confirm_soulfray_risk=confirm_soulfray_risk,
        soulfray_consented=soulfray_consented,
        use_base_form=use_base_form,
        position_params=position_params,
        preferred_resonance=preferred_resonance,
        cast_openly=cast_openly,
        check_context=check_context,
    )


def _route_other_pc_cast(  # noqa: PLR0913
    *,
    scene: Scene,
    initiator_persona: Persona,
    target_persona: Persona,
    technique: Technique,
    fury_commitment: FuryTier | None,
    fury_resonance: Resonance | None,
    cast_pull: CastPullDeclaration | None,
    confirm_soulfray_risk: bool = True,
    soulfray_consented: bool | None = None,
    use_base_form: bool = False,
    position_params: dict[str, int] | None = None,
    originated_as_entrance: bool = False,
    preferred_resonance: Resonance | None = None,
    cast_openly: bool = False,
    check_context: CheckContext | None = None,
    chosen_wound: Wound | None = None,
) -> CastResult:
    """Route a cast directed at another PC (not the caster's own sheet).

    A hostile cast seeds or feeds combat; every other cast resolves at once. A
    behaviour-changing condition the cast carries does not hold the cast: it lands held on
    the target until she answers (#5347, ``world.conditions.consent``).
    """
    renewal = is_allegiance_renewal(
        technique,
        caster=initiator_persona.character_sheet.character,
        target=target_persona.character_sheet.character,
    )
    if renewal:
        return _route_immediate_cast(
            scene=scene,
            initiator_persona=initiator_persona,
            target_persona=target_persona,
            technique=technique,
            fury_commitment=fury_commitment,
            fury_resonance=fury_resonance,
            cast_pull=cast_pull,
            confirm_soulfray_risk=confirm_soulfray_risk,
            soulfray_consented=soulfray_consented,
            use_base_form=use_base_form,
            position_params=position_params,
            preferred_resonance=preferred_resonance,
            cast_openly=cast_openly,
            check_context=check_context,
            chosen_wound=chosen_wound,
        )
    if is_technique_hostile(technique):
        if cast_pull is not None:
            msg = "Pulls cannot be declared on hostile casts."
            raise InvalidCastTarget(msg)
        return _route_hostile_cast(
            scene=scene,
            initiator_persona=initiator_persona,
            target_persona=target_persona,
            technique=technique,
            originated_as_entrance=originated_as_entrance,
            cast_openly=cast_openly,
            preferred_resonance=preferred_resonance,
        )
    return _route_immediate_cast(
        scene=scene,
        initiator_persona=initiator_persona,
        target_persona=target_persona,
        technique=technique,
        fury_commitment=fury_commitment,
        fury_resonance=fury_resonance,
        cast_pull=cast_pull,
        confirm_soulfray_risk=confirm_soulfray_risk,
        soulfray_consented=soulfray_consented,
        use_base_form=use_base_form,
        position_params=position_params,
        preferred_resonance=preferred_resonance,
        cast_openly=cast_openly,
        check_context=check_context,
        chosen_wound=chosen_wound,
    )


def _not_able_line(caster: CharacterSheet, technique: Technique) -> str:
    """Why ``caster`` cannot perform ``technique``: the shared line, and the first capability
    they lack ("Speaking needs a voice.")."""
    from actions.inputs.requirements import lack_of  # noqa: PLC0415

    missed = unmet_requirements(caster, [technique]).get(technique.pk)
    if missed is None:
        return NOT_ABLE_MESSAGE
    reason, values = lack_of(missed.capability.name)
    return InputRefused(NOT_ABLE_MESSAGE, reason, {"act": technique.name, **values}).user_message


def _refuse_closed_cast_targets(
    scene: Scene, caster: CharacterSheet, targets: list[Persona]
) -> None:
    """Refuse a cast naming a player's character across a block or mute (#5846).

    A fight both are already in goes on as it is, healing included. A cast that names nobody,
    an area cast among them, is not asked, and a character that does not answer for itself
    takes the cast as before.
    """
    from world.roster.services.activity import answers_for_itself  # noqa: PLC0415
    from world.scenes.action_services import not_receptive_refusal  # noqa: PLC0415

    asked = [
        persona
        for persona in targets
        if persona.character_sheet_id != caster.pk and answers_for_itself(persona.character_sheet)
    ]
    closed = closed_request_targets(
        sender_sheet=caster,
        target_sheets=[persona.character_sheet for persona in asked],
        flag=True,
        scene=scene,
        unless=lambda sheet: share_a_fight(scene, caster, sheet),
    )
    if closed:
        persona = next(persona for persona in asked if persona.character_sheet == closed[0])
        raise InvalidCastTarget(not_receptive_refusal(persona))


def request_technique_cast(  # noqa: PLR0913
    *,
    scene: Scene,
    initiator_persona: Persona,
    target_persona: Persona | None = None,
    technique: Technique,
    fury_commitment: FuryTier | None = None,
    fury_resonance: Resonance | None = None,
    cast_pull: CastPullDeclaration | None = None,
    supplied_personas: list[Persona] | None = None,
    confirm_soulfray_risk: bool = True,
    soulfray_consented: bool | None = None,
    use_base_form: bool = False,
    position_params: dict[str, int] | None = None,
    originated_as_entrance: bool = False,
    preferred_resonance: Resonance | None = None,
    cast_openly: bool = False,
    check_context: CheckContext | None = None,
    chosen_wound: Wound | None = None,
) -> CastResult:
    """Route a standalone technique cast per the combat/immediate matrix.

    Args:
        scene: The scene the cast happens in.
        initiator_persona: The casting persona (FK to a CharacterSheet).
        target_persona: The targeted persona, or None for self/room/no-target.
        technique: The technique being cast (must be castable standalone).
        fury_commitment: Optional FuryTier the player declared.
        fury_resonance: the kindled Resonance she gives in to (its strength caps the tier).
        cast_pull: Optional declared thread pull. Charged in-line on the
            immediate path; rejected on hostile casts (combat pulls go through
            ``CombatPull``).
        check_context: Optional goal, like or struggle the caster says the cast is about,
            and a reverie to spend on it (#5381). Opened as the cast rolls, on every
            route that resolves in the scene. A hostile cast that seeds or feeds a fight
            rolls nothing here, and its context is not carried into the fight.
        supplied_personas: For FILTERED_GROUP techniques, the people the player picked. All
            of them must be in the caster's view, or the cast is refused (#5774). Those who
            meet the technique's ``target_prerequisites`` are reached (``resolve_targets``).
            Only the immediate (benign) path is supported; a hostile FILTERED_GROUP
            raises ``InvalidCastTarget``.
        confirm_soulfray_risk: When ``False`` and the caster has an active Soulfray
            stage, the cast is halted before resolving and a ``CastResult`` with
            ``soulfray_warning`` populated (and no request row) is returned. Defaults
            ``True`` so all existing callers are unaffected.
        soulfray_consented: The caster's explicit consent (#3573) to hold a
            ward-bearing cast's protective condition alive past zero anima via
            Soulfray. ``None`` (the default) preserves every existing caller's
            behavior unchanged - forwarded through to ``_resolve_and_pose_cast``,
            which derives it from ``confirm_soulfray_risk`` when ``None``. The web
            standalone-cast view MUST pass an explicit bool: its
            ``confirm_soulfray_risk`` defaults ``True`` (the telnet-only soulfray
            halt/accept flow must not block web casts), so without an explicit
            value here every web cast would be silently stamped consented.
        originated_as_entrance: Marks the cast as dispatched by a technique-driven
            combat entrance (#2183). Threaded onto the ``SceneActionRequest`` row on
            the other-PC hostile paths (combat seeding and the risk-gated PENDING) only —
            the self/room/no-target immediate path resolves in this same call and
            has no later resolution step to gate. Defaults ``False`` so all existing
            callers are unaffected.
        chosen_wound: The wound a heal at ``target_persona`` is aimed at (#5436). Read only by
            a treatment that mends; it falls back to the target's most healable wound when it
            is not the target's or has nothing left to heal.
        cast_openly: One-way waiver of the caster's style-imposed cast concealment
            for this cast (#2710). It can only remove concealment a subtle style
            already imposes; it can never add concealment to an overt style.
            Persisted on the ``SceneActionRequest`` (rather than threaded through
            the call stack alone) so a risk-gated hostile cast, resolved at accept
            time, still reads the caster's choice. Defaults ``False`` so all
            existing callers are unaffected.

    Returns:
        A CastResult whose populated payload depends on the routing branch taken.

    Raises:
        ValidationError: If the caster does not know the technique.
        MagicError: If the caster cannot perform the technique now, with what they lack.
        TechniqueNotCastable: If the technique has no action template.
        InvalidCastTarget: If ``supplied_personas`` is provided for a hostile
            FILTERED_GROUP technique (a deferred path), if a hostile AREA technique is cast
            with nobody picked and somebody else in the room, if somebody picked is not here
            for the caster to see, or if a pull is declared on a hostile cast (#5774).
    """
    knows_technique = CharacterTechnique.objects.filter(
        character_id=initiator_persona.character_sheet_id,
        technique=technique,
    ).exists()
    if not knows_technique:
        msg = f"Character does not know technique '{technique}'."
        raise ValidationError(msg)

    # The one question a fight asks before it lets her cast (ADR-0167), asked before any route
    # so that a hostile cast seeds no fight and a refused one costs nothing (#5777).
    if not technique_performable(initiator_persona.character_sheet, technique):
        raise MagicError(_not_able_line(initiator_persona.character_sheet, technique))

    if preferred_resonance is not None:
        # #5231: refuse a resonance the Gift's thread does not hold before any route, so a
        # risk-gated hostile cast refuses now rather than when it later resolves.
        from world.magic.specialization.services import cast_resonance_for  # noqa: PLC0415

        cast_resonance_for(
            initiator_persona.character_sheet.character, technique, preferred_resonance
        )

    if not technique.action_template_id:
        raise TechniqueNotCastable

    picked = _supplied_or_single(supplied_personas, target_persona)
    if personas_out_of_view(initiator_persona, picked):
        # Somebody picked has left or hidden since: refused before any anima is paid, and
        # before anything is asked about the target, so the answer is always this one (#5774).
        raise InvalidCastTarget(CANNOT_SEE_THEM_MESSAGE)

    validate_cast_target(
        technique=technique,
        initiator_persona=initiator_persona,
        target_personas=[target_persona] if target_persona is not None else [],
    )

    # Whoever the cast names: the one it is aimed at, whatever the technique reaches, and
    # for a group the people picked (#5846).
    named = [target_persona] if target_persona is not None else []
    if technique.target_type == ActionTargetType.FILTERED_GROUP:
        named += supplied_personas or []
    _refuse_closed_cast_targets(scene, initiator_persona.character_sheet, named)

    if supplied_personas is not None and technique.target_type == ActionTargetType.FILTERED_GROUP:
        return _route_filtered_group_cast(
            scene=scene,
            initiator_persona=initiator_persona,
            technique=technique,
            fury_commitment=fury_commitment,
            fury_resonance=fury_resonance,
            cast_pull=cast_pull,
            supplied_personas=supplied_personas,
            confirm_soulfray_risk=confirm_soulfray_risk,
            soulfray_consented=soulfray_consented,
            use_base_form=use_base_form,
            position_params=position_params,
            preferred_resonance=preferred_resonance,
            cast_openly=cast_openly,
            check_context=check_context,
        )

    # Inline the other-PC check (rather than a bool var) so the type checker can
    # narrow ``target_persona`` to non-None inside the block.
    if (
        target_persona is not None
        and target_persona.character_sheet_id != initiator_persona.character_sheet_id
    ):
        return _route_other_pc_cast(
            scene=scene,
            initiator_persona=initiator_persona,
            target_persona=target_persona,
            technique=technique,
            fury_commitment=fury_commitment,
            fury_resonance=fury_resonance,
            cast_pull=cast_pull,
            confirm_soulfray_risk=confirm_soulfray_risk,
            soulfray_consented=soulfray_consented,
            use_base_form=use_base_form,
            position_params=position_params,
            originated_as_entrance=originated_as_entrance,
            preferred_resonance=preferred_resonance,
            cast_openly=cast_openly,
            check_context=check_context,
            chosen_wound=chosen_wound,
        )

    if (
        technique.target_type == ActionTargetType.AREA
        and is_technique_hostile(technique)
        and _somebody_else_in_the_room(initiator_persona)
    ):
        # Harm to other people starts or joins a fight, and this route does neither (#5774).
        raise InvalidCastTarget(HOSTILE_AREA_MESSAGE)

    return _route_immediate_cast(
        scene=scene,
        initiator_persona=initiator_persona,
        target_persona=target_persona,
        technique=technique,
        fury_commitment=fury_commitment,
        fury_resonance=fury_resonance,
        cast_pull=cast_pull,
        confirm_soulfray_risk=confirm_soulfray_risk,
        soulfray_consented=soulfray_consented,
        use_base_form=use_base_form,
        position_params=position_params,
        preferred_resonance=preferred_resonance,
        cast_openly=cast_openly,
        check_context=check_context,
        chosen_wound=chosen_wound,
    )


def _create_cast_request(  # noqa: PLR0913
    *,
    scene: Scene,
    initiator_persona: Persona,
    target_persona: Persona | None,
    technique: Technique,
    status: str,
    fury_commitment: FuryTier | None = None,
    fury_resonance: Resonance | None = None,
    resolved_at: datetime | None = None,
    originated_as_entrance: bool = False,
    cast_openly: bool = False,
    cast_resonance: Resonance | None = None,
) -> SceneActionRequest:
    """Create a SceneActionRequest for a standalone cast.

    Shared by all three routing branches so the identical create() call is not
    copy-pasted across ``_route_benign_cast``, ``_route_hostile_cast``, and
    ``_route_immediate_cast``. The hostile branch passes ``resolved_at`` so the
    audit timestamp is written in a single INSERT rather than a follow-up UPDATE.
    """
    return SceneActionRequest.objects.create(
        scene=scene,
        initiator_persona=initiator_persona,
        target_persona=target_persona,
        technique=technique,
        status=status,
        fury_commitment=fury_commitment,
        fury_resonance=fury_resonance,
        resolved_at=resolved_at,
        originated_as_entrance=originated_as_entrance,
        cast_openly=cast_openly,
        cast_resonance=cast_resonance,
    )


def _route_hostile_cast(  # noqa: PLR0913 - cohesive hostile-cast routing params
    *,
    scene: Scene,
    initiator_persona: Persona,
    target_persona: Persona,
    technique: Technique,
    originated_as_entrance: bool = False,
    cast_openly: bool = False,
    preferred_resonance: Resonance | None = None,
) -> CastResult:
    """Hostile cast at another PC → audit request + seed/feed a combat encounter.

    When the cast would pull an unacknowledged target into a high-risk encounter
    (#777), it becomes a PENDING consent request instead; acceptance resolves it
    via the hostile branch of resolve_accepted_cast.
    """
    refuse_caster_removed_by_gm(scene, initiator_persona.character_sheet)
    refuse_cast_into_a_duel(
        scene, initiator_persona.character_sheet, target_persona.character_sheet
    )
    gating_encounter = encounter_requiring_risk_acknowledgement(
        scene, target_persona.character_sheet
    )
    if gating_encounter is not None:
        request = _create_cast_request(
            scene=scene,
            initiator_persona=initiator_persona,
            target_persona=target_persona,
            technique=technique,
            status=ActionRequestStatus.PENDING,
            originated_as_entrance=originated_as_entrance,
            cast_openly=cast_openly,
            cast_resonance=preferred_resonance,
        )
        tell_waiting_target(request)
        return CastResult(request=request)
    with transaction.atomic():
        request = _create_cast_request(
            scene=scene,
            initiator_persona=initiator_persona,
            target_persona=target_persona,
            technique=technique,
            status=ActionRequestStatus.RESOLVED,
            resolved_at=timezone.now(),
            originated_as_entrance=originated_as_entrance,
            cast_openly=cast_openly,
        )
        encounter = seed_or_feed_encounter_from_cast(
            caster_sheet=initiator_persona.character_sheet,
            target_sheet=target_persona.character_sheet,
            technique=technique,
            scene=scene,
            room=scene.room,
            from_entrance=originated_as_entrance,
            cast_resonance=preferred_resonance,
        )
    return CastResult(request=request, encounter=encounter)


def _maybe_seat_caster_after_benign_cast(  # noqa: PLR0913 - cohesive seating params
    *,
    scene: Scene,
    initiator_persona: Persona,
    target_persona: Persona | None,
    technique: Technique,
    supplied_personas: list[Persona] | None,
    result: EnhancedSceneActionResult | None,
) -> bool:
    """Seat the caster in combat when a benign cast touched an embattled ally (#2226).

    Returns True if the caster was seated (newly or already). The cast must
    have succeeded (success_level > 0) and the technique must be non-hostile
    (hostile casts seed encounters via ``_route_hostile_cast``).

    Enumerates the target sheets by targeting mode:
    - SINGLE: the single ``target_persona``.
    - FILTERED_GROUP: the ``supplied_personas`` list.
    - AREA: the same list, which ``_route_immediate_cast`` reads before the cast resolves,
      because what the cast does may hide or move the people it reached (#5774).
    """
    if result is None:
        return False
    main = result.action_resolution.main_result
    success_level = main.check_result.success_level if main is not None else 0
    if success_level <= 0:
        return False
    if is_technique_hostile(technique):
        return False

    caster_sheet = initiator_persona.character_sheet
    target_sheets: list[CharacterSheet] = []

    if supplied_personas is not None:
        target_sheets = [p.character_sheet for p in supplied_personas]
    elif target_persona is not None:
        target_sheets = [target_persona.character_sheet]

    if not target_sheets:
        return False

    participant = seat_caster_for_benign_intervention(
        caster_sheet=caster_sheet,
        target_sheets=target_sheets,
        scene=scene,
    )
    return participant is not None


def _route_immediate_cast(  # noqa: PLR0913 - cohesive immediate-cast routing params
    *,
    scene: Scene,
    initiator_persona: Persona,
    target_persona: Persona | None,
    technique: Technique,
    fury_commitment: FuryTier | None = None,
    fury_resonance: Resonance | None = None,
    cast_pull: CastPullDeclaration | None = None,
    supplied_personas: list[Persona] | None = None,
    confirm_soulfray_risk: bool = True,
    soulfray_consented: bool | None = None,
    use_base_form: bool = False,
    position_params: dict[str, int] | None = None,
    preferred_resonance: Resonance | None = None,
    cast_openly: bool = False,
    check_context: CheckContext | None = None,
    chosen_wound: Wound | None = None,
) -> CastResult:
    """Self/room/no-target cast → resolve now, persist RESOLVED, author OUTCOME pose.

    When ``confirm_soulfray_risk=False`` and the caster has an active Soulfray stage,
    ``use_technique`` will return without resolving. In that case no request row is
    persisted and a ``CastResult`` with only ``soulfray_warning`` populated is returned.

    ``soulfray_consented`` (#3573) is forwarded unchanged to ``_resolve_and_pose_cast``
    - see that function's docstring for the ``None``-derives-from-``confirm_soulfray_risk``
    fallback. The web standalone-cast view passes an explicit bool here so a web cast
    is never silently stamped consented just because ``confirm_soulfray_risk`` defaults
    ``True`` on that path (the telnet-only soulfray halt/accept flow must not block web
    casts, so web always confirms - that confirmation is not the caster's ward consent).
    """
    from world.magic.services.techniques import soulfray_warning_for_cast  # noqa: PLC0415

    # Pre-flight soulfray check: avoid creating a SceneActionRequest when the cast
    # will be halted by the soulfray gate (use_technique returns confirmed=False).
    if not confirm_soulfray_risk:
        character = initiator_persona.character_sheet.character
        warning = soulfray_warning_for_cast(
            character,
            technique,
            lethal=False,  # a standalone scene cast is never lethal (the charge below)
            apply_variant=not use_base_form,
            preferred_resonance=preferred_resonance,
        )
        if warning is not None:
            return CastResult(soulfray_warning=warning)

    reached = supplied_personas
    if (
        reached is None
        and target_persona is None
        and technique.target_type == ActionTargetType.AREA
    ):
        reached = resolve_targets(
            technique=technique, initiator_persona=initiator_persona, supplied_personas=[]
        )

    with transaction.atomic():
        request = _create_cast_request(
            scene=scene,
            initiator_persona=initiator_persona,
            target_persona=target_persona,
            technique=technique,
            status=ActionRequestStatus.PENDING,
            fury_commitment=fury_commitment,
            fury_resonance=fury_resonance,
            cast_openly=cast_openly,
        )
        if check_context is not None:
            from world.quirks.check_context import store_check_context  # noqa: PLC0415

            store_check_context(check_context, scene_action_request=request)
        result, power_ledger, pose = _resolve_and_pose_cast(
            request=request,
            scene=scene,
            caster_persona=initiator_persona,
            target_persona=target_persona,
            technique=technique,
            fury_commitment=fury_commitment,
            fury_resonance=fury_resonance,
            cast_pull=cast_pull,
            supplied_personas=supplied_personas,
            confirm_soulfray_risk=confirm_soulfray_risk,
            soulfray_consented=soulfray_consented,
            use_base_form=use_base_form,
            position_params=position_params,
            preferred_resonance=preferred_resonance,
            chosen_wound=chosen_wound,
        )

    return CastResult(
        request=request,
        result=result,
        outcome_interaction=pose,
        power_ledger=power_ledger,
        combat_seated=_maybe_seat_caster_after_benign_cast(
            scene=scene,
            initiator_persona=initiator_persona,
            target_persona=target_persona,
            technique=technique,
            supplied_personas=reached,
            result=result,
        ),
    )
