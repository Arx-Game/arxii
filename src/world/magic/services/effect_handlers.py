"""Flow CALL_SERVICE_FUNCTION handlers for the castable effect palette (#1584).

Each handler is keyword-only ``def h(*, payload) -> None`` and is referenced by
its dotted path from a seeded FlowDefinition's CALL_SERVICE_FUNCTION step.

Once-only (``UNTIL_USED``) conditions end when used (#4584): the reactive wards
(``absorb_pool``, ``reflect_damage``, ``blink_dodge``, ``strike_back``) spend theirs
after a successful fire, and the one-shot marker adapters (``*_on_condition``) spend
the marker once its flow has fired. Spending goes through ``spend_condition_use``,
which leaves a lasting condition alone.
"""

from dataclasses import dataclass
from decimal import Decimal
from typing import TYPE_CHECKING, Any, cast

from flows.consts import FlowActionChoices
from world.areas.positioning.models import Position
from world.areas.positioning.services import (
    create_conjured_obstacle,
    force_move_to_position,
    position_of,
)
from world.character_sheets.models import CharacterSheet
from world.conditions.constants import ReactiveMoment, SpendNarration
from world.conditions.models import ConditionInstance
from world.conditions.reactive_narration import narrate_reactive_moment, presented_names
from world.conditions.services import end_conditions, place_cast_scope, spend_condition_use
from world.magic.models.anima import CharacterAnima
from world.magic.services.soulfray import accumulate_soulfray

if TYPE_CHECKING:
    from collections.abc import Iterable

    from evennia.objects.models import ObjectDB

    from world.combat.models import CombatEncounter, CombatOpponent, CombatParticipant
    from world.companions.models import Companion
    from world.magic.models import Technique, TechniqueManifestOption
    from world.mechanics.models import ChallengeTemplate


def move_position(*, payload: Any) -> None:
    """Relocate payload.target to payload.destination_position_id (force move).

    Uses force_move_to_position which bypasses capability and gate checks but
    requires destination to be in the same room as the objectdb.
    """
    dest = Position.objects.get(pk=payload.destination_position_id)
    force_move_to_position(payload.target, dest)


def create_obstacle(*, payload: Any, power: int = 0) -> None:
    """Raise a conjured wall on the edge between two positions (#2019, #4606).

    Every spell wall gets a strength and a way past it: integrity is
    ``CONJURED_WALL_BASE_INTEGRITY`` plus the cast's power term (``power``, the
    marker's power-scaled severity), and the edge is gated by a fresh instance of
    the authored "Conjured Barrier" challenge (climb over or smash through,
    ADR-0109), held by the room. ``power`` is the cast's power term; the Barricade
    adapter passes the marker's severity. Delegates to ``create_conjured_obstacle``; with no
    caster on the payload the wall has no owner, so scene teardown leaves it.
    """
    from world.areas.positioning.constants import (  # noqa: PLC0415
        CONJURED_BARRIER_CHALLENGE_NAME,
        CONJURED_WALL_BASE_INTEGRITY,
    )
    from world.mechanics.challenge_resolution import instantiate_challenge  # noqa: PLC0415
    from world.mechanics.models import ChallengeTemplate  # noqa: PLC0415

    a = Position.objects.get(pk=payload.position_a_id)
    b = Position.objects.get(pk=payload.position_b_id)
    # Suppression justified: flow-payload optional param (fields vary per FlowDefinition).
    flight_ward_level = getattr(payload, "flight_ward_level", 0)  # noqa: GETATTR_LITERAL
    # Suppression justified: flow-payload optional param (fields vary per FlowDefinition).
    caster_sheet = getattr(payload, "caster_sheet", None)  # noqa: GETATTR_LITERAL
    # Suppression justified: flow-payload optional param (fields vary per FlowDefinition).
    duration_rounds = getattr(payload, "duration_rounds", None)  # noqa: GETATTR_LITERAL

    room = a.room
    template = ChallengeTemplate.objects.get(name=CONJURED_BARRIER_CHALLENGE_NAME)
    gate = instantiate_challenge(
        template,
        location=room,
        target_object=_barrier_prop(template),
    )
    create_conjured_obstacle(
        a,
        b,
        caster_sheet=caster_sheet,
        integrity=CONJURED_WALL_BASE_INTEGRITY + power,
        duration_rounds=duration_rounds,
        gating_challenge=gate,
        flight_ward_level=flight_ward_level,
    )


def _barrier_prop(template: "ChallengeTemplate") -> "ObjectDB":
    """The prop that embodies a conjured wall, tough at the template's severity level.

    A strike at it takes from a pool (``strike_thing``) and the blow that empties it opens
    the wall (#5350). Without the authored durability property the prop is a bare one: the
    wall can be climbed but not broken.
    """
    from world.areas.positioning.barrier_content import (  # noqa: PLC0415
        BARRIER_DURABILITY_PROPERTY_NAME,
    )
    from world.mechanics.models import ObjectProperty, Property  # noqa: PLC0415
    from world.mechanics.situation_services import create_challenge_target_object  # noqa: PLC0415

    prop = create_challenge_target_object("a conjured wall")
    durable = Property.objects.filter(
        name=BARRIER_DURABILITY_PROPERTY_NAME, durability__isnull=False
    ).first()
    if durable is not None:
        ObjectProperty.objects.create(object=prop, property=durable, value=template.severity_level)
    return prop


def _caster_sheet_from_instance(instance: ConditionInstance | None):
    """Resolve the caster's CharacterSheet from a ConditionInstance (#2019).

    Returns None when the instance has no source_character or the character
    has no sheet.
    """
    if instance is None or instance.source_character_id is None:
        return None
    try:
        return instance.source_character.sheet_data
    except (AttributeError, instance.source_character.__class__.DoesNotExist):
        return None


def _duration_from_instance(instance: ConditionInstance | None) -> int | None:
    """Get the duration (rounds) from a ConditionInstance (#2019)."""
    if instance is None:
        return None
    return instance.rounds_remaining


def _marker_instance(payload: Any) -> ConditionInstance | None:
    """The marker instance a CONDITION_APPLIED payload carries, or None when it has none."""
    try:
        return payload.instance
    except AttributeError:
        return None


def _spend_marker(payload: Any) -> None:
    """Spend the one-shot marker whose CONDITION_APPLIED flow just fired (#4584).

    Called by each ``*_on_condition`` adapter after its ``_*_effect`` helper returns, early
    returns included: the marker's flow fired and cannot fire again for that instance,
    whether or not it found a destination. Never called while an exception unwinds (no
    ``finally``): the apply is atomic, so an errored effect rolls back the marker anyway,
    and a teardown during unwind could raise and mask the original error. Tolerates a
    payload with no ``instance`` (or ``instance=None``); ``spend_condition_use`` leaves a
    non-``UNTIL_USED`` marker in place and ignores one already spent.
    """
    instance = _marker_instance(payload)
    if instance is not None:
        spend_condition_use(instance, narration=SpendNarration.NONE)


# ---------------------------------------------------------------------------
# Reactive helpers (DAMAGE_PRE_APPLY interceptors, #1584)
# ---------------------------------------------------------------------------


