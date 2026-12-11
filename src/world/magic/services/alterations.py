"""Magical alteration (Mage Scar) service functions."""

from __future__ import annotations

from typing import TYPE_CHECKING

from django.db import transaction
from django.utils import timezone

from world.conditions.line_filler import persona_line_problem
from world.items.constants import BodyRegion
from world.magic.constants import (
    ALTERATION_TIER_CAPS,
    MIN_ALTERATION_DESCRIPTION_LENGTH,
    AlterationKind,
    AlterationTier,
    PendingAlterationStatus,
)
from world.magic.exceptions import ScarLookRefused
from world.magic.models import (
    CharacterScarLook,
    MagicalAlterationEvent,
    MagicalAlterationTemplate,
    PendingAlteration,
)
from world.magic.types import (
    AlterationResolutionError,
    AlterationResolutionResult,
    PendingAlterationResult,
    PendingAlterationTierReduction,
)

#: The longest sight text a player writes for a Mage Scar. The column is unbounded text.
SCAR_SIGHT_TEXT_MAX_LENGTH = 2000
#: The longest entry line a player writes for her own Mage Scar (#5422). A placeholder number.
SCAR_ENTRY_LINE_MAX_LENGTH = 500
#: How long a player-written scar line waits after any of the bearer's scar lines fires
#: (#5422). A placeholder number; staff set the wait for each line they write.
SCAR_ENTRY_LINE_WAIT_MINUTES = 60

if TYPE_CHECKING:
    from collections.abc import Iterable

    from django.db.models import QuerySet
    from evennia.accounts.models import AccountDB

    from world.character_sheets.models import CharacterSheet
    from world.conditions.models import (
        ConditionCategory,
        ConditionInstance,
        ConditionTemplate,
        DamageType,
    )
    from world.magic.models import (
        Affinity,
        Resonance as ResonanceModel,
        Technique,
    )
    from world.scenes.models import Scene


def create_pending_alteration(  # noqa: PLR0913
    *,
    character: CharacterSheet,
    tier: int,
    origin_affinity: Affinity,
    origin_resonance: ResonanceModel,
    scene: Scene | None,
    triggering_technique: Technique | None = None,
    triggering_intensity: int | None = None,
    triggering_control: int | None = None,
    triggering_anima_cost: int | None = None,
    triggering_anima_deficit: int | None = None,
    triggering_soulfray_stage: int | None = None,
    audere_active: bool = False,
    is_cosmetic: bool = False,
) -> PendingAlterationResult:
    """Create or escalate a PendingAlteration for a character.

    Same-scene dedup: if an OPEN pending exists for the same character +
    scene, upgrade its tier if the new tier is higher. Otherwise no-op.
    Different scenes (or scene=None) always create new pendings.

    A cosmetic scar (a trial's reward, #4501) merges only with another cosmetic scar, and
    a costly one only with a costly one: a reward never raises a cost's tier, and a cost
    never turns a reward into a drawback-bearing scar.
    """
    from world.magic.constants import PendingAlterationStatus  # noqa: PLC0415
    from world.magic.models import PendingAlteration  # noqa: PLC0415

    snapshot_fields = {
        "triggering_technique": triggering_technique,
        "triggering_intensity": triggering_intensity,
        "triggering_control": triggering_control,
        "triggering_anima_cost": triggering_anima_cost,
        "triggering_anima_deficit": triggering_anima_deficit,
        "triggering_soulfray_stage": triggering_soulfray_stage,
        "audere_active": audere_active,
    }

    if scene is not None:
        existing = PendingAlteration.objects.filter(
            character=character,
            triggering_scene=scene,
            status=PendingAlterationStatus.OPEN,
            is_cosmetic=is_cosmetic,
        ).first()

        if existing is not None:
            if tier > existing.tier:
                previous_tier = existing.tier
                existing.tier = tier
                for field_name, value in snapshot_fields.items():
                    setattr(existing, field_name, value)
                existing.save()
                return PendingAlterationResult(
                    pending=existing,
                    created=False,
                    previous_tier=previous_tier,
                )
            return PendingAlterationResult(
                pending=existing,
                created=False,
                previous_tier=None,
            )

    pending = PendingAlteration.objects.create(
        character=character,
        tier=tier,
        origin_affinity=origin_affinity,
        origin_resonance=origin_resonance,
        triggering_scene=scene,
        is_cosmetic=is_cosmetic,
        **snapshot_fields,
    )
    return PendingAlterationResult(
        pending=pending,
        created=True,
        previous_tier=None,
    )


