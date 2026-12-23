"""Declaring a joust and resolving its passes."""

from __future__ import annotations

import contextlib
from dataclasses import dataclass
from typing import TYPE_CHECKING

from actions.errors import ActionDispatchError
from world.checks.constants import CRITICAL_SUCCESS_TIER_MIN_LEVEL
from world.combat import services as _svc
from world.combat.constants import (
    ENTITY_TYPE_PC,
    JOUST_DECISIVE_MARGIN,
    ActionCategory,
    CombatManeuver,
    EncounterType,
)
from world.combat.models import CombatOpponent, CombatParticipant, CombatRoundAction
from world.combat.services.declarations.round_action import upsert_round_action
from world.combat.services.equipment.equipped_weapon import (
    _equipped_weapon_archetype,
    effective_weapon_profile,
)
from world.combat.services.techniques.intensity import _sum_active_flat_bonuses
from world.combat.services.techniques.kindled_deed import award_rolled
from world.combat.services.techniques.technique_resolver import CombatTechniqueResolver
from world.combat.types import ActionOutcome
from world.fatigue.constants import EffortLevel
from world.magic.constants import KindlingActKind, ResistResult
from world.scenes.constants import RoundStatus

if TYPE_CHECKING:
    from world.checks.types import CheckResult, ExtraTraitTerm
    from world.conditions.models import DamageType
    from world.magic.models import Resonance, Technique
    from world.magic.types.magic_skills import CastCheck
    from world.magic.types.place_conditions import PlaceResist


_JOUST_PARTICIPANT_COUNT = 2  # jousts are strictly 1v1 DUEL encounters


def declare_joust(
    participant: CombatParticipant,
    technique: Technique,
) -> CombatRoundAction:
    """Declare a joust — a mounted, lance-armed opposed pass (#1843).

    Only declarable in a DUEL encounter with exactly two participants where
    BOTH duelists currently hold the Mounted condition and have a
    LANCE-archetype weapon equipped. Resolution
    (``_resolve_joust_pass``, dispatched from ``_resolve_pc_action`` once both
    sides have declared JOUST) rolls one opposed weapon-attack check per side
    and grades the outcome by the success_level gap into
    ``JOUST_DECISIVE_MARGIN``/``JOUST_NARROW_MARGIN`` bands.

    Raises ValueError with clear messages for validation failures.
    """
    from world.companions.mount_content import MOUNTED_CONDITION_NAME  # noqa: PLC0415
    from world.conditions.models import ConditionTemplate  # noqa: PLC0415
    from world.conditions.services import has_condition  # noqa: PLC0415
    from world.items.constants import GearArchetype  # noqa: PLC0415
    from world.vitals.services import can_act  # noqa: PLC0415

    encounter = participant.encounter
    if not can_act(participant.character_sheet):
        msg = "Cannot joust: character is dead or incapacitated."
        raise ValueError(msg)
    if encounter.status != RoundStatus.DECLARING:
        msg = (
            f"Cannot joust: encounter status is "
            f"'{encounter.get_status_display()}', expected 'Declaring'."
        )
        raise ValueError(msg)
    if encounter.encounter_type != EncounterType.DUEL:
        msg = "Cannot joust: only valid in a duel."
        raise ValueError(msg)

    other = (
        CombatParticipant.objects.filter(encounter=encounter)
        .exclude(pk=participant.pk)
        .select_related("character_sheet")
        .first()
    )
    if other is None or encounter.participants.count() != _JOUST_PARTICIPANT_COUNT:
        msg = "Cannot joust: requires exactly two duelists."
        raise ValueError(msg)

    mounted_template = ConditionTemplate.get_by_name(MOUNTED_CONDITION_NAME)
    for combatant in (participant, other):
        if not has_condition(combatant.character_sheet.character, mounted_template):
            msg = "Cannot joust: both duelists must be mounted."
            raise ValueError(msg)
        if _equipped_weapon_archetype(combatant.character_sheet.character) != GearArchetype.LANCE:
            msg = "Cannot joust: both duelists must wield a lance."
            raise ValueError(msg)

    action, _created = upsert_round_action(
        participant,
        encounter.round_number,
        defaults={
            "focused_action": technique,
            "focused_category": technique.action_category,
            "effort_level": EffortLevel.MEDIUM,
            "focused_opponent_target": None,
            "focused_ally_target": None,
            "maneuver": CombatManeuver.JOUST,
            "rally_target": None,  # a whole-round maneuver drops the Rally (#3771)
            "rally_resonance": None,
            "physical_passive": None,
            "social_passive": None,
            "mental_passive": None,
            "combo_upgrade": None,
            "cast_resonance": None,  # a re-declaration drops the last cast's resonance (#5231)
            "is_ready": False,
        },
    )
    return action


