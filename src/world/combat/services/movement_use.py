"""One use of a movement power: a cast of its technique, or fatigue for anything else (#5066).

Every use of a technique-granted movement power (each automatic dodge, each move on her turn
that needs the power, each blow her smoke form softens) is a cast of the granting technique:
``use_technique`` pays its anima (an overspend goes through the deficit and Soulfray path,
never a refusal), and the resolve function here rolls the technique's own check with the
round's pulls that relate to it. The roll sets the use's **strength**: the grant's value at
this cast's power, scaled by the success level (a failure gives none). The strength is the
dodge's bonus on her defense roll and, through the shared bands
(``traversal.reach_for_strength``), how far she may go. Nothing lasts past the use: the
standing capability is never raised (ADR-0248 stands).

A condition a worn item gives (#5074) with a per-use anima cost pays that anima on every
use, in a fight or out of one, and never fizzles for lack of it: an overspend goes through
the deficit and Soulfray path like a cast's, whatever her dodge plan's Soulfray box says.
Any other source (trained ability, a condition, species, a distinction) pays physical
fatigue in a fight (``MovementConfig.dodge_fatigue_cost``) and nothing outside one, as
walking; its strength is its value.

Two answers protect her. With ``confirm_soulfray_risk`` False (her dodge plan's "dodge even
into Soulfray" box unticked) a cast that would overspend her anima or deepen her Soulfray
does not go off and costs nothing. And a use she did not choose herself is never lethal for a
player who is not connected ("AFK never kills"): the cast runs non-lethal, so it cannot draw
past her pool or reach a Soulfray stage that can kill.
"""

from __future__ import annotations

from contextlib import nullcontext
from dataclasses import dataclass
from typing import TYPE_CHECKING

from world.areas.positioning.constants import ReactionReach
from world.areas.positioning.traversal import reach_for_strength
from world.combat.constants import ActionCategory
from world.magic.models import CharacterAnima

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from world.areas.positioning.traversal import MovementSource
    from world.checks.types import CheckResult
    from world.combat.models import CombatParticipant
    from world.conditions.models import ConditionInstance
    from world.magic.models import Technique, TechniqueCapabilityGrant
    from world.magic.types.magic_skills import CastCheck
    from world.magic.types.power_ledger import PowerLedger


@dataclass
class MovementUse:
    """What one use of a movement power did."""

    went_off: bool
    strength: int
    technique: Technique | None = None
    roll: CheckResult | None = None
    anima_paid: int = 0
    fatigue_paid: int = 0
    soulfray_added: int = 0

    @property
    def reach(self) -> str:
        """How far this use may take her: none when it did not go off."""
        if not self.went_off:
            return ReactionReach.NONE
        return reach_for_strength(self.strength)


def scaled_strength(value: int, success_level: int) -> int:
    """A technique use's strength from its grant's ``value`` and the roll's success level.

    A failure (below 1) gives none; a bare success gives the value; each level above adds
    ``MovementConfig.strength_per_success_level_percent`` of it.
    """
    from world.combat.models import MovementConfig  # noqa: PLC0415

    if success_level < 1 or value <= 0:
        return 0
    row = MovementConfig.objects.cached_singleton() or MovementConfig()
    percent = 100 + row.strength_per_success_level_percent * (success_level - 1)
    return value * percent // 100


def roll_technique(
    character: ObjectDB,  # noqa: OBJECTDB_PARAM - the roller's game object, as perform_check
    cast_check: CastCheck,
    *,
    extra_modifiers: int = 0,
) -> CheckResult:
    """The technique roll of one movement use: its cast check, unopposed.

    A chosen use also adds the caster's place condition penalty for the cast's affinity
    (#3771), and no other condition modifier.
    """
    from world.checks.services import perform_check  # noqa: PLC0415
    from world.conditions.services import place_condition_penalty  # noqa: PLC0415

    penalty = place_condition_penalty(character.character_sheet, cast_check.check_type)
    return perform_check(
        character,
        cast_check.check_type,
        target_difficulty=0,
        extra_modifiers=extra_modifiers + penalty,
        extra_traits=cast_check.extra_traits,
    )


