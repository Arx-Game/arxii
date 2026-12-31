"""Handlers for applying consequence effects from challenge resolution."""

from decimal import Decimal
from functools import partial
import logging
from typing import TYPE_CHECKING

from django.core.exceptions import ObjectDoesNotExist
from django.db import transaction
from evennia.utils.utils import iter_to_str

from core.text import with_indefinite_article
from world.checks.constants import SUCCESS_TIER_MIN_LEVEL, EffectTarget, EffectType
from world.codex.constants import CodexKnowledgeStatus
from world.codex.models import CharacterCodexKnowledge
from world.conditions.reactive_narration import presented_names
from world.conditions.services import apply_condition, can_end_in_death, remove_condition
from world.magic.constants import AlterationTier
from world.mechanics.models import ObjectProperty
from world.mechanics.types import AppliedEffect
from world.room_features.brig_services import brig_has_capacity as _brig_has_capacity
from world.roster.models import RosterEntry
from world.scenes.level_services import level_of
from world.vitals.harm.services import deal_harm
from world.vitals.harm.types import Harm, SparingHarm

if TYPE_CHECKING:
    from collections.abc import Sequence

    from evennia.objects.models import ObjectDB

    from evennia_extensions.models import RoomProfile
    from world.areas.positioning.models import Position
    from world.character_sheets.models import CharacterSheet
    from world.checks.models import Consequence, ConsequenceEffect
    from world.checks.types import ResolutionContext
    from world.combat.models import CombatEncounter
    from world.conditions.models import DamageType
    from world.magic.models import Affinity, Resonance, Technique
    from world.societies.legend_settlement import SettlementReport
    from world.societies.named_organizations import NamedReaction
    from world.stories.models import StakeContractActivation

logger = logging.getLogger(__name__)

_SKIP_ATTACK = "Attack system not yet implemented."
_NO_SHEET_DESCRIPTION = "Target has no character sheet"
_NO_SHEET_SKIP_REASON = "Target has no CharacterSheet"

# Role constants for _resolve_position — discriminate named-lookup variants.
_ROLE_DESTINATION = "destination"
_ROLE_NAMED = "named"
_ROLE_NAMED_B = "named_b"

# Skip-reason descriptions repeated across relationship/affection/regard handlers.
_NO_SHEET_MSG = "Actor or target has no character sheet; skipped."
_SAME_CHAR_MSG = "Actor and target are the same character; skipped."
_NO_ROSTER_ENTRY_MSG = "Character has no roster entry"


def apply_effect(
    effect: "ConsequenceEffect",
    context: "ResolutionContext",
) -> AppliedEffect:
    """Dispatch a single ConsequenceEffect and return the result."""
    handler = _HANDLER_REGISTRY.get(effect.effect_type)
    if handler is None:
        return AppliedEffect(
            effect_type=effect.effect_type,
            description="",
            applied=False,
            skip_reason=f"No handler for effect type {effect.effect_type}",
        )
    return handler(effect, context)


def apply_all_effects(
    consequence: "Consequence",
    context: "ResolutionContext",
    *,
    skip_effect_types: frozenset[str] = frozenset(),
    spare_roller: bool = False,
) -> list[AppliedEffect]:
    """Apply all effects on a consequence. Returns empty list for unsaved consequences.

    ``skip_effect_types``: effect types to leave unfired (an expiry completion
    passes ``{EffectType.LEGEND_AWARD}``: expiry earns no legend, ADR-0066).
    ``spare_roller`` leaves out every effect that lands on the one who rolled.
    """
    if consequence.pk is None:
        return []
    effects = consequence.effects.all().order_by("execution_order", "pk")
    has_target = context.target is not None
    return [
        apply_effect(e, context)
        for e in effects
        if e.effect_type not in skip_effect_types
        and not (spare_roller and lands_on_roller(e.target, has_target=has_target))
    ]


def _shown(obj: "ObjectDB") -> str:  # noqa: OBJECTDB_PARAM - an effect may land on any object
    """What an effect's line calls ``obj``: a character's worn face, else the key (#5403).

    A player can read these lines (what a prayer landed, a drawn answer), so they never name
    the character under a mask.
    """
    return presented_names([obj])[obj.pk]


def lands_on_roller(effect_target: str, *, has_target: bool) -> bool:
    """Whether an effect aimed at ``effect_target`` lands on the one who rolled.

    An effect on themselves does, and so does one on a target when the check has none.
    """
    if effect_target == EffectTarget.TARGET:
        return not has_target
    return effect_target == EffectTarget.SELF


def _resolve_target(
    effect: "ConsequenceEffect",
    context: "ResolutionContext",
) -> "ObjectDB":
    """Resolve the target ObjectDB for an effect based on EffectTarget."""
    if lands_on_roller(effect.target, has_target=context.target is not None):
        return context.character
    if effect.target == EffectTarget.TARGET:
        return context.target
    if effect.target == EffectTarget.LOCATION:
        return context.location
    return context.character


# ---------------------------------------------------------------------------
# Individual effect handlers
# ---------------------------------------------------------------------------


def _strength_level(
    context: "ResolutionContext",
    target: "ObjectDB | None",  # noqa: OBJECTDB_PARAM - any effect target
) -> int | None:
    """The level a condition this resolution lays on ``target`` counts at (#6100)."""
    return context.strength_level or level_of(context.cause_of_harm_to(target))


def _apply_condition(
    effect: "ConsequenceEffect",
    context: "ResolutionContext",
) -> AppliedEffect:
    """Apply a condition to the resolved target."""
    target = _resolve_target(effect, context)
    severity = effect.condition_severity or 1
    source, technique = context.source_character, None
    # A condition that can end in death names who laid it on somebody else (#5664). Any
    # other condition keeps the context's own source.
    if source is None:
        cause = context.cause_of_harm_to(target)
        if cause is not None and can_end_in_death(effect.condition_template):
            source, technique = cause, context.technique
    apply_condition(
        target,
        effect.condition_template,
        severity=severity,
        source_character=source,
        source_technique=technique,
        discovery_fallback=context.character,
        modifier_level=_strength_level(context, target),
    )
    condition_name = effect.condition_template.name
    return AppliedEffect(
        effect_type=EffectType.APPLY_CONDITION,
        description=f"Applied {condition_name} (severity {severity}) to {_shown(target)}",
        applied=True,
    )


def _remove_condition(
    effect: "ConsequenceEffect",
    context: "ResolutionContext",
) -> AppliedEffect:
    """Remove a condition from the resolved target."""
    target = _resolve_target(effect, context)
    removed = remove_condition(target, effect.condition_template)
    condition_name = effect.condition_template.name
    if removed:
        description = f"Removed {condition_name} from {_shown(target)}"
    else:
        description = f"{condition_name} was not present on {_shown(target)}"
    return AppliedEffect(
        effect_type=EffectType.REMOVE_CONDITION,
        description=description,
        applied=True,
    )


def _set_relationship_condition(
    effect: "ConsequenceEffect",
    context: "ResolutionContext",
) -> AppliedEffect:
    """Set a directed relationship-condition: the TARGET becomes attracted to the actor (#1697).

    The actor (``context.character``) is the one found attractive; the effect's TARGET becomes
    Attracted To them, so the directed relationship is ``source=target, target=actor`` — exactly the
    direction ``relationship_gated_contributions`` reads. A null duration is permanent, a set
    duration is temporary (Very Attracted).
    """
    from world.relationships.services import add_relationship_condition  # noqa: PLC0415
    from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

    actor = context.character
    recipient = _resolve_target(effect, context)
    try:
        actor_sheet = actor.sheet_data
        recipient_sheet = recipient.sheet_data
    except ObjectDoesNotExist:
        return AppliedEffect(
            effect_type=EffectType.SET_RELATIONSHIP_CONDITION,
            description=_NO_SHEET_MSG,
            applied=False,
            skip_reason="missing_sheet",
        )
    if recipient_sheet.pk == actor_sheet.pk:
        return AppliedEffect(
            effect_type=EffectType.SET_RELATIONSHIP_CONDITION,
            description=_SAME_CHAR_MSG,
            applied=False,
            skip_reason="self_target",
        )
    add_relationship_condition(
        source=active_persona_for_sheet(recipient_sheet),
        target=active_persona_for_sheet(actor_sheet),
        condition=effect.relationship_condition,
        duration=effect.relationship_condition_duration,
    )
    condition_name = effect.relationship_condition.name
    return AppliedEffect(
        effect_type=EffectType.SET_RELATIONSHIP_CONDITION,
        description=f"{_shown(recipient)} is now '{condition_name}' toward {_shown(actor)}",
        applied=True,
    )


def _shift_affection(
    effect: "ConsequenceEffect",
    context: "ResolutionContext",
) -> AppliedEffect:
    """Shift the TARGET's affection toward the actor (#1697).

    The generic valence-signed success consequence: Flirt (+5) / Seduce (+50)
    warm the target's regard for the actor; future gated offensive actions
    carry negative amounts onto Friction. Only the first success of a given
    effect per scene per pair shifts (``apply_affection_shift`` returns None
    on the dedup — the diminishing-returns rule). Sceneless resolutions skip
    rather than allow undeduped spam.
    """
    from world.relationships.services import (  # noqa: PLC0415
        apply_affection_shift,
        relationship_gain_for,
    )
    from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

    actor = context.character
    recipient = _resolve_target(effect, context)
    amount = effect.affection_amount or 0
    if context.scene is None:
        return AppliedEffect(
            effect_type=EffectType.SHIFT_AFFECTION,
            description="No scene on the resolution context; affection shift skipped.",
            applied=False,
            skip_reason="no_scene",
        )
    try:
        actor_sheet = actor.sheet_data
        recipient_sheet = recipient.sheet_data
    except ObjectDoesNotExist:
        return AppliedEffect(
            effect_type=EffectType.SHIFT_AFFECTION,
            description=_NO_SHEET_MSG,
            applied=False,
            skip_reason="missing_sheet",
        )
    if recipient_sheet.pk == actor_sheet.pk:
        return AppliedEffect(
            effect_type=EffectType.SHIFT_AFFECTION,
            description=_SAME_CHAR_MSG,
            applied=False,
            skip_reason="self_target",
        )
    # #4394: a relationship-gain lever can scale a gain to nothing; that is not the
    # per-scene dedup, so it gets its own reason before the service is asked.
    if amount > 0 and relationship_gain_for(recipient_sheet, amount) == 0:
        return AppliedEffect(
            effect_type=EffectType.SHIFT_AFFECTION,
            description=f"{_shown(recipient)}'s regard for {_shown(actor)} does not move.",
            applied=False,
            skip_reason="no_gain",
        )
    shift = apply_affection_shift(
        source=active_persona_for_sheet(recipient_sheet),
        target=active_persona_for_sheet(actor_sheet),
        scene=context.scene,
        effect=effect,
        amount=amount,
    )
    if shift is None:
        return AppliedEffect(
            effect_type=EffectType.SHIFT_AFFECTION,
            description="Affection already shifted this scene; skipped.",
            applied=False,
            skip_reason="already_shifted",
        )
    return AppliedEffect(
        effect_type=EffectType.SHIFT_AFFECTION,
        description=f"{_shown(recipient)}'s regard for {_shown(actor)} shifts {shift.amount:+d}",
        applied=True,
    )