def _narrate_reactive_fizzle(
    instance: ConditionInstance,
    payer: "ObjectDB",  # noqa: OBJECTDB_PARAM - whichever character the ward bills, per below
) -> None:
    """Tell the payer, the bearer (when different) and, in combat, the room that a
    standing ward did not block a blow (#3574).

    The payer's private line says the anima ran short; the bearer's line never mentions
    the cost (it is the caster's economy). The room line only exists inside an
    encounter (``active_combat_engagement_for``): out of combat (Sudden Harm)
    the payer and bearer are the whole audience that matters, and there is no
    scene-persisting room seam outside combat to reuse.

    A ward cast in secret is told only to those who noticed the cast, and its bearer's
    private line names its caster only when she did (#5659).
    """
    from world.combat.services import (  # noqa: PLC0415
        _broadcast_commitment_line,
        active_combat_engagement_for,
    )
    from world.magic.services.cast_observation import (  # noqa: PLC0415
        audience_of_standing_effect,
        may_read_caster,
    )
    from world.scenes.interaction_services import narrate_privately  # noqa: PLC0415

    bearer = instance.target
    ward = instance.condition.name
    names = presented_names([payer, bearer])
    audience = audience_of_standing_effect(instance)
    if payer.pk == bearer.pk:
        narrate_privately(
            payer, f"Your {ward} does not block the blow. You do not have enough anima."
        )
    else:
        narrate_privately(
            payer,
            f"Your {ward} on {names[bearer.pk]} does not block the blow. "
            "You do not have enough anima.",
        )
        whose = f"{names[payer.pk]}'s" if may_read_caster(audience, bearer) else "The"
        narrate_privately(bearer, f"{whose} {ward} over you does not block the blow.")
    engagement = active_combat_engagement_for(bearer)
    if engagement is not None:
        _broadcast_commitment_line(
            engagement.source,
            f"The {ward} over {names[bearer.pk]} flickers and fails.",
            audience=audience,
        )


def _try_spend_reactive(instance: ConditionInstance) -> bool:
    """Spend the reactive anima cost, debiting the APPLIER (caster) when known.

    Payer rule (#2208): ``source_character`` pays when set — an ally ward
    strains its caster, never its bearer. Self-cast wards are unchanged
    (source == bearer). Unaffordable and unconsented -> False (a fizzle,
    narrated by ``_narrate_reactive_fizzle``, #3574). A consented instance
    (#3573, ``soulfray_consented``) always accrues Soulfray on fire and always
    spends through ``deduct_anima``; whether that spend can run into an
    overburn deficit (life-force draw) depends on ``lethal``, which comes
    from the payer's live combat engagement — ``lethal=True`` in a LETHAL
    encounter pays into deficit, but outside combat (or inside a non-lethal
    encounter) ``deduct_anima`` clamps the spend to available anima instead
    (#4098 fix round 2, controller ruling: Soulfray kills only in combat
    encounters) — the old default fell through to ``lethal=True`` for any
    reactive fire with no active combat engagement, which is exactly
    backwards. A payer engaged in something other than COMBAT (challenge/
    mission stakes), or an NPC opponent payer with no reachable
    ``CharacterEngagement`` at all, also falls through to ``lethal=False``
    here — a deliberate safe-side default, since neither case can be proven
    to be inside a lethal combat encounter.

    Returns True immediately when cost is 0 (free-to-fire condition).
    Does NOT use select_for_update — single-threaded game tick is the expected
    caller; add locking if a concurrent path is introduced.
    """
    cost = instance.condition.reactive_anima_cost
    if cost <= 0:
        return True
    payer = instance.source_character or instance.target
    anima = CharacterAnima.objects.filter(character_id=payer.pk).first()
    if anima is None:
        _narrate_reactive_fizzle(instance, payer)
        return False

    from world.combat.services import active_combat_engagement_for  # noqa: PLC0415
    from world.magic.models.soulfray import SoulfrayConfig  # noqa: PLC0415
    from world.magic.services.anima import deduct_anima  # noqa: PLC0415

    engagement = active_combat_engagement_for(payer)
    lethal = engagement.source.is_lethal if engagement is not None else False
    consented = _soulfray_consented(instance, payer, engagement)
    if anima.current < cost and not consented:
        _narrate_reactive_fizzle(instance, payer)
        return False
    deficit = deduct_anima(payer, cost, lethal=lethal)
    if consented:
        accumulate_soulfray(
            character=payer,
            anima=anima,
            deficit=deficit,
            soulfray_config=SoulfrayConfig.objects.cached_singleton(),
            check_result=None,
            lethal=lethal,
        )
    return True


def _soulfray_consented(
    instance: ConditionInstance,
    payer: "ObjectDB",  # noqa: OBJECTDB_PARAM - a ward's payer may be any bearer
    engagement: Any,
) -> bool:
    """Whether the payer agreed to be pushed into Soulfray by this ward (#5424).

    One read: a payer in a fight answers with her fight plan's "dodge even into Soulfray"
    (``CombatParticipant.dodge_into_soulfray``), so the ward in front of a blow and a dodge
    obey the same box. Outside a fight the instance's own consent (#3573) stands.
    """
    if engagement is not None:
        from world.combat.models import CombatParticipant  # noqa: PLC0415

        participant = CombatParticipant.objects.filter(
            encounter=engagement.source, character_sheet__character=payer
        ).first()
        if participant is not None:
            return participant.dodge_into_soulfray
    return instance.soulfray_consented


def barrier_pool_instance(target: "ObjectDB") -> ConditionInstance | None:  # noqa: OBJECTDB_PARAM
    """``target``'s oldest active barrier pool that still holds buffer (a condition holding
    ``absorb_remaining``), or None. The oldest is the one a blow wears first. A refilling pool
    drained to 0 stays on the target and does not hide a pool behind it."""
    return (
        ConditionInstance.objects.filter(
            target=target, absorb_remaining__gt=0, resolved_at__isnull=True
        )
        .select_related("condition")
        .order_by("pk")  # oldest first — pk is monotone; no applied_at on this model
        .first()
    )


def barrier_pool_max(instance: ConditionInstance) -> int | None:
    """The most a barrier pool holds: the barrier-pool lane at the barrier's level (#5424).

    The barrier's level is its caster's level (the bearer's when it has no caster) plus every
    BARRIER level term the caster carries (a vow's barrier bonus, #5424), read at that fractional
    level (``value_at_level``). None when the lane is not seeded, so a pool with no maximum is
    never refilled past what it holds. A pool whose init step authored a ``buffer`` above 0
    started at that number; it refills only up to this lane value.
    """
    from world.checks.constants import LevelTarget, ModifierLane  # noqa: PLC0415
    from world.checks.exceptions import ModifierConfigError  # noqa: PLC0415
    from world.checks.levels import value_at_level  # noqa: PLC0415
    from world.checks.types import round_half_up  # noqa: PLC0415
    from world.combat.models import CombatOpponent  # noqa: PLC0415
    from world.mechanics.level_terms import (  # noqa: PLC0415
        LevelTermContext,
        collect_level_terms,
        holder_level_of,
    )

    owner = instance.source_character or instance.target
    sheet = CharacterSheet.objects.filter(pk=owner.pk).first()
    if sheet is not None:
        level = Decimal(holder_level_of(sheet))
        level += sum(
            (
                term.levels
                for term in collect_level_terms(
                    sheet, target=LevelTarget.BARRIER, context=LevelTermContext()
                )
            ),
            Decimal(0),
        )
    else:
        opponent = CombatOpponent.objects.filter(objectdb=owner).first()
        level = Decimal(opponent.level if opponent is not None else 1)
    try:
        return round_half_up(value_at_level(level, ModifierLane.BARRIER_POOL))
    except ModifierConfigError:
        return None