def _alteration_tier_label(value: object) -> str:
    """Render an alteration tier as its human label, falling back to the raw value."""
    try:
        return AlterationTier(value).label
    except (ValueError, TypeError):
        return str(value)


def _library_entry_mismatch_errors(
    library_entry: MagicalAlterationTemplate,
    *,
    pending_tier: int,
    pending_affinity_id: int,
    pending_resonance_id: int,
) -> list[str]:
    """Tier/affinity/resonance mismatches between a library entry and its pending alteration."""
    errors: list[str] = []
    if library_entry.tier != pending_tier:
        errors.append(
            f"Library entry tier {_alteration_tier_label(library_entry.tier)} "
            f"does not match pending tier {_alteration_tier_label(pending_tier)}."
        )
    if library_entry.origin_affinity_id != pending_affinity_id:
        errors.append("Library entry origin affinity does not match the pending alteration.")
    if library_entry.origin_resonance_id != pending_resonance_id:
        errors.append("Library entry origin resonance does not match the pending alteration.")
    return errors


def _validate_library_alteration_resolution(  # noqa: PLR0913 - cohesive validation context
    *,
    pending_tier: int,
    pending_affinity_id: int,
    pending_resonance_id: int,
    payload: dict,
    character_sheet: CharacterSheet | None,
    is_cosmetic: bool = False,
) -> list[str]:
    """Library use-as-is resolution path — minimal checks only.

    All scratch-path checks are skipped — the library entry was already validated
    when authored.
    """
    if character_sheet is None:
        return ["character_sheet is required to validate library_entry_pk."]

    from world.conditions.models import ConditionInstance  # noqa: PLC0415

    library_entry = MagicalAlterationTemplate.objects.filter(
        pk=payload.get("library_entry_pk"),
        is_library_entry=True,
    ).first()
    if library_entry is None:
        return ["Library entry not found or not a library entry."]

    errors = _library_entry_mismatch_errors(
        library_entry,
        pending_tier=pending_tier,
        pending_affinity_id=pending_affinity_id,
        pending_resonance_id=pending_resonance_id,
    )
    if ConditionInstance.objects.filter(
        target=character_sheet.character,
        condition=library_entry.condition_template,
    ).exists():
        errors.append("Character already has this condition active.")
    if is_cosmetic and not _library_entry_is_drawback_free(library_entry):
        errors.append("A cosmetic Mage Scar takes only a library entry that has no drawbacks.")
    return errors


def _library_entry_is_drawback_free(library_entry: MagicalAlterationTemplate) -> bool:
    """Three magnitudes at 0 and a condition carrying no effect rows (#4501)."""
    from django.db.models import Q  # noqa: PLC0415

    from world.conditions.models import ConditionOrStageEffect  # noqa: PLC0415

    if (
        library_entry.weakness_magnitude
        or library_entry.resonance_bonus_magnitude
        or library_entry.social_reactivity_magnitude
    ):
        return False
    template_id = library_entry.condition_template_id
    return not any(
        model.objects.filter(
            Q(condition_id=template_id) | Q(stage__condition_id=template_id)
        ).exists()
        for model in ConditionOrStageEffect.__subclasses__()
    )