def _shift_npc_regard(
    effect: "ConsequenceEffect",
    context: "ResolutionContext",
) -> AppliedEffect:
    """Shift the notable-NPC recipient's NpcRegard for the actor (#2039).

    Structured-consequence-authored twin of _shift_affection: content authors
    pre-declare npc_regard_amount on an effect row; GMs never freehand the
    amount (mechanics/CLAUDE.md: "structured consequences only"). Cites the
    resolution's Scene, since ResolutionContext doesn't carry the originating
    SceneActionRequest.
    """
    from world.npc_services.constants import NpcRegardEventReason  # noqa: PLC0415
    from world.npc_services.regard import record_npc_regard_event  # noqa: PLC0415
    from world.scenes.models import Persona  # noqa: PLC0415

    actor = context.character
    recipient = _resolve_target(effect, context)
    amount = effect.npc_regard_amount or 0
    if context.scene is None:
        return AppliedEffect(
            effect_type=EffectType.SHIFT_NPC_REGARD,
            description="No scene on the resolution context; regard shift skipped.",
            applied=False,
            skip_reason="no_scene",
        )
    if amount == 0:
        return AppliedEffect(
            effect_type=EffectType.SHIFT_NPC_REGARD,
            description="No regard amount configured; skipped.",
            applied=False,
            skip_reason="zero_amount",
        )
    try:
        actor_sheet = actor.sheet_data
        recipient_sheet = recipient.sheet_data
    except ObjectDoesNotExist:
        return AppliedEffect(
            effect_type=EffectType.SHIFT_NPC_REGARD,
            description=_NO_SHEET_MSG,
            applied=False,
            skip_reason="missing_sheet",
        )
    if recipient_sheet.pk == actor_sheet.pk:
        return AppliedEffect(
            effect_type=EffectType.SHIFT_NPC_REGARD,
            description=_SAME_CHAR_MSG,
            applied=False,
            skip_reason="self_target",
        )
    try:
        holder_persona = recipient_sheet.primary_persona
        actor_persona = actor_sheet.primary_persona
    except Persona.DoesNotExist:
        return AppliedEffect(
            effect_type=EffectType.SHIFT_NPC_REGARD,
            description="Actor or recipient has no primary persona; skipped.",
            applied=False,
            skip_reason="missing_persona",
        )
    record_npc_regard_event(
        holder_persona=holder_persona,
        target=actor_persona,
        amount=amount,
        reason=NpcRegardEventReason.SOCIAL_ACTION_RESOLVED,
        source_scene=context.scene,
    )
    return AppliedEffect(
        effect_type=EffectType.SHIFT_NPC_REGARD,
        description=f"{_shown(recipient)}'s regard for {_shown(actor)} shifts {amount:+d}",
        applied=True,
    )


def _add_property(
    effect: "ConsequenceEffect",
    context: "ResolutionContext",
) -> AppliedEffect:
    """Add or update an ObjectProperty on the resolved target."""
    target = _resolve_target(effect, context)
    value = effect.property_value or 1
    obj_prop, _ = ObjectProperty.objects.update_or_create(
        object=target,
        property=effect.property,
        defaults={"value": value},
    )
    prop_name = effect.property.name
    return AppliedEffect(
        effect_type=EffectType.ADD_PROPERTY,
        description=f"Added property {prop_name} ({value}) to {_shown(target)}",
        applied=True,
        created_instance=obj_prop,
    )


def _remove_property(
    effect: "ConsequenceEffect",
    context: "ResolutionContext",
) -> AppliedEffect:
    """Remove an ObjectProperty from the resolved target."""
    target = _resolve_target(effect, context)
    deleted_count, _ = ObjectProperty.objects.filter(
        object=target,
        property=effect.property,
    ).delete()
    prop_name = effect.property.name
    if deleted_count:
        description = f"Removed property {prop_name} from {_shown(target)}"
    else:
        description = f"Property {prop_name} was not present on {_shown(target)}"
    return AppliedEffect(
        effect_type=EffectType.REMOVE_PROPERTY,
        description=description,
        applied=True,
    )


def _wear_item(
    effect: "ConsequenceEffect",
    context: "ResolutionContext",
) -> AppliedEffect:
    """Lower the durability of the item the roll was made with by the effect's amount.

    The item is the one whose grant opened the approach (``context.used_item``). A roll made
    with no item, or with an item that tracks no durability, wears nothing.
    """
    from world.items.services.durability import decrement_item_durability  # noqa: PLC0415

    item = context.used_item
    amount = effect.damage_amount or 0
    if item is None or item.durability is None or amount <= 0:
        return AppliedEffect(
            effect_type=EffectType.WEAR_ITEM,
            description="No item was worn by the attempt",
            applied=False,
        )
    worn = decrement_item_durability(item_instance=item, amount=amount)
    return AppliedEffect(
        effect_type=EffectType.WEAR_ITEM,
        description=f"Wore {item.display_name} to durability {worn.durability}",
        applied=True,
    )


def _grant_distinction(
    effect: "ConsequenceEffect",
    context: "ResolutionContext",
) -> AppliedEffect:
    """Grant or rank up a Distinction on the resolved target via the shared acquisition
    seam (#2037). Mirrors ``_add_property``'s shape: ``distinction_rank`` null means
    "advance one step" (the seam's default), matching ``property_value``'s optional-int
    convention. Skips gracefully — never crashes the surrounding resolution — when the
    target has no character sheet, or when the grant would violate a mutual/variant
    exclusion (mirrors ``_apply_capture``'s ``AlreadyCapturedError`` skip pattern).
    """
    from world.distinctions.exceptions import DistinctionExclusionError  # noqa: PLC0415
    from world.distinctions.services import grant_distinction  # noqa: PLC0415
    from world.distinctions.types import DistinctionOrigin  # noqa: PLC0415

    target = _resolve_target(effect, context)
    try:
        sheet = target.sheet_data
    except (AttributeError, ObjectDoesNotExist):
        return AppliedEffect(
            effect_type=EffectType.GRANT_DISTINCTION,
            description=_NO_SHEET_DESCRIPTION,
            applied=False,
            skip_reason=_NO_SHEET_SKIP_REASON,
        )

    distinction_name = effect.distinction.name
    try:
        grant_distinction(
            sheet,
            effect.distinction,
            origin=DistinctionOrigin.CONSEQUENCE_POOL,
            rank=effect.distinction_rank,
        )
    except DistinctionExclusionError as exc:
        logger.info(
            "Consequence effect: distinction grant skipped for %s (%s)",
            target.db_key,
            exc.user_message,
        )
        return AppliedEffect(
            effect_type=EffectType.GRANT_DISTINCTION,
            description=f"{distinction_name} grant skipped for {_shown(target)}",
            applied=False,
            skip_reason=exc.user_message,
        )

    return AppliedEffect(
        effect_type=EffectType.GRANT_DISTINCTION,
        description=f"Granted distinction {distinction_name} to {_shown(target)}",
        applied=True,
    )


def damage_after_protection(
    target: "ObjectDB",  # noqa: OBJECTDB_PARAM
    amount: int,
    damage_type: "DamageType | None",
) -> int:
    """What a flat ``amount`` comes to on *target*: thread reduction, then toughness.

    0 when her threads take all of it, else at least 1. The damage pipeline, a lethal hit and
    the "Can kill" warning all read it, so a warning and the blow agree. A trap, a place's harm
    or any other resolved amount is a flat amount (#5424): its level is read back from the damage
    ranges and the target's toughness mitigates it. The target's damage-type resistance
    (condition and gift-thread, #1588) counts in that toughness, so traps still meet it.
    """
    from world.combat.services.damage_level import mitigate_flat_damage  # noqa: PLC0415
    from world.conditions.services import resolved_damage_type  # noqa: PLC0415
    from world.magic.services import apply_damage_reduction_from_threads  # noqa: PLC0415

    effective = amount
    if hasattr(target, "threads"):
        effective = apply_damage_reduction_from_threads(target, effective)
    if effective <= 0:
        return 0
    # Untyped damage is Physical (#4742).
    return mitigate_flat_damage(
        effective, target.sheet_data, damage_type=resolved_damage_type(damage_type)
    )


