"""Service functions for standalone technique casts.

``request_technique_cast`` is the central routing service for a cast made
outside an enhanced base action. It dispatches three ways per the feature
matrix:

- Self / room / no-target (or the caster's own persona) → resolve immediately
  through the technique pipeline, persist a RESOLVED ``SceneActionRequest``, and
  author a Narrator OUTCOME pose.
- Benign technique at another PC → create a PENDING ``SceneActionRequest`` for
  consent; resolution happens later on accept.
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

from actions.services import spend_or_defer_condition_uses, start_action_resolution
from world.checks.types import ResolutionContext
from world.combat.cast_seed import (
    encounter_requiring_risk_acknowledgement,
    refuse_caster_removed_by_gm,
    seat_caster_for_benign_intervention,
    seed_or_feed_encounter_from_cast,
)
from world.combat.services import acknowledge_encounter_risk
from world.magic.models.techniques import CharacterTechnique, ConditionTargetKind
from world.magic.narration import render_cast_outcome_narration
from world.magic.services.condition_application import (
    apply_technique_conditions,
    apply_technique_treatments,
    remove_technique_conditions,
)
from world.magic.services.hostility import is_allegiance_renewal, is_technique_hostile
from world.magic.services.magic_skills import resolve_cast_check
from world.magic.services.place_conditions import tell_deferred_place_resists
from world.magic.services.signature_effects import apply_signature_bonus_conditions
from world.magic.services.targeting import (
    InvalidCastTarget,
    cast_requires_consent,
    derive_target_relationship,
    resolve_targets,
    validate_cast_target,
)
from world.mechanics.effect_targets import TechniqueConditionBonus
from world.scenes.action_constants import (
    CAST_ACTION_KEY,
    CAST_DIFFICULTY_BANDS,
    ActionRequestStatus,
)
from world.scenes.action_models import (
    SceneActionPullDeclaration,
    SceneActionRequest,
    ScenePullThread,
)
from world.scenes.constants import InteractionMode, InteractionVisibility
from world.scenes.interaction_services import (
    create_interaction,
    deliver_outcome_interaction,
    write_target_personas,
)
from world.scenes.narrator import get_or_create_narrator_persona
from world.scenes.types import CastResult, EnhancedSceneActionResult

if TYPE_CHECKING:
    from collections.abc import Callable

    from evennia.objects.models import ObjectDB

    from actions.types import PendingActionResolution
    from world.character_sheets.models import CharacterSheet
    from world.magic.models import FuryTier, Resonance, Technique
    from world.magic.services.cast_observation import CastAudience
    from world.magic.services.fury import FuryResolution
    from world.magic.types.power_ledger import PowerLedger
    from world.magic.types.pull import CastPullDeclaration
    from world.scenes.models import Interaction, Persona, Scene

_PULL_FIZZLE_NOTE = "The declared thread pull fizzles — its committed resonance is spent."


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
    strain_commitment: int = 0,
    fury_commitment: FuryTier | None = None,
    fury_resonance: Resonance | None = None,
    cast_pull: CastPullDeclaration | None = None,
    confirm_soulfray_risk: bool = True,
    apply_variant: bool = True,
    preferred_resonance: Resonance | None = None,
    after_roll: Callable[[PendingActionResolution, PowerLedger], None] | None = None,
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
        strain_commitment: Extra anima committed beyond the technique baseline,
            forwarded to ``use_technique`` so anima costs are tallied correctly.
        fury_commitment: Optional FuryTier the player declared.
        fury_resonance: the kindled Resonance she gives in to (its strength caps the tier).
        after_roll: Run with the resolved roll and the power ledger inside ``use_technique``'s
            resolution, so what it does is part of the one cast (#5363).

    Returns the ``EnhancedSceneActionResult`` (``None`` when ``use_technique``
    returns ``confirmed=False`` — soulfray gate not confirmed), the cast-level
    ``PowerLedger`` (BASE + ENVIRONMENT stages), and the ``FuryResolution`` (None
    if no fury).
    """
    from world.magic.services import use_technique  # noqa: PLC0415
    from world.magic.services.cast_threads import applicable_threads_for_cast  # noqa: PLC0415

    action_template = technique.action_template
    context = ResolutionContext(character=character, target=target)

    # The cast rolls the CASTER'S personal magic check, falling back to the
    # template's own check — the shared rule every cast path uses (ADR-0096) — plus
    # the technique's skill term, when one resolves (#4450).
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

    # Signature-motif bonus (#1582): a flat intensity delta on the signed technique's
    # thread folds into the cast's power derivation (no-op / 0 when unsigned).
    from world.magic.services.signature_effects import signature_intensity_delta  # noqa: PLC0415

    sig_intensity_delta = signature_intensity_delta(character, technique)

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
        resolution = start_action_resolution(
            character=character,
            template=action_template,
            target_difficulty=difficulty,
            context=context,
            check_type=cast_check.check_type if cast_check is not None else None,
            extra_modifiers=extra_modifiers + check_modifier_total,
            extra_traits=cast_check.extra_traits if cast_check is not None else (),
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
        strain_commitment=strain_commitment,
        applicable_threads=applicable_threads,
        cast_pull=cast_pull,
        pull_target=target,
        cast_check=cast_check,
        fury=fury,
        power_intensity_bonus=sig_intensity_delta,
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

    # Signature-motif cosmetic (#1582): append the signed bonus's narrative snippet
    # (or primary Motif facet name as fallback) to the cast-outcome narration.
    from world.magic.services.signature_effects import resolve_signature_snippet  # noqa: PLC0415

    signature_snippet = resolve_signature_snippet(
        caster_persona.character_sheet.character, technique
    )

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
        signature_snippet=signature_snippet,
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


def _apply_cast_effects(  # noqa: PLR0913 - one cast's effects, bound once by its caller
    resolution: PendingActionResolution,
    ledger: PowerLedger,
    *,
    scene: Scene,
    character: ObjectDB,  # noqa: OBJECTDB_PARAM - the caster's character, as use_technique takes it
    caster_persona: Persona,
    target_persona: Persona | None,
    technique: Technique,
    supplied_personas: list[Persona] | None,
    preferred_resonance: Resonance | None,
    position_params: dict[str, int] | None,
    soulfray_consented: bool,
    resolved_intensity: int,
) -> None:
    """What the cast does to its targets, run as the roll settles.

    Inside ``use_technique``'s resolution, as a fight cast's effects are, so a treatment's
    anima joins the cast's one Soulfray accrual and the caster reads one reveal (#5363).
    """
    _take_part_by_casting(scene, character)

    # #5124: a cast on a person earns what it feeds, scaled by the cast's own roll. This one
    # seam covers the immediate cast and the consent-accepted one.
    if resolution.main_result is not None:
        from world.magic.services.kindling import award_scene_act  # noqa: PLC0415

        award_scene_act(
            caster_persona.character_sheet,
            target_persona.character_sheet if target_persona is not None else None,
            technique,
            resolution.main_result.check_result.outcome,
            check_type=resolution.main_result.check_result.check_type,
        )

    # Apply technique-authored conditions to resolved targets.
    main_result = resolution.main_result
    success_level = main_result.check_result.success_level if main_result is not None else 0
    eff_intensity = ledger.total if ledger is not None else resolved_intensity
    relationship = derive_target_relationship(technique)
    if relationship == ConditionTargetKind.SELF:
        # A SELF technique's effect always lands on the caster, independent of the
        # technique's target_type cardinality — mirrors combat's _resolve_condition_target,
        # where SELF resolves to caster_od unconditionally. resolve_targets is
        # cardinality-driven (SINGLE + no supplied target → []), so a self-cast with
        # the default SINGLE cardinality would otherwise resolve to no targets and
        # silently drop the condition.
        targets_by_kind: dict[str, list] = {relationship: [character]}
    else:
        # Use the caller-supplied list when provided (FILTERED_GROUP picks a subset);
        # fall back to the single-target form for SELF/SINGLE/AREA paths.
        _supplied = _supplied_or_single(supplied_personas, target_persona)
        resolved_personas = resolve_targets(
            technique=technique,
            initiator_persona=caster_persona,
            scene=scene,
            supplied_personas=_supplied,
        )
        targets_by_kind = {relationship: [p.character_sheet.character for p in resolved_personas]}
    # The caster's condition severity and duration modifiers (#4822), worked out per target so
    # an opponent scope reads who each condition lands on (#4823), ride the technique's own
    # rows only; the signature and vow rows below keep their own sources.
    from world.magic.specialization.services import cast_resonance_for  # noqa: PLC0415

    condition_bonus = TechniqueConditionBonus.for_cast(
        caster_persona.character_sheet,
        technique,
        cast_resonance=cast_resonance_for(
            character, technique, preferred_resonance, refuse_off_thread=False
        ),
    )
    apply_technique_conditions(
        technique=technique,
        success_level=success_level,
        eff_intensity=eff_intensity,
        targets_by_kind=targets_by_kind,
        source_character=character,
        position_params=position_params,
        soulfray_consented=soulfray_consented,
        target_bonus=condition_bonus.for_target,
    )
    # Signature-motif bonus (#1582): apply the signed technique's bonus conditions
    # through the SAME shared seam, over the same resolved targets. No-op when the
    # technique is not signed or the bonus carries no condition rows.
    apply_signature_bonus_conditions(
        character=character,
        technique=technique,
        success_level=success_level,
        eff_intensity=eff_intensity,
        targets_by_kind=targets_by_kind,
        source_character=character,
        soulfray_consented=soulfray_consented,
    )
    # Technique treatment (#2668): perform bounded-mend treatments on resolved
    # targets. Fires BEFORE remove_technique_conditions so the wound condition
    # is still present when the treatment looks for it. No-op when the technique
    # has no treatment rows.
    apply_technique_treatments(
        technique=technique,
        success_level=success_level,
        eff_intensity=eff_intensity,
        targets_by_kind=targets_by_kind,
        source_character=character,
        scene=scene,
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
        from world.covenants.added_effects import (  # noqa: PLC0415
            apply_vow_effect_payloads,
            vow_added_effects_for_cast,
        )

        apply_vow_effect_payloads(
            vow_added_effects_for_cast(
                caster_persona.character_sheet,
                technique,
                resolution=None,
                target=target_persona.character_sheet if target_persona is not None else None,
            ),
            technique=technique,
            success_level=success_level,
            eff_intensity=eff_intensity,
            targets_by_kind=targets_by_kind,
            source_character=character,
            scene=scene,
            soulfray_consented=soulfray_consented,
        )
    # Dispel/cleanse sibling (#1585): strip technique-authored conditions from the
    # same resolved targets. Independent of the apply call — a technique may apply
    # some conditions and remove others. No-op when the technique has no
    # removed_conditions rows.
    remove_technique_conditions(
        technique=technique,
        success_level=success_level,
        eff_intensity=eff_intensity,
        targets_by_kind=targets_by_kind,
        source_character=character,
    )


def _resolve_and_pose_cast(  # noqa: PLR0913 - one cohesive cast resolution
    *,
    request: SceneActionRequest,
    scene: Scene,
    caster_persona: Persona,
    target_persona: Persona | None,
    technique: Technique,
    strain_commitment: int,
    fury_commitment: FuryTier | None = None,
    fury_resonance: Resonance | None = None,
    cast_pull: CastPullDeclaration | None = None,
    fizzle_note: str | None = None,
    supplied_personas: list[Persona] | None = None,
    confirm_soulfray_risk: bool = True,
    soulfray_consented: bool | None = None,
    use_base_form: bool = False,
    position_params: dict[str, int] | None = None,
    preferred_resonance: Resonance | None = None,
) -> tuple[EnhancedSceneActionResult | None, PowerLedger | None, Interaction | None]:
    """Resolve a persisted standalone-cast request, mark it RESOLVED, author the OUTCOME pose.

    Shared by the immediate path (request just created) and the consent-accept path
    (an existing PENDING request). The caller MUST wrap this in ``transaction.atomic()``.

    Args:
        fizzle_note: Optional note forwarded to ``create_cast_outcome_pose`` when a
            declared pull could not be charged and fizzled instead.
        supplied_personas: For FILTERED_GROUP techniques, the player-picked subset of
            targets already resolved from ``target_persona_ids``. Passed directly to
            ``resolve_targets`` as ``supplied_personas``. If ``None``, falls back to
            ``[target_persona]`` (the pre-existing single-target path).
        soulfray_consented: The caster's Soulfray consent (#3573) to stamp on any
            condition minted by this cast. When ``None`` (the default, used by the
            immediate path), derived from ``confirm_soulfray_risk`` - that flag
            means "the caster confirmed this cast" on the immediate path, so it
            doubles as consent there. The consent-accept path passes ``False``
            explicitly: its ``confirm_soulfray_risk=True`` only bypasses the
            re-halt on a cast the caster already got past, and is NOT the
            caster's Soulfray consent.
    """
    soulfray_consented = confirm_soulfray_risk if soulfray_consented is None else soulfray_consented
    character = caster_persona.character_sheet.character
    target = target_persona.character_sheet.character if target_persona is not None else None

    resolved_name, resolved_intensity = _cast_display_form(
        caster_persona, technique, use_base_form, preferred_resonance
    )

    difficulty = derive_cast_difficulty(technique)

    result, power_ledger, fury_res = _resolve_cast(
        technique=technique,
        character=character,
        target=target,
        difficulty=difficulty,
        scene=scene,
        character_sheet=caster_persona.character_sheet,
        strain_commitment=strain_commitment,
        fury_commitment=fury_commitment,
        fury_resonance=fury_resonance,
        cast_pull=cast_pull,
        confirm_soulfray_risk=confirm_soulfray_risk,
        apply_variant=not use_base_form,
        preferred_resonance=preferred_resonance,
        after_roll=partial(
            _apply_cast_effects,
            scene=scene,
            character=character,
            caster_persona=caster_persona,
            target_persona=target_persona,
            technique=technique,
            supplied_personas=supplied_personas,
            preferred_resonance=preferred_resonance,
            position_params=position_params,
            soulfray_consented=soulfray_consented,
            resolved_intensity=resolved_intensity,
        ),
    )

    # Soulfray gate: use_technique returned unconfirmed — propagate without resolving.
    if result is None:
        return None, None, None

    request.status = ActionRequestStatus.RESOLVED
    request.resolved_at = timezone.now()
    request.resolved_difficulty = difficulty
    request.save(update_fields=["status", "resolved_at", "resolved_difficulty"])

    from world.magic.services.cast_observation import resolve_cast_audience  # noqa: PLC0415

    audience = resolve_cast_audience(
        caster=character, technique=technique, cast_openly=request.cast_openly
    )

    pose = create_cast_outcome_pose(
        scene=scene,
        caster_persona=caster_persona,
        target_persona=target_persona,
        technique=technique,
        result=result,
        audience=audience,
        power_ledger=power_ledger,
        fizzle_note=fizzle_note,
        technique_name=resolved_name,
    )
    request.result_interaction = pose
    request.save(update_fields=["result_interaction"])
    # #3771: after the pose, which was registered to go out on commit first.
    tell_deferred_place_resists(character, result.technique_result)

    from world.scenes.interaction_services import create_action_interaction_core  # noqa: PLC0415
    from world.scenes.power_ledger_services import persist_power_ledger  # noqa: PLC0415

    action_interaction = create_action_interaction_core(
        persona=caster_persona,
        scene=scene,
        summary_label=f"{resolved_name}",
        strain_committed=strain_commitment,
        fury_committed=fury_res.realized_tier if fury_res else None,
    )
    if audience.concealed:
        _conceal_action_interaction(action_interaction, audience)
    persist_power_ledger(interaction=action_interaction, ledger=power_ledger)
    request.action_interaction = action_interaction
    request.save(update_fields=["action_interaction"])

    # #2646: an out-of-combat PERCEPTION-tagged cast by a ground-preparing role
    # holder rides this resolved cast to record/refresh a PreparedGround. Pure
    # rider — no-op unless every condition holds (see the service docstring).
    from world.covenants.perks.services import (  # noqa: PLC0415
        record_ground_preparation_from_cast,
    )

    record_ground_preparation_from_cast(
        caster_persona.character_sheet, technique, character.location
    )

    return result, power_ledger, pose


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


def _resolve_cast_pull(
    declaration: SceneActionPullDeclaration | None,
    initiator_persona: Persona,
) -> tuple[CastPullDeclaration | None, str | None]:
    """Resolve a committed pull declaration into a payable cast pull.

    Returns ``(cast_pull, fizzle_note)``: when the committed pull's preview is
    still affordable it is charged with the cast; otherwise the cast resolves
    pull-less and the OUTCOME pose carries a fizzle note.
    """
    from world.magic.services.resonance import preview_resonance_pull  # noqa: PLC0415
    from world.magic.types.pull import CastPullDeclaration  # noqa: PLC0415

    if declaration is None:
        return None, None
    threads = list(declaration.threads.filter(retired_at__isnull=True))
    payers = declaration.payers()
    preview = (
        preview_resonance_pull(
            initiator_persona.character_sheet,
            declaration.tier,
            threads,
            payers=payers,
            with_options=False,  # only ``affordable`` is read here
        )
        if threads
        else None
    )
    if preview is not None and preview.affordable:
        cast_pull = CastPullDeclaration(
            tier=declaration.tier,
            threads=tuple(threads),
            burn=declaration.burn,
            burn_resonance=declaration.burn_resonance,
            payers=payers,
        )
        return cast_pull, None
    return None, _PULL_FIZZLE_NOTE


def _stored_cast_resonance_still_held(action_request: SceneActionRequest) -> Resonance | None:
    """The resonance stored on a pending cast, or None when it is no longer usable (#5231).

    Time passes between a consent-gated request and its acceptance, and the Gift's thread
    can lose that resonance in between. The cast then resolves in the default resonance:
    a player is never left unable to cast.
    """
    from world.magic.specialization.services import resonance_on_gift_thread  # noqa: PLC0415

    return resonance_on_gift_thread(
        action_request.initiator_persona.character_sheet.character,
        action_request.technique,
        action_request.cast_resonance,
    )


def resolve_accepted_cast(
    action_request: SceneActionRequest,
) -> EnhancedSceneActionResult | None:
    """Resolve a PENDING standalone cast on consent acceptance.

    Benign casts resolve via the cast pipeline (check result + OUTCOME pose).
    Hostile casts — PENDING only when the #777 risk gate fired — resolve by
    seeding/feeding the combat encounter and recording the target's risk
    acknowledgement; they return None (combat state carries the outcome; the
    only caller's view guards ``result is not None``).

    Args:
        action_request: A PENDING SceneActionRequest with ``is_standalone_cast`` True.

    Returns:
        The resolved EnhancedSceneActionResult for benign casts; None for hostile
        casts resolved into combat.

    A persisted ``SceneActionPullDeclaration`` is re-checked here on the benign
    path: if the committed pull is still payable it is charged with the cast;
    otherwise the cast resolves pull-less and the OUTCOME pose carries a fizzle
    note. (Hostile casts never carry a declaration — pulls are rejected on the
    hostile route at request time.)

    Note:
        The affordability preview is unlocked and does not cover every charge-time
        gate (anchor-in-action, worn facets, engagement, protagonism locks, or a
        balance drained by a concurrent spend). Any ``MagicError`` raised while
        charging the pull is caught and the cast degrades to the fizzle path
        rather than surfacing as an error to the consent accepter.
    """

    initiator = action_request.initiator_persona
    target = action_request.target_persona
    technique = action_request.technique
    if (
        target is not None
        and target.character_sheet_id != initiator.character_sheet_id
        and is_technique_hostile(technique)
    ):
        _resolve_hostile_accepted_cast(action_request, initiator, target, technique)
        return None

    declaration = SceneActionPullDeclaration.objects.filter(request=action_request).first()
    cast_pull, fizzle_note = _resolve_cast_pull(declaration, action_request.initiator_persona)
    cast_resonance = _stored_cast_resonance_still_held(action_request)

    from world.magic.exceptions import PULL_REFUSALS, pull_fizzle_note  # noqa: PLC0415

    def _resolve(
        pull: CastPullDeclaration | None, note: str | None
    ) -> tuple[EnhancedSceneActionResult | None, PowerLedger | None, Interaction | None]:
        with transaction.atomic():
            return _resolve_and_pose_cast(
                request=action_request,
                scene=action_request.scene,
                caster_persona=action_request.initiator_persona,
                target_persona=action_request.target_persona,
                technique=action_request.technique,
                strain_commitment=action_request.strain_commitment,
                fury_commitment=action_request.fury_commitment,
                fury_resonance=action_request.fury_resonance,
                cast_pull=pull,
                fizzle_note=note,
                confirm_soulfray_risk=True,  # consent-accept always confirms soulfray
                # the True above bypasses the re-halt; it is not the caster's Soulfray
                # consent, which the pending request does not persist (#3573)
                soulfray_consented=False,
                preferred_resonance=cast_resonance,
            )

    try:
        result, _power_ledger, _pose = _resolve(cast_pull, fizzle_note)
    except PULL_REFUSALS as refusal:
        if cast_pull is None:
            raise
        # Charge-time pull failure after an affordable preview (drained balance,
        # anchor no longer in action, lock acquired, …) — degrade to the fizzle
        # path instead of failing the consent accept, and say why, as a social pull does.
        result, _power_ledger, _pose = _resolve(None, pull_fizzle_note(refusal))

    if action_request.originated_as_entrance and result is not None:
        _run_entrance_benign_accept_hooks(action_request, initiator, target, technique, result)

    # #2226: Generalized benign-intervention seating — any benign cast accepted
    # by the target seats the caster if the target is an embattled ally. This
    # supersedes the entrance-only seating that used to live inside
    # _run_entrance_benign_accept_hooks; entrance casts still get their hooks
    # (flourish/disposition/suggestion) from the block above, but seating is
    # now handled here for all benign casts.
    if result is not None and not is_technique_hostile(technique):
        _maybe_seat_after_consent_accept(
            scene=action_request.scene,
            initiator_persona=initiator,
            target_persona=target,
            result=result,
        )

    # #1748: fire any pending decisive-check marker after a benign cast resolves.
    _maybe_fire_decisive_for_cast(action_request, result)

    return result  # result.power_ledger is already set from _resolve_cast


def _maybe_seat_after_consent_accept(
    *,
    scene: Scene,
    initiator_persona: Persona,
    target_persona: Persona | None,
    result: EnhancedSceneActionResult,
) -> None:
    """Seat the caster in combat when a benign consent-accept cast touched an
    embattled ally (#2226).

    The consent-accept benign path is always SINGLE-target (``_route_benign_cast``
    creates requests with a single ``target_persona``; AREA/FILTERED_GROUP
    behavior-altering casts raise ``InvalidCastTarget``), so the target sheet is
    simply ``target_persona.character_sheet``.

    Guarded by ``success_level > 0`` — a resolved-but-fizzled cast does not seat.
    """
    main = result.action_resolution.main_result
    success_level = main.check_result.success_level if main is not None else 0
    if success_level <= 0:
        return
    if target_persona is None:
        return

    seat_caster_for_benign_intervention(
        caster_sheet=initiator_persona.character_sheet,
        target_sheets=[target_persona.character_sheet],
        scene=scene,
    )


def _maybe_fire_decisive_for_cast(
    action_request: SceneActionRequest,
    result: EnhancedSceneActionResult | None,
) -> None:
    """Fire any pending DecisiveCheckMarker after a benign cast resolves (#1748)."""
    if result is None:
        return
    from world.scenes.decisive_check_services import maybe_fire_decisive_check  # noqa: PLC0415

    main = result.action_resolution.main_result
    if main is None:
        return
    maybe_fire_decisive_check(
        scene=action_request.scene,
        check_outcome=main.check_result.outcome,
        initiator_sheet=action_request.initiator_persona.character_sheet,
        target_persona=action_request.target_persona,
    )


def _run_entrance_benign_accept_hooks(
    action_request: SceneActionRequest,
    initiator: Persona,
    target: Persona | None,
    technique: Technique,
    result: EnhancedSceneActionResult,
) -> None:
    """Fire the #2183 deferred hooks for an accepted benign entrance cast.

    Mirrors ``EntranceAction._resolve_inline_entrance_result`` (the resolved-inline
    branch), but at accept-time resolution instead of request-time: disposition
    (non-hostile + target present, raw resolution), flourish + suggestion when the
    resolved success level clears 0.

    Combat seating (#2226) is no longer handled here — the generalized
    ``_maybe_seat_after_consent_accept`` call in ``resolve_accepted_cast``
    handles it for all benign casts (entrance and non-entrance alike).
    """
    from actions.definitions.social import run_entrance_success_hooks  # noqa: PLC0415
    from world.npc_services.social_disposition import (  # noqa: PLC0415
        apply_social_disposition_delta,
    )

    actor = initiator.character_sheet.character
    main = result.action_resolution.main_result
    success_level = main.check_result.success_level if main is not None else 0

    if target is not None and not is_technique_hostile(technique):
        apply_social_disposition_delta(actor, target.pk, result.action_resolution)

    if success_level <= 0:
        return

    run_entrance_success_hooks(
        actor,
        action_request.scene,
        success_level=success_level,
        target_persona_id=target.pk if target is not None else None,
        technique=technique,
    )


def _guard_area_consent(technique: Technique, *, caster: ObjectDB) -> None:  # noqa: OBJECTDB_PARAM
    """Raise InvalidCastTarget when a behavior-altering AREA cast would expand without consent.

    ``caster`` is the casting game Character so the caster's signed
    ``SignatureMotifBonus`` conditions are included in the consent decision (#1582).
    """
    from actions.constants import ActionTargetType  # noqa: PLC0415

    if technique.target_type != ActionTargetType.AREA or not cast_requires_consent(
        technique, caster=caster
    ):
        return
    if derive_target_relationship(technique) == ConditionTargetKind.ALLY:
        # TODO(#1321 follow-up): mass-consent state machine for AREA behavior-altering
        # techniques; per-target consent is not yet supported for multi-target casts.
        msg = (
            "Multi-target behavior-altering AREA casts are not yet supported; "
            "obtain individual consent before casting."
        )
        raise InvalidCastTarget(msg)


def _route_filtered_group_cast(  # noqa: PLR0913
    *,
    scene: Scene,
    initiator_persona: Persona,
    technique: Technique,
    strain_commitment: int,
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
) -> CastResult:
    """Route a FILTERED_GROUP cast that has a player-supplied persona list.

    Raises InvalidCastTarget for hostile or behavior-altering cases (deferred paths).
    """
    if is_technique_hostile(technique):
        # TODO(#1321 follow-up): multi-target hostile FILTERED_GROUP needs
        # per-target combat seeds; not yet supported.
        msg = (
            "Multi-target hostile FILTERED_GROUP casts are not yet supported standalone; "
            "use combat targeting instead."
        )
        raise InvalidCastTarget(msg)
    if cast_requires_consent(technique, caster=initiator_persona.character_sheet.character):
        # TODO(#1321 follow-up): behavior-altering FILTERED_GROUP requires a
        # per-target consent state machine; not yet supported.
        msg = (
            "Multi-target behavior-altering FILTERED_GROUP casts are not yet supported; "
            "obtain individual consent before casting."
        )
        raise InvalidCastTarget(msg)
    return _route_immediate_cast(
        scene=scene,
        initiator_persona=initiator_persona,
        target_persona=None,  # no single primary target; resolve_targets uses supplied_personas
        technique=technique,
        strain_commitment=strain_commitment,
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
    )


def _route_other_pc_cast(  # noqa: PLR0913
    *,
    scene: Scene,
    initiator_persona: Persona,
    target_persona: Persona,
    technique: Technique,
    strain_commitment: int,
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
) -> CastResult:
    """Route a cast directed at another PC (not the caster's own sheet)."""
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
            strain_commitment=strain_commitment,
            fury_commitment=fury_commitment,
            fury_resonance=fury_resonance,
            cast_pull=cast_pull,
            confirm_soulfray_risk=confirm_soulfray_risk,
            soulfray_consented=soulfray_consented,
            use_base_form=use_base_form,
            position_params=position_params,
            preferred_resonance=preferred_resonance,
            cast_openly=cast_openly,
        )
    if is_technique_hostile(technique):
        if cast_pull is not None:
            msg = "Pulls cannot be declared on hostile casts."
            raise ValidationError(msg)
        return _route_hostile_cast(
            scene=scene,
            initiator_persona=initiator_persona,
            target_persona=target_persona,
            technique=technique,
            originated_as_entrance=originated_as_entrance,
            cast_openly=cast_openly,
            preferred_resonance=preferred_resonance,
        )
    if cast_requires_consent(technique, caster=initiator_persona.character_sheet.character):
        return _route_benign_cast(
            scene=scene,
            initiator_persona=initiator_persona,
            target_persona=target_persona,
            technique=technique,
            strain_commitment=strain_commitment,
            fury_commitment=fury_commitment,
            fury_resonance=fury_resonance,
            cast_pull=cast_pull,
            confirm_soulfray_risk=confirm_soulfray_risk,
            originated_as_entrance=originated_as_entrance,
            cast_openly=cast_openly,
            preferred_resonance=preferred_resonance,
        )
    return _route_immediate_cast(
        scene=scene,
        initiator_persona=initiator_persona,
        target_persona=target_persona,
        technique=technique,
        strain_commitment=strain_commitment,
        fury_commitment=fury_commitment,
        fury_resonance=fury_resonance,
        cast_pull=cast_pull,
        confirm_soulfray_risk=confirm_soulfray_risk,
        soulfray_consented=soulfray_consented,
        use_base_form=use_base_form,
        position_params=position_params,
        preferred_resonance=preferred_resonance,
        cast_openly=cast_openly,
    )


def request_technique_cast(  # noqa: PLR0913
    *,
    scene: Scene,
    initiator_persona: Persona,
    target_persona: Persona | None = None,
    technique: Technique,
    strain_commitment: int = 0,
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
) -> CastResult:
    """Route a standalone technique cast per the consent/combat/immediate matrix.

    Args:
        scene: The scene the cast happens in.
        initiator_persona: The casting persona (FK to a CharacterSheet).
        target_persona: The targeted persona, or None for self/room/no-target.
        technique: The technique being cast (must be castable standalone).
        strain_commitment: Extra anima committed beyond the technique baseline.
        fury_commitment: Optional FuryTier the player declared.
        fury_resonance: the kindled Resonance she gives in to (its strength caps the tier).
        cast_pull: Optional declared thread pull. Charged in-line on the
            immediate path; persisted as a ``SceneActionPullDeclaration`` on the
            benign consent path; rejected on hostile casts (combat pulls go
            through ``CombatPull``).
        supplied_personas: For FILTERED_GROUP techniques, the player-picked subset of
            targets. When provided alongside a FILTERED_GROUP technique, they are
            forwarded to ``resolve_targets`` for intersection with the eligible set.
            Only the immediate (benign, consent-free) path is supported; hostile or
            behavior-altering FILTERED_GROUP raises ``InvalidCastTarget``.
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
            combat entrance (#2183). Threaded onto the PENDING ``SceneActionRequest``
            row on the other-PC (benign consent / hostile risk-gated) paths only —
            the self/room/no-target immediate path resolves in this same call and
            has no later resolution step to gate. Defaults ``False`` so all existing
            callers are unaffected.
        cast_openly: One-way waiver of the caster's style-imposed cast concealment
            for this cast (#2710). It can only remove concealment a subtle style
            already imposes; it can never add concealment to an overt style.
            Persisted on the ``SceneActionRequest`` (rather than threaded through
            the call stack alone) so a consent-gated cast — which poses at ACCEPT
            time, not at request time — still reads the caster's choice. Defaults
            ``False`` so all existing callers are unaffected.

    Returns:
        A CastResult whose populated payload depends on the routing branch taken.

    Raises:
        ValidationError: If the caster does not know the technique, the
            technique has no action template (not castable standalone), or a
            pull is declared on a hostile cast.
        InvalidCastTarget: If ``supplied_personas`` is provided for a FILTERED_GROUP
            technique that requires consent or is hostile (deferred paths).
    """
    from actions.constants import ActionTargetType  # noqa: PLC0415
    from world.magic.models import CharacterAnima  # noqa: PLC0415

    if isinstance(strain_commitment, bool) or not isinstance(strain_commitment, int):
        raise ValidationError({"strain_commitment": "Strain commitment must be an integer."})
    if strain_commitment < 0:
        raise ValidationError({"strain_commitment": "Strain commitment cannot be negative."})
    anima_current = (
        CharacterAnima.objects.filter(character=initiator_persona.character_sheet)
        .values_list("current", flat=True)
        .first()
        or 0
    )
    if strain_commitment > anima_current:
        raise ValidationError(
            {
                "strain_commitment": (
                    f"Strain commitment ({strain_commitment}) exceeds available "
                    f"anima ({anima_current})."
                )
            }
        )

    knows_technique = CharacterTechnique.objects.filter(
        character_id=initiator_persona.character_sheet_id,
        technique=technique,
    ).exists()
    if not knows_technique:
        msg = f"Character does not know technique '{technique}'."
        raise ValidationError(msg)

    if preferred_resonance is not None:
        # #5231: refuse a resonance the Gift's thread does not hold before any route, so a
        # consent-gated or hostile cast refuses now rather than when it later resolves.
        from world.magic.specialization.services import cast_resonance_for  # noqa: PLC0415

        cast_resonance_for(
            initiator_persona.character_sheet.character, technique, preferred_resonance
        )

    if not technique.action_template_id:
        msg = "Technique is not castable standalone (no action template)."
        raise ValidationError(msg)

    validate_cast_target(
        technique=technique,
        initiator_persona=initiator_persona,
        target_personas=[target_persona] if target_persona is not None else [],
    )

    _guard_area_consent(technique, caster=initiator_persona.character_sheet.character)

    if supplied_personas is not None and technique.target_type == ActionTargetType.FILTERED_GROUP:
        return _route_filtered_group_cast(
            scene=scene,
            initiator_persona=initiator_persona,
            technique=technique,
            strain_commitment=strain_commitment,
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
            strain_commitment=strain_commitment,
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
        )

    return _route_immediate_cast(
        scene=scene,
        initiator_persona=initiator_persona,
        target_persona=target_persona,
        technique=technique,
        strain_commitment=strain_commitment,
        fury_commitment=fury_commitment,
        fury_resonance=fury_resonance,
        cast_pull=cast_pull,
        confirm_soulfray_risk=confirm_soulfray_risk,
        soulfray_consented=soulfray_consented,
        use_base_form=use_base_form,
        position_params=position_params,
        preferred_resonance=preferred_resonance,
        cast_openly=cast_openly,
    )


def _create_cast_request(  # noqa: PLR0913
    *,
    scene: Scene,
    initiator_persona: Persona,
    target_persona: Persona | None,
    technique: Technique,
    status: str,
    strain_commitment: int = 0,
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
        strain_commitment=strain_commitment,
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


def _route_benign_cast(  # noqa: PLR0913 - cohesive benign-cast routing params
    *,
    scene: Scene,
    initiator_persona: Persona,
    target_persona: Persona,
    technique: Technique,
    strain_commitment: int,
    fury_commitment: FuryTier | None = None,
    fury_resonance: Resonance | None = None,
    cast_pull: CastPullDeclaration | None = None,
    confirm_soulfray_risk: bool = True,  # noqa: ARG001 — resolution deferred to accept; kept for signature symmetry
    originated_as_entrance: bool = False,
    cast_openly: bool = False,
    preferred_resonance: Resonance | None = None,
) -> CastResult:
    """Benign cast at another PC → PENDING request awaiting consent (resolved on accept).

    A declared pull is persisted (not charged) as a ``SceneActionPullDeclaration``
    so it survives until consent-resolution re-checks affordability.
    """
    with transaction.atomic():
        request = _create_cast_request(
            scene=scene,
            initiator_persona=initiator_persona,
            target_persona=target_persona,
            technique=technique,
            status=ActionRequestStatus.PENDING,
            strain_commitment=strain_commitment,
            fury_commitment=fury_commitment,
            fury_resonance=fury_resonance,
            originated_as_entrance=originated_as_entrance,
            cast_openly=cast_openly,
            cast_resonance=preferred_resonance,
        )
        if cast_pull is not None:
            declaration = SceneActionPullDeclaration.objects.create(
                request=request,
                tier=cast_pull.tier,
                burn=cast_pull.burn,
                burn_resonance=cast_pull.burned_resonance if cast_pull.burn else None,
            )
            ScenePullThread.objects.bulk_create(
                ScenePullThread(
                    declaration=declaration,
                    thread=thread,
                    paying_resonance_id=cast_pull.payer_for(thread).pk,
                )
                for thread in cast_pull.threads
            )
    return CastResult(request=request)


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
    - AREA: ``resolve_targets`` (a pure query) to enumerate affected scene personas.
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
    else:
        # AREA cast: enumerate affected personas via the pure query.
        from actions.constants import ActionTargetType  # noqa: PLC0415

        if technique.target_type == ActionTargetType.AREA:
            resolved = resolve_targets(
                technique=technique,
                initiator_persona=initiator_persona,
                scene=scene,
                supplied_personas=[],
            )
            target_sheets = [p.character_sheet for p in resolved]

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
    strain_commitment: int = 0,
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
    from world.magic.services.soulfray import get_soulfray_warning  # noqa: PLC0415

    # Pre-flight soulfray check: avoid creating a SceneActionRequest when the cast
    # will be halted by the soulfray gate (use_technique returns confirmed=False).
    if not confirm_soulfray_risk:
        character = initiator_persona.character_sheet.character
        warning = get_soulfray_warning(character)
        if warning is not None:
            return CastResult(soulfray_warning=warning)

    with transaction.atomic():
        request = _create_cast_request(
            scene=scene,
            initiator_persona=initiator_persona,
            target_persona=target_persona,
            technique=technique,
            status=ActionRequestStatus.PENDING,
            strain_commitment=strain_commitment,
            fury_commitment=fury_commitment,
            fury_resonance=fury_resonance,
            cast_openly=cast_openly,
        )
        result, power_ledger, pose = _resolve_and_pose_cast(
            request=request,
            scene=scene,
            caster_persona=initiator_persona,
            target_persona=target_persona,
            technique=technique,
            strain_commitment=strain_commitment,
            fury_commitment=fury_commitment,
            fury_resonance=fury_resonance,
            cast_pull=cast_pull,
            supplied_personas=supplied_personas,
            confirm_soulfray_risk=confirm_soulfray_risk,
            soulfray_consented=soulfray_consented,
            use_base_form=use_base_form,
            position_params=position_params,
            preferred_resonance=preferred_resonance,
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
            supplied_personas=supplied_personas,
            result=result,
        ),
    )