def _scratch_magnitude_cap_errors(*, pending_tier: int, payload: dict, caps: dict) -> list[str]:
    """Weakness/resonance/social magnitude-cap errors for the scratch resolution path."""
    errors: list[str] = []
    weakness = payload.get("weakness_magnitude", 0)
    if weakness > caps.get("weakness_cap", 0):
        errors.append(
            f"Weakness magnitude {weakness} exceeds tier {pending_tier} cap "
            f"of {caps.get('weakness_cap', 0)}."
        )
    if weakness > 0 and not payload.get("weakness_damage_type_id"):
        errors.append("weakness_damage_type is required when weakness_magnitude > 0.")

    resonance = payload.get("resonance_bonus_magnitude", 0)
    if resonance > caps.get("resonance_cap", 0):
        errors.append(
            f"Resonance bonus magnitude {resonance} exceeds tier {pending_tier} cap "
            f"of {caps.get('resonance_cap', 0)}."
        )

    social = payload.get("social_reactivity_magnitude", 0)
    if social > caps.get("social_cap", 0):
        errors.append(
            f"Social reactivity magnitude {social} exceeds tier {pending_tier} cap "
            f"of {caps.get('social_cap', 0)}."
        )
    return errors


def _scratch_description_errors(payload: dict) -> list[str]:
    """Minimum-length errors for the scratch resolution path's description fields."""
    errors: list[str] = []
    for field in ("player_description", "observer_description"):
        value = payload.get(field, "")
        if len(value) < MIN_ALTERATION_DESCRIPTION_LENGTH:
            errors.append(
                f"{field} must be at least {MIN_ALTERATION_DESCRIPTION_LENGTH} characters "
                f"(got {len(value)})."
            )
    return errors


def scar_look_problems(body_region: str, sight_text: str, *, marks_body: bool = True) -> list[str]:
    """Why a Mage Scar cannot keep this spot and sight text. An empty list means it can."""
    problems: list[str] = []
    if body_region and body_region not in BodyRegion.values:
        problems.append(f"Spot '{body_region}' was not found.")
    elif body_region and not marks_body:
        problems.append("This Mage Scar does not mark the body.")
    if len(sight_text) > SCAR_SIGHT_TEXT_MAX_LENGTH:
        problems.append(f"Sight text holds at most {SCAR_SIGHT_TEXT_MAX_LENGTH} characters.")
    problem = persona_line_problem(sight_text)
    if problem:
        problems.append(problem)
    return problems


def editable_scars(sheet_ids: Iterable[int]) -> QuerySet[ConditionInstance]:
    """Every Mage Scar these characters bear, whose spot and sight text their players may set.

    A scar from the library or one shared with other characters counts too: what a player
    writes is kept in that character's own ``CharacterScarLook``, never on the shared
    template.
    """
    from world.conditions.models import ConditionInstance  # noqa: PLC0415

    return ConditionInstance.objects.filter(
        target_id__in=sheet_ids,
        resolved_at__isnull=True,
        condition__magical_alteration__kind=AlterationKind.MAGE_SCAR,
    ).select_related("condition__magical_alteration", "target__sheet_data")


def mage_scars_by_condition(
    condition_ids: Iterable[int],
) -> dict[int, MagicalAlterationTemplate]:
    """The Mage Scar of each of these condition templates that is one, by condition template
    id. Read from the authored catalog kept whole in the identity map (#5403)."""
    wanted = set(condition_ids)
    if not wanted:
        return {}
    return {
        template.condition_template_id: template
        for template in MagicalAlterationTemplate.objects.cached_all()
        if template.condition_template_id in wanted
    }


def scar_looks_of(sheet: CharacterSheet) -> dict[int, CharacterScarLook]:
    """This character's own scar spots and texts, by scar template id, from the sheet's
    cached rows (#5403)."""
    return {row.scar_id: row for row in sheet.cached_scar_looks}


def scar_looks_for(sheet_ids: Iterable[int]) -> dict[tuple[int, int], CharacterScarLook]:
    """These characters' own scar spots and texts, by (sheet id, scar template id)."""
    rows = CharacterScarLook.objects.filter(character_id__in=list(sheet_ids))
    return {(row.character_id, row.scar_id): row for row in rows}


def worn_scar_spot(look: CharacterScarLook | None, template: MagicalAlterationTemplate) -> str:
    """Where a scar sits on a character: their own spot, else the scar's."""
    return (look.body_region if look else "") or template.body_region


def worn_scar_sight_text(look: CharacterScarLook | None, condition: ConditionTemplate) -> str:
    """What a magical sight reads of a scar: the character's own text, else the scar's.

    ``condition`` is the scar template's condition.
    """
    return (look.sight_text if look else "") or condition.sight_text