def deal_lethal_hit(
    target: "ObjectDB",  # noqa: OBJECTDB_PARAM - whoever an outcome can kill
    level: int,
    *,
    source_character: "ObjectDB | None" = None,  # noqa: OBJECTDB_PARAM
) -> int:
    """Deal what "Can kill" means (#5664): to 0 health, then one blow of ``level`` past it.

    The blow is the middle of the level's damage range after protection, at least 1 (1 when
    the damage ladder has no row for the level). It goes through ``deal_harm``, so anima may
    block it and the death check meets what gets through.
    Returns the damage dealt; 0 for a target with no vitals or one already dead.

    ``source_character`` is who caused the harm; who may kill whom reads it (ADR-0023).
    """
    from world.checks.exceptions import ModifierConfigError  # noqa: PLC0415
    from world.checks.levels import damage_range  # noqa: PLC0415
    from world.checks.types import round_half_up  # noqa: PLC0415
    from world.conditions.services import resolved_damage_type  # noqa: PLC0415
    from world.magic.services import coherence_cache_scope  # noqa: PLC0415
    from world.vitals.constants import CharacterLifeState  # noqa: PLC0415

    try:
        vitals = target.sheet_data.vitals
    except (AttributeError, ObjectDoesNotExist):
        return 0
    if vitals.life_state == CharacterLifeState.DEAD:
        return 0
    damage_type = resolved_damage_type(None)
    with coherence_cache_scope():
        try:
            low, high = damage_range(Decimal(level))
        except ModifierConfigError:
            blow = 1
        else:
            middle = round_half_up(Decimal(low + high) / 2)
            blow = max(1, damage_after_protection(target, middle, damage_type))
        harm = Harm(
            amount=max(vitals.health, 0) + blow, damage_type=damage_type, cause=source_character
        )
        return deal_harm(target.sheet_data, harm).damage_dealt


def apply_resolved_damage(
    target: "ObjectDB",  # noqa: OBJECTDB_PARAM
    amount: int,
    damage_type: "DamageType | None",
    *,
    lethal: bool = True,
    source_character: "ObjectDB | None" = None,  # noqa: OBJECTDB_PARAM
) -> int:
    """Apply a resolved (post-interpose, if any) damage amount to *target*'s health.

    Shared tail of the non-combat damage pipeline: what protects the target
    (``damage_after_protection``), then ``deal_harm``. Used both by the immediate path (no
    reactive beat needed) and by ``world.scenes.sudden_harm.resolve_pending_interpose_harm``
    (post-interpose resolution). Returns the damage dealt (0 if fully absorbed).

    ``lethal=False`` (a place's harm, #3771) never kills: health stops at 1, the death step
    is skipped and the wound and knockout steps run as usual. A target already at 0 health or
    below takes nothing.

    ``source_character`` is who caused the harm; who may kill whom reads it (ADR-0023).
    """
    from world.conditions.services import resolved_damage_type  # noqa: PLC0415
    from world.magic.services import coherence_cache_scope  # noqa: PLC0415

    # Untyped damage is Physical (#4742).
    damage_type = resolved_damage_type(damage_type)
    with coherence_cache_scope():
        if not lethal and target.sheet_data.vitals.health <= 0:
            return 0
        effective = damage_after_protection(target, amount, damage_type)
        if effective <= 0:
            return 0
        kind = Harm if lethal else SparingHarm
        harm = kind(amount=effective, damage_type=damage_type, cause=source_character)
        return deal_harm(target.sheet_data, harm).damage_dealt


def _deal_damage(
    effect: "ConsequenceEffect",
    context: "ResolutionContext",
) -> AppliedEffect:
    """Apply damage to target's health and trigger survivability pipeline."""
    if not effect.damage_amount or effect.damage_amount <= 0:
        return AppliedEffect(
            effect_type=EffectType.DEAL_DAMAGE,
            description="No damage to deal",
            applied=False,
            skip_reason="Damage amount is zero or negative",
        )

    target = _resolve_target(effect, context)
    if target is None:
        return AppliedEffect(
            effect_type=EffectType.DEAL_DAMAGE,
            description="No target to damage",
            applied=False,
            skip_reason="Target not found",
        )

    try:
        _ = target.sheet_data.vitals
    except (AttributeError, ObjectDoesNotExist):
        if _damage_foe_without_sheet(effect, context, target):
            return AppliedEffect(
                effect_type=EffectType.DEAL_DAMAGE,
                description=f"Dealt {effect.damage_amount} damage to a foe in a fight",
                applied=True,
            )
        return AppliedEffect(
            effect_type=EffectType.DEAL_DAMAGE,
            description="Target has no vitals",
            applied=False,
            skip_reason="Target has no CharacterVitals",
        )

    from world.scenes.sudden_harm import arm_or_apply_sudden_harm  # noqa: PLC0415

    damage_type_name = effect.damage_type.name if effect.damage_type else "untyped"
    arm_or_apply_sudden_harm(
        target,
        effect.damage_amount,
        effect.damage_type,
        source_character=context.cause_of_harm_to(target),
    )
    return AppliedEffect(
        effect_type=EffectType.DEAL_DAMAGE,
        description=(
            f"Dealt (or held pending Interpose) {effect.damage_amount} {damage_type_name} damage"
        ),
        applied=True,
    )


def _damage_foe_without_sheet(
    effect: "ConsequenceEffect",
    context: "ResolutionContext",
    target: "ObjectDB",  # noqa: OBJECTDB_PARAM - a foe made for one fight has no sheet
) -> bool:
    """Harm ``target`` through its row in the fight; ``False`` when it is in none (#5965).

    A foe made for a fight has no sheet, so its health is on its ``CombatOpponent``.
    """
    from world.combat.constants import OpponentStatus  # noqa: PLC0415
    from world.combat.models import CombatOpponent  # noqa: PLC0415
    from world.combat.services import apply_damage_to_opponent  # noqa: PLC0415

    foe = CombatOpponent.objects.filter(objectdb=target, status=OpponentStatus.ACTIVE).first()
    if foe is None or effect.damage_amount is None:
        return False
    source = context.cause_of_harm_to(target)
    apply_damage_to_opponent(
        foe,
        effect.damage_amount,
        damage_type=effect.damage_type,
        source_sheet=source.character_sheet if source is not None else None,
        flat=True,
        probes=False,
    )
    return True


def _launch_attack(
    effect: "ConsequenceEffect",
    context: "ResolutionContext",  # noqa: ARG001
) -> AppliedEffect:
    """Stub handler for attack effects — awaiting combat system."""
    return AppliedEffect(
        effect_type=EffectType.LAUNCH_ATTACK,
        description=f"Would launch attack with {effect.damage_type.name}",
        applied=False,
        skip_reason=_SKIP_ATTACK,
    )


def _launch_flow(
    effect: "ConsequenceEffect",
    context: "ResolutionContext",
) -> AppliedEffect:
    """Launch a flow from a consequence effect. Flow engine exists but has no runtime data."""
    flow_name = effect.flow_definition.name if effect.flow_definition else "unknown"
    logger.info(
        "Flow effect triggered: %s for character %s",
        flow_name,
        context.character.db_key,
    )
    return AppliedEffect(
        effect_type=EffectType.LAUNCH_FLOW,
        description=f"Launched flow {flow_name}",
        applied=True,
    )


def _grant_codex(
    effect: "ConsequenceEffect",
    context: "ResolutionContext",
) -> AppliedEffect:
    """Grant a codex entry to the character via their RosterEntry."""
    character = context.character
    try:
        roster_entry = character.sheet_data.roster_entry
    except RosterEntry.DoesNotExist:
        return AppliedEffect(
            effect_type=EffectType.GRANT_CODEX,
            description=_NO_ROSTER_ENTRY_MSG,
            applied=False,
            skip_reason=_NO_ROSTER_ENTRY_MSG,
        )

    entry_name = effect.codex_entry.name
    if effect.grants_known:
        # A trial's Success (#4501): the entry becomes KNOWN through the one chokepoint that
        # stamps learned_at, fires the stories hook, announces it and lists what it opens.
        from world.codex.services import grant_codex_entry  # noqa: PLC0415
        from world.covenants.perks.constants import Situation  # noqa: PLC0415
        from world.magic.services.kindling_moments import kindle_situation  # noqa: PLC0415

        with transaction.atomic():
            _, newly_known = grant_codex_entry(roster_entry, effect.codex_entry)
            if newly_known:
                # The entry is announced to the character, so it is a find (#5618).
                kindle_situation([character.sheet_data], Situation.SECRET_LEARNED)
        return AppliedEffect(
            effect_type=EffectType.GRANT_CODEX,
            description=(
                f"Codex entry now known: {entry_name}"
                if newly_known
                else f"Codex entry already known: {entry_name}"
            ),
            applied=True,
        )

    _, created = CharacterCodexKnowledge.objects.get_or_create(
        roster_entry=roster_entry,
        entry=effect.codex_entry,
        defaults={"status": CodexKnowledgeStatus.UNCOVERED},
    )
    if created:
        description = f"Granted codex entry: {entry_name}"
    else:
        description = f"Codex entry already known: {entry_name}"
    return AppliedEffect(
        effect_type=EffectType.GRANT_CODEX,
        description=description,
        applied=True,
    )


def _grant_secret(
    effect: "ConsequenceEffect",
    context: "ResolutionContext",
) -> AppliedEffect:
    """Grant secret knowledge to the character via their RosterEntry (#3071).

    Mirrors ``_grant_codex`` above, but with an important difference in HOW it
    mirrors it. ``SecretKnowledge`` has no UNCOVERED-style status field for
    ``_grant_codex`` to deliberately stay below — holding the row at all already
    means the **fact** layer is known; ``knows_category``/``knows_consequences``
    are two independently-unlockable boolean layers on top (see
    ``world.secrets.models.SecretKnowledge``). So this handler calls the
    canonical ``grant_secret_knowledge`` service directly (unlike ``_grant_codex``,
    which bypasses ``grant_codex_entry`` on purpose) — with both layer flags left
    at their defaults (``False``). That default IS the "a scene hands you a lead,
    not the answer" grant: the character learns the secret exists but not its
    deeper category/consequences layers, the same shape codex's UNCOVERED status
    is meant to capture, just expressed as unset booleans instead of a status enum.
    """
    character = context.character
    try:
        roster_entry = character.sheet_data.roster_entry
    except RosterEntry.DoesNotExist:
        return AppliedEffect(
            effect_type=EffectType.GRANT_SECRET,
            description=_NO_ROSTER_ENTRY_MSG,
            applied=False,
            skip_reason=_NO_ROSTER_ENTRY_MSG,
        )

    from world.secrets.services import grant_secret_knowledge  # noqa: PLC0415

    knowledge = grant_secret_knowledge(roster_entry=roster_entry, secret=effect.secret)
    description = f"Granted secret knowledge: level {knowledge.secret.get_level_display()}"
    return AppliedEffect(
        effect_type=EffectType.GRANT_SECRET,
        description=description,
        applied=True,
    )