def _joust_offense_check(
    participant: CombatParticipant, action: CombatRoundAction, cast_check: CastCheck | None
) -> CheckResult:
    """Roll one side's JOUST offense check via the shared CombatTechniqueResolver seam.

    Reuses ``CombatTechniqueResolver._roll_check`` so EFFORT/PULL/bond bonuses
    and the LANCE_UNMOUNTED_PENALTY gate all compose exactly as they would for
    a normal attack (both jousters are validated Mounted+LANCE at declare
    time, so the unmounted-lance penalty never actually fires here).
    ``cast_check`` is what the side's magic check rolls, as ``_joust_cast`` resolved it.
    """
    technique = action.focused_action
    if technique.action_template is None:
        raise ActionDispatchError(ActionDispatchError.TECHNIQUE_NOT_COMBAT_READY)
    if cast_check is None:
        raise ActionDispatchError(ActionDispatchError.TECHNIQUE_NOT_COMBAT_READY)
    resolver = CombatTechniqueResolver(
        participant=participant,
        action=action,
        pull_flat_bonus=_sum_active_flat_bonuses(
            participant, technique=technique, cast_check=cast_check
        ),
        fatigue_category=action.focused_category or ActionCategory.PHYSICAL,
        offense_check_type=cast_check.check_type,
        offense_check_fn=None,
        offense_extra_traits=cast_check.extra_traits,
    )
    return resolver._roll_check()  # noqa: SLF001 - same-module reuse of the shared roll seam


@dataclass(frozen=True)
class _JoustCast:
    """One duelist's side of a pass as the deliberate cast it is (#3771)."""

    participant: CombatParticipant
    action: CombatRoundAction
    #: The resonance the pass is worked in, None for a technique worked in none.
    cast_resonance: Resonance | None
    #: What the places that test casts rolled against it.
    resists: tuple[PlaceResist, ...]
    #: What the side's magic check rolls: the check type and its terms. The terms carry
    #: the Path's stats, which the bonus resonance check after the pass borrows (#5394).
    cast_check: CastCheck | None

    @property
    def terms(self) -> tuple[ExtraTraitTerm, ...]:
        """The terms the side's roll adds to its check type; none without a check."""
        return self.cast_check.extra_traits if self.cast_check is not None else ()

    def roll(self) -> CheckResult:
        """The side's offense roll, taking the casting penalty of a place condition for
        the pass's affinity unless a Critical Success kept it off."""
        from world.conditions.services import place_cast_scope  # noqa: PLC0415

        exempt = frozenset(
            resisted.test.pairing.place_condition_id
            for resisted in self.resists
            if resisted.result == ResistResult.CRITICAL_SUCCESS
        )
        with place_cast_scope(
            self.participant.character_sheet.character.pk,
            self.cast_resonance.affinity_id if self.cast_resonance is not None else None,
            exempt,
        ):
            return _joust_offense_check(self.participant, self.action, self.cast_check)

    def finish(self) -> None:
        """Land what a failed second-stage resist brings, once the pass has happened."""
        if not self.resists:
            return
        from world.magic.services.techniques import apply_place_second_stage  # noqa: PLC0415

        apply_place_second_stage(
            self.participant.character_sheet.character,
            self.action.focused_action,
            self.cast_resonance,
            self.cast_check,
            self.resists,
        )


