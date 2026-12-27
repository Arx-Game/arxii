"""Challenge resolution service functions."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import TYPE_CHECKING

from django.core.exceptions import ObjectDoesNotExist
from django.db import transaction
from django.utils import timezone

from world.checks.consequence_resolution import (
    apply_resolution,
    select_consequence_from_result,
)
from world.checks.constants import ModifierSourceKind
from world.checks.models import Consequence
from world.checks.outcome_utils import build_outcome_display
from world.checks.services import collect_check_modifiers, perform_check
from world.checks.text import outcome_words, result_text
from world.checks.theater import deliver_wheel
from world.checks.types import (
    ModifierBreakdown,
    ModifierContribution,
    ResolutionContext,
)
from world.mechanics.constants import CapabilitySourceType, DiscoveryType, ResolutionType
from world.mechanics.models import (
    ApproachConsequence,
    ChallengeInstance,
    ChallengeTemplateConsequence,
    CharacterChallengeRecord,
    ObjectProperty,
)
from world.mechanics.reactions import (
    ephemeral_scene_in,
    tell_roll_lines_to_non_web,
    tell_room_non_web,
)
from world.mechanics.types import (
    ChallengeResolutionError,
    ChallengeResolutionResult,
)

if TYPE_CHECKING:
    from decimal import Decimal

    from evennia.objects.models import ObjectDB

    from actions.types import PendingActionResolution, StepResult, WeightedConsequence
    from world.character_sheets.models import CharacterSheet
    from world.checks.models import CheckType
    from world.checks.types import CheckResult, ExtraTraitTerm, PendingResolution
    from world.covenants.style_fit import StyleFit
    from world.items.models import ItemInstance
    from world.mechanics.models import (
        ChallengeApproach,
        ChallengeTemplate,
    )
    from world.mechanics.types import CapabilitySource
    from world.scenes.models import Interaction, Persona

    # What gathered challenge modifiers differ by: check type, scene and skill terms.
    BreakdownKey = tuple[int, int | None, tuple[tuple[int, Decimal], ...]]

_ERR_NOT_ACTIVE = "Challenge is not active."
_ERR_NOT_REVEALED = "Challenge has not been revealed."
_ERR_ALREADY_RESOLVED = "Character has already resolved this challenge."
_ERR_WRONG_APPROACH = "Approach does not belong to this challenge's template."


def instantiate_challenge(
    template: ChallengeTemplate,
    *,
    location: ObjectDB,
    target_object: ObjectDB,
) -> ChallengeInstance:
    """Mint a bare, active ChallengeInstance from a template.

    No SituationInstance involved — mirrors the direct-mint pattern
    ``positioning/plummet.py`` uses for the "Catch the Faller" challenge.

    ``is_revealed`` follows the template's authored ``discovery_type`` (#2865).
    It used to be hardcoded ``True``, which silently defeated
    ``DiscoveryType.DISCOVERABLE`` on every authored template this function
    minted — a GM staging a hidden beat got it revealed anyway. Every reactive
    combat challenge minted through here (Interpose, Succor, Catch the Faller)
    is authored OBVIOUS, so their behavior is unchanged.
    """
    return ChallengeInstance.objects.create(
        template=template,
        location=location,
        target_object=target_object,
        is_active=True,
        is_revealed=template.discovery_type == DiscoveryType.OBVIOUS,
    )


def resolve_challenge(  # noqa: PLR0913 - keyword-only roll options
    character: ObjectDB,
    challenge_instance: ChallengeInstance,
    approach: ChallengeApproach,
    capability_source: CapabilitySource,
    *,
    extra_modifiers: int = 0,
    outcome_text: Callable[[CheckResult], str] | None = None,
    target_difficulty: int | None = None,
    style_fit: StyleFit | None = None,
) -> ChallengeResolutionResult:
    """
    Resolve a character's action against a challenge.

    1. Validate state
    2. Gather the character's modifiers for the check (#4629)
    3. Perform check with them and ``extra_modifiers``
    4. Select consequence
    5. Apply effects
    6. Update challenge state
    7. Create record, then announce the roll: one outcome line and the wheel (see
       :func:`_announce_roll`), storing the breakdown the roll used
    8. Return result, carrying the roll's line

    The roll counts what any other check counts: worn items, buffs, conditions,
    distinctions and the active scene's modifiers, gathered by
    ``collect_check_modifiers`` (see :func:`_gather_challenge_modifiers`). The capability
    source (the one capability instance that opened this approach, ADR-0145) decides whether
    the approach can be attempted and adds nothing to the roll (#5350); authored
    ``CheckTypeCapabilityModifier`` points are added once, by ``perform_check`` itself.
    ``extra_modifiers`` is the caller's own bonus (the bond bonus on Interpose and Succor).
    ``outcome_text``, when given, is called with the roll's result and returns the text the
    outcome Interaction carries in place of the roll's own line; it is called only when an
    Interaction is written, and ``roll_line`` on the result is still the roll's own line.

    ``target_difficulty`` (#5424), when given, is the points the roll is made against in place
    of the instance's own severity: a reaction to a blow or a hazard rolls against what it
    answers, not a fixed band. ``style_fit`` adds the combat style's skill to the roll while it
    counts, as it does on every combat check.

    A technique source makes the roll a cast of that technique (#5503, ADR-5503): the cast
    pays its anima first (``world.mechanics.technique_casts.cast_for_roll``) and the roll
    runs as its ``resolve_fn``, adding the grant's value at the cast's power, weighted by the
    check's authored capability links, and the cast's pull bonus. Any other source rolls as
    it is.
    """
    _validate(character, challenge_instance, approach)
    if capability_source.source_type == CapabilitySourceType.TECHNIQUE:
        from world.mechanics.services import _roll_check_type  # noqa: PLC0415
        from world.mechanics.technique_casts import (  # noqa: PLC0415
            cast_for_roll,
            cast_link_points,
        )

        def roll(value: int, pull_bonus: int) -> ChallengeResolutionResult:
            # A cast's value is not a standing one, so the check's authored links weigh it
            # here, the way a mission option's roll does; a standing source adds nothing.
            linked = cast_link_points(
                _roll_check_type(approach), capability_source.capability_id, value
            )
            return _resolve_roll(
                character,
                challenge_instance,
                approach,
                capability_source,
                extra_modifiers=extra_modifiers + pull_bonus + linked,
                outcome_text=outcome_text,
                target_difficulty=target_difficulty,
                style_fit=style_fit,
                cast_link=_cast_link_row(capability_source, linked),
            )

        return cast_for_roll(
            character, capability_source.source_id, capability_source.capability_id, roll
        )
    return _resolve_roll(
        character,
        challenge_instance,
        approach,
        capability_source,
        extra_modifiers=extra_modifiers,
        outcome_text=outcome_text,
        target_difficulty=target_difficulty,
        style_fit=style_fit,
    )


def _resolve_roll(  # noqa: PLR0913 - resolve_challenge's own inputs
    character: ObjectDB,
    challenge_instance: ChallengeInstance,
    approach: ChallengeApproach,
    capability_source: CapabilitySource,
    *,
    extra_modifiers: int,
    outcome_text: Callable[[CheckResult], str] | None,
    target_difficulty: int | None,
    style_fit: StyleFit | None,
    cast_link: ModifierContribution | None = None,
) -> ChallengeResolutionResult:
    """Steps 2 to 8 of :func:`resolve_challenge`: the roll and everything after it.

    ``cast_link`` is the points a technique cast's capability adds through the check's
    authored links. They are already inside ``extra_modifiers``; the row only lets the stored
    breakdown add up to the roll (#5350).
    """
    extra_traits = capability_skill_terms(character, capability_source)
    if style_fit is not None:
        roll_check_type = (
            approach.action_template.check_type
            if approach.action_template is not None
            else approach.check_type
        )
        extra_traits = (
            *extra_traits,
            *style_fit.extra_traits(roll_check_type, counted=extra_traits),
        )
    difficulty = (
        challenge_instance.effective_severity if target_difficulty is None else target_difficulty
    )

    if approach.action_template is not None:
        return _resolve_via_template(
            character,
            challenge_instance,
            approach,
            extra_modifiers=extra_modifiers,
            extra_traits=extra_traits,
            outcome_text=outcome_text,
            target_difficulty=difficulty,
            used_item=_used_item(capability_source),
            cast_link=cast_link,
        )

    template = challenge_instance.template

    # 2-3. Gather modifiers, then perform check.
    # effective_severity, not template.severity: a GM who placed this instance may
    # have shifted it one band with a stated reason (#2865).
    breakdown = _gather_challenge_modifiers(
        character,
        approach.check_type,
        challenge_instance,
        extra_traits=extra_traits,
    )
    breakdown = _with_cast_link(breakdown, cast_link)
    check_result = perform_check(
        character,
        approach.check_type,
        target_difficulty=difficulty,
        extra_modifiers=_roll_modifiers(breakdown, extra_modifiers),
        extra_traits=extra_traits,
    )
    if breakdown is not None:
        # Lazy import: world.conditions.services imports world.checks at load time.
        from world.conditions.services import spend_contributing_conditions  # noqa: PLC0415

        spend_contributing_conditions(breakdown)

    # 4. Select consequence and resolution metadata
    pending, consequence, resolution_type = _select_consequence(
        approach, template, check_result, character
    )
    check_result = pending.check_result

    # 5. Apply effects
    # target=challenge_instance.target_object (#2503): ChallengeInstance.target_object
    # is a required field naming "the object embodying this challenge" — for a
    # bare-object affordance that's the actual torch/door/etc a consequence effect
    # with EffectTarget.TARGET must land on, not the acting character (the previous
    # unconditional None left every such effect falling back to context.character).
    context = ResolutionContext(
        character=character,
        challenge_instance=challenge_instance,
        target=challenge_instance.target_object,
        used_item=_used_item(capability_source),
    )
    applied_effects = apply_resolution(pending, context)

    for effect in applied_effects:
        if effect.created_instance is not None and isinstance(
            effect.created_instance, ObjectProperty
        ):
            effect.created_instance.source_challenge = challenge_instance
            effect.created_instance.save(update_fields=["source_challenge"])

    # 6. Determine resolution type and update challenge state
    challenge_deactivated = False
    if resolution_type == ResolutionType.DESTROY:
        challenge_instance.is_active = False
        challenge_instance.save()
        challenge_deactivated = True
    # TEMPORARY: For MVP, treated same as PERSONAL (challenge stays active).
    # Future: track bypass duration and re-activate after N rounds.

    # 7. Create record
    record = CharacterChallengeRecord.objects.create(
        character=character.sheet_data,
        challenge_instance=challenge_instance,
        approach=approach,
        outcome=check_result.outcome,
        consequence=consequence if consequence.pk else None,
    )
    _note_attempt(character, challenge_instance)

    roll_line = _announce_roll(
        character=character,
        record=record,
        title=template.name,
        check_result=check_result,
        check_type=approach.check_type,
        pool=None,
        consequence=consequence,
        breakdown=breakdown,
        rows=pending.rows,
        selected=pending.selected_consequence,
        hidden_ids=pending.hidden_ids,
        outcome_text=outcome_text,
    )

    # 8. Build display consequences and return
    all_consequences = list(
        Consequence.objects.filter(
            challenge_template_consequences__challenge_template=template,
        )
    )
    display_consequences = build_outcome_display(all_consequences, consequence)

    return ChallengeResolutionResult(
        challenge_instance_id=challenge_instance.pk,
        challenge_name=template.name,
        approach_name=approach.display_name,
        check_result=check_result,
        consequence=consequence,
        applied_effects=applied_effects,
        resolution_type=resolution_type,
        challenge_deactivated=challenge_deactivated,
        display_consequences=display_consequences,
        roll_line=roll_line,
    )


def capability_skill_terms(
    character: ObjectDB,
    capability_source: CapabilitySource,
) -> tuple[ExtraTraitTerm, ...]:
    """The skill term a challenge roll adds for ``capability_source`` (#4450).

    A capability that comes from a technique makes the roll magical, so it adds that
    technique's skill. Any other source adds nothing. The difficulty indicator shown
    before the player commits previews with the same terms, so the label matches the roll.
    """
    if capability_source.source_type != CapabilitySourceType.TECHNIQUE:
        return ()
    from world.magic.models import Technique  # noqa: PLC0415
    from world.magic.services.magic_skills import technique_skill_term  # noqa: PLC0415

    term = technique_skill_term(character, Technique.objects.get(pk=capability_source.source_id))
    return (term,) if term is not None else ()


def _sheet_or_none(character: ObjectDB) -> CharacterSheet | None:
    """The character's sheet, or None for a sheet-less actor (a GM puppet, a prop)."""
    try:
        return character.sheet_data
    except (AttributeError, ObjectDoesNotExist):
        return None


def _gather_challenge_modifiers(
    character: ObjectDB,
    check_type: CheckType,
    challenge_instance: ChallengeInstance,
    *,
    extra_traits: tuple[ExtraTraitTerm, ...] = (),
    bases: dict[BreakdownKey, ModifierBreakdown] | None = None,
) -> ModifierBreakdown | None:
    """The character's modifiers for a challenge roll, gathered once, before it (#4629).

    Through ``collect_check_modifiers`` with the active scene at the challenge's
    location, so worn items, buffs, conditions, distinctions, fashion and the scene's
    own modifiers count as on any other check. The approach's capability adds nothing of its
    own: it reaches the roll only through an authored ``CheckTypeCapabilityModifier`` row,
    which the seam records and ``perform_check`` counts (#5350). This one breakdown feeds the
    roll and is the one stored on the ``ConsequenceOutcome``; nothing rebuilds it afterwards.
    None for a sheet-less actor, which rolls without gathered modifiers.

    A listing building several cards for one character passes ``bases``: what
    ``collect_check_modifiers`` gathers for a check type, scene and skill terms is read
    once into it and shared. A roll passes none.
    """
    sheet = _sheet_or_none(character)
    if sheet is None:
        return None
    from world.scenes.interaction_services import get_active_scene  # noqa: PLC0415

    scene = get_active_scene(challenge_instance.location)
    key: BreakdownKey = (
        check_type.pk,
        scene.pk if scene is not None else None,
        tuple((term.trait.pk, term.weight) for term in extra_traits),
    )
    base = bases.get(key) if bases is not None else None
    if base is None:
        base = collect_check_modifiers(sheet, check_type, scene=scene, extra_traits=extra_traits)
        if bases is not None:
            bases[key] = base
    return base


def _cast_link_row(capability_source: CapabilitySource, points: int) -> ModifierContribution | None:
    """The stored row for the points a cast's capability adds through the check's links.

    None when the links add nothing, so a roll with no link stores no capability row.
    """
    if not points:
        return None
    return ModifierContribution(
        source_kind=ModifierSourceKind.CAPABILITY,
        source_label=capability_source.capability_name,
        value=points,
    )


def _with_cast_link(
    breakdown: ModifierBreakdown | None, cast_link: ModifierContribution | None
) -> ModifierBreakdown | None:
    """``breakdown`` with the cast's linked capability points recorded beside the rest (#5350).

    The points are counted by the roll through ``extra_modifiers``; a CAPABILITY row is left
    out of ``extra_modifiers_total``, so recording it here cannot count it twice and the
    stored modifiers add up to the roll. A sheet-less roller has no breakdown and stores none.
    """
    if breakdown is None or cast_link is None:
        return breakdown
    return ModifierBreakdown(
        contributions=[*breakdown.contributions, cast_link], tapers=breakdown.tapers
    )


def _roll_modifiers(breakdown: ModifierBreakdown | None, extra_modifiers: int) -> int:
    """What a challenge roll adds as ``extra_modifiers``: each term exactly once.

    The caller's bonus and the gathered breakdown's ``extra_modifiers_total``, which leaves
    out every CAPABILITY row: authored capability links are added by ``perform_check`` itself
    (#4453). The capability source's own value adds nothing (#5350, ADR-0145 amended): a
    capability decides whether the approach can be attempted, and the check decides how hard
    it is, with a ``CheckTypeCapabilityModifier`` row as the only link between the two.
    """
    gathered = breakdown.extra_modifiers_total if breakdown is not None else 0
    return extra_modifiers + gathered


def _template_wheel_rows(
    pool,  # actions.ConsequencePool | None — no import to avoid a cross-app cycle
    main: StepResult | None,
) -> tuple[list[WeightedConsequence], WeightedConsequence | None]:
    """The pool's rows, and the row the main step landed on, for the wheel."""
    from world.checks.display import pool_rows  # noqa: PLC0415

    rows = pool_rows(pool)
    if main is None or main.consequence_id is None:
        return rows, None
    return rows, next((row for row in rows if row.pk == main.consequence_id), None)


def _announce_roll(  # noqa: PLR0913 - keyword-only roll context
    *,
    character: ObjectDB,
    record: CharacterChallengeRecord,
    title: str,
    check_result: CheckResult | None,
    check_type: CheckType | None,
    pool,  # actions.ConsequencePool | None — no import to avoid a cross-app cycle
    consequence: Consequence,
    breakdown: ModifierBreakdown | None,
    rows: Sequence[WeightedConsequence],
    selected: WeightedConsequence | Consequence | None,
    hidden_ids: frozenset[int],
    spin: bool = True,
    outcome_text: Callable[[CheckResult], str] | None = None,
) -> str:
    """Tell everyone who sees the roll its result, store it, and spin the wheel.

    Where the character's room has an active scene, the roll is one outcome-mode
    Interaction written for the roller's persona, carrying the roll's line. The stored
    roll is linked to that Interaction, so everyone who reads the Interaction reads the
    roll. With no active scene (or no Interaction written) the stored roll is linked to
    ``record`` and nothing is written to a feed. The wheel reaches whoever the Interaction
    reaches, or the roller alone when there is none. ``outcome_text`` replaces the text of
    the Interaction (see :func:`_write_roll_interaction`); the returned line is unchanged.

    Returns the roll's line, for the caller to hand back to the roller. An empty string
    when nothing rolled.
    """
    if check_result is None:
        _record_challenge_outcome(
            record=record,
            character=character,
            pool=pool,
            check_type=check_type,
            consequence=consequence,
            breakdown=breakdown,
        )
        return ""
    sheet = _sheet_or_none(character)
    persona = None
    if sheet is not None:
        from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

        persona = active_persona_for_sheet(sheet)
    who = str(persona.name) if persona is not None else str(character.key)
    label = consequence.label if consequence.pk else ""
    if label == check_result.outcome_name:
        label = ""
    line = result_text(check_result, who=who, outcome_label=outcome_words(label))

    interaction = _write_roll_interaction(
        character=character,
        persona=persona,
        line=line,
        check_result=check_result,
        check_type=check_type,
        pool=pool,
        consequence=consequence,
        breakdown=breakdown,
        outcome_text=outcome_text,
    )
    if interaction is None:
        _record_challenge_outcome(
            record=record,
            character=character,
            pool=pool,
            check_type=check_type,
            consequence=consequence,
            breakdown=breakdown,
            check_result=check_result,
        )
    if spin:
        deliver_wheel(
            title=title,
            check_result=check_result,
            rows=rows,
            selected=selected,
            landed_outcome=check_result.outcome,
            hidden_ids=hidden_ids,
            roller=character,
            interaction=interaction,
            location=character.location,
            to_room=interaction is None and ephemeral_scene_in(character.location) is not None,
        )
    return line


def _write_roll_interaction(  # noqa: PLR0913 - keyword-only roll context
    *,
    character: ObjectDB,
    persona: Persona | None,
    line: str,
    check_result: CheckResult,
    check_type: CheckType | None,
    pool,  # actions.ConsequencePool | None — no import to avoid a cross-app cycle
    consequence: Consequence,
    breakdown: ModifierBreakdown | None,
    outcome_text: Callable[[CheckResult], str] | None = None,
) -> Interaction | None:
    """The outcome line for a roll made in a scene, with the roll stored against it.

    The line is ``line`` unless ``outcome_text`` is given, in which case the Interaction
    carries ``outcome_text(check_result)``.

    None when the character's room has no active scene, the character has no persona, or
    the scene keeps no rows. Everyone in the room who is not on the web is sent the line
    on commit, except the roller, who reads it in the action's own response. An ephemeral
    scene keeps no rows, so the room's telnet sessions are sent the same text with no
    Interaction. When ``outcome_text`` replaces the line there, the room is pushed the
    roll's own line ahead of it, since no row carries the line.
    """
    sheet = _sheet_or_none(character)
    if sheet is None or persona is None or check_type is None or breakdown is None:
        return None
    room = character.location
    if room is None:
        return None
    from actions.definitions.scene_checks import roll_recorder  # noqa: PLC0415
    from world.magic.services.kindling_moments import kindle_room_roll  # noqa: PLC0415
    from world.scenes.constants import InteractionMode, ScenePrivacyMode  # noqa: PLC0415
    from world.scenes.interaction_services import (  # noqa: PLC0415
        get_active_scene,
        record_interaction,
        send_outcome_text_to_non_web,
    )

    scene = get_active_scene(room)
    if scene is None:
        return None
    content = outcome_text(check_result) if outcome_text is not None else line
    if scene.privacy_mode == ScenePrivacyMode.EPHEMERAL and content != line:
        # Pushed and not stored, as every ephemeral interaction is.
        record_interaction(
            character=character,
            content=line,
            mode=InteractionMode.OUTCOME,
            scene=scene,
            persona=persona,
        )
    interaction = record_interaction(
        character=character,
        content=content,
        mode=InteractionMode.OUTCOME,
        scene=scene,
        persona=persona,
        on_created=roll_recorder(
            sheet,
            check_result,
            breakdown=breakdown,
            pool=pool,
            selected_consequence=consequence if consequence.pk else None,
            check_type=check_type,
        ),
    )
    if interaction is None:
        # An ephemeral scene: the text that would have been the row goes to the room's
        # telnet sessions, the roll's own line first when the row would have read as narration.
        tell_room_non_web(room, [line] if content == line else [line, content], exclude=[character])
        kindle_room_roll(room, check_result)
        return None
    if outcome_text is not None:
        # The row reads as narration, so telnet is sent the roll's own line ahead of it.
        tell_roll_lines_to_non_web(interaction, location=room, lines=[line], exclude=[character])
    transaction.on_commit(
        lambda: send_outcome_text_to_non_web(interaction, location=room, exclude=[character])
    )
    return interaction


def _record_challenge_outcome(  # noqa: PLR0913 - keyword-only record context
    *,
    record: CharacterChallengeRecord,
    character: ObjectDB,
    pool,  # actions.ConsequencePool | None — no import to avoid a cross-app cycle
    check_type,  # checks.CheckType | None
    consequence: Consequence,
    breakdown: ModifierBreakdown | None,
    check_result: CheckResult | None = None,
) -> None:
    """Persist a ConsequenceOutcome for a challenge resolution (#850).

    Side-effect only — never changes the returned ChallengeResolutionResult.
    Skips silently when the inputs required by the non-nullable ConsequenceOutcome
    columns are absent: a missing check_type (gate-only resolution), or a character
    with no CharacterSheet.

    A null pool is valid — it represents a plain (non-template) challenge resolution
    whose roulette is reconstructed on read from the authored consequence links.

    ``breakdown`` is the one the roll used, gathered before it by
    :func:`_gather_challenge_modifiers` and passed through (#4629). It is never
    rebuilt here: a rebuild after the roll would see conditions the consequence just
    applied or a once-only condition the roll just spent, and before #4629 it stored
    modifiers the roll had never counted. An empty breakdown means the roll used
    none (a gate-only template resolution).

    ``check_result`` is the roll, so the stored row keeps its result and rank gap (#5373).
    None only for a resolution that rolled nothing.
    """
    from world.checks.services import record_consequence_outcome  # noqa: PLC0415

    if check_type is None or breakdown is None:
        return
    character_sheet = _sheet_or_none(character)
    if character_sheet is None:
        return

    record_consequence_outcome(
        character_sheet,
        check_type,
        pool,
        consequence if consequence.pk else None,
        breakdown,
        challenge_record=record,
        check_result=check_result,
    )


def _validate(
    character: ObjectDB,
    challenge_instance: ChallengeInstance,
    approach: ChallengeApproach,
) -> None:
    """Validate that challenge resolution can proceed."""
    if not challenge_instance.is_active:
        raise ChallengeResolutionError(_ERR_NOT_ACTIVE)
    if not challenge_instance.is_revealed:
        raise ChallengeResolutionError(_ERR_NOT_REVEALED)
    template = challenge_instance.template
    if (
        template.once_ever
        and CharacterChallengeRecord.objects.filter(
            character_id=character.pk,
            challenge_instance=challenge_instance,
        ).exists()
    ):
        raise ChallengeResolutionError(_ERR_ALREADY_RESOLVED)
    if template.once_per_scene and _attempt_waiting(character, challenge_instance):
        raise ChallengeResolutionError(_ERR_ALREADY_RESOLVED)
    if approach.challenge_template_id != challenge_instance.template_id:
        raise ChallengeResolutionError(_ERR_WRONG_APPROACH)


def _used_item(capability_source: CapabilitySource) -> ItemInstance | None:
    """The carried item an ITEM source names, or None for any other source."""
    from world.items.models import ItemInstance  # noqa: PLC0415

    if capability_source.source_type != CapabilitySourceType.ITEM:
        return None
    return ItemInstance.objects.filter(pk=capability_source.source_id).first()


def _scene_memory(challenge_instance: ChallengeInstance):
    """The room's in-memory record the once-a-scene attempts are kept in, or None."""
    room = challenge_instance.location
    if room is None or not hasattr(room, "line_cooldowns"):
        return None
    return room.line_cooldowns


def _attempt_waiting(character: ObjectDB, challenge_instance: ChallengeInstance) -> bool:
    """Whether this character has already attempted this challenge in the room's scene.

    The limit is each character's own: the key names the character, so one character's attempt
    never refuses another's. It is kept in memory like a cooldown (owner ruling, #5350), so a
    restart or the scene finishing starts it over.
    """
    from world.narrative.line_cooldowns import challenge_attempt_key  # noqa: PLC0415

    memory = _scene_memory(challenge_instance)
    if memory is None:
        return False
    return memory.is_waiting(
        challenge_attempt_key(character.pk, challenge_instance.pk), timezone.now()
    )


def _note_attempt(character: ObjectDB, challenge_instance: ChallengeInstance) -> None:
    """Remember a character's attempt at a challenge flagged once a scene."""
    from world.narrative.line_cooldowns import (  # noqa: PLC0415
        CHALLENGE_ATTEMPT_MINUTES,
        challenge_attempt_key,
    )

    memory = _scene_memory(challenge_instance)
    if memory is not None and challenge_instance.template.once_per_scene:
        memory.start(
            challenge_attempt_key(character.pk, challenge_instance.pk),
            timezone.now(),
            CHALLENGE_ATTEMPT_MINUTES,
        )


def challenge_rows(
    approach: ChallengeApproach, template: ChallengeTemplate
) -> list[WeightedConsequence]:
    """The rows a challenge roll can land on, as weighted rows.

    Per success level, the approach's own rows when it has any at that level, else the
    template's. A row's weight is its consequence's weight.
    """
    return challenge_rows_by_approach([(approach, template)])[approach.pk]


def challenge_rows_by_approach(
    pairs: Sequence[tuple[ChallengeApproach, ChallengeTemplate]],
) -> dict[int, list[WeightedConsequence]]:
    """:func:`challenge_rows` for each (approach, template) pair, by approach pk.

    One query reads every approach's own rows and one every template's, however many
    approaches share a template.
    """
    from actions.types import WeightedConsequence  # noqa: PLC0415

    if not pairs:
        return {}
    own: dict[int, list[Consequence]] = {}
    for link in (
        ApproachConsequence.objects.filter(approach_id__in=[a.pk for a, _ in pairs])
        .select_related("consequence__outcome_tier")
        .order_by("pk")
    ):
        own.setdefault(link.approach_id, []).append(link.consequence)
    shared: dict[int, list[Consequence]] = {}
    for link in (
        ChallengeTemplateConsequence.objects.filter(
            challenge_template_id__in={template.pk for _, template in pairs}
        )
        .select_related("consequence__outcome_tier")
        .order_by("pk")
    ):
        shared.setdefault(link.challenge_template_id, []).append(link.consequence)
    rows: dict[int, list[WeightedConsequence]] = {}
    for approach, template in pairs:
        approach_rows = own.get(approach.pk, [])
        overridden = {consequence.outcome_tier_id for consequence in approach_rows}
        consequences = approach_rows + [
            consequence
            for consequence in shared.get(template.pk, [])
            if consequence.outcome_tier_id not in overridden
        ]
        rows[approach.pk] = [
            WeightedConsequence(
                consequence=consequence,
                weight=consequence.weight,
                character_loss=consequence.character_loss,
            )
            for consequence in consequences
        ]
    return rows


def _select_consequence(
    approach: ChallengeApproach,
    template: ChallengeTemplate,
    check_result: CheckResult,
    character: ObjectDB,
) -> tuple[PendingResolution, Consequence, str]:
    """
    Select a consequence for the roll through the one selection function.

    The rows are :func:`challenge_rows`. Returns the pending resolution (its check result
    carries the resolved success level), the selected consequence (a synthetic unsaved one
    when the level has no rows) and the selected row's resolution type.
    """
    pending = select_consequence_from_result(
        character, check_result, challenge_rows(approach, template)
    )
    selected = pending.selected_consequence
    consequence = selected if isinstance(selected, Consequence) else selected.consequence
    if consequence.pk is None:
        return pending, consequence, ResolutionType.PERSONAL
    approach_link = ApproachConsequence.objects.filter(
        approach=approach, consequence_id=consequence.pk
    ).first()
    if approach_link is not None:
        return pending, consequence, approach_link.resolution_type or ResolutionType.PERSONAL
    template_link = ChallengeTemplateConsequence.objects.get(
        challenge_template=template, consequence_id=consequence.pk
    )
    return pending, consequence, template_link.resolution_type


def _outcome_of_pending(
    pending: PendingActionResolution,
) -> tuple[Consequence, CheckResult | None]:
    """The consequence a finished pipeline landed on, and the check behind it.

    A pipeline that selected a real consequence hands back the saved row. One
    that did not — a gate-only resolution, or a main step with no consequence —
    gets an unsaved stand-in labelled from the outcome tier, falling back to the
    last gate's check result and finally to "Unknown" when nothing rolled at all.
    """
    main = pending.main_result
    if main and main.consequence_id:
        return Consequence.objects.get(pk=main.consequence_id), main.check_result
    if main:
        check_result = main.check_result
    elif pending.gate_results:
        check_result = pending.gate_results[-1].check_result
    else:
        check_result = None
    outcome = check_result.outcome if check_result else None
    consequence = Consequence(
        outcome_tier=outcome,
        label=str(outcome.name) if outcome else "Unknown",
        weight=1,
        character_loss=False,
    )
    return consequence, check_result


def _resolution_type_for(
    challenge_instance: ChallengeInstance, consequence: Consequence
) -> ResolutionType:
    """What this consequence does to the challenge, per the template's own links.

    PERSONAL unless the template says otherwise — which is also the answer for an
    unsaved stand-in consequence, since nothing can be linked to it.
    """
    if not consequence.pk:
        return ResolutionType.PERSONAL
    link = ChallengeTemplateConsequence.objects.filter(
        challenge_template=challenge_instance.template,
        consequence=consequence,
    ).first()
    return link.resolution_type if link else ResolutionType.PERSONAL


def _resolve_via_template(  # noqa: PLR0913 - mirrors resolve_challenge's inputs
    character: ObjectDB,
    challenge_instance: ChallengeInstance,
    approach: ChallengeApproach,
    *,
    extra_modifiers: int = 0,
    extra_traits: tuple[ExtraTraitTerm, ...] = (),
    outcome_text: Callable[[CheckResult], str] | None = None,
    target_difficulty: int,
    used_item: ItemInstance | None = None,
    cast_link: ModifierContribution | None = None,
) -> ChallengeResolutionResult:
    """Resolve challenge using the approach's ActionTemplate pipeline.

    The template's main check gets the same roll inputs as the plain path (#4629):
    the gathered modifiers and the caller's ``extra_modifiers``. Gates roll without them, as
    ``start_action_resolution`` documents for every caller.
    """
    from actions.services import (  # noqa: PLC0415
        spend_or_defer_condition_uses,
        start_action_resolution,
    )

    action_template = approach.action_template
    # target=challenge_instance.target_object (#2503) — see the direct-path comment above.
    context = ResolutionContext(
        character=character,
        challenge_instance=challenge_instance,
        target=challenge_instance.target_object,
        used_item=used_item,
    )

    breakdown = _gather_challenge_modifiers(
        character,
        action_template.check_type,
        challenge_instance,
        extra_traits=extra_traits,
    )
    breakdown = _with_cast_link(breakdown, cast_link)
    pending = start_action_resolution(
        character=character,
        template=action_template,
        target_difficulty=target_difficulty,
        context=context,
        extra_modifiers=_roll_modifiers(breakdown, extra_modifiers),
        extra_traits=extra_traits,
    )
    if breakdown is not None:
        spend_or_defer_condition_uses(pending, breakdown)
        if pending.main_result is None:
            # The main check never rolled (a gate stopped or paused it): nothing the
            # breakdown holds moved a roll, so the record stores no modifiers.
            breakdown = ModifierBreakdown()

    consequence, check_result = _outcome_of_pending(pending)
    resolution_type = _resolution_type_for(challenge_instance, consequence)

    challenge_deactivated = False
    if resolution_type == ResolutionType.DESTROY:
        challenge_instance.is_active = False
        challenge_instance.save()
        challenge_deactivated = True

    record = CharacterChallengeRecord.objects.create(
        character=character.sheet_data,
        challenge_instance=challenge_instance,
        approach=approach,
        outcome=check_result.outcome if check_result else None,
        consequence=consequence if consequence.pk else None,
    )
    _note_attempt(character, challenge_instance)

    # Persist the unified ConsequenceOutcome (#850). The action-template path
    # records with its own ConsequencePool; the standard path records with
    # pool=None (#865, roulette reconstructed on read from the authored links).
    # check_result may be None for a gate-only resolution; without a check_type
    # we cannot record.
    main = pending.main_result
    rows, selected = _template_wheel_rows(action_template.consequence_pool, main)
    roll_line = _announce_roll(
        character=character,
        record=record,
        title=challenge_instance.template.name,
        check_result=check_result,
        check_type=action_template.check_type,
        pool=action_template.consequence_pool,
        consequence=consequence,
        breakdown=breakdown,
        rows=rows,
        selected=selected,
        hidden_ids=main.hidden_consequence_ids if main is not None else frozenset(),
        spin=main is not None,
        outcome_text=outcome_text,
    )

    all_consequences = list(
        Consequence.objects.filter(
            challenge_template_consequences__challenge_template=challenge_instance.template,
        )
    )
    display_consequences = build_outcome_display(all_consequences, consequence)

    return ChallengeResolutionResult(
        challenge_instance_id=challenge_instance.pk,
        challenge_name=challenge_instance.template.name,
        approach_name=approach.display_name,
        check_result=check_result,
        consequence=consequence,
        applied_effects=[],
        resolution_type=resolution_type,
        challenge_deactivated=challenge_deactivated,
        display_consequences=display_consequences,
        roll_line=roll_line,
    )