def _tier_multiplier(success_level: int) -> float:
    """Clamped multiplier from a CheckOutcome's success_level.

    1.0 baseline (no bonus for non-positive tiers); +0.2 per point of positive
    success_level, so a max +10 tier is worth 3.0x. Deliberately simple and
    reused nowhere else — tune this curve during implementation review against
    real CheckOutcome rows if the numbers don't feel right in play.
    """
    return 1.0 + max(0, success_level) / 5


# #1824 — the CheckType whose declared mission approach marks a deed as sneaky.
_STEALTH_CHECK_NAME = "stealth"


def _outcome_degree(success_level: int) -> str:
    """How well a LEGEND_AWARD effect's roll went, as the size table names it (#4599)."""
    from world.societies.constants import OutcomeDegree  # noqa: PLC0415

    if success_level >= _LEGEND_DEGREE_LEGENDARY:
        return OutcomeDegree.LEGENDARY.value
    if success_level >= _LEGEND_DEGREE_GREAT:
        return OutcomeDegree.GREAT.value
    if success_level >= 1:
        return OutcomeDegree.GOOD.value
    return OutcomeDegree.STANDARD.value


#: Success levels at which a roll reads as great or legendary. Placeholders with the sizes.
_LEGEND_DEGREE_GREAT = 3
_LEGEND_DEGREE_LEGENDARY = 6


def _legend_award(
    effect: "ConsequenceEffect",
    context: "ResolutionContext",
) -> AppliedEffect:
    """Award Legend to the participants listed in context, priced through the one seam.

    The effect no longer prices anything itself (#4599). It builds a claim from where it
    fired, and ``settle_legend_for`` prices it; ``effect.legend_base_value`` is the author's
    ceiling on each deed, never a floor. Where it fired decides the claim:

    - a beat with an open stakes contract: that contract's beat share;
    - a fight (``context.encounter``): a beat share at the fight's size, with only the
      characters' own lives at stake;
    - a mission run (``context.mission_instance``): the mission's end Legend at its scope.

    With none of them there is nothing to price, so it mints nothing and logs why: a flat
    authored amount used to pay for a fight nobody was in danger in.

    Requires ``context.participants``. The deed's description falls back from
    ``effect.legend_description_template`` to ``context.beat.player_resolution_text`` to
    ``"Legendary deed"``. ``context.interaction`` (#2987) is passed through so a public,
    crime-tagged entry can open a WITNESS reaction window for bystanders.
    """
    from world.societies.exceptions import LegendAwardParticipantMissingError  # noqa: PLC0415

    if not context.participants:
        raise LegendAwardParticipantMissingError

    fallback_text = (
        context.beat.player_resolution_text
        if context.beat is not None and context.beat.player_resolution_text
        else "Legendary deed"
    )
    description = effect.legend_description_template or fallback_text
    # #4473: the organizations the authored effect names, each sized by the outcome tier.
    from world.societies.named_organizations import consequence_reactions  # noqa: PLC0415

    tier_multiplier = (
        _tier_multiplier(context.outcome_tier.success_level)
        if context.outcome_tier is not None
        else 1.0
    )
    named_reactions = consequence_reactions(effect, tier_multiplier)

    # #1824 - choosing a Stealth approach for the challenge IS the "do it
    # sneakily" declaration: the resulting deed rolls act-time concealment.
    concealed = (
        context.chosen_approach is not None
        and context.chosen_approach.check_type.name.lower() == _STEALTH_CHECK_NAME
    )
    report = _settle_authored_legend(
        effect,
        context,
        description=description,
        concealed=concealed,
        named_reactions=named_reactions,
    )
    if report is None or not report.minted:
        reason = "nothing to price it against" if report is None else report.reason
        logger.info("LEGEND_AWARD effect %s minted nothing: %s", effect.pk, reason)
        return AppliedEffect(
            effect_type=EffectType.LEGEND_AWARD,
            description="No legend awarded",
            applied=False,
            skip_reason=reason,
        )
    return AppliedEffect(
        effect_type=EffectType.LEGEND_AWARD,
        description=f"Awarded legend to {len(report.entries)} participant(s)",
        applied=True,
        created_instance=report.event,
    )


def _settle_authored_legend(
    effect: "ConsequenceEffect",
    context: "ResolutionContext",
    *,
    description: str,
    concealed: bool,
    named_reactions: "Sequence[NamedReaction]",
) -> "SettlementReport | None":
    """Build the claim for the place the effect fired and settle it; None with no place."""
    from world.societies.constants import LegendStage  # noqa: PLC0415
    from world.societies.legend_settlement import LegendClaim, settle_legend_for  # noqa: PLC0415
    from world.stories.services.legend_settlement import authored_risk_awards  # noqa: PLC0415

    sheets = list({p.character_sheet_id: p.character_sheet for p in context.participants}.values())
    common = {
        "source_type": effect.legend_source_type,
        "title": description[:200],
        "description": description,
        "scene": context.scene,
        "story": context.story,
        "concealed": concealed,
        "interaction": context.interaction,
        "crime_kinds": list(effect.crime_kinds.all()) or None,
        "named_reactions": named_reactions,
        "amount_ceiling": effect.legend_base_value,
        "outcome_degree": _outcome_degree(
            context.outcome_tier.success_level if context.outcome_tier is not None else 0
        ),
        "risk_awards": authored_risk_awards(),
    }
    activation = _open_activation(context)
    if activation is not None:
        from world.stories.services.legend_settlement import (  # noqa: PLC0415
            settle_legend_for_activation,
        )

        return settle_legend_for_activation(
            activation,
            sheets=sheets,
            source_type=effect.legend_source_type,
            title=description[:200],
            description=description,
            scene=context.scene,
            concealed=concealed,
            interaction=context.interaction,
            crime_kinds=common["crime_kinds"],
            named_reactions=named_reactions,
            amount_ceiling=effect.legend_base_value,
            outcome_degree=common["outcome_degree"],
        )
    encounter = _fight_of(context, sheets)
    if encounter is not None:
        from world.combat.legend_settlement import encounter_claim_parts  # noqa: PLC0415

        if context.encounter is None:
            # A fight found through one earner prices only those enlisted in it.
            sheets = [
                sheet
                for sheet in sheets
                if any(
                    row.encounter_id == encounter.pk for row in sheet.cached_combat_participations
                )
            ]

        from world.stories.services.lethality import fight_is_non_lethal  # noqa: PLC0415

        participants, units, fight_size = encounter_claim_parts(encounter, sheets)
        return settle_legend_for(
            LegendClaim(
                stage=LegendStage.BEAT_SHARE.value,
                participants=participants,
                units=units,
                fight_size=fight_size,
                is_non_lethal=fight_is_non_lethal(encounter),
                **common,
            )
        )
    if context.mission_instance is not None:
        from world.missions.services.legend_pricing import settle_mission_claim  # noqa: PLC0415
        from world.stories.services.lethality import beat_is_non_lethal  # noqa: PLC0415

        return settle_mission_claim(
            context.mission_instance.template,
            sheets,
            is_non_lethal=beat_is_non_lethal(context.mission_instance.source_beat),
            **common,
        )
    return None


def _fight_of(
    context: "ResolutionContext", sheets: "Sequence[CharacterSheet]"
) -> "CombatEncounter | None":
    """The fight an effect fired in: the context's, else the one its earners are fighting in.

    Mid-round triggers (a volatile object, a clash) carry no encounter on their context, but
    the characters the deed credits are enlisted in one that has not completed. A fight found
    this way pays only the credited characters enlisted in it.
    """
    if context.encounter is not None:
        return context.encounter
    for sheet in sheets:
        running = max(
            (
                row
                for row in sheet.cached_combat_participations
                if row.encounter.completed_at is None
            ),
            key=lambda row: row.pk,
            default=None,
        )
        if running is not None:
            return running.encounter
    return None


def _open_activation(context: "ResolutionContext") -> "StakeContractActivation | None":
    """The beat's open stakes contract, when the effect fired on a beat that holds one."""
    if context.beat is None:
        return None
    from world.stories.services.stakes import get_open_activation  # noqa: PLC0415

    return get_open_activation(context.beat)


def _severity_to_tier(severity: int) -> int:
    """Map a condition_severity value to an AlterationTier integer (clamped 1–5)."""
    valid_tiers = {t.value for t in AlterationTier}
    if severity in valid_tiers:
        return severity
    if severity < min(valid_tiers):
        return min(valid_tiers)
    return max(valid_tiers)


def _derive_alteration_origin(
    character: "ObjectDB",
) -> "tuple[Affinity | None, Resonance | None]":
    """Derive origin affinity and resonance from the character's resonances.

    Picks the most recently earned CharacterResonance for the character via the
    ``character.resonances`` handler (Spec A §3.7). Returns (None, None) if the
    character has no sheet or no resonance rows — callers must handle this case
    by skipping pending alteration creation.
    """
    try:
        sheet = character.sheet_data
    except (AttributeError, ObjectDoesNotExist):
        return None, None
    if sheet is None:
        return None, None
    char_res = character.resonances.most_recently_earned()
    if char_res is None:
        return None, None
    return char_res.resonance.affinity, char_res.resonance