def _joust_cast(participant: CombatParticipant, action: CombatRoundAction) -> _JoustCast:
    """Resist the places that test this side's pass, before anything is rolled (#3771).

    A joust the compulsion declared is not the player's cast and is not tested. The
    side's magic check is resolved here, once, for the roll, the award and the second stage.
    """
    from world.magic.services.magic_skills import resolve_cast_check  # noqa: PLC0415
    from world.magic.services.techniques import resist_place_for_affinities  # noqa: PLC0415
    from world.magic.specialization.services import cast_resonance_for  # noqa: PLC0415

    character = participant.character_sheet.character
    cast_resonance = cast_resonance_for(character, action.focused_action)
    resists: tuple[PlaceResist, ...] = ()
    if cast_resonance is not None and not action.declared_by_compulsion:
        resists = resist_place_for_affinities(character, {cast_resonance.affinity_id})
    cast_check = resolve_cast_check(character, action.focused_action)
    return _JoustCast(participant, action, cast_resonance, resists, cast_check)


def _resolve_joust_pass(
    participant: CombatParticipant,
    action: CombatRoundAction,
    other: CombatParticipant,
    other_action: CombatRoundAction,
) -> None:
    """Resolve a JOUST's single opposed pass — grades by the success_level gap (#1843).

    Each side is a deliberate cast (#3771): it resists a place that tests casts, rolls
    with that place's penalty, and takes a failed second-stage roll's effects after the
    pass.

    decisive gap (>= JOUST_DECISIVE_MARGIN): loser takes the winner's lance
    weapon damage x2 + the Unhorsed condition, which force-dismounts them.
    narrow gap (>= JOUST_NARROW_MARGIN, < decisive): loser takes the winner's
    lance weapon damage x1, keeps the saddle. Tie (gap 0): both jarred, no
    damage. Damage is applied to the loser's mirror CombatOpponent via
    ``apply_damage_to_opponent`` — the same non-bypassing pipeline every
    normal duel attack already uses (defenses/soak/non-lethal PvP capping,
    ADR-0023, all fire unchanged).
    """
    cast_a = _joust_cast(participant, action)
    cast_b = _joust_cast(other, other_action)
    check_a = cast_a.roll()
    check_b = cast_b.roll()
    _land_joust_pass(cast_a, check_a, cast_b, check_b)
    cast_a.finish()
    cast_b.finish()


def _land_joust_pass(
    cast_a: _JoustCast, check_a: CheckResult, cast_b: _JoustCast, check_b: CheckResult
) -> None:
    """What the two rolls of a pass earn, and what the loser takes."""
    from world.companions.mount_content import UNHORSED_CONDITION_NAME  # noqa: PLC0415
    from world.companions.services import MountError, dismount_companion  # noqa: PLC0415
    from world.conditions.models import ConditionTemplate  # noqa: PLC0415
    from world.conditions.services import apply_condition  # noqa: PLC0415

    participant, action = cast_a.participant, cast_a.action
    other, other_action = cast_b.participant, cast_b.action
    gap = check_a.success_level - check_b.success_level
    # #5124: each duelist's own roll earns what the pass feeds, aimed at the other duelist.
    award_rolled(
        participant,
        action,
        kind=KindlingActKind.ATTACK,
        what="Jousted",
        outcome=check_a.outcome,
        target=other.character_sheet,
        check_type=check_a.check_type,
        extra_traits=cast_a.terms,
    )
    award_rolled(
        other,
        other_action,
        kind=KindlingActKind.ATTACK,
        what="Jousted",
        outcome=check_b.outcome,
        target=participant.character_sheet,
        check_type=check_b.check_type,
        extra_traits=cast_b.terms,
    )

    if gap == 0:
        return  # tie — both jarred, no damage

    winner, loser = (participant, other) if gap > 0 else (other, participant)
    winner_cast = cast_a if gap > 0 else cast_b
    margin = abs(gap)
    # A lost pass is a missed attack (#4858): it builds the loser's intensity, as any miss.
    from world.combat.services.techniques.intensity import (  # noqa: PLC0415
        record_miss_intensity,
    )

    record_miss_intensity(loser)

    loser_mirror = CombatOpponent.objects.filter(
        encounter=participant.encounter, mirrors_participant=loser
    ).first()
    if loser_mirror is None:
        return

    weapon = effective_weapon_profile(winner.character_sheet.character)
    weapon_type = weapon.damage_type if weapon is not None else None
    decisive = margin >= JOUST_DECISIVE_MARGIN
    _svc.apply_damage_to_opponent(
        loser_mirror,
        _joust_damage(winner_cast, loser_mirror, weapon_type, decisive=decisive),
        damage_type=weapon_type,
        source_sheet=winner.character_sheet,
    )
    if decisive:
        unhorsed = ConditionTemplate.get_by_name(UNHORSED_CONDITION_NAME)
        apply_condition(
            loser.character_sheet.character,
            unhorsed,
            source_character=winner.character_sheet.character,
        )
        with contextlib.suppress(MountError):
            # Not actually mounted somehow — nothing to dismount.
            dismount_companion(loser.character_sheet)