def refill_barrier_pool(instance: ConditionInstance) -> None:
    """Refill one barrier pool by its template's ``barrier_refill_percent`` of its maximum,
    never past the maximum (#5424). A template that refills nothing leaves the pool alone."""
    percent = instance.condition.barrier_refill_percent
    maximum = barrier_pool_max(instance) if percent > 0 else None
    if maximum is None or instance.absorb_remaining is None:
        return
    refilled = min(maximum, instance.absorb_remaining + maximum * percent // 100)
    if refilled != instance.absorb_remaining:
        instance.absorb_remaining = refilled
        instance.save(update_fields=["absorb_remaining"])


def refill_barrier_pools(targets: "Iterable[ObjectDB]") -> None:  # noqa: OBJECTDB_PARAM
    """Refill every barrier pool the ``targets`` hold, once at the start of a round (#5424)."""
    for instance in ConditionInstance.objects.filter(
        target__in=list(targets),
        absorb_remaining__isnull=False,
        resolved_at__isnull=True,
        condition__barrier_refill_percent__gt=0,
    ).select_related("condition"):
        refill_barrier_pool(instance)


def _wear_pool(instance: ConditionInstance, soaked: int) -> None:
    """Take ``soaked`` out of a pool that absorbed it, and end what the absorb used up.

    A once-only (``UNTIL_USED``) barrier soaks one blow and ends through ``spend_condition_use``
    (#4584), whatever buffer is left, so CONDITION_REMOVED, the stories hook and the trigger
    refresh run as for every other spend. A lasting barrier that refills (#5424) stays at 0 to
    refill; one that does not is deleted when absorb_remaining reaches 0 (buffer spent).
    """
    instance.absorb_remaining -= soaked
    if spend_condition_use(instance):
        return  # a once-only barrier is used up by its first soak
    if instance.absorb_remaining <= 0 and instance.condition.barrier_refill_percent <= 0:
        end_conditions([instance])  # buffer fully consumed; condition expires
    else:
        instance.save(update_fields=["absorb_remaining"])


@dataclass(frozen=True)
class BarrierHit:
    """What a blow came to against a barrier: what got past the pool, what the pool took, and
    whether the defense roll deflected the blow free."""

    through: int
    absorbed: int
    deflected: bool


def barrier_leak_percent(defense_success_level: int) -> int:
    """The share of what the pool would absorb that leaks through, from the defense roll."""
    from world.combat.constants import (  # noqa: PLC0415
        BARRIER_LEAK_PERCENT_BY_SUCCESS_LEVEL,
        BARRIER_LEAK_PERCENT_ON_FAILURE,
    )

    return BARRIER_LEAK_PERCENT_BY_SUCCESS_LEVEL.get(
        defense_success_level,
        BARRIER_LEAK_PERCENT_ON_FAILURE
        if defense_success_level < 0
        else min(BARRIER_LEAK_PERCENT_BY_SUCCESS_LEVEL.values()),
    )


def resolve_barrier_hit(
    pool: ConditionInstance, amount: int, *, defense_success_level: int
) -> BarrierHit:
    """A player's barrier meets one blow of ``amount``, after her defense roll (#5424).

    A critical defense deflects the blow free: nothing gets through and the barrier pays and
    spends nothing. On any other result the pool would absorb what it can hold of the blow,
    but a share of that, set by the defense roll (``barrier_leak_percent``), leaks through;
    the pool takes only the rest, so a weaker roll wears it less and lets more past. The
    barrier pays its anima only now that a blow has reached it, and a blow it cannot pay for
    passes whole (``_try_spend_reactive`` narrates the fizzle). What gets through is mitigated
    by the caller.
    """
    from world.checks.constants import CRITICAL_SUCCESS_TIER_MIN_LEVEL  # noqa: PLC0415

    if amount <= 0 or pool.absorb_remaining is None:
        return BarrierHit(through=max(0, amount), absorbed=0, deflected=False)
    if defense_success_level >= CRITICAL_SUCCESS_TIER_MIN_LEVEL:
        return BarrierHit(through=0, absorbed=0, deflected=True)
    would_absorb = min(pool.absorb_remaining, amount)
    leak = would_absorb * barrier_leak_percent(defense_success_level) // 100
    absorbed = would_absorb - leak
    if absorbed <= 0 or not _try_spend_reactive(pool):
        return BarrierHit(through=amount, absorbed=0, deflected=False)
    _wear_pool(pool, absorbed)
    return BarrierHit(through=amount - absorbed, absorbed=absorbed, deflected=False)


def absorb_pool(*, payload: Any) -> None:
    """Drain a force-field buffer to soak incoming damage (DAMAGE_PRE_APPLY).

    Lowest-priority interceptor (priority 10); mutation-only — overflow still
    lands.  Stop-on-cancel is the dispatch layer's job; we only guard the
    already-zeroed case so a prior mutation-only handler doesn't cause a
    negative debit.

    Mechanics:
    - Finds the bearer's oldest active ConditionInstance holding a buffer
      (``absorb_remaining`` set), whatever its template is named.
    - Does nothing for a blow the defender's barrier already answered with her defense roll
      (``barrier_answered``, ``resolve_barrier_hit``), or for a technique profile that
      ``bypasses_wards`` (#5424).
    - Pays reactive_anima_cost only for a blow it takes (fizzles if unaffordable, narrated by
      ``_try_spend_reactive``, unless the payer consented (#3573)). A ward that takes none of
      the blow pays and spends nothing (#5424).
    - Reduces payload.amount by min(buffer, amount); decrements absorb_remaining (``_wear_pool``).
    """
    from world.covenants.defense import BARRIER_ANSWERED, WARDS_BYPASSED  # noqa: PLC0415

    if payload.amount <= 0 or BARRIER_ANSWERED.get() or WARDS_BYPASSED.get():
        return
    instance = barrier_pool_instance(payload.target)
    if instance is None or instance.absorb_remaining <= 0:
        return
    soaked = min(instance.absorb_remaining, payload.amount)
    if not _try_spend_reactive(instance):
        return
    payload.amount -= soaked
    _wear_pool(instance, soaked)


#: Dotted path a reflect ward's flow step carries.  ``reflect_damage`` designates the
#: reflecting ConditionInstance by this step (not by template name); the seed in
#: ``world.magic.effect_palette_content`` authors the same path.
REFLECT_DAMAGE_HANDLER_PATH: str = "world.magic.services.effect_handlers.reflect_damage"


#: Dotted path a blink ward's flow step carries.  ``blink_dodge`` designates the
#: blinking ConditionInstance by this step (not by template name); the seed in
#: ``world.magic.effect_palette_content`` authors the same path.
BLINK_DODGE_HANDLER_PATH: str = "world.magic.services.effect_handlers.blink_dodge"


def reflect_damage(*, payload: Any) -> None:
    """Bounce incoming damage back to the attacker (DAMAGE_PRE_APPLY, priority 20).

    Finds the bearer's oldest active ConditionInstance whose template carries a
    reactive trigger wired to this handler (designated by the template's own
    trigger data, not its name, so staff may call a reflect ward anything), pays
    reactive_anima_cost via ``_try_spend_reactive`` (fizzles if unaffordable,
    narrated by ``_try_spend_reactive``, unless the instance is consented
    (#3573)), zeros ``payload.amount``, then applies the
    recorded amount to the attacker using ``bypass_pre_apply=True`` so the
    bounce never re-emits DAMAGE_PRE_APPLY - terminating any reflect↔reflect loop.

    Attacker resolution from ``payload.source.ref``:
    - ``CombatOpponent``  → ``apply_damage_to_opponent``  (primary E2E path)
    - DefaultCharacter objectdb → lookup active CombatParticipant →
      ``apply_damage_to_participant``
    - None / Technique / unresolvable / no active participant → payload zeroed,
      no bounce (no attacker to hit; no crash).

    A once-only (``UNTIL_USED``) ward is spent through ``spend_condition_use`` after
    the bounce (#4584); a fizzle spends nothing.
    """
    if payload.amount <= 0:
        return

    instance = (
        ConditionInstance.objects.filter(
            target=payload.target,
            condition__reactive_triggers__flow_definition__steps__action=(
                FlowActionChoices.CALL_SERVICE_FUNCTION
            ),
            condition__reactive_triggers__flow_definition__steps__variable_name=(
                REFLECT_DAMAGE_HANDLER_PATH
            ),
            resolved_at__isnull=True,
        )
        .order_by("pk")  # oldest first — pk is monotone
        .first()
    )
    if instance is None or not _try_spend_reactive(instance):
        return

    # The attacker meets its own toughness once: the blow goes back as it was before the
    # bearer's toughness took its share (#5424).
    amount = payload.before_mitigation(payload.amount)
    payload.amount = 0
    _bounce_to_attacker(payload, amount)
    spend_condition_use(instance)


def _bounce_to_attacker(payload: Any, amount: int) -> None:
    """Apply a reflected ``amount`` to the attacker ``payload.source.ref`` names, if any.

    A bounced hit on a character has the consequences of any blow, and names the reflecting
    bearer as its cause (a duel mirror's object is its player's character) (#5664).
    """
    ref = payload.source.ref

    # Lazy imports to avoid circular dependency: combat.services already
    # lazy-imports world.magic.services for thread DR.
    from world.combat.models import (  # noqa: PLC0415
        CombatOpponent,
        CombatParticipant,
        ParticipantStatus,
    )
    from world.combat.services import (  # noqa: PLC0415
        apply_damage_to_opponent,
        apply_damage_to_participant,
        settle_wound_triggers,
    )
    from world.vitals.services import process_damage_consequences  # noqa: PLC0415

    if isinstance(ref, CombatOpponent):
        apply_damage_to_opponent(
            ref, amount, bypass_pre_apply=True, damage_type=payload.damage_type, flat=True
        )
        return

    # PC attacker path — ref must be a DefaultCharacter objectdb.
    try:
        from evennia.objects.objects import DefaultCharacter  # noqa: PLC0415

        is_character = isinstance(ref, DefaultCharacter)
    except ImportError:
        is_character = False

    if is_character:
        participant = CombatParticipant.objects.filter(
            character_sheet__character=ref, status=ParticipantStatus.ACTIVE
        ).first()
        if participant is not None:
            # The blow come back is no cast, though it may land inside her own cast's scope:
            # a place's casting penalty (#3771) stays off the rolls it makes.
            with place_cast_scope(ref.pk, None, frozenset()):
                bounced = apply_damage_to_participant(
                    participant,
                    amount,
                    bypass_pre_apply=True,
                    damage_type=payload.damage_type,
                    flat=True,
                    source_character=payload.target,
                )
                process_damage_consequences(
                    character_sheet=participant.character_sheet,
                    damage_dealt=bounced.damage_dealt,
                    damage_type=payload.damage_type,
                    source_character=payload.target,
                    spare_death=not bounced.death_eligible,
                )
                # The knockout check has landed: a knockout-band hit's wound triggers roll now.
                settle_wound_triggers(participant, bounced)
    # else: ref is None / Technique / unknown → payload already zeroed, no bounce


def strike_back(*, payload: Any, instance: ConditionInstance) -> None:
    """Answer a landed hit on a warded bearer by striking the NPC that dealt it (#4584).

    Called from the combat damage seam (``_emit_post_damage_events``) right after it
    emits DAMAGE_APPLIED, once per instance ``retaliating_instances`` finds on the
    bearer: the ward is designated by its template's ``retaliation_damage`` /
    ``retaliation_condition`` fields, never by its name, and no flow rows are needed.
    That seam only runs for hits on player characters, so a strike-back ward on an
    NPC or a summon does nothing (out of scope for #4584).

    Answers only a blow that dealt damage, from a ``CombatOpponent`` still in the
    fight: PCs roll and NPCs are targets, so it never strikes a player character
    (ADR-0023, as ``_fire_rampart_retaliation``). The payer (the ward's caster, else
    the bearer) pays ``reactive_anima_cost`` through ``_try_spend_reactive``, which
    narrates a fizzle; a ward with neither damage nor a condition charges nothing.
    The damage carries the payer's sheet, so it counts as the payer's threat, and the
    condition is laid with the payer as its source (pair it with a provoke and the
    struck NPC turns on the caster). No condition is laid on an NPC the strike-back
    defeated. ``bypass_pre_apply=True``, and the opponent damage path never emitting
    DAMAGE_APPLIED, end any retaliation loop. A once-only (``UNTIL_USED``) ward is spent
    through ``spend_condition_use`` once it has struck, so a second hit in the same round
    finds it gone (``retaliating_instances`` queries afresh per hit). Each strike is told
    (#4587): the template's ``retaliation_narration``, else a plain line, to the fight's room
    (privately when the ward is hidden or its bearer or source concealed); the spend then
    adds only an authored ``spent_narration``, never a second plain line.
    """
    if payload.amount_dealt <= 0 or instance.pk is None:
        return  # nothing landed, or the ward was spent earlier this round
    template = instance.condition
    if template.retaliation_damage <= 0 and template.retaliation_condition_id is None:
        return

    # Lazy imports: combat.services lazy-imports world.magic.services.
    from world.combat.constants import OpponentStatus  # noqa: PLC0415
    from world.combat.models import CombatOpponent  # noqa: PLC0415
    from world.combat.services import apply_damage_to_opponent  # noqa: PLC0415
    from world.conditions.services import apply_condition  # noqa: PLC0415

    opponent = payload.source.ref
    if not isinstance(opponent, CombatOpponent) or opponent.status != OpponentStatus.ACTIVE:
        return
    if not _try_spend_reactive(instance):
        return

    payer = instance.source_character or instance.target
    defeated = False
    if template.retaliation_damage > 0:
        result = apply_damage_to_opponent(
            opponent,
            template.retaliation_damage,
            bypass_pre_apply=True,
            damage_type=template.retaliation_damage_type,
            source_sheet=_sheet_of(payer),
            flat=True,
        )
        defeated = result.defeated
    if template.retaliation_condition is not None and opponent.objectdb_id and not defeated:
        apply_condition(opponent.objectdb, template.retaliation_condition, source_character=payer)
    narrate_reactive_moment(
        instance,
        ReactiveMoment.RETALIATION,
        attacker=opponent.name,
        encounter=opponent.encounter,
    )
    spend_condition_use(instance, narration=SpendNarration.AUTHORED_ONLY)


def _sheet_of(
    character: "ObjectDB",  # noqa: OBJECTDB_PARAM - a ward's payer may be any bearer
) -> CharacterSheet | None:
    """The character's sheet, or None for an object without one (an NPC payer)."""
    return CharacterSheet.objects.filter(pk=character.pk).first()


def summon_ally(*, payload: Any) -> None:
    """Create an ALLY CombatOpponent in the caster's encounter, OR — when
    ``payload.military`` is set — a BattleUnit in the caster's active Battle
    (#1711, military-grade summons too potent for a skirmish).

    Reads from payload:
    - ``payload.caster``         – caster's character ObjectDB.
    - ``payload.threat_pool_name`` – name of the ThreatPool to use.
    - ``payload.bond_rounds``    – optional int; sets bond_expires_round on the
                                   skirmish summon. Not applicable to the military
                                   branch (battles have no per-encounter round-bond
                                   concept).
    - ``payload.max_health``     – optional int (default 30); explicit max_health for
                                   manual mode (skips scaling formula → SQLite-safe).
                                   In the military branch, used as the new unit's
                                   ``strength``.
    - ``payload.military``       – optional bool (default False, #1711). When True,
                                   routes to the BattleUnit branch instead of the
                                   skirmish CombatOpponent branch.
    - ``payload.properties``     – optional list[str] (#1794, military branch only);
                                   Property names to attach to the summoned unit.
    - ``payload.capabilities``   – optional dict[str, int] (#1794, military branch
                                   only); CapabilityType name -> authored magnitude.
    - ``payload.quality``        – optional str (#1711, military branch only); a
                                   ``UnitQuality`` value. Defaults to TRAINED.

    Skirmish resolution (military falsy/absent — unchanged from pre-#1711):
    1. Finds the caster's active CombatParticipant; returns early if not in combat.
    2. Creates an ephemeral MOOK CombatOpponent via ``add_opponent`` (reuse — ADR-0016).
    3. Sets allegiance=ALLY, summoned_by=caster sheet, bond_expires_round if provided.
    4. Defensively moves the summon to the caster's Position (no-op when not positioned).

    Military resolution (payload.military is True, #1711):
    1. Finds the caster's active BattleParticipant; returns early if none (mirrors
       the skirmish no-op convention).
    2. Creates a BattleUnit via ``add_unit`` on the participant's side/place, with
       strength from ``max_health``, quality/properties/capabilities from the
       payload (or defaults), summoned_by=caster sheet.
    """
    # Suppression justified: flow-payload optional param (fields vary per FlowDefinition).
    if getattr(payload, "military", False):  # noqa: GETATTR_LITERAL
        _summon_military_unit(payload=payload)
        return

    # Lazy imports to avoid the combat↔magic circular dependency.
    from world.combat.constants import (  # noqa: PLC0415
        CombatAllegiance,
        OpponentTier,
        ParticipantStatus,
    )
    from world.combat.models import CombatParticipant, ThreatPool  # noqa: PLC0415
    from world.combat.services import add_opponent  # noqa: PLC0415

    participant = (
        CombatParticipant.objects.filter(
            character_sheet__character=payload.caster,
            status=ParticipantStatus.ACTIVE,
        )
        .select_related("encounter", "character_sheet")
        .first()
    )
    if participant is None:
        return  # Caster is not in active combat — nothing to summon into.

    encounter = participant.encounter
    caster_sheet = participant.character_sheet

    # get_by_natural_key routes through the natural-key index (#2687, closes #2679)
    # and matches case-insensitively (__iexact on text components).
    threat_pool = cast(
        "ThreatPool", ThreatPool.objects.get_by_natural_key(payload.threat_pool_name)
    )
    # Suppression justified: flow-payload optional param (fields vary per FlowDefinition).
    max_health: int = getattr(payload, "max_health", 30)  # noqa: GETATTR_LITERAL
    # Suppression justified: flow-payload optional param (fields vary per FlowDefinition).
    bond_rounds: int | None = getattr(payload, "bond_rounds", None)  # noqa: GETATTR_LITERAL

    # Reuse the canonical opponent-creation primitive (anti-reinvention, ADR-0016).
    # Passing max_health explicitly → manual mode → no scaling formula → SQLite-safe.
    opp = add_opponent(
        encounter,
        name=f"{caster_sheet.character.db_key}'s Summon",
        tier=OpponentTier.MOOK,
        threat_pool=threat_pool,
        max_health=max_health,
        # A spell's summon is level 1 (#5405 leaves what a cast touches to #5424).
        level=1,
    )

    # Set summon fields (add_opponent does not set these).
    update_fields = ["allegiance", "summoned_by"]
    opp.allegiance = CombatAllegiance.ALLY
    opp.summoned_by = caster_sheet
    if bond_rounds is not None:
        opp.bond_expires_round = encounter.round_number + bond_rounds
        update_fields.append("bond_expires_round")
    opp.save(update_fields=update_fields)

    # Defensively place the summon at the caster's Position (same room guaranteed).
    pos = position_of(payload.caster)
    if pos is not None:
        force_move_to_position(opp.objectdb, pos)


def _bring_body_into_room(body: "ObjectDB", room: "ObjectDB") -> bool:
    """Move a manifesting entity's body into the caster's room; True when it is there.

    ``move_to`` can be vetoed (MOVE_PRE_DEPART) or have its destination rewritten by a
    flow, so the result is read back from the body's location, not trusted.
    """
    if body.db_location_id != room.pk:
        body.move_to(room, quiet=True, move_type="teleport")
    return body.db_location_id == room.pk


def _in_another_running_fight(body: "ObjectDB", encounter: "CombatEncounter") -> bool:
    """True when ``body`` still fights, undefeated, in a different encounter."""
    from world.combat.constants import OpponentStatus  # noqa: PLC0415
    from world.combat.models import CombatOpponent  # noqa: PLC0415
    from world.scenes.constants import RoundStatus  # noqa: PLC0415

    return (
        CombatOpponent.objects.filter(objectdb=body, status=OpponentStatus.ACTIVE)
        .exclude(encounter=encounter)
        .exclude(encounter__status=RoundStatus.COMPLETED)
        .exists()
    )


def manifest_bound_entity(
    *, participant: "CombatParticipant", technique: "Technique"
) -> "CombatOpponent | None":
    """Bring the caster's chosen bound entity into the encounter (#4118).

    Called on a successful, unbounced cast only. Returns the new ally ``CombatOpponent``,
    or None when nothing manifests: the caster is no longer active in the fight or has no
    location, their version of this technique names no entity, the bond has lapsed, a
    being has no avatar sheet, a companion has no body or is Savaged, the body cannot be
    brought into the caster's room, a being's avatar still fights in another running
    encounter, or that entity already has a row in this encounter (one row per objectdb
    per encounter, so a defeated avatar is not re-added either). A being option's
    ``tier`` must have an ``OpponentTierTemplate`` row (flagged on the Required-content
    dashboard): a missing one raises from the scaling block on purpose, which rolls back
    the whole ``resolve_round`` for every participant until staff add the row, and the
    avatar's move into the caster's room may then show in memory while the database has
    it elsewhere.
    """
    from world.combat.constants import ParticipantStatus  # noqa: PLC0415
    from world.magic.models import CharacterManifestation  # noqa: PLC0415

    if participant.status != ParticipantStatus.ACTIVE:
        return None
    caster = participant.character_sheet.character
    if caster.db_location is None:
        return None
    manifestation = (
        CharacterManifestation.objects.filter(
            character=participant.character_sheet,
            technique=technique,
            option__technique=technique,
        )
        .select_related("option__being__avatar_sheet__character", "companion")
        .first()
    )
    if manifestation is None or not manifestation.bond_is_active():
        return None
    if manifestation.option.being_id is not None:
        return _manifest_being_avatar(participant, manifestation.option, caster)
    return _manifest_companion(participant, manifestation.companion, caster)


def _manifest_being_avatar(
    participant: "CombatParticipant", option: "TechniqueManifestOption", caster: "ObjectDB"
) -> "CombatOpponent | None":
    """A being option: the avatar arrives in the caster's room as an ALLY opponent."""
    from world.combat.constants import CombatAllegiance  # noqa: PLC0415
    from world.combat.models import CombatOpponent  # noqa: PLC0415
    from world.combat.scaling import compute_opponent_stat_block  # noqa: PLC0415
    from world.combat.services import add_opponent  # noqa: PLC0415

    encounter = participant.encounter
    avatar = option.being.avatar_sheet
    if avatar is None:
        return None
    body = avatar.character
    if CombatOpponent.objects.filter(encounter=encounter, objectdb=body).exists():
        return None
    if _in_another_running_fight(body, encounter):
        return None
    # The entity arrives: bring the avatar into the caster's room first, or
    # add_opponent refuses the caster's position as being in another room.
    if not _bring_body_into_room(body, caster.db_location):
        return None
    opponent = add_opponent(
        encounter,
        name=option.being.name,
        tier=option.tier,
        threat_pool=option.threat_pool,
        existing_objectdb=body,
        position=position_of(caster),
        # A being's avatar takes the party's average level, not its own (#5424 owns casts).
        level=compute_opponent_stat_block(option.tier, encounter).level,
    )
    opponent.allegiance = CombatAllegiance.ALLY
    opponent.summoned_by = participant.character_sheet
    opponent.save(update_fields=["allegiance", "summoned_by"])
    return opponent


def _manifest_companion(
    participant: "CombatParticipant", companion: "Companion", caster: "ObjectDB"
) -> "CombatOpponent | None":
    """An archetype option: the character's own companion joins the fight."""
    from world.combat.models import CombatOpponent  # noqa: PLC0415
    from world.companions.services import (  # noqa: PLC0415
        companion_is_savaged,
        materialize_companion_as_combat_opponent,
    )

    if companion.objectdb_id is None or companion_is_savaged(companion):
        return None
    already = CombatOpponent.objects.filter(
        encounter=participant.encounter, objectdb_id=companion.objectdb_id
    )
    if already.exists():
        return None
    if not _bring_body_into_room(companion.objectdb, caster.db_location):
        return None
    return materialize_companion_as_combat_opponent(companion, participant.encounter)


def _summon_military_unit(*, payload: Any) -> None:
    """Military-grade branch of ``summon_ally`` (#1711): create a BattleUnit in the
    caster's active Battle instead of a CombatOpponent.

    No-op (mirrors the skirmish path's convention) if the caster has no ACTIVE
    BattleParticipant.
    """
    from world.battles.constants import BattleParticipantStatus, UnitQuality  # noqa: PLC0415
    from world.battles.models import BattleParticipant  # noqa: PLC0415
    from world.battles.services import add_unit  # noqa: PLC0415
    from world.conditions.models import CapabilityType  # noqa: PLC0415
    from world.mechanics.models import Property  # noqa: PLC0415

    participant = (
        BattleParticipant.objects.filter(
            character_sheet__character=payload.caster,
            status=BattleParticipantStatus.ACTIVE,
        )
        .select_related("battle", "side", "place", "character_sheet")
        .first()
    )
    if participant is None:
        return  # Caster is not an active battle participant — nothing to summon into.

    caster_sheet = participant.character_sheet
    # Suppression justified: flow-payload optional param (fields vary per FlowDefinition).
    max_health: int = getattr(payload, "max_health", 30)  # noqa: GETATTR_LITERAL
    # Suppression justified: flow-payload optional param (fields vary per FlowDefinition).
    quality: str = getattr(payload, "quality", UnitQuality.TRAINED)  # noqa: GETATTR_LITERAL
    # Suppression justified: flow-payload optional param (fields vary per FlowDefinition).
    property_names: list[str] = getattr(payload, "properties", [])  # noqa: GETATTR_LITERAL
    capability_magnitudes: dict[str, int] = getattr(
        payload,
        # Suppression justified: flow-payload optional param (fields vary per FlowDefinition).
        "capabilities",  # noqa: GETATTR_LITERAL
        {},
    )

    properties = list(Property.objects.filter(name__in=property_names))
    capability_values = [
        (capability, capability_magnitudes[capability.name])
        for capability in CapabilityType.objects.filter(name__in=capability_magnitudes.keys())
    ]

    add_unit(
        battle=participant.battle,
        side=participant.side,
        name=f"{caster_sheet.character.db_key}'s Summon",
        quality=quality,
        strength=max_health,
        place=participant.place,
        summoned_by=caster_sheet,
        properties=properties,
        capability_values=capability_values,
    )


def move_position_on_condition(*, payload: Any, destination_position_id: int) -> None:
    """CONDITION_APPLIED adapter: relocate payload.target to its cast-time destination.

    Reads the destination from payload.instance.cast_destination (set by the cast
    pipeline via position_params, #2019). Falls back to the static
    destination_position_id step param for backward compatibility (the placeholder
    is 0, so this is a no-op when no cast-time destination was set).

    Used by the teleport (Phase Jump, SELF) and telekinesis (Force Grip, ENEMY)
    effect bundles. For SELF conditions payload.target is the caster; for ENEMY
    conditions it is the enemy objectdb.
    """
    _move_position_on_condition_effect(
        payload=payload, destination_position_id=destination_position_id
    )
    _spend_marker(payload)


def _move_position_on_condition_effect(*, payload: Any, destination_position_id: int) -> None:
    """The effect of ``move_position_on_condition``, before its marker is spent."""
    from types import SimpleNamespace  # noqa: PLC0415

    # #2019: Prefer the cast-time destination on the instance.
    instance = _marker_instance(payload)
    if instance is not None and instance.cast_destination_id is not None:
        destination_pk = instance.cast_destination_id
    elif destination_position_id > 0:
        destination_pk = destination_position_id
    else:
        return  # no destination resolved — no-op

    move_position(
        payload=SimpleNamespace(
            target=payload.target,
            destination_position_id=destination_pk,
        )
    )


def force_move_target_on_condition(*, payload: Any, destination_position_id: int) -> None:
    """CONDITION_APPLIED adapter: force-move payload.target to its cast-time destination.

    Like move_position_on_condition but uses ``force_move_to_position`` (bypasses
    passability + capability gates) and fires landing checks (traps, chasm plummet)
    after the move. Used by the telekinesis (Force Grip, ENEMY) effect bundle.

    If the target becomes unplaced between declaration and resolution (KO, etc.),
    the force-move is a no-op with a clean return (not a crash).
    """
    _force_move_target_on_condition_effect(
        payload=payload, destination_position_id=destination_position_id
    )
    _spend_marker(payload)


def _force_move_target_on_condition_effect(*, payload: Any, destination_position_id: int) -> None:
    """The effect of ``force_move_target_on_condition``, before its marker is spent."""
    from world.areas.positioning.exceptions import PositionError  # noqa: PLC0415
    from world.room_features.trap_services import check_traps_at_position  # noqa: PLC0415

    # #2019: Prefer the cast-time destination on the instance.
    instance = _marker_instance(payload)
    if instance is not None and instance.cast_destination_id is not None:
        destination_pk = instance.cast_destination_id
    elif destination_position_id > 0:
        destination_pk = destination_position_id
    else:
        return  # no destination resolved — no-op

    try:
        destination = Position.objects.get(pk=destination_pk)
        force_move_to_position(payload.target, destination)
    except PositionError:
        return  # target may have become invalid (unplaced, left room, etc.)

    # Fire landing checks — traps, chasm plummet.
    check_traps_at_position(
        payload.target,
        destination,
        caused_by=None if instance is None else instance.source_character,
    )


def create_obstacle_on_condition(
    *,
    payload: Any,
    position_a_id: int,
    position_b_id: int,
) -> None:
    """CONDITION_APPLIED adapter: seal the edge between two cast-time positions.

    Reads the positions from payload.instance.cast_position_a / cast_position_b
    (set by the cast pipeline via position_params, #2019). Falls back to the
    static step params for backward compatibility.

    Used by the obstacle (Barricade, SELF) effect bundle.
    """
    _create_obstacle_on_condition_effect(
        payload=payload, position_a_id=position_a_id, position_b_id=position_b_id
    )
    _spend_marker(payload)


def _create_obstacle_on_condition_effect(
    *,
    payload: Any,
    position_a_id: int,
    position_b_id: int,
) -> None:
    """The effect of ``create_obstacle_on_condition``, before its marker is spent."""
    from types import SimpleNamespace  # noqa: PLC0415

    # #2019: Prefer the cast-time positions on the instance.
    instance = _marker_instance(payload)
    if instance is not None and instance.cast_position_a_id is not None:
        pos_a_pk = instance.cast_position_a_id
        pos_b_pk = instance.cast_position_b_id
    elif position_a_id > 0 and position_b_id > 0:
        pos_a_pk = position_a_id
        pos_b_pk = position_b_id
    else:
        return  # no positions resolved — no-op

    create_obstacle(
        payload=SimpleNamespace(
            position_a_id=pos_a_pk,
            position_b_id=pos_b_pk,
            caster_sheet=_caster_sheet_from_instance(instance),
            duration_rounds=_duration_from_instance(instance),
        ),
        power=instance.severity if instance is not None else 0,
    )


def create_zone_hazard_on_condition(  # noqa: PLR0913
    *,
    payload: Any,
    position_id: int,
    duration_rounds: int,
    consequence_pool_id: int,
    detect_check_type_id: int,
    disarm_check_type_id: int | None = None,
    hazard_name: str = "Conjured Hazard",
) -> None:
    """CONDITION_APPLIED adapter: create a position-anchored zone hazard (#2019).

    Creates a Trap at the cast-time destination position with the given damage
    consequence pool + duration. The hazard ticks damage on occupants each round
    via the round-tick path (consequence_pool resolution).

    Reads the destination from payload.instance.cast_destination (set by the
    cast pipeline via position_params).
    """
    _create_zone_hazard_on_condition_effect(
        payload=payload,
        position_id=position_id,
        duration_rounds=duration_rounds,
        consequence_pool_id=consequence_pool_id,
        detect_check_type_id=detect_check_type_id,
        disarm_check_type_id=disarm_check_type_id,
        hazard_name=hazard_name,
    )
    _spend_marker(payload)


def _create_zone_hazard_on_condition_effect(  # noqa: PLR0913
    *,
    payload: Any,
    position_id: int,
    duration_rounds: int,
    consequence_pool_id: int,
    detect_check_type_id: int,
    disarm_check_type_id: int | None = None,
    hazard_name: str = "Conjured Hazard",
) -> None:
    """The effect of ``create_zone_hazard_on_condition``, before its marker is spent."""
    from evennia_extensions.models import RoomProfile  # noqa: PLC0415

    # #2019: Prefer the cast-time destination on the instance.
    instance = _marker_instance(payload)
    if instance is not None and instance.cast_destination_id is not None:
        position = instance.cast_destination
    elif position_id > 0:
        position = Position.objects.get(pk=position_id)
    else:
        return  # no position resolved — no-op

    room_profile, _created = RoomProfile.objects.get_or_create(objectdb=position.room)
    caster_sheet = _caster_sheet_from_instance(instance)

    from actions.models import ConsequencePool  # noqa: PLC0415
    from world.checks.models import CheckType  # noqa: PLC0415
    from world.room_features.models import Trap  # noqa: PLC0415

    pool = ConsequencePool.objects.get(pk=consequence_pool_id)
    detect_check = CheckType.objects.get(pk=detect_check_type_id)
    disarm_check = (
        CheckType.objects.get(pk=disarm_check_type_id) if disarm_check_type_id else detect_check
    )

    Trap.objects.create(
        room_profile=room_profile,
        position=position,
        name=hazard_name,
        consequence_pool=pool,
        detect_check_type=detect_check,
        disarm_check_type=disarm_check,
        detect_difficulty_level=0,
        disarm_difficulty_level=0,
        is_armed=True,
        is_hidden=False,
        duration_rounds=duration_rounds,
        created_by_sheet=caster_sheet,
    )


def raise_rampart_on_condition(
    *,
    payload: Any,
    position_id: int,
    element_profile_name: str,
    integrity: int,
    duration_rounds: int | None = None,
) -> None:
    """CONDITION_APPLIED adapter: raise a living-barrier Rampart at the cast destination (#2209).

    Reads the destination from payload.instance.cast_destination (set by the
    cast pipeline via position_params); falls back to the static position_id
    step param for backward compatibility (placeholder 0 -> no-op), mirroring
    create_zone_hazard_on_condition. Delegates to raise_rampart, which replaces
    any existing rampart on the position (re-cast semantics) and — for a
    SEAL_EDGES profile — also seals every PositionEdge touching the position.
    """
    _raise_rampart_on_condition_effect(
        payload=payload,
        position_id=position_id,
        element_profile_name=element_profile_name,
        integrity=integrity,
        duration_rounds=duration_rounds,
    )
    _spend_marker(payload)


def _raise_rampart_on_condition_effect(
    *,
    payload: Any,
    position_id: int,
    element_profile_name: str,
    integrity: int,
    duration_rounds: int | None = None,
) -> None:
    """The effect of ``raise_rampart_on_condition``, before its marker is spent."""
    from world.areas.positioning.models import RampartElementProfile  # noqa: PLC0415
    from world.areas.positioning.services import raise_rampart  # noqa: PLC0415

    instance = _marker_instance(payload)
    if instance is not None and instance.cast_destination_id is not None:
        position = instance.cast_destination
    elif position_id > 0:
        position = Position.objects.get(pk=position_id)
    else:
        return  # no position resolved — no-op

    # get_by_natural_key routes through the natural-key index (#2687, closes #2679)
    # and matches case-insensitively (__iexact on text components).
    element_profile = cast(
        "RampartElementProfile",
        RampartElementProfile.objects.get_by_natural_key(element_profile_name),
    )
    caster_sheet = _caster_sheet_from_instance(instance)

    raise_rampart(
        position,
        caster_sheet=caster_sheet,
        element_profile=element_profile,
        integrity=integrity,
        duration_rounds=duration_rounds,
    )


def summon_ally_on_condition(
    *, payload: Any, threat_pool_name: str, bond_rounds: int | None = None, max_health: int = 30
) -> None:
    """CONDITION_APPLIED adapter that bridges to ``summon_ally`` (#1584, Task 14a).

    Seeded as the CALL_SERVICE_FUNCTION step of the Summoning condition's reactive
    flow: casting a SELF summon technique applies the Summoning condition, whose
    trigger fires this with the event's ``ConditionAppliedPayload`` plus the static
    ``threat_pool_name`` / ``bond_rounds`` / ``max_health`` params from the flow step.

    ``payload.target`` is the bearer of the condition, which — for a SELF condition —
    is the caster. We repackage it into the bespoke namespace ``summon_ally`` reads.
    """
    _summon_ally_on_condition_effect(
        payload=payload,
        threat_pool_name=threat_pool_name,
        bond_rounds=bond_rounds,
        max_health=max_health,
    )
    _spend_marker(payload)


def _summon_ally_on_condition_effect(
    *, payload: Any, threat_pool_name: str, bond_rounds: int | None = None, max_health: int = 30
) -> None:
    """The effect of ``summon_ally_on_condition``, before its marker is spent."""
    from types import SimpleNamespace  # noqa: PLC0415

    summon_ally(
        payload=SimpleNamespace(
            caster=payload.target,
            threat_pool_name=threat_pool_name,
            bond_rounds=bond_rounds,
            max_health=max_health,
        )
    )


def _is_barrier(instance: ConditionInstance) -> bool:
    """Whether the condition fills a pool of its own when it lands."""
    return instance.condition.reactive_triggers.filter(
        flow_definition__steps__variable_name=f"{__name__}.{init_absorb_buffer.__name__}"
    ).exists()


def init_absorb_buffer(*, payload: Any, buffer: int) -> None:
    """CONDITION_APPLIED init: seed the force-field instance's absorb buffer.

    Called by the Aegis Field condition's CONDITION_APPLIED reactive trigger.
    Sets ``absorb_remaining`` on the freshly applied instance only when the field is still
    uninitialized (``absorb_remaining is None``), so a double-fire (idempotent seed calls)
    never overwrites an already-seeded value. The pool starts full: the barrier-pool lane at
    the barrier's level (``barrier_pool_max``, #5424), or *buffer* where the lane is not seeded.

    A *buffer* above 0 authored on this flow step overrides the lane: staff who write a number
    on the step get that number, whatever the barrier's level. Write 0, or no number, to let the
    lane set the pool.

    The trigger stands on the bearer, so it fires for every condition she takes while her
    barrier is up. Only a condition that is a barrier itself gets a pool.
    """
    inst = payload.instance
    if inst is not None and inst.absorb_remaining is None and _is_barrier(inst):
        maximum = barrier_pool_max(inst)
        inst.absorb_remaining = buffer if buffer > 0 or maximum is None else maximum
        inst.save(update_fields=["absorb_remaining"])


def _hazard_defense_avoids(target: Any, amount: int) -> bool:  # noqa: OBJECTDB_PARAM - the ward's bearer, any object
    """Whether a defense roll at the hazard's level avoids it (#5424).

    A hazard (a trap, a fall, a blast with no attacker's roll) has the damage level its amount
    reads back to. The ward no longer avoids it free: the bearer rolls the melee defense check
    against that level and avoids it on a Success or better. With no defense check authored the
    ward cannot roll and does not avoid.
    """
    from world.checks.models import CheckType  # noqa: PLC0415
    from world.checks.services import level_opposition, perform_check  # noqa: PLC0415
    from world.combat.constants import DEFENSE_AVOIDS_HIT_LEVEL  # noqa: PLC0415
    from world.combat.interpose_content import MELEE_DEFENSE_CHECK_TYPE_NAME  # noqa: PLC0415
    from world.combat.services.damage_level import level_of_damage_amount  # noqa: PLC0415
    from world.combat.stat_mapping import DEFENSE_STAT  # noqa: PLC0415

    check_type = CheckType.objects.filter(name=MELEE_DEFENSE_CHECK_TYPE_NAME).first()
    if check_type is None:
        return False
    level = max(1, round(level_of_damage_amount(amount)))
    roll = perform_check(
        target,
        check_type,
        target_difficulty=level_opposition(check_type, level=level),
        stat_override=DEFENSE_STAT,
    )
    return (roll.success_level or 0) >= DEFENSE_AVOIDS_HIT_LEVEL


def blink_dodge(*, payload: Any) -> None:
    """Phase Step outside an NPC attack: a defense roll avoids the hit (#4676, #5424).

    Highest-priority DAMAGE_PRE_APPLY interceptor (priority 30). Against an NPC attack
    the ward is a dodge source instead (``world.combat.services.reactions``): her
    defense roll decides the hit and her dodge plan decides the landing, so this
    handler steps aside while ``DODGE_ROLL_ACTIVE`` is set. Anywhere else (damage
    with no defense roll) the bearer pays ``reactive_anima_cost`` via
    ``_try_spend_reactive`` and rolls a defense at the hazard's level
    (``_hazard_defense_avoids``): a Success or better avoids the whole hit, and she lands on her
    combat dodge plan's place if she set one, else stays where she is. The game
    never picks a place for her.

    Finds the bearer's oldest active ConditionInstance whose template carries a
    reactive trigger wired to this handler (designated by trigger data, not template
    name). Fizzles if unaffordable, narrated by ``_try_spend_reactive``, unless the
    instance is consented (#3573). Mutation-only: setting ``payload.amount = 0`` stops
    lower-priority interceptors. A once-only (``UNTIL_USED``) ward is spent through
    ``spend_condition_use`` after the dodge (#4584).
    """
    from world.combat.services.reactions import DODGE_ROLL_ACTIVE  # noqa: PLC0415

    if payload.amount <= 0 or DODGE_ROLL_ACTIVE.get():
        return

    instance = (
        ConditionInstance.objects.filter(
            target=payload.target,
            condition__reactive_triggers__flow_definition__steps__action=(
                FlowActionChoices.CALL_SERVICE_FUNCTION
            ),
            condition__reactive_triggers__flow_definition__steps__variable_name=(
                BLINK_DODGE_HANDLER_PATH
            ),
            resolved_at__isnull=True,
        )
        .order_by("pk")
        .first()
    )
    if instance is None or not _try_spend_reactive(instance):
        return
    if not _hazard_defense_avoids(payload.target, payload.amount):
        return

    from world.combat.services.movement_budget import (  # noqa: PLC0415
        active_combat_participant,
    )

    participant = active_combat_participant(payload.target)
    landing = participant.dodge_landing if participant is not None else None
    if landing is not None and landing.room_id == payload.target.db_location_id:
        force_move_to_position(payload.target, landing)

    payload.amount = 0
    spend_condition_use(instance)