def _apply_magical_scars(
    effect: "ConsequenceEffect",
    context: "ResolutionContext",
) -> AppliedEffect:
    """Create a PendingAlteration the player must later resolve.

    Does NOT apply any condition directly. The character's most-recently-earned
    resonance provides the origin affinity and resonance — the scar marks come
    from their magical essence. If the character has no sheet or no resonance
    rows, the handler skips gracefully and returns applied=False.
    """
    from world.magic.services import create_pending_alteration  # noqa: PLC0415

    target = _resolve_target(effect, context)

    try:
        sheet: CharacterSheet = target.sheet_data
    except (AttributeError, ObjectDoesNotExist):
        return AppliedEffect(
            effect_type=EffectType.MAGICAL_SCARS,
            description=_NO_SHEET_DESCRIPTION,
            applied=False,
            skip_reason=_NO_SHEET_SKIP_REASON,
        )

    # A cast's surplus marks the scar with the Abyss she burned (#5347); otherwise her
    # most recently earned resonance does.
    if context.burned_resonance is not None:
        resonance = context.burned_resonance
        affinity = resonance.affinity
    else:
        affinity, resonance = _derive_alteration_origin(target)
    if affinity is None or resonance is None:
        return AppliedEffect(
            effect_type=EffectType.MAGICAL_SCARS,
            description="Target has no resonance — cannot determine alteration origin",
            applied=False,
            skip_reason="No CharacterResonance found",
        )

    severity = effect.condition_severity or 1
    tier = _severity_to_tier(severity)

    result = create_pending_alteration(
        character=sheet,
        tier=tier,
        origin_affinity=affinity,
        origin_resonance=resonance,
        scene=None,  # Deferred: thread scene through ResolutionContext when available
        is_cosmetic=effect.scar_is_cosmetic,
    )
    if result.created or result.previous_tier is not None:
        _announce_queued_scar(sheet, tier, cosmetic=effect.scar_is_cosmetic)

    verb = "escalated" if not result.created else "acquired"
    kind = "cosmetic alteration" if effect.scar_is_cosmetic else "alteration"
    return AppliedEffect(
        effect_type=EffectType.MAGICAL_SCARS,
        description=f"Magical {kind} {verb}: tier {tier} pending for {_shown(target)}",
        applied=True,
    )


def _announce_queued_scar(sheet: "CharacterSheet", tier: int, *, cosmetic: bool) -> None:
    """Tell the player a Mage Scar is queued, and whether it holds back advancement (#4501)."""
    from world.narrative.constants import NarrativeCategory  # noqa: PLC0415
    from world.narrative.services import send_narrative_message  # noqa: PLC0415

    if cosmetic:
        body = (
            f"A cosmetic Mage Scar (tier {tier}) is queued. Describe it when you like; it "
            "does not hold back advancement."
        )
    else:
        body = (
            f"A Mage Scar (tier {tier}) is queued. Describe it in the scar form; advancement "
            "waits until you do."
        )
    send_narrative_message(
        recipients=[sheet],
        body=body,
        category=NarrativeCategory.SYSTEM,
        sender_account=None,
    )


def _find_brig_for_captor(context: "ResolutionContext") -> "RoomProfile | None":
    """Find an active Brig room feature in the captor's building (#1862).

    Thin wrapper (#2378 Task 4): resolves the captor's building from
    ``context.location``, then delegates to the promoted
    ``room_features.brig_services.find_brig_for_area`` — the pipeline's arrest
    custody path shares that same lookup without needing a ResolutionContext.
    """
    from world.buildings.room_services import building_for_room  # noqa: PLC0415
    from world.room_features.brig_services import find_brig_for_area  # noqa: PLC0415

    captor_room = context.location
    if captor_room is None:
        return None
    building = building_for_room(captor_room)
    if building is None or building.area_id is None:
        return None
    return find_brig_for_area(building.area)


def _capture_group_key(
    effect: "ConsequenceEffect",
    context: "ResolutionContext",
) -> str | None:
    """Stable key grouping captives of one capture event into a shared cell.

    Keyed on the resolution's scene (the encounter's location handle the
    context reliably carries) plus the captor org, so the same captor taking
    several PCs in one scene shares a cell, while different captors — or no
    scene at all — fall back to separate cells.
    """
    scene = context.scene
    if scene is None:
        return None
    captor_part = effect.capture_captor_organization_id or "none"
    return f"capture:scene:{scene.pk}:{captor_part}"


def _apply_capture(
    effect: "ConsequenceEffect",
    context: "ResolutionContext",
) -> AppliedEffect:
    """Take the resolved target into captivity (#931).

    Fires the captivity service from any consequence pool — combat aftermath,
    a mission route, a magical mishap — without that author touching the
    captivity internals. The capture site (``context.location``) becomes the
    cell's return location. Skips gracefully if the target has no sheet or is
    already held, so a capture consequence never crashes a resolution.
    """
    from world.captivity.exceptions import AlreadyCapturedError  # noqa: PLC0415
    from world.captivity.services import capture_character, resolve_capture_setup  # noqa: PLC0415

    target = _resolve_target(effect, context)
    try:
        sheet = target.sheet_data
    except (AttributeError, ObjectDoesNotExist):
        return AppliedEffect(
            effect_type=EffectType.CAPTURE,
            description=_NO_SHEET_DESCRIPTION,
            applied=False,
            skip_reason=_NO_SHEET_SKIP_REASON,
        )

    # Per-capture override layered over the one CaptivityConfig default — cell flavor,
    # the captive's loop, the rescue mission, and the rescue-clue text (#931 Phase 4).
    setup = resolve_capture_setup(
        captive_template=effect.capture_captive_template,
        rescue_template=effect.capture_rescue_template,
        cell_name=effect.capture_cell_name,
        cell_description=effect.capture_cell_description,
        clue_name=effect.capture_clue_name,
        clue_description=effect.capture_clue_description,
        clue_detect_difficulty_level=effect.capture_clue_detect_difficulty_level,
    )

    try:
        # #1862: if the captor's building has a Brig room feature, route the
        # captive there instead of spawning a temporary InstancedRoom cell.
        brig_room = _find_brig_for_captor(context)
        if brig_room is not None:
            if not _brig_has_capacity(brig_room):
                return AppliedEffect(
                    effect_type=EffectType.CAPTURE,
                    description=f"{_shown(target)} could not be captured — Brig at capacity",
                    applied=False,
                    skip_reason="Brig at capacity",
                )
            captivity = capture_character(
                captive=sheet,
                captor_organization=effect.capture_captor_organization,
                return_location=target.location,
                offscreen_loss_allowed=effect.capture_offscreen_loss_allowed,
                holding_room=brig_room,
            )
        else:
            captivity = capture_character(
                captive=sheet,
                captor_organization=effect.capture_captor_organization,
                # The captive's own location is the capture site they return to —
                # not context.location (the caster's room), which differs for a
                # TARGET capture. target.location may be None; the service allows it.
                return_location=target.location,
                offscreen_loss_allowed=effect.capture_offscreen_loss_allowed,
                # Empty string → let the spawner fall back to its placeholder flavor.
                cell_name=setup.cell_name or None,
                cell_description=setup.cell_description or None,
                # Captives taken in one encounter (same scene + captor) share a
                # cell — the shared-cell default, honoured on the per-character
                # consequence path. No scene → per-character cells (group_key None).
                group_key=_capture_group_key(effect, context),
            )
    except AlreadyCapturedError:
        return AppliedEffect(
            effect_type=EffectType.CAPTURE,
            description=f"{_shown(target)} is already a captive",
            applied=False,
            skip_reason="Target already held",
        )

    # Hand the captive their own loop from inside the cell — the escape +
    # get-word-out options on the resolved (override-then-default) template.
    # No template authored yet → no loop granted; capture still stands.
    if setup.captive_template is not None:
        from world.missions.services.run import grant_captive_mission  # noqa: PLC0415

        grant_captive_mission(setup.captive_template, target)

    # Stamp the rescue mission and plant a discoverable rescue clue at the capture
    # site, so allies who search there are handed the rescue (#931 Phase 4).
    _setup_rescue_discovery(captivity, setup)

    return AppliedEffect(
        effect_type=EffectType.CAPTURE,
        description=f"Captured {_shown(target)}",
        applied=True,
    )


def _gating_far_side(
    effect: "ConsequenceEffect",  # noqa: ARG001
    context: "ResolutionContext",
) -> "Position | None":
    """Return the far side of the gating edge the actor is currently crossing.

    Reads context.challenge_instance; finds the edge whose gating_challenge
    is that instance; returns the endpoint that is NOT the actor's current
    position. Returns None if context has no challenge_instance, the actor
    has no position, or no matching edge is found.
    """
    from world.areas.positioning.services import position_of  # noqa: PLC0415

    if context.challenge_instance is None:
        return None
    actor_pos = position_of(context.character)
    if actor_pos is None:
        return None
    edges = context.challenge_instance.gated_position_edges.select_related(
        "position_a", "position_b"
    )
    for edge in edges:
        if edge.position_a_id == actor_pos.pk:
            return edge.position_b
        if edge.position_b_id == actor_pos.pk:
            return edge.position_a
    return None


def _resolve_position(
    effect: "ConsequenceEffect",
    context: "ResolutionContext",
    *,
    role: str,
) -> "Position | None":
    """Resolve a Position within the actor's room for a positioning effect.

    role="destination" uses effect.position_destination; role="named" looks up
    effect.position_name by name in the room; role="named_b" uses position_name_b.
    Returns None when unresolved (handler skips).
    """
    from world.areas.positioning.models import Position  # noqa: PLC0415

    room = context.location
    if role == _ROLE_NAMED:
        return Position.objects.filter(room=room, name=effect.position_name).first()
    if role == _ROLE_NAMED_B:
        return Position.objects.filter(room=room, name=effect.position_name_b).first()
    return _resolve_destination(effect, context)


def _resolve_destination(
    effect: "ConsequenceEffect",
    context: "ResolutionContext",
) -> "Position | None":
    """Dispatch role="destination" on effect.position_destination."""
    from world.areas.positioning.models import Position  # noqa: PLC0415
    from world.areas.positioning.services import position_of  # noqa: PLC0415
    from world.checks.constants import PositionDestination  # noqa: PLC0415

    room = context.location
    dest = effect.position_destination
    if dest == PositionDestination.ACTOR_POSITION:
        return position_of(context.character)
    if dest == PositionDestination.NAMED:
        return Position.objects.filter(room=room, name=effect.position_name).first()
    if dest == PositionDestination.GATING_FAR_SIDE:
        return _gating_far_side(effect, context)
    if dest == PositionDestination.AWAY_FROM_ACTOR:
        return _resolve_away_from_actor(effect, context)
    return None