def _joust_damage(
    cast: _JoustCast,
    loser_mirror: CombatOpponent,
    weapon_type: DamageType | None,
    *,
    decisive: bool,
) -> int:
    """What a won pass deals (#1843, #5424): the winner's damage level (her own level on the
    side's magic check, her lance's level and every boost), read at a narrow or a decisive
    pass's impact grade (nothing, or a Critical Success's share of a level) and mitigated by
    the loser's toughness. A pass rolls no separate impact: the margin of the two rolls is
    its grade."""
    from world.combat.round_context import CombatRoundContext  # noqa: PLC0415
    from world.combat.services.damage_level import (  # noqa: PLC0415
        MIDDLE_OF_RANGE,
        DamageGatherer,
        ImpactRoll,
        resolve_impact,
        toughness_level,
    )
    from world.combat.services.equipment.equipped_weapon import (  # noqa: PLC0415
        _select_equipped_weapon,
        weapon_damage_bonus_points,
    )
    from world.conditions.services import (  # noqa: PLC0415
        resolved_damage_type,
        scaled_outgoing_damage,
    )
    from world.mechanics.level_terms import LevelTermContext  # noqa: PLC0415

    participant = cast.participant
    sheet = participant.character_sheet
    gatherer = DamageGatherer.build(
        sheet,
        LevelTermContext(
            encounter=participant.encounter,
            technique=cast.action.focused_action,
            cast_resonance=cast.cast_resonance,
            cast_check=cast.cast_check,
            situation_ctx=CombatRoundContext(participant),
        ),
        check_type=cast.cast_check.check_type,
        extra_traits=cast.terms,
    )
    (level,) = gatherer.levels(
        [
            gatherer.part(
                weapon=_select_equipped_weapon(sheet.character),
                modifier_points=weapon_damage_bonus_points(sheet),
            )
        ]
    )
    damage_type = resolved_damage_type(weapon_type)
    result = resolve_impact(
        level,
        impact=ImpactRoll(
            success_level=CRITICAL_SUCCESS_TIER_MIN_LEVEL if decisive else 0,
            fraction=MIDDLE_OF_RANGE,
        ),
        toughness=toughness_level(
            loser_mirror, damage_type=damage_type, encounter=participant.encounter
        ),
    )
    return scaled_outgoing_damage(sheet.character, result.damage, damage_type)


def _resolve_joust(participant: CombatParticipant, action: CombatRoundAction) -> ActionOutcome:
    """Dispatch a declared JOUST maneuver — resolves once both duelists have declared it.

    Deterministic single-resolution: only the lower-pk participant's call
    actually runs ``_resolve_joust_pass`` (avoids a schema field just to
    memoize "already resolved this round" — the higher-pk participant's own
    ``_resolve_pc_action`` pass is a no-op once its partner's pass already
    applied both sides' outcomes).
    """
    outcome = ActionOutcome(entity_type=ENTITY_TYPE_PC, entity_label=str(participant))
    outcome.participant_id = participant.pk

    other = (
        CombatParticipant.objects.filter(encounter=participant.encounter)
        .exclude(pk=participant.pk)
        .select_related("character_sheet")
        .first()
    )
    if other is not None:
        other_action = CombatRoundAction.objects.filter(
            participant=other, round_number=action.round_number
        ).first()
        if (
            other_action is not None
            and other_action.maneuver == CombatManeuver.JOUST
            and participant.pk <= other.pk
        ):
            _resolve_joust_pass(participant, action, other, other_action)

    return outcome