@dataclass
class MovementCast:
    """The ``resolve_fn`` ``use_technique`` runs once the use is paid: roll and size it.

    The roll is the technique's cast check, unopposed, plus the round's committed FLAT_BONUS
    pull effects that relate to this technique (``round_pull_bonus``); the power is the cast's
    ledger plus the related INTENSITY_BUMP effects. Returns itself; ``check_result`` is the
    roll, which a control mishap reads.
    """

    character: ObjectDB
    technique: Technique
    grant: TechniqueCapabilityGrant | None
    cast_check: CastCheck
    participant: CombatParticipant | None = None
    #: The value a use with no grant scales (a form's authored resistance).
    base_value: int = 0
    #: False for an automatic use (a dodge, a softened blow): a reflexive cast takes no
    #: place condition penalty (#3771).
    chosen_by_player: bool = True
    check_result: CheckResult | None = None
    strength: int = 0

    def __call__(
        self,
        *,
        power: int,  # noqa: ARG002 - the ledger carries it
        ledger: PowerLedger,
        extra_modifiers: int = 0,  # noqa: ARG002 - the pull is on this roll
    ) -> MovementCast:
        from world.conditions.services import place_cast_scope  # noqa: PLC0415
        from world.magic.constants import EffectKind  # noqa: PLC0415

        flat = self._pull(EffectKind.FLAT_BONUS)
        effective_power = ledger.total + self._pull(EffectKind.INTENSITY_BUMP)
        # A scope with no affinity withholds the place's penalty from a reflexive roll.
        scope = (
            nullcontext()
            if self.chosen_by_player
            else place_cast_scope(self.character.pk, None, frozenset())
        )
        with scope:
            self.check_result = roll_technique(
                self.character, self.cast_check, extra_modifiers=flat
            )
        value = (
            self.grant.calculate_value(effective_power=effective_power)
            if self.grant is not None
            else self.base_value
        )
        self.strength = scaled_strength(value, self.check_result.success_level)
        return self

    def _pull(self, kind: str) -> int:
        if self.participant is None:
            return 0
        from world.combat.pull_helpers import round_pull_bonus  # noqa: PLC0415

        return round_pull_bonus(
            self.participant,
            kind=kind,
            technique_id=self.technique.pk,
            cast_check=self.cast_check,
        )


def player_is_present(character: ObjectDB) -> bool:  # noqa: OBJECTDB_PARAM - a session check
    """Whether a player is connected to ``character`` right now."""
    return character.sessions.count() > 0


def use_movement_source(  # noqa: PLR0913 - one use and its two consent answers
    character: ObjectDB,  # noqa: OBJECTDB_PARAM - the caster's game object, as use_technique
    movement: MovementSource,
    *,
    participant: CombatParticipant | None = None,
    lethal: bool = False,
    confirm_soulfray_risk: bool = True,
    chosen_by_player: bool = True,
    category: str = ActionCategory.PHYSICAL,
) -> MovementUse:
    """Make one use of ``movement``: a cast of its technique, or fatigue for anything else.

    ``participant`` is set in a fight (the round's pulls reach the roll; fatigue is charged);
    ``lethal`` is the encounter's. ``chosen_by_player`` False marks an automatic use (a
    dodge, a softened blow): for a player not connected it runs non-lethal.
    """
    if movement.technique_id is None:
        gear = gear_condition_with_cost(character, movement)
        if gear is not None:
            return _use_gear_power(
                character,
                movement,
                gear,
                lethal=lethal and (chosen_by_player or player_is_present(character)),
            )
        return _use_non_technique(character, movement, participant=participant, category=category)
    lethal = lethal and (chosen_by_player or player_is_present(character))
    return _cast_technique(
        character,
        movement,
        participant=participant,
        lethal=lethal,
        confirm_soulfray_risk=confirm_soulfray_risk,
        chosen_by_player=chosen_by_player,
    )