def _resolve_away_from_actor(
    effect: "ConsequenceEffect",
    context: "ResolutionContext",
) -> "Position | None":
    """Resolve a knockback destination: a Position adjacent to the TARGET that
    is not itself adjacent to the actor (i.e. actually puts distance between
    them). Deterministic tie-break by lowest pk. Returns None if either side
    lacks a Position, the target has no valid neighbor to be pushed into, or
    the target resists via the ``sure_footed`` Capability (#1793) — same
    no-op semantics as every other early return here.
    """
    from world.areas.positioning.services import (  # noqa: PLC0415
        adjacent_open_positions,
        position_of,
    )

    target = _resolve_target(effect, context)
    if target.has_capability("sure_footed"):
        return None
    actor_pos = position_of(context.character)
    target_pos = position_of(target)
    if actor_pos is None or target_pos is None:
        return None

    target_edges = adjacent_open_positions(target_pos)
    neighbors = [
        e.position_b if e.position_a_id == target_pos.pk else e.position_a for e in target_edges
    ]
    if not neighbors:
        return None

    actor_neighbor_ids = {
        e.position_b_id if e.position_a_id == actor_pos.pk else e.position_a_id
        for e in adjacent_open_positions(actor_pos)
    }
    away = [p for p in neighbors if p.pk not in actor_neighbor_ids and p.pk != actor_pos.pk]
    candidates = away or [p for p in neighbors if p.pk != actor_pos.pk]
    if not candidates:
        return None
    return min(candidates, key=lambda p: p.pk)


def _create_position(
    effect: "ConsequenceEffect",
    context: "ResolutionContext",
) -> AppliedEffect:
    """Create a new Position in the actor's room and optionally connect/place occupant."""
    from world.areas.positioning.constants import PositionKind  # noqa: PLC0415
    from world.areas.positioning.services import (  # noqa: PLC0415
        connect_positions,
        create_position,
        force_move_to_position,
        maybe_emit_fall,
        position_of,
    )

    room = context.location
    kind = effect.position_kind or PositionKind.FEATURE
    new_pos = create_position(
        room,
        effect.position_name,
        kind=kind,
        description=effect.position_description,
    )
    actor_pos = position_of(context.character)
    if effect.position_connect_from_actor and actor_pos is not None:
        connect_positions(actor_pos, new_pos)
    if effect.position_place_occupant:
        occupant = _resolve_target(effect, context)
        force_move_to_position(occupant, new_pos)
        maybe_emit_fall(occupant, new_pos, source_character=context.cause_of_harm_to(occupant))
    return AppliedEffect(
        effect_type=EffectType.CREATE_POSITION,
        description=f"Created position {new_pos.name} in {room.db_key}",
        applied=True,
        created_instance=new_pos,
    )


def _sever_edge(
    effect: "ConsequenceEffect",
    context: "ResolutionContext",
) -> AppliedEffect:
    """Remove the edge between two named positions in the actor's room."""
    from world.areas.positioning.services import disconnect_positions, edge_between  # noqa: PLC0415

    a = _resolve_position(effect, context, role=_ROLE_NAMED)
    b = _resolve_position(effect, context, role=_ROLE_NAMED_B)
    if a is None or b is None or edge_between(a, b) is None:
        return AppliedEffect(
            effect_type=EffectType.SEVER_EDGE,
            description="No edge to sever",
            applied=False,
            skip_reason="Endpoints/edge not found",
        )
    disconnect_positions(a, b)
    return AppliedEffect(
        effect_type=EffectType.SEVER_EDGE,
        description=f"Severed edge {a.name}<->{b.name}",
        applied=True,
    )


def _connect_edge(
    effect: "ConsequenceEffect",
    context: "ResolutionContext",
) -> AppliedEffect:
    """Create an edge between two named positions in the actor's room (idempotent)."""
    from world.areas.positioning.services import connect_positions, edge_between  # noqa: PLC0415

    a = _resolve_position(effect, context, role=_ROLE_NAMED)
    b = _resolve_position(effect, context, role=_ROLE_NAMED_B)
    if a is None or b is None:
        return AppliedEffect(
            effect_type=EffectType.CONNECT_EDGE,
            description="Endpoints not found",
            applied=False,
            skip_reason="Named endpoints not found",
        )
    if edge_between(a, b) is None:
        connect_positions(a, b)
    return AppliedEffect(
        effect_type=EffectType.CONNECT_EDGE,
        description=f"Connected {a.name}<->{b.name}",
        applied=True,
    )


def _apply_grasping_if_covered(target: "ObjectDB", destination: "Position") -> None:  # noqa: OBJECTDB_PARAM
    """Afflict a CombatOpponent forced onto a GRASPING rampart's position (#2209).

    The shared landing seam: every forced-move (knockback, force-grip, ...)
    funnels through ``force_move_to_position`` via ``_move_to_position``, so
    hooking here catches every way a CombatOpponent can be shoved onto a
    rampart-covered position. No-op for PC targets, non-GRASPING profiles, an
    absent rampart, or an absent signature_condition.
    """
    from world.areas.positioning.constants import RampartSignature  # noqa: PLC0415
    from world.areas.positioning.services import rampart_at  # noqa: PLC0415
    from world.combat.models import CombatOpponent  # noqa: PLC0415

    rampart = rampart_at(destination)
    if rampart is None or rampart.element_profile.signature_behavior != RampartSignature.GRASPING:
        return
    condition = rampart.element_profile.signature_condition
    if condition is None:
        return
    if not CombatOpponent.objects.filter(objectdb=target).exists():
        return
    apply_condition(target, condition)


def _move_to_position(
    effect: "ConsequenceEffect",
    context: "ResolutionContext",
) -> AppliedEffect:
    """Move the resolved target to the destination position."""
    from world.areas.positioning.services import (  # noqa: PLC0415
        force_move_to_position,
        maybe_emit_fall,
    )

    target = _resolve_target(effect, context)
    destination = _resolve_position(effect, context, role=_ROLE_DESTINATION)
    if destination is None:
        return AppliedEffect(
            effect_type=EffectType.MOVE_TO_POSITION,
            description="No destination resolved",
            applied=False,
            skip_reason="Destination position could not be resolved",
        )
    force_move_to_position(target, destination)
    maybe_emit_fall(target, destination, source_character=context.cause_of_harm_to(target))
    _apply_grasping_if_covered(target, destination)
    return AppliedEffect(
        effect_type=EffectType.MOVE_TO_POSITION,
        description=f"Moved {_shown(target)} to {destination.name}",
        applied=True,
    )


def _setup_rescue_discovery(captivity: object, setup: object) -> None:
    """Stamp the rescue mission on the captivity and plant its discovery clue (#931).

    Skips when there is no rescue mission (nothing to discover), no authored clue text
    (the GM declined the discoverable clue — the rescue can still be granted by other
    means), or the capture site has no room profile to anchor the clue to.
    """
    if setup.rescue_template is None:
        return
    captivity.rescue_template = setup.rescue_template
    captivity.save(update_fields=["rescue_template"])
    if not setup.clue_name:
        return
    cell = captivity.cell
    return_location = cell.return_location if cell is not None else None
    if return_location is None:
        return

    from evennia_extensions.models import RoomProfile  # noqa: PLC0415
    from world.clues.services import plant_rescue_clue  # noqa: PLC0415

    try:
        room_profile = return_location.room_profile
    except RoomProfile.DoesNotExist:
        return
    plant_rescue_clue(
        captivity,
        room_profile,
        name=setup.clue_name,
        description=setup.clue_description,
        detect_difficulty_level=setup.clue_detect_difficulty_level,
    )


def _apply_escape_captivity(
    effect: "ConsequenceEffect",
    context: "ResolutionContext",
) -> AppliedEffect:
    """Free the resolved target from their own captivity (#931 Phase 4).

    The terminal effect of a captive's escape option: a success route attaches
    this, and the captive walks. Skips gracefully if the target has no sheet or
    isn't currently held (a stale or double-fired route), so it never crashes a
    resolution. The ally-side sibling is the rescue route's RESCUE handling.
    """
    from world.captivity.services import escape_captivity  # noqa: PLC0415

    target = _resolve_target(effect, context)
    try:
        sheet = target.sheet_data
    except (AttributeError, ObjectDoesNotExist):
        return AppliedEffect(
            effect_type=EffectType.ESCAPE_CAPTIVITY,
            description=_NO_SHEET_DESCRIPTION,
            applied=False,
            skip_reason=_NO_SHEET_SKIP_REASON,
        )

    if not escape_captivity(sheet):
        return AppliedEffect(
            effect_type=EffectType.ESCAPE_CAPTIVITY,
            description=f"{_shown(target)} is not currently held",
            applied=False,
            skip_reason="Target not held",
        )

    return AppliedEffect(
        effect_type=EffectType.ESCAPE_CAPTIVITY,
        description=f"{_shown(target)} escaped captivity",
        applied=True,
    )


def _grant_flight(
    effect: "ConsequenceEffect",
    context: "ResolutionContext",
) -> AppliedEffect:
    """Move the resolved target to the aerial layer above their current position."""
    from world.areas.positioning.services import enter_aerial  # noqa: PLC0415

    target = _resolve_target(effect, context)
    enter_aerial(target)
    return AppliedEffect(
        effect_type=EffectType.GRANT_FLIGHT,
        description=f"{_shown(target)} took to the air",
        applied=True,
    )


