"""Applying damage to a participant."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import TYPE_CHECKING

from flows.constants import EventName
from flows.events.payloads import (
    CharacterIncapacitatedPayload,
    DamageAppliedPayload,
    DamagePreApplyPayload,
)
from world.combat import services as _svc
from world.combat.constants import ParticipantStatus, StrikeDelivery
from world.combat.damage_source import classify_source
from world.combat.models import CombatOpponent, CombatParticipant
from world.combat.services.damage.companion_defend import _fire_on_hit_pool, _try_companion_defend
from world.combat.services.damage.condition_interaction import _apply_condition_damage_interactions
from world.combat.services.damage.execute import _apply_execute_multiplier
from world.combat.services.damage.interception import apply_rampart_interception
from world.combat.services.damage.reactive_save import try_reactive_save
from world.combat.services.declarations.cover import apply_position_cover
from world.combat.services.encounter.death_gate import _emit_death_gate
from world.combat.services.equipment.armor_soak import wear_armor_that_stood
from world.combat.services.npc.sustained import _apply_sustained_erosion_rider
from world.combat.types import ParticipantDamageResult, WoundCrossing
from world.mechanics.meters import definition, preview
from world.scenes.constants import RoundStatus
from world.vitals.health import take_damage

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from actions.models.consequence_pools import ConsequencePool
    from flows.events.payloads import DamageSource
    from typeclasses.characters import Character
    from world.character_sheets.models import CharacterSheet
    from world.combat.models import CombatEncounter
    from world.conditions.models import DamageType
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


def _answer_with_strike_backs(applied_payload: DamageAppliedPayload) -> None:
    """Let each strike-back ward on the struck PC answer the blow, oldest first (#4584).

    Read here, where the hit has landed, from the wards' own retaliation fields
    (``retaliating_instances``), not through a seeded flow. ``strike_back`` decides
    whether the blow is answered (an NPC striker, damage dealt, the fee paid).
    A hit from anything but a ``CombatOpponent`` can never be answered (PCs roll,
    NPCs are targets), so it skips the wards query.
    """
    if applied_payload.amount_dealt <= 0:
        return
    if not isinstance(applied_payload.source.ref, CombatOpponent):
        return
    # Lazy imports: magic.services imports combat.services.
    from world.conditions.services import retaliating_instances  # noqa: PLC0415
    from world.magic.services.effect_handlers import strike_back  # noqa: PLC0415

    for instance in retaliating_instances(applied_payload.target):
        strike_back(payload=applied_payload, instance=instance)


def _emit_post_damage_events(  # noqa: PLR0913
    *,
    character: Character,
    room: ObjectDB | None,
    effective_damage: int,
    damage_type: DamageType | None,
    damage_source: DamageSource,
    health_before: int,
    health_after: int,
    max_health: int,
    knockout_eligible: bool,
    was_in_knockout_band: bool,
    death_eligible: bool,
    force_death: bool,
) -> WoundCrossing | None:
    """Emit DAMAGE_APPLIED, CHARACTER_INCAPACITATED, and CHARACTER_KILLED events post-save.

    Returns the hit's wound crossing when its wound triggers wait for the knockout check
    (a hit into the knockout band); the caller rolls them with ``settle_wound_triggers``.

    Called after vitals.save(); no-op when room is None (unlocated characters).
    Strike-back wards on the struck PC answer right after DAMAGE_APPLIED (#4584).
    """
    if room is None:
        return None
    applied_payload = DamageAppliedPayload(
        target=character,
        amount_dealt=effective_damage,
        damage_type=damage_type,
        source=damage_source,
        hp_after=health_after,
    )
    _svc.emit_event(EventName.DAMAGE_APPLIED, applied_payload, location=room)
    _answer_with_strike_backs(applied_payload)
    # Lazy import: world.conditions.control_loss imports checks and magic services.
    from world.conditions.control_loss import fire_wound_triggers  # noqa: PLC0415

    # A killing hit rolls nothing; nor does a character who cannot act (fire_wound_triggers
    # checks can_act). A hit into the knockout band waits for its knockout check, which the
    # caller rolls next: one who passes fights on and rolls, one knocked out rolls nothing.
    pending = None
    if health_after >= 0 and not (death_eligible or force_death):
        crossing = WoundCrossing(
            health_before=health_before, health_after=health_after, max_health=max_health
        )
        if knockout_eligible:
            pending = crossing
        else:
            fire_wound_triggers(
                character,
                health_before=health_before,
                health_after=health_after,
                max_health=max_health,
            )

    will_emit_death_gate = death_eligible or force_death
    if knockout_eligible and not was_in_knockout_band and not will_emit_death_gate:
        _svc.emit_event(
            EventName.CHARACTER_INCAPACITATED,
            CharacterIncapacitatedPayload(
                character=character,
                source_event=EventName.DAMAGE_PRE_APPLY,
            ),
            location=room,
        )
    if will_emit_death_gate:
        _emit_death_gate(character, room)
    return pending


def settle_wound_triggers(participant: CombatParticipant, result: ParticipantDamageResult) -> None:
    """Roll the wound triggers a knockout-band hit held back, once its knockout check landed.

    Every caller of ``apply_damage_to_participant`` that rolls the hit's consequences
    (``process_damage_consequences``) calls this right after; a caller that rolls none calls
    it straight away. ``fire_wound_triggers`` skips a character the knockout left unable to
    act. A hit that held nothing back does nothing here.
    """
    crossing = result.pending_wound_crossing
    if crossing is None:
        return
    from world.conditions.control_loss import fire_wound_triggers  # noqa: PLC0415
    from world.conditions.services import place_cast_scope  # noqa: PLC0415

    character = participant.character_sheet.character
    if character is None:
        return
    # A hit reflected back during her own cast lands inside that cast's scope; a wound
    # roll is no cast, so it takes no casting penalty from a place condition (#3771).
    with place_cast_scope(character.pk, None, frozenset()):
        fire_wound_triggers(
            character,
            health_before=crossing.health_before,
            health_after=crossing.health_after,
            max_health=crossing.max_health,
        )


def _run_pre_apply_interceptors(
    participant: CombatParticipant,
    pre_payload: DamagePreApplyPayload,
    room: ObjectDB | None,
    vitals: CharacterVitals,
) -> ParticipantDamageResult | None:
    """Run the cancellable ``DAMAGE_PRE_APPLY`` event and reactive interceptors.

    Returns a zero-damage ``ParticipantDamageResult`` when the event is
    cancelled or the amount is fully zeroed by a reactive interceptor
    (blink/reflect/force-field) — signalling an early exit. Returns ``None``
    when the payload survives and interception (interpose/companion-defend)
    has been applied.
    """
    if room is not None:
        stack = _svc.emit_event(
            EventName.DAMAGE_PRE_APPLY,
            pre_payload,
            location=room,
        )
        if stack.was_cancelled():
            return ParticipantDamageResult(
                damage_dealt=0,
                health_after=vitals.health,
                knockout_eligible=False,
                death_eligible=False,
                permanent_wound_eligible=False,
            )

    # A reactive interceptor (blink/reflect/force-field) that fully avoids the
    # hit zeroes pre_payload.amount via mutation rather than CANCEL_EVENT (#1584).
    # Short-circuit BEFORE _try_interpose so an ally is not charged interpose
    # fatigue for blocking a hit that no longer exists.
    if pre_payload.amount <= 0:
        return ParticipantDamageResult(
            damage_dealt=0,
            health_after=vitals.health,
            knockout_eligible=False,
            death_eligible=False,
            permanent_wound_eligible=False,
        )

    _svc._try_interpose(participant, pre_payload)  # noqa: SLF001 (test patch seam)
    _try_companion_defend(participant, pre_payload)
    # Last answer: a covenant healer softens a blow that would still drop her (#4810).
    try_reactive_save(participant, pre_payload, vitals)
    return None


def _health_fraction(health: int, maximum: int) -> float:
    """Return nonnegative health as a fraction of a positive maximum."""
    return max(0.0, health / maximum) if maximum > 0 else 0.0


def apply_damage_to_participant(  # noqa: PLR0913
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
) -> ParticipantDamageResult:
    """Apply damage to a PC via their CharacterVitals.

    ``source_character`` is who caused the harm, the same value the caller gives
    ``process_damage_consequences`` (``take_damage`` reads it).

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

    Does NOT roll for knockout/death/wounds — only reports eligibility.
    The caller is responsible for acting on the result.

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

    Emits reactive events:
    - DAMAGE_PRE_APPLY (cancellable, mutable amount)
    - DAMAGE_APPLIED (post-save, frozen)
    - CHARACTER_INCAPACITATED (only on the transition into the knockout band,
      and only when the death gate does not also fire — death supersedes)
    - CHARACTER_KILLED (if death_eligible or force_death)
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
    if not bypass_pre_apply:
        early = _run_pre_apply_interceptors(participant, pre_payload, room, vitals)
        if early is not None:
            return early
    if pre_payload.amount <= 0:
        return ParticipantDamageResult(
            damage_dealt=0,
            health_after=vitals.health,
            knockout_eligible=False,
            death_eligible=False,
            permanent_wound_eligible=False,
        )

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

    # health_before(_pct) captured HERE, before this hit's own reductions/subtraction
    # below — the PRE-hit basis both the execute multiplier (#2643) and the
    # knockout/death classification further down share. vitals.health is untouched
    # by anything above this line, so this is safe to read early.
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

    taken = take_damage(vitals, effective_damage, source_character=source_character)
    effective_damage = taken.dealt
    health_after = vitals.health

    spec = definition(vitals, "health")

    def selected(event: str, points: int) -> bool:
        return bool(
            preview(
                spec,
                event,
                points,
                facts={
                    "maximum": vitals.max_health,
                    "points": points,
                    "amount": effective_damage,
                },
            ).effects
        )

    # A hit anima blocked all of the lethal part of leads to no death check (#5664).
    death_eligible = selected("death", health_after) and taken.got_through > 0
    knockout_eligible = not death_eligible and selected("knockout", health_after)
    was_in_knockout_band = selected("knockout", health_before)
    permanent_wound_eligible = selected("wound", health_after)

    # Incapacitation / dying state is no longer written here. It is applied by
    # process_damage_consequences (Bleeding-Out / Unconscious conditions) which
    # the caller invokes after damage. force_death still drives the
    # CHARACTER_KILLED event below; the dying condition itself comes from the
    # consequence pipeline — no stray vitals.status write.

    # Achievement counters: see world.combat.achievement_counters. Wired in
    # a follow-up phase — keeping the source_sheet kwarg in place so the
    # call sites are pre-threaded.
    del source_sheet

    pending_wound_crossing = _emit_post_damage_events(
        character=character,
        room=room,
        effective_damage=effective_damage,
        damage_type=pre_payload.damage_type,
        damage_source=damage_source,
        health_before=health_before,
        health_after=health_after,
        max_health=vitals.max_health,
        knockout_eligible=knockout_eligible,
        was_in_knockout_band=was_in_knockout_band,
        death_eligible=death_eligible,
        force_death=force_death,
    )

    # A sustained action's absorption budget is eroded by the FINAL applied
    # damage — after rampart interception, pre-apply interceptors, thread
    # resistance, position cover, condition interactions, and the
    # execute multiplier have all run. Placing this any earlier would erode on
    # damage that never actually landed (#2705).
    _apply_sustained_erosion_rider(participant, effective_damage)

    return ParticipantDamageResult(
        damage_dealt=effective_damage,
        health_after=health_after,
        knockout_eligible=knockout_eligible,
        death_eligible=death_eligible,
        permanent_wound_eligible=permanent_wound_eligible,
        damage_interaction=interaction_result,
        pending_wound_crossing=pending_wound_crossing,
    )