def _keep_scar_look(
    sheet_id: int,
    template: MagicalAlterationTemplate,
    *,
    body_region: str | None,
    sight_text: str | None,
) -> None:
    """Write one character's own spot and sight text for a scar. None keeps a value."""
    sent = {
        field: value
        for field, value in (("body_region", body_region), ("sight_text", sight_text))
        if value is not None
    }
    look = CharacterScarLook.objects.filter(character_id=sheet_id, scar=template).first()
    if look is None:
        if any(sent.values()):
            CharacterScarLook.objects.create(character_id=sheet_id, scar=template, **sent)
        return
    for field, value in sent.items():
        setattr(look, field, value)
    if sent:
        look.save(update_fields=list(sent))


@transaction.atomic
def set_scar_look(
    scar: ConditionInstance,
    *,
    body_region: str | None = None,
    sight_text: str | None = None,
) -> None:
    """Set where a Mage Scar sits and what a magical sight reads of it. None keeps a value.

    ``scar`` is one of ``editable_scars``. A blank value goes back to the scar's own.

    Raises:
        ScarLookRefused: the spot or the text cannot be kept.
    """
    template = scar.condition.magical_alteration
    problems = scar_look_problems(
        body_region or "", sight_text or "", marks_body=template.marks_body
    )
    if problems:
        raise ScarLookRefused(problems[0])
    _keep_scar_look(scar.target_id, template, body_region=body_region, sight_text=sight_text)


def _validate_scratch_alteration_resolution(
    *,
    pending_tier: int,
    pending_affinity_id: int,
    pending_resonance_id: int,
    payload: dict,
    is_staff: bool,
) -> list[str]:
    """Scratch-authored resolution path — tier, magnitude, description, and visibility checks."""
    errors: list[str] = []
    caps = ALTERATION_TIER_CAPS.get(pending_tier, {})

    tier = payload.get("tier")
    if tier != pending_tier:
        errors.append(
            f"Tier mismatch: payload tier {_alteration_tier_label(tier)} "
            f"!= pending tier {_alteration_tier_label(pending_tier)}."
        )

    if payload.get("origin_affinity_id") != pending_affinity_id:
        errors.append("Origin affinity does not match the pending alteration.")

    if payload.get("origin_resonance_id") != pending_resonance_id:
        errors.append("Origin resonance does not match the pending alteration.")

    errors.extend(
        _scratch_magnitude_cap_errors(pending_tier=pending_tier, payload=payload, caps=caps)
    )
    errors.extend(_scratch_description_errors(payload))
    errors.extend(
        scar_look_problems(payload.get("body_region") or "", payload.get("sight_text") or "")
    )

    if caps.get("visibility_required") and not payload.get("is_visible_at_rest"):
        errors.append(f"is_visible_at_rest must be True at tier {pending_tier}.")

    if payload.get("is_library_entry") and not is_staff:
        errors.append("Only staff can create library entries.")

    return errors


def validate_alteration_resolution(  # noqa: PLR0913 - cohesive validation-context params
    *,
    pending_tier: int,
    pending_affinity_id: int,
    pending_resonance_id: int,
    payload: dict,
    is_staff: bool,
    character_sheet: CharacterSheet | None = None,
    is_cosmetic: bool = False,
) -> list[str]:
    """Validate a resolution payload against the pending's tier and origin.

    Returns a list of error strings. Empty list = valid.
    character_sheet is required for library duplicate checks.

    Two distinct paths:
    - Library path (library_entry_pk present): validates tier/affinity/resonance match and
      duplicate check only. All scratch-path checks are skipped — the library entry was
      already validated when authored.
    - Scratch path (no library_entry_pk): validates all tier, magnitude, description, and
      visibility constraints.
    """
    if payload.get("library_entry_pk"):
        if payload.get("entry_line") or payload.get("own_entry_line"):
            return [LIBRARY_KEEPS_ITS_ENTRY_LINE]
        return _validate_library_alteration_resolution(
            pending_tier=pending_tier,
            pending_affinity_id=pending_affinity_id,
            pending_resonance_id=pending_resonance_id,
            payload=payload,
            character_sheet=character_sheet,
            is_cosmetic=is_cosmetic,
        )

    errors = _validate_scratch_alteration_resolution(
        pending_tier=pending_tier,
        pending_affinity_id=pending_affinity_id,
        pending_resonance_id=pending_resonance_id,
        payload=payload,
        is_staff=is_staff,
    )
    if is_cosmetic:
        errors.extend(_cosmetic_drawback_errors(payload))
    errors.extend(
        scar_entry_line_problems(payload.get("entry_line", ""), payload.get("own_entry_line", ""))
    )
    return errors