def _remove_flight(
    effect: "ConsequenceEffect",
    context: "ResolutionContext",
) -> AppliedEffect:
    """Knock the resolved target out of the air: it falls (#4608, slice 3 of #4576).

    Grounding is not a landing (``leave_aerial`` stays the voluntary, soft one): the
    target falls through the plummet rules from where it is (``ground_flier``). A
    character gets a catch window when someone is there to catch and lands at the
    end-of-round tick, its fall naming whoever knocked it down (#5664). A combat opponent
    has no catch window: it lands now and the impact comes off its health, with the fall
    damage type. A target
    that is not in the air is skipped.
    """
    from world.areas.positioning.constants import (  # noqa: PLC0415
        FALL_DAMAGE_TYPE_NAME,
        PositionKind,
    )
    from world.areas.positioning.plummet import ground_flier  # noqa: PLC0415
    from world.areas.positioning.services import position_of  # noqa: PLC0415
    from world.combat.constants import OpponentStatus  # noqa: PLC0415
    from world.combat.models import CombatOpponent  # noqa: PLC0415

    target = _resolve_target(effect, context)
    position = position_of(target)
    if position is None or position.kind != PositionKind.AERIAL:
        return AppliedEffect(
            effect_type=EffectType.REMOVE_FLIGHT,
            description=f"{_shown(target)} is not in the air",
            applied=False,
            skip_reason="Target is not in the air",
        )
    opponent = (
        CombatOpponent.objects.filter(objectdb=target, status=OpponentStatus.ACTIVE)
        .order_by("-pk")
        .first()
    )
    allow_catch = opponent is None and target.character_sheet is not None
    damage = ground_flier(
        target, allow_catch=allow_catch, source_character=context.cause_of_harm_to(target)
    )
    if opponent is not None and damage:
        from world.combat.services import apply_damage_to_opponent  # noqa: PLC0415
        from world.conditions.models import DamageType  # noqa: PLC0415

        apply_damage_to_opponent(
            opponent,
            damage,
            damage_type=DamageType.objects.filter(name=FALL_DAMAGE_TYPE_NAME).first(),
            probes=False,
            skip_condition_interactions=True,
            flat=True,
        )
    return AppliedEffect(
        effect_type=EffectType.REMOVE_FLIGHT,
        description=f"{_shown(target)} falls out of the air",
        applied=True,
    )


def _apply_rescue_captive(
    _effect: "ConsequenceEffect",
    context: "ResolutionContext",
) -> AppliedEffect:
    """Free the run's ``rescue_target`` from captivity (#931 Phase 4 rescue).

    The terminal effect of a rescue run's success route: it reaches the captive
    through the resolving ``MissionInstance.rescue_target`` (carried on the
    context), not the acting character — the rescuer frees someone else. Skips
    gracefully off the mission path, on a non-rescue run, or when the target is
    no longer held (already freed / escaped), so it never crashes a resolution.
    The captive-side sibling is :data:`EffectType.ESCAPE_CAPTIVITY`.
    """
    from world.captivity.services import rescue_captive  # noqa: PLC0415

    instance = context.mission_instance
    captive = instance.rescue_target if instance is not None else None
    if captive is None:
        return AppliedEffect(
            effect_type=EffectType.RESCUE_CAPTIVE,
            description="No rescue target on this resolution",
            applied=False,
            skip_reason="No rescue_target in context",
        )

    if not rescue_captive(captive):
        return AppliedEffect(
            effect_type=EffectType.RESCUE_CAPTIVE,
            description="Rescue target is not currently held",
            applied=False,
            skip_reason="Rescue target not held",
        )

    return AppliedEffect(
        effect_type=EffectType.RESCUE_CAPTIVE,
        description=f"Freed captive {captive.pk}",
        applied=True,
    )


def _apply_asset_status(
    effect: "ConsequenceEffect",
    context: "ResolutionContext",
) -> AppliedEffect:
    """Transition the target character's ACTIVE assets to a new status (#1905).

    Asset status transitions are never GM fiat — they flow through consequence
    pools. This handler resolves the target character (per EffectTarget),
    bridges ObjectDB → Persona via ``persona_for_character``, queries the
    character's ACTIVE NPCAssets, and transitions each via
    ``transition_asset_status()``.
    """
    from world.assets.constants import AssetStatus, AssetTransitionReason  # noqa: PLC0415
    from world.assets.services import transition_asset_status  # noqa: PLC0415
    from world.scenes.services import (  # noqa: PLC0415
        MissingPrimaryPersonaError,
        persona_for_character,
    )

    target = _resolve_target(effect, context)
    target_status = effect.asset_status_target
    if not target_status:
        return AppliedEffect(
            effect_type=EffectType.ASSET_STATUS,
            description="",
            applied=False,
            skip_reason="ASSET_STATUS effect has no asset_status_target set",
        )

    # #2820 tasking: a dispatched agent in context narrows the effect to that
    # single asset — a botched job burns the agent on it, not the handler's
    # whole roster.
    if context.npc_asset is not None:
        if context.npc_asset.status != AssetStatus.ACTIVE:
            return AppliedEffect(
                effect_type=EffectType.ASSET_STATUS,
                description="",
                applied=False,
                skip_reason="Context asset is not active",
            )
        transition_asset_status(
            context.npc_asset,
            target_status,
            reason=AssetTransitionReason.CONSEQUENCE,
        )
        return AppliedEffect(
            effect_type=EffectType.ASSET_STATUS,
            description=(
                f"Transitioned asset to {target_status}: {context.npc_asset.asset_persona}"
            ),
            applied=True,
        )

    try:
        promoter_persona = persona_for_character(target)
    except MissingPrimaryPersonaError:
        return AppliedEffect(
            effect_type=EffectType.ASSET_STATUS,
            description="",
            applied=False,
            skip_reason=_NO_SHEET_SKIP_REASON,
        )

    from world.assets.models import NPCAsset  # noqa: PLC0415

    active_assets = NPCAsset.objects.filter(
        promoter_persona=promoter_persona,
        status="active",
    )
    if not active_assets:
        return AppliedEffect(
            effect_type=EffectType.ASSET_STATUS,
            description="",
            applied=False,
            skip_reason="Target character owns no active assets",
        )

    transitioned: list[str] = []
    for asset in active_assets:
        transition_asset_status(
            asset,
            target_status,
            reason=AssetTransitionReason.CONSEQUENCE,
        )
        transitioned.append(str(asset.asset_persona))

    label = ", ".join(transitioned)
    return AppliedEffect(
        effect_type=EffectType.ASSET_STATUS,
        description=f"Transitioned assets to {target_status}: {label}",
        applied=True,
    )


def _restore_fatigue(
    effect: "ConsequenceEffect",
    context: "ResolutionContext",
) -> AppliedEffect:
    """Recover fatigue on the resolved target (#2852 — food and drink)."""
    from world.fatigue.services import recover_fatigue  # noqa: PLC0415

    target = _resolve_target(effect, context)
    try:
        sheet = target.character_sheet if target is not None else None
    except (AttributeError, ObjectDoesNotExist):
        sheet = None
    if sheet is None:
        return AppliedEffect(
            effect_type=EffectType.RESTORE_FATIGUE,
            description="No character to restore",
            applied=False,
            skip_reason="Target has no CharacterSheet",
        )
    recovered = recover_fatigue(sheet, effect.fatigue_category, effect.fatigue_amount or 0)
    return AppliedEffect(
        effect_type=EffectType.RESTORE_FATIGUE,
        description=f"Recovered {recovered} {effect.fatigue_category} fatigue",
        applied=recovered > 0,
        skip_reason=None if recovered > 0 else "Nothing to recover",
    )


def _restore_anima(
    effect: "ConsequenceEffect",
    context: "ResolutionContext",
) -> AppliedEffect:
    """Restore anima, clamped to maximum (#2852 — the magical-consumable exception).

    Consumption is not regeneration: appetite holders' no-natural-regen rule
    (#2853) is untouched — Cardian ambrosia feeds them like anyone else.
    """
    target = _resolve_target(effect, context)
    try:
        sheet = target.character_sheet if target is not None else None
    except (AttributeError, ObjectDoesNotExist):
        sheet = None
    anima = sheet.anima_or_none if sheet is not None else None
    if anima is None:
        return AppliedEffect(
            effect_type=EffectType.RESTORE_ANIMA,
            description="No anima pool to restore",
            applied=False,
            skip_reason="Target has no CharacterAnima",
        )
    restored = min(effect.anima_amount or 0, anima.maximum - anima.current)
    if restored <= 0:
        return AppliedEffect(
            effect_type=EffectType.RESTORE_ANIMA,
            description="Anima already full",
            applied=False,
            skip_reason="Nothing to restore",
        )
    anima.current += restored
    anima.save(update_fields=["current"])
    return AppliedEffect(
        effect_type=EffectType.RESTORE_ANIMA,
        description=f"Restored {restored} anima",
        applied=True,
    )


def _intoxicate(
    effect: "ConsequenceEffect",
    context: "ResolutionContext",
) -> AppliedEffect:
    """One drink's worth of intoxication (#2852) — the whole drunk loop's seam.

    Advances the Intoxicated condition by the drink's potency. Past the
    Blackout threshold, each further drink rolls the existing stamina check
    (``fatigue_endurance_physical``); failure = the built Unconscious
    machinery (wake rolls, deadlines) + Hungover queued for the morning.
    """
    from world.conditions.intoxication_service import imbibe  # noqa: PLC0415

    target = _resolve_target(effect, context)
    if target is None:
        return AppliedEffect(
            effect_type=EffectType.INTOXICATE,
            description="No one to intoxicate",
            applied=False,
            skip_reason="Target not found",
        )
    result = imbibe(
        target,
        potency=effect.intoxication_potency or 0,
        condition_template=effect.condition_template,
        source_character=context.cause_of_harm_to(target),
        # As _apply_condition: the cast goes with a cause taken from the roller.
        source_technique=context.technique if context.source_character is None else None,
        modifier_level=_strength_level(context, target),
    )
    return AppliedEffect(
        effect_type=EffectType.INTOXICATE,
        description=result.description,
        applied=result.applied,
        skip_reason=None if result.applied else result.description,
    )


def _send_system_notice(sheet: "CharacterSheet", body: str) -> None:
    from world.narrative.constants import NarrativeCategory  # noqa: PLC0415
    from world.narrative.services import send_narrative_message  # noqa: PLC0415

    send_narrative_message(
        recipients=[sheet],
        body=body,
        category=NarrativeCategory.SYSTEM,
        sender_account=None,
    )