def gear_condition_with_cost(
    character: ObjectDB,  # noqa: OBJECTDB_PARAM - the user's game object, as use_technique
    movement: MovementSource,
) -> ConditionInstance | None:
    """The condition behind a magical item grant that is this movement's source, when staff
    set it a per-use anima cost (#5074, #4445).

    The source is an ``ITEM`` source whose grant runs through a worn condition
    (``gear_condition_id``); the condition is the one she holds from that same item. None
    for any other source (a plain tool pays as any non-technique source does), and for a
    character with no anima pool, who pays fatigue.
    """
    from world.mechanics.constants import CapabilitySourceType  # noqa: PLC0415

    source = movement.source
    if source.source_type != CapabilitySourceType.ITEM or source.gear_condition_id is None:
        return None
    if not CharacterAnima.objects.filter(character_id=character.pk).exists():
        return None
    return next(
        (
            instance
            for instance in character.conditions.active()
            if instance.source_item_id == source.source_id
            and instance.condition_id == source.gear_condition_id
            and instance.condition.reactive_anima_cost > 0
        ),
        None,
    )


def _use_gear_power(
    character: ObjectDB,  # noqa: OBJECTDB_PARAM - the user's game object, as use_technique
    movement: MovementSource,
    instance: ConditionInstance,
    *,
    lethal: bool,
) -> MovementUse:
    """One use of a power a worn item's condition gives: its anima cost, overspent into
    Soulfray when she cannot pay, never refused (#5074 decision 1).

    """
    from world.magic.models.soulfray import SoulfrayConfig  # noqa: PLC0415
    from world.magic.services.anima import deduct_anima  # noqa: PLC0415
    from world.magic.services.soulfray import accumulate_soulfray  # noqa: PLC0415

    anima = CharacterAnima.objects.get(character_id=character.pk)
    cost = instance.condition.reactive_anima_cost
    deficit = deduct_anima(character, cost, lethal=lethal)
    soulfray = accumulate_soulfray(
        character=character,
        anima=anima,
        deficit=deficit,
        soulfray_config=SoulfrayConfig.objects.cached_singleton(),
        check_result=None,
        lethal=lethal,
    )
    return MovementUse(
        went_off=True,
        strength=movement.standing_strength,
        anima_paid=cost,
        soulfray_added=soulfray.severity_added if soulfray is not None else 0,
    )


def _use_non_technique(
    character: ObjectDB,  # noqa: OBJECTDB_PARAM - the mover's game object
    movement: MovementSource,
    *,
    participant: CombatParticipant | None,
    category: str,
) -> MovementUse:
    """Physical (or the use's own kind of) fatigue in a fight; free outside one."""
    fatigue = 0
    if participant is not None:
        from world.combat.services.reactions import reaction_tuning  # noqa: PLC0415
        from world.fatigue.constants import EffortLevel  # noqa: PLC0415
        from world.fatigue.services import apply_fatigue  # noqa: PLC0415

        fatigue = reaction_tuning().dodge_fatigue_cost
        apply_fatigue(character.sheet_data, category, fatigue, EffortLevel.LOW)
    return MovementUse(went_off=True, strength=movement.standing_strength, fatigue_paid=fatigue)


def _would_overspend(character: ObjectDB, technique: Technique) -> bool:  # noqa: OBJECTDB_PARAM
    """Whether a cast now would cost more anima than she holds, or she is already in Soulfray.

    Priced at the full cost: a non-lethal fight caps what a cast takes at what she holds,
    but the cast still drains her toward Soulfray, which is what her answer is about.
    """
    from world.magic.services.soulfray import get_soulfray_warning  # noqa: PLC0415
    from world.magic.services.techniques import preview_technique_anima_cost  # noqa: PLC0415

    if get_soulfray_warning(character) is not None:
        return True
    cost = preview_technique_anima_cost(character, technique, lethal=True)
    return cost.effective_cost > cost.current_anima