#: Refusals for a player's scar entry lines (#5422).
OWN_ENTRY_LINE_ALONE = "An entry line for the bearer needs an entry line."
LIBRARY_KEEPS_ITS_ENTRY_LINE = "A Mage Scar from the library keeps its own entry line."


def scar_entry_line_text_problem(text: str) -> str:
    """Why one scar entry line cannot be saved, or "" when it can: its length and braces."""
    from world.narrative.ambient_content import entry_line_problem  # noqa: PLC0415

    if len(text) > SCAR_ENTRY_LINE_MAX_LENGTH:
        return f"An entry line holds at most {SCAR_ENTRY_LINE_MAX_LENGTH} characters."
    return entry_line_problem(text)


def scar_entry_line_problems(entry_line: str, own_entry_line: str) -> list[str]:
    """Why a player cannot give her new Mage Scar these entry lines (#5422). Empty: she can.

    The room's line is required for the bearer's own; each holds only the two slots, and at
    most ``SCAR_ENTRY_LINE_MAX_LENGTH`` characters.
    """
    problems: list[str] = []
    if own_entry_line and not entry_line:
        problems.append(OWN_ENTRY_LINE_ALONE)
    for text in (entry_line, own_entry_line):
        problem = scar_entry_line_text_problem(text)
        if problem and problem not in problems:
            problems.append(problem)
    return problems


def _cosmetic_drawback_errors(payload: dict) -> list[str]:
    """A cosmetic Mage Scar carries no drawbacks: every magnitude stays 0 (#4501)."""
    if (
        payload.get("weakness_magnitude", 0)
        or payload.get("resonance_bonus_magnitude", 0)
        or payload.get("social_reactivity_magnitude", 0)
        or payload.get("weakness_damage_type_id")
    ):
        return ["A cosmetic Mage Scar has no drawbacks; leave every magnitude at 0."]
    return []


def get_library_entries(
    *,
    tier: int,
    character_affinity_id: int | None = None,
) -> QuerySet[MagicalAlterationTemplate]:
    """Return library entries matching the given tier.

    Sorted: matching origin_affinity first, then everything else, then by name.
    """
    from django.db.models import Case, Value, When  # noqa: PLC0415

    qs = MagicalAlterationTemplate.objects.filter(
        is_library_entry=True,
        tier=tier,
    ).select_related(
        "condition_template",
        "origin_affinity",
        "origin_resonance",
    )
    if character_affinity_id is not None:
        qs = qs.annotate(
            affinity_match=Case(
                When(origin_affinity_id=character_affinity_id, then=Value(0)),
                default=Value(1),
            ),
        ).order_by("affinity_match", "condition_template__name")
    else:
        qs = qs.order_by("condition_template__name")
    return qs


