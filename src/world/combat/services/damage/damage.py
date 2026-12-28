"""What a hit on a participant comes to, up to the moment it lands."""

from __future__ import annotations

import contextlib
from dataclasses import dataclass
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from flows.constants import EventName
from flows.events.payloads import (
    DamagePreApplyPayload,
)
from world.combat import services as _svc
from world.combat.constants import ParticipantStatus, StrikeDelivery
from world.combat.damage_source import classify_source
from world.combat.models import CombatParticipant
from world.combat.services.damage.blow import Blow, FightHarm
from world.combat.services.damage.companion_defend import _fire_on_hit_pool, _try_companion_defend
from world.combat.services.damage.condition_interaction import _apply_condition_damage_interactions
from world.combat.services.damage.execute import _apply_execute_multiplier
from world.combat.services.damage.interception import apply_rampart_interception
from world.combat.services.damage.reactive_save import try_reactive_save
from world.combat.services.declarations.cover import apply_position_cover
from world.combat.services.equipment.armor_soak import wear_armor_that_stood
from world.scenes.constants import RoundStatus
from world.vitals.harm.services import deal_harm

if TYPE_CHECKING:
    from collections.abc import Callable

    from evennia.objects.models import ObjectDB

    from actions.models.consequence_pools import ConsequencePool
    from world.character_sheets.models import CharacterSheet
    from world.combat.models import CombatEncounter
    from world.conditions.models import DamageType
    from world.vitals.harm.types import HarmResult
    from world.vitals.models import CharacterVitals, Wound


@dataclass(frozen=True)
class CombatWoundOrigin:
    """The live fight a character is in, and its current round (#4810)."""

    encounter: CombatEncounter
    round_number: int


def combat_wound_origin(character_sheet: CharacterSheet) -> CombatWoundOrigin | None:
    """The unfinished fight she is an active participant of, or None out of combat.

    A wound that lands now lands in this fight and round; a mend made now is made
    in it. Her newest participation wins if somehow more than one is live.
    """
    participant = (
        CombatParticipant.objects.filter(
            character_sheet=character_sheet,
            status=ParticipantStatus.ACTIVE,
        )
        .exclude(encounter__status=RoundStatus.COMPLETED)
        .select_related("encounter")
        .order_by("-pk")
        .first()
    )
    if participant is None:
        return None
    encounter = participant.encounter
    return CombatWoundOrigin(encounter=encounter, round_number=encounter.round_number)


def stamp_combat_wound_origin(details: Wound, character_sheet: CharacterSheet) -> None:
    """Stamp a new wound with the fight and round it landed in (#4810).

    Called by ``world.vitals.harm.injuries._record_major_wound`` when it mints a
    ``Wound`` row. Out of combat nothing is stamped, so that wound's healable
    limit never shrinks. ``mend_wound`` reads these to shrink the limit per round. A wound
    that lands before round 1 is stamped round 1 (#5436).
    """
    origin = combat_wound_origin(character_sheet)
    if origin is None:
        return
    details.created_encounter = origin.encounter
    details.created_round = max(1, origin.round_number)
    details.save(update_fields=["created_encounter", "created_round"])


def _run_pre_apply_interceptors(
    participant: CombatParticipant,
    pre_payload: DamagePreApplyPayload,
    room: ObjectDB | None,
    vitals: CharacterVitals,
) -> bool:
    """Run the cancellable ``DAMAGE_PRE_APPLY`` event and reactive interceptors.

    Returns False when the event is cancelled or the amount is fully zeroed by a
    reactive interceptor (blink/reflect/force-field): the attack never reaches her.
    Returns True when the payload survives and interception
    (interpose/companion-defend) has been applied.
    """
    if room is not None:
        stack = _svc.emit_event(
            EventName.DAMAGE_PRE_APPLY,
            pre_payload,
            location=room,
        )
        if stack.was_cancelled():
            return False

    # A reactive interceptor (blink/reflect/force-field) that fully avoids the
    # hit zeroes pre_payload.amount via mutation rather than CANCEL_EVENT (#1584).
    # Short-circuit BEFORE _try_interpose so an ally is not charged interpose
    # fatigue for blocking a hit that no longer exists.
    if pre_payload.amount <= 0:
        return False

    _svc._try_interpose(participant, pre_payload)  # noqa: SLF001 (test patch seam)
    _try_companion_defend(participant, pre_payload)
    # Last answer: a covenant healer softens a blow that would still drop her (#4810).
    try_reactive_save(participant, pre_payload, vitals)
    return True


def _health_fraction(health: int, maximum: int) -> float:
    """Return nonnegative health as a fraction of a positive maximum."""
    return max(0.0, health / maximum) if maximum > 0 else 0.0