def _cast_technique(  # noqa: PLR0913 - one use and its consent answers
    character: ObjectDB,  # noqa: OBJECTDB_PARAM - the caster's game object
    movement: MovementSource,
    *,
    participant: CombatParticipant | None,
    lethal: bool,
    confirm_soulfray_risk: bool,
    chosen_by_player: bool,
) -> MovementUse:
    from world.magic.models import Technique, TechniqueCapabilityGrant  # noqa: PLC0415

    technique = Technique.objects.get(pk=movement.technique_id)
    grant = TechniqueCapabilityGrant.objects.filter(
        technique=technique, capability_id=movement.application.capability_id
    ).first()
    if grant is None:
        return MovementUse(went_off=False, strength=0, technique=technique)
    return _cast(
        character,
        technique,
        grant=grant,
        base_value=0,
        participant=participant,
        lethal=lethal,
        confirm_soulfray_risk=confirm_soulfray_risk,
        chosen_by_player=chosen_by_player,
    )


def use_technique_for_strength(  # noqa: PLR0913 - one use and its consent answers
    character: ObjectDB,  # noqa: OBJECTDB_PARAM - the caster's game object
    technique: Technique,
    *,
    base_value: int,
    participant: CombatParticipant | None,
    lethal: bool,
    confirm_soulfray_risk: bool,
    chosen_by_player: bool = True,
) -> MovementUse:
    """One cast of ``technique`` whose roll scales ``base_value`` (a form softening a blow,
    #5066 decision 18): the same cast, consent and away-player rule as a movement use."""
    lethal = lethal and (chosen_by_player or player_is_present(character))
    return _cast(
        character,
        technique,
        grant=None,
        base_value=base_value,
        participant=participant,
        lethal=lethal,
        confirm_soulfray_risk=confirm_soulfray_risk,
        chosen_by_player=chosen_by_player,
    )


def _cast(  # noqa: PLR0913 - one cast and what it scales
    character: ObjectDB,  # noqa: OBJECTDB_PARAM - the caster's game object
    technique: Technique,
    *,
    grant: TechniqueCapabilityGrant | None,
    base_value: int,
    participant: CombatParticipant | None,
    lethal: bool,
    confirm_soulfray_risk: bool,
    chosen_by_player: bool,
) -> MovementUse:
    from world.magic.services import use_technique  # noqa: PLC0415
    from world.magic.services.magic_skills import resolve_cast_check  # noqa: PLC0415

    cast_check = resolve_cast_check(character, technique)
    if cast_check is None:
        # A technique with no check to roll cannot be cast; the use does not happen.
        return MovementUse(went_off=False, strength=0, technique=technique)
    if not confirm_soulfray_risk and _would_overspend(character, technique):
        return MovementUse(went_off=False, strength=0, technique=technique)
    cast = MovementCast(
        character=character,
        technique=technique,
        grant=grant,
        cast_check=cast_check,
        participant=participant,
        base_value=base_value,
        chosen_by_player=chosen_by_player,
    )
    situation_ctx = None
    if participant is not None:
        from world.combat.round_context import CombatRoundContext  # noqa: PLC0415

        situation_ctx = CombatRoundContext(participant)
    use = use_technique(
        character=character,
        technique=technique,
        resolve_fn=cast,
        confirm_soulfray_risk=confirm_soulfray_risk,
        lethal=lethal,
        cast_check=cast_check,
        situation_ctx=situation_ctx,
        deliberate=chosen_by_player,
    )
    if not use.confirmed or cast.check_result is None:
        return MovementUse(went_off=False, strength=0, technique=technique)
    soulfray = use.soulfray_result.severity_added if use.soulfray_result is not None else 0
    return MovementUse(
        went_off=True,
        strength=cast.strength,
        technique=technique,
        roll=cast.check_result,
        anima_paid=use.anima_cost.effective_cost,
        soulfray_added=soulfray,
    )