@transaction.atomic
def resolve_pending_alteration(  # noqa: PLR0913
    *,
    pending: PendingAlteration,
    name: str,
    player_description: str,
    observer_description: str,
    weakness_damage_type: DamageType | None = None,
    weakness_magnitude: int = 0,
    resonance_bonus_magnitude: int = 0,
    social_reactivity_magnitude: int = 0,
    is_visible_at_rest: bool,
    resolved_by: AccountDB | None,
    parent_template: MagicalAlterationTemplate | None = None,
    is_library_entry: bool = False,
    library_template: MagicalAlterationTemplate | None = None,
    body_region: str = "",
    sight_text: str = "",
    entry_line: str = "",
    own_entry_line: str = "",
) -> AlterationResolutionResult:
    """Resolve a PendingAlteration by creating or selecting a template.

    If library_template is provided, use it directly (use-as-is path).
    Otherwise create a new ConditionTemplate + MagicalAlterationTemplate.
    ``body_region`` and ``sight_text`` are kept as the character's own
    (``CharacterScarLook``), or on the template when it is a new library entry (its values
    are the defaults). A scar taken from the library takes neither here.
    ``entry_line`` and ``own_entry_line`` give a scar written from scratch its entry line
    (#5422): what the room reads, and what the bearer reads, when she arrives. The line's
    triggers are derived before the condition is applied, so the new bearer has them at once.
    In both cases: apply the condition, create the event, mark resolved.
    """
    # Lock the pending row to prevent concurrent double-resolution.
    pending = PendingAlteration.objects.select_for_update().get(pk=pending.pk)
    if pending.status != PendingAlterationStatus.OPEN:
        raise AlterationResolutionError

    from world.conditions.constants import DurationType  # noqa: PLC0415
    from world.conditions.models import (  # noqa: PLC0415
        ConditionResistanceModifier,
        ConditionTemplate,
    )
    from world.conditions.services import apply_condition  # noqa: PLC0415

    if library_template is not None:
        alteration_template = library_template
        condition_template = library_template.condition_template
    else:
        condition_template = ConditionTemplate.objects.create(
            name=name,
            category=_get_or_create_alteration_category(),
            player_description=player_description,
            observer_description=observer_description,
            sight_text=sight_text if is_library_entry else "",
            default_duration_type=DurationType.PERMANENT,
        )

        if weakness_damage_type and weakness_magnitude > 0:
            ConditionResistanceModifier.objects.create(
                condition=condition_template,
                damage_type=weakness_damage_type,
                modifier_value=-weakness_magnitude,  # negative = vulnerability
            )

        # TODO: Create ConditionCheckModifier for social_reactivity when
        # observer targeting is resolved (Open Question #1 in spec).
        # Current behavior: magnitude is stored on the template but no effect
        # row is created; the value is a data-capture placeholder.

        # TODO: Create resonance bonus modifier when the target model for
        # resonance bonuses is clarified. Current behavior: magnitude is stored
        # on the template but no effect row is created.

        alteration_template = MagicalAlterationTemplate.objects.create(
            condition_template=condition_template,
            tier=pending.tier,
            origin_affinity=pending.origin_affinity,
            origin_resonance=pending.origin_resonance,
            weakness_damage_type=weakness_damage_type,
            weakness_magnitude=weakness_magnitude,
            resonance_bonus_magnitude=resonance_bonus_magnitude,
            social_reactivity_magnitude=social_reactivity_magnitude,
            is_visible_at_rest=is_visible_at_rest,
            authored_by=resolved_by,
            parent_template=parent_template,
            is_library_entry=is_library_entry,
            body_region=body_region if is_library_entry else "",
        )

        if entry_line:
            _write_scar_entry_line(alteration_template, entry_line, own_entry_line)

    # Apply the condition to the character (CharacterSheet.character is the ObjectDB)
    target_obj = pending.character.character
    result = apply_condition(target_obj, condition_template)

    if not result.success or result.instance is None:
        raise AlterationResolutionError

    if library_template is None and not is_library_entry:
        _keep_scar_look(
            pending.character_id,
            alteration_template,
            body_region=body_region,
            sight_text=sight_text,
        )

    # Create the audit event
    event = MagicalAlterationEvent.objects.create(
        character=pending.character,
        alteration_template=alteration_template,
        active_condition=result.instance,
        triggering_scene=pending.triggering_scene,
        triggering_technique=pending.triggering_technique,
        triggering_intensity=pending.triggering_intensity,
        triggering_control=pending.triggering_control,
        triggering_anima_cost=pending.triggering_anima_cost,
        triggering_anima_deficit=pending.triggering_anima_deficit,
        triggering_soulfray_stage=pending.triggering_soulfray_stage,
        audere_active=pending.audere_active,
    )

    # Mark pending as resolved
    pending.status = PendingAlterationStatus.RESOLVED
    pending.resolved_alteration = alteration_template
    pending.resolved_at = timezone.now()
    pending.resolved_by = resolved_by
    pending.save()

    return AlterationResolutionResult(
        pending=pending,
        template=alteration_template,
        condition_instance=result.instance,
        event=event,
    )