def blow_at(  # noqa: PLR0913
    participant: CombatParticipant,
    damage: int,
    *,
    force_death: bool = False,
    resistance_shift: int = 0,
    bypass_pre_apply: bool = False,
    damage_type: DamageType | None = None,
    source: object | None = None,
    source_sheet: CharacterSheet | None = None,
    on_hit_pool: ConsequencePool | None = None,
    delivery: str = StrikeDelivery.MELEE,
    is_area: bool = False,
    execute_missing_health_multiplier: Decimal = Decimal(0),
    flat: bool = False,
    mitigation_ratio: Decimal = Decimal(1),
    source_character: ObjectDB | None = None,  # noqa: OBJECTDB_PARAM - any attacker object
    reacting: Callable[[], contextlib.AbstractContextManager[None]] = contextlib.nullcontext,
) -> FightHarm:
    """What ``damage`` comes to against a PC once everything that meets it has: the harm to deal.

    Moves no health of its own. The caller lands the harm with ``deal_harm``. A ``Blow`` reached
    her, even if what soaks it left 0; an attack that was cancelled or stopped whole is a plain
    ``FightHarm`` of 0.

    ``source`` is what the flows and wards see striking her; ``source_character`` is who caused
    the harm (``Harm.cause``). ``reacting`` is entered around what answers the blow (``Blow``).

    ``flat=True`` marks an amount with no damage level of its own (a reflected or redirected
    blow, a fall): its level is read back from the damage ranges and the PC's toughness mitigates
    it here (``mitigate_flat_damage``), before any interception.

    Worn armor takes nothing off here any more (#5424): it is part of the defender's toughness,
    which an attack's mitigation reads before the damage reaches this function. It still wears
    under a hit that lands (``wear_armor_that_stood``). Thread damage
    reduction always applies, regardless of attack type. Damage-type resistance counts in her
    toughness (``toughness_level``), not here. ``resistance_shift`` takes points off that
    resistance for a ``flat`` hit's mitigation only.

    ``mitigation_ratio`` is how much larger the blow was before the toughness that already
    mitigated it took its share (``ImpactResult.unmitigated_ratio``, 1 for none). A reflect,
    an interpose or a companion's defence hands the blow to a second holder as it was before
    that mitigation, so each holder's toughness mitigates it once (#5424). A ``flat`` hit works
    the ratio out itself.

    When ``source_sheet`` is provided (e.g. PC vs PC damage), increments the
    source's ``damage_dealt`` counter. The target always gets a
    ``damage_received`` increment (regardless of source).

    ``delivery``/``is_area`` (#2209) — NPC callers pass the striking
    ``ThreatPoolEntry.delivery`` and ``targeting_mode != SINGLE``; other
    callers default to MELEE/False. Rampart interception (see
    ``apply_rampart_interception``) runs first, before any other reduction,
    UNLESS ``bypass_pre_apply=True`` (the reflect/retaliation loop guard).

    ``execute_missing_health_multiplier`` (#2643): symmetric sibling of
    :func:`apply_damage_to_opponent`'s same-named kwarg — default 0 (no-op, every
    existing caller unaffected). No live caller passes a nonzero value yet: combat
    technique damage in this codebase only ever resolves against ``CombatOpponent``
    targets (``CombatTechniqueResolver._apply_damage``), never a PC
    ``CombatParticipant`` — this parameter exists so the capability is symmetric and
    directly testable, ready for the day PC-vs-PC technique damage is wired. Uses the
    existing ``health_before_pct`` (captured once, before the condition-damage-
    interaction multiply, and reused for both the execute scaling AND the
    knockout/death classification below it — see :func:`_apply_execute_multiplier`).

    Emits DAMAGE_PRE_APPLY (cancellable, mutable amount). ``Blow`` emits the rest once the
    harm lands; ``force_death`` makes it fire the death gate whatever health is left.
    """
    from world.vitals.models import CharacterVitals  # noqa: PLC0415

    vitals = CharacterVitals.objects.get(
        character_sheet=participant.character_sheet,
    )

    character = participant.character_sheet.character
    room = character.location
    from world.conditions.services import resolved_damage_type  # noqa: PLC0415

    # Untyped damage is Physical (#4742): resolve once so every read below agrees.
    damage_type = resolved_damage_type(damage_type)
    if flat:
        from world.combat.services.damage.form_resistance import (  # noqa: PLC0415
            blow_form_shift,
        )
        from world.combat.services.damage_level import (  # noqa: PLC0415
            mitigate_flat_damage,
            unmitigated_ratio,
        )

        # A form she cast on herself is paid and rolled on every blow it softens (#5066
        # decision 18): its resistance counts in her toughness as far as this roll made it.
        unmitigated = damage
        damage = mitigate_flat_damage(
            damage,
            participant.character_sheet,
            damage_type=damage_type,
            encounter=participant.encounter,
            resistance_shift=resistance_shift + blow_form_shift(participant, damage_type),
        )
        mitigation_ratio = unmitigated_ratio(unmitigated, damage)

    if not bypass_pre_apply:
        damage = apply_rampart_interception(
            character,
            damage,
            damage_type,
            attacker_ref=source,
            delivery=delivery,
            is_area=is_area,
        )

    damage_source = classify_source(source)

    # --- DAMAGE_PRE_APPLY (cancellable, amount may be modified) ---
    # bypass_pre_apply=True skips emit + interpose; the bounced-reflect path
    # uses this to terminate re-emission (loop guard). pre_payload is still
    # built so effective_damage derives from it regardless.
    pre_payload = DamagePreApplyPayload(
        target=character,
        amount=damage,
        damage_type=damage_type,
        source=damage_source,
        mitigation_ratio=mitigation_ratio,
    )
    reached = True
    if not bypass_pre_apply:
        reached = _run_pre_apply_interceptors(participant, pre_payload, room, vitals)
    if not reached or pre_payload.amount <= 0:
        return FightHarm(amount=0, damage_type=damage_type, cause=source_character)

    # Use the (possibly interposed/modified) amount from the payload.
    # Coerce to int: the MODIFY_PAYLOAD multiply op (DEFEND halves amount by
    # multiplying by 0.5) and INTERPOSE's floor-division both can widen an
    # int amount to float in memory. Django coerces on save, but keeping the
    # in-memory value integral avoids a float flowing through the damage
    # reductions and threshold comparisons below (#1318).
    effective_damage = int(pre_payload.amount)

    # Thread-derived damage reduction (Spec A §5.8 lines 1658–1668).
    # Inlined here rather than a flow subscriber because the flow/event
    # system dispatches on FlowDefinition rows, not Python callables
    # (see Phase 13 Open Item 3). Reads handler caches; near-zero cost.
    from world.magic.services import apply_damage_reduction_from_threads  # noqa: PLC0415

    # Thread DR is an unconditional survivability baseline, never armor to pierce.
    effective_damage = apply_damage_reduction_from_threads(character, effective_damage)

    # Damage-type resistance (condition and gift-thread) is part of her toughness (#5424): it
    # counted in the mitigation her blow already met, so nothing more comes off here.

    # Deliberate ordering: the on-hit pool (knockback/trap) fires only for a hit that
    # survives thread DR (#4742); a hit soaked by armor or cover below still knocks back.
    # The pool may apply its own damage to vitals.health BEFORE this hit's own
    # health movement runs; both writes land on the same
    # idmapper-cached CharacterVitals, so the arithmetic composes in either order
    # (e.g. 100 - 10 hit - 30 trap = 60).
    if on_hit_pool is not None and effective_damage > 0:
        _fire_on_hit_pool(character, source, on_hit_pool)

    # Worn armor still wears under a hit (#508); what it stops is toughness now (#5424).
    wear_armor_that_stood(character, effective_damage, damage_type)

    # Attack-cover from PositionShelter (applies_to_attacks=True rows, #2011).
    effective_damage = apply_position_cover(character, effective_damage, damage_type)

    # health_before(_pct) captured HERE, before this hit's own reductions below — the
    # PRE-hit basis the execute multiplier (#2643) and ``Blow``'s knockout band share.
    # vitals.health is untouched by anything above this line, so this is safe to read early.
    health_before = vitals.health
    health_before_pct = _health_fraction(health_before, vitals.max_health)

    # Condition-damage interactions (#2018). Final percentage multiplier on
    # net damage, after resistance. May consume/transform conditions.
    interaction_result = None
    if effective_damage > 0:
        effective_damage, interaction_result = _apply_condition_damage_interactions(
            character, damage_type, effective_damage, source_sheet=source_sheet
        )

    # Execute (#2643): see apply_damage_to_opponent's twin block + docstring.
    effective_damage = _apply_execute_multiplier(
        effective_damage, execute_missing_health_multiplier, health_before_pct
    )

    # Achievement counters: see world.combat.achievement_counters. Wired in
    # a follow-up phase — keeping the source_sheet kwarg in place so the
    # call sites are pre-threaded.
    del source_sheet

    return Blow(
        amount=effective_damage,
        damage_type=damage_type,
        cause=source_character,
        participant=participant,
        room=room,
        source=damage_source,
        reported_type=pre_payload.damage_type,
        health_before=health_before,
        force_death=force_death,
        reacting=reacting,
        damage_interaction=interaction_result,
    )


def apply_damage_to_participant(
    participant: CombatParticipant,
    damage: int,
    **hit: Any,
) -> HarmResult:
    """Land ``damage`` on a PC in a fight: meet it with all that protects her, then deal it.

    ``hit`` holds the keywords of ``blow_at``.
    """
    return deal_harm(participant.character_sheet, blow_at(participant, damage, **hit))