def _training_refusal_text(error: Exception, technique: "Technique", *, earned_names: bool) -> str:
    """What a refused trial grant tells the player (#4501).

    Only a Success or better has earned the technique's name, its gift and the missing
    requirements: below that the trial has not made the entry known, and naming any of them
    would hand out hidden information for free (it comes only from a successful check).
    """
    from world.magic.exceptions import GiftNotOwned  # noqa: PLC0415

    if not earned_names:
        return "Your training did not begin: you do not yet meet what it needs."
    if isinstance(error, GiftNotOwned):
        return f"Technique not granted: you do not hold {technique.gift.name}."
    return f"Technique not granted: {error.user_message}"


def _technique_training(
    effect: "ConsequenceEffect",
    context: "ResolutionContext",
) -> AppliedEffect:
    """Put a trial's training on the technique's meter, or grant it outright (#4501).

    Every route goes through ``learn_technique``, so the gift, the prerequisites and the
    technique cap are checked; only the TRIAL origin differs from a trained technique, and it
    skips nothing. On a refusal nothing is minted and no points are credited, the message
    says why, and the rest of the consequence (the codex entry, the cost, a cosmetic reward)
    still applies.
    """
    from world.achievements.constants import AccessChangeSource  # noqa: PLC0415
    from world.magic.constants import AcquisitionOrigin  # noqa: PLC0415
    from world.magic.exceptions import MagicError  # noqa: PLC0415
    from world.magic.models import CharacterTechnique, TechniqueProgress  # noqa: PLC0415
    from world.magic.services.technique_acquisition import learn_technique  # noqa: PLC0415
    from world.magic.services.technique_progress import (  # noqa: PLC0415
        credit_technique_progress,
    )

    try:
        sheet: CharacterSheet = context.character.sheet_data
    except (AttributeError, ObjectDoesNotExist):
        return AppliedEffect(
            effect_type=EffectType.TECHNIQUE_TRAINING,
            description=_NO_SHEET_DESCRIPTION,
            applied=False,
            skip_reason=_NO_SHEET_SKIP_REASON,
        )
    technique = effect.technique
    if CharacterTechnique.objects.filter(character=sheet, technique=technique).exists():
        return AppliedEffect(
            effect_type=EffectType.TECHNIQUE_TRAINING,
            description=f"Already knows {technique.name}",
            applied=False,
            skip_reason="Already knows the technique",
        )

    earned_names = effect.consequence.outcome_tier.success_level >= SUCCESS_TIER_MIN_LEVEL
    meter = TechniqueProgress.objects.filter(character_sheet=sheet, technique=technique).first()
    try:
        if effect.grants_technique_outright:
            learn_technique(
                sheet,
                technique,
                source=AccessChangeSource.TRIAL,
                ap_cost=0,
                origin=AcquisitionOrigin.TRIAL,
            )
            if meter is not None:
                meter.delete()
            return AppliedEffect(
                effect_type=EffectType.TECHNIQUE_TRAINING,
                description=f"Granted {technique.name} outright",
                applied=True,
            )
        if meter is None:
            meter = learn_technique(
                sheet,
                technique,
                source=AccessChangeSource.TRIAL,
                ap_cost=effect.training_meter_size,
            )
        minted = credit_technique_progress(meter, effect.training_points)
    except MagicError as error:
        text = _training_refusal_text(error, technique, earned_names=earned_names)
        _send_system_notice(sheet, text)
        return AppliedEffect(
            effect_type=EffectType.TECHNIQUE_TRAINING,
            description=text,
            applied=False,
            skip_reason=text,
        )
    if minted is not None:
        description = f"Training filled the meter: {technique.name} learned"
    else:
        meter.refresh_from_db()
        description = (
            f"Training toward {technique.name}: {meter.points_accumulated} of "
            f"{meter.total_required}"
        )
        _send_system_notice(sheet, description + ".")
    return AppliedEffect(
        effect_type=EffectType.TECHNIQUE_TRAINING,
        description=description,
        applied=True,
    )


def _reveal_primum(
    effect: "ConsequenceEffect",
    context: "ResolutionContext",
) -> AppliedEffect:
    """Let the acting character perceive the Primum and the charge where she stands (#5125, #3771).

    A plain success names the strongest substance and the strongest resonance, a good success
    names them all (the scope the consequence carries). The sightings last until she leaves the
    room or goes offline. Her room state is pushed afterwards so the web client shows what she
    now senses. What she senses, or that she senses nothing, is told to her alone once the
    resolution commits: the action pipeline keeps no applied effect's description (#3771).
    """
    from world.magic.services.primum_perception import reveal  # noqa: PLC0415

    character = context.character
    try:
        sheet: CharacterSheet = character.sheet_data
    except (AttributeError, ObjectDoesNotExist):
        return AppliedEffect(
            effect_type=EffectType.REVEAL_PRIMUM,
            description=_NO_SHEET_DESCRIPTION,
            applied=False,
            skip_reason=_NO_SHEET_SKIP_REASON,
        )
    room = context.location
    if room is None:
        return AppliedEffect(
            effect_type=EffectType.REVEAL_PRIMUM,
            description="No place to sense",
            applied=False,
            skip_reason="Character has no location",
        )
    named = reveal(sheet, room, effect.primum_reveal)
    if not named:
        nothing = "You sense nothing here: there is no Primum and no resonance."
        transaction.on_commit(partial(character.msg, nothing))
        return AppliedEffect(
            effect_type=EffectType.REVEAL_PRIMUM,
            description=nothing,
            applied=False,
            skip_reason="You sense neither Primum nor resonance here.",
        )
    character.send_room_state()
    sensed = [f"{substance.name} Primum" for substance in named.substances]
    sensed += [
        with_indefinite_article(f"{resonance.name} resonance") for resonance in named.resonances
    ]
    description = f"You sense {iter_to_str(sensed)}."
    transaction.on_commit(partial(character.msg, description))
    return AppliedEffect(
        effect_type=EffectType.REVEAL_PRIMUM,
        description=description,
        applied=True,
    )


def _apply_surplus_infection(
    effect: "ConsequenceEffect",
    context: "ResolutionContext",
) -> AppliedEffect:
    """Spread a cast's surplus of the Abyss into the caster's threads, aura or corruption.

    The row moves ``max(1, floor(surplus x surplus_percent / 100))`` points into
    ``infection_target`` (#5347). The surplus is the caster's own, so it always lands on
    ``context.character``. Nothing moves, and nothing raises, when the cast has no surplus, the
    caster has no sheet, or no Fall rate is authored for the pair.
    """
    from world.magic.services.surplus import infection_points, spread_surplus  # noqa: PLC0415

    if context.surplus <= 0:
        return AppliedEffect(
            effect_type=EffectType.INFECT_FROM_SURPLUS,
            description="No surplus to spread",
            applied=False,
            skip_reason="No surplus",
        )
    try:
        sheet: CharacterSheet = context.character.sheet_data
    except (AttributeError, ObjectDoesNotExist):
        return AppliedEffect(
            effect_type=EffectType.INFECT_FROM_SURPLUS,
            description=_NO_SHEET_DESCRIPTION,
            applied=False,
            skip_reason=_NO_SHEET_SKIP_REASON,
        )
    points = infection_points(context.surplus, effect.surplus_percent)
    lines = spread_surplus(
        sheet,
        target=effect.infection_target,
        points=points,
        threads=context.pulled_threads,
        burned_resonance=context.burned_resonance,
    )
    return AppliedEffect(
        effect_type=EffectType.INFECT_FROM_SURPLUS,
        description="\n".join(lines) if lines else "Nothing spread",
        applied=bool(lines),
        skip_reason="" if lines else "Nothing spread",
    )


# ---------------------------------------------------------------------------
# Handler registry
# ---------------------------------------------------------------------------

_HANDLER_REGISTRY: dict[str, type[None] | object] = {
    EffectType.APPLY_CONDITION: _apply_condition,
    EffectType.REMOVE_CONDITION: _remove_condition,
    EffectType.SET_RELATIONSHIP_CONDITION: _set_relationship_condition,
    EffectType.SHIFT_AFFECTION: _shift_affection,
    EffectType.SHIFT_NPC_REGARD: _shift_npc_regard,
    EffectType.ADD_PROPERTY: _add_property,
    EffectType.REMOVE_PROPERTY: _remove_property,
    EffectType.GRANT_DISTINCTION: _grant_distinction,
    EffectType.DEAL_DAMAGE: _deal_damage,
    EffectType.LAUNCH_ATTACK: _launch_attack,
    EffectType.LAUNCH_FLOW: _launch_flow,
    EffectType.GRANT_CODEX: _grant_codex,
    EffectType.GRANT_SECRET: _grant_secret,
    EffectType.MAGICAL_SCARS: _apply_magical_scars,
    EffectType.LEGEND_AWARD: _legend_award,
    EffectType.CAPTURE: _apply_capture,
    EffectType.ESCAPE_CAPTIVITY: _apply_escape_captivity,
    EffectType.RESCUE_CAPTIVE: _apply_rescue_captive,
    EffectType.CREATE_POSITION: _create_position,
    EffectType.MOVE_TO_POSITION: _move_to_position,
    EffectType.SEVER_EDGE: _sever_edge,
    EffectType.CONNECT_EDGE: _connect_edge,
    EffectType.GRANT_FLIGHT: _grant_flight,
    EffectType.REMOVE_FLIGHT: _remove_flight,
    EffectType.ASSET_STATUS: _apply_asset_status,
    EffectType.RESTORE_FATIGUE: _restore_fatigue,
    EffectType.RESTORE_ANIMA: _restore_anima,
    EffectType.INTOXICATE: _intoxicate,
    EffectType.WEAR_ITEM: _wear_item,
    EffectType.TECHNIQUE_TRAINING: _technique_training,
    EffectType.REVEAL_PRIMUM: _reveal_primum,
    EffectType.INFECT_FROM_SURPLUS: _apply_surplus_infection,
}