def _write_scar_entry_line(
    scar: MagicalAlterationTemplate, entry_line: str, own_entry_line: str
) -> None:
    """Give a player-written scar its entry line, with the player defaults, and its triggers."""
    from world.narrative.ambient_triggers import resync_scar_line_triggers  # noqa: PLC0415
    from world.narrative.constants import EntryLineParent  # noqa: PLC0415
    from world.narrative.models import AmbientEmoteLine  # noqa: PLC0415

    AmbientEmoteLine.objects.create(
        parent_type=EntryLineParent.SCAR,
        scar=scar,
        bystander_body=entry_line,
        arriver_body=own_entry_line,
        fire_chance=100,
        cooldown_minutes=SCAR_ENTRY_LINE_WAIT_MINUTES,
    )
    resync_scar_line_triggers(scar)


@transaction.atomic
def reduce_pending_alteration_tier(
    pending: PendingAlteration,
    amount: int,
    reason: str,  # noqa: ARG001
) -> PendingAlterationTierReduction:
    """Reduce the tier on a PendingAlteration. Distinct from resolve_pending_alteration.

    Per spec §5.7. When tier reaches 0, marks RESOLVED with
    resolved_alteration=None (treatment cleared the debt without
    authoring an alteration). No MagicalAlterationEvent is created.
    """
    from django.utils import timezone as _tz  # noqa: PLC0415

    from world.game_clock.services import get_ic_now  # noqa: PLC0415

    pending = PendingAlteration.objects.select_for_update().get(pk=pending.pk)
    if pending.status != PendingAlterationStatus.OPEN:
        raise AlterationResolutionError

    previous_tier = pending.tier
    new_tier = max(0, previous_tier - amount)
    resolved = new_tier == 0

    update_fields = ["tier"]
    pending.tier = new_tier
    if resolved:
        pending.status = PendingAlterationStatus.RESOLVED
        pending.resolved_alteration = None
        pending.resolved_at = get_ic_now() or _tz.now()
        update_fields.extend(["status", "resolved_alteration", "resolved_at"])
    pending.save(update_fields=update_fields)

    return PendingAlterationTierReduction(
        pending=pending,
        previous_tier=previous_tier,
        new_tier=new_tier,
        resolved=resolved,
    )


def _get_or_create_alteration_category() -> ConditionCategory:
    """Get or create the ConditionCategory for Mage Scars."""
    from world.conditions.models import ConditionCategory  # noqa: PLC0415

    cat, _ = ConditionCategory.objects.get_or_create(
        name="Magical Alteration",
        defaults={"description": "Permanent magical changes from Soulfray overburn."},
    )
    return cat


def has_pending_alterations(character: CharacterSheet) -> bool:
    """Check if this character has any unresolved Mage Scar that holds back advancement.

    A cosmetic scar (a trial's reward, #4501) is still owed a description but never
    gates advancement, so it is not counted here.
    """
    return PendingAlteration.objects.filter(
        character=character,
        status=PendingAlterationStatus.OPEN,
        is_cosmetic=False,
    ).exists()


def enforce_advancement_gate(character: CharacterSheet) -> None:
    """Raise if ``character`` may not spend advancement points right now.

    Shared gate for every XP-spend site (mirrors ``spend_xp_on_unlock``):
    protagonism lock first, then unresolved Mage Scars. See #898.
    """
    from world.magic.exceptions import ProtagonismLockedError  # noqa: PLC0415
    from world.magic.types import AlterationGateError  # noqa: PLC0415

    if character.is_protagonism_locked:
        raise ProtagonismLockedError
    if has_pending_alterations(character):
        raise AlterationGateError


def staff_clear_alteration(
    *,
    pending: PendingAlteration,
    staff_account: AccountDB | None,
    notes: str = "",
) -> None:
    """Clear a PendingAlteration without resolving it. Staff escape hatch."""
    pending.status = PendingAlterationStatus.STAFF_CLEARED
    pending.resolved_by = staff_account
    pending.resolved_at = timezone.now()
    pending.notes = notes
    pending.save()
