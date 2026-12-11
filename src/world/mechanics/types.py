"""
Mechanics System Types

Dataclasses and type definitions for the mechanics service layer.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Protocol

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from actions.models.action_templates import ActionTemplate
    from world.checks.display import CheckCard
    from world.checks.models import CheckType, Consequence
    from world.checks.types import CheckResult
    from world.distinctions.models import DistinctionEffect
    from world.mechanics.models import ChallengeApproach, ChallengeInstance, ChallengeTemplate

from world.checks.types import OutcomeDisplay
from world.mechanics.constants import CapabilitySourceType
from world.mechanics.models import Prerequisite

# Re-export for backwards compatibility within mechanics app
ConsequenceDisplay = OutcomeDisplay

if TYPE_CHECKING:
    from world.conditions.models import CapabilityType
    from world.mechanics.models import Property


class HasCapabilities(Protocol):
    """Duck-typed contract: something that can be asked for its magnitude on a
    CapabilityType. Implemented by CharacterSheet (delegates to
    get_effective_capability_value) and BattleUnit (reads its own
    BattleUnitCapability rows) — no isinstance branching (#1794)."""

    def effective_capability(self, capability: CapabilityType) -> int: ...


class HasProperties(Protocol):
    """Duck-typed contract: something that can be asked whether it carries a
    Property tag. Implemented by CharacterSheet (delegates to ObjectProperty/
    persona-authored properties) and BattleUnit (reads its own properties M2M)
    — no isinstance branching (#1794)."""

    def has_property(self, prop: Property) -> bool: ...


@dataclass
class ModifierSourceDetail:
    """Single modifier source with calculation details.

    ``level`` and ``size`` (#4638) are set only when a sized distinction effect was valued
    from a lane's value table (``get_modifier_breakdown(value_lane=...)``): the holder's
    level and the ``ModifierSize`` the held rank names (#4660: rank steps the size, never
    multiplies the number). ``base_value`` is then the table's number. Every other source
    leaves both None and keeps its flat value.
    """

    source_name: str
    base_value: int
    amplification: int
    final_value: int
    is_amplifier: bool
    blocked_by_immunity: bool
    level: int | None = None
    size: int | None = None


@dataclass
class ModifierBreakdown:
    """Full breakdown for a modifier target."""

    modifier_target_name: str
    sources: list[ModifierSourceDetail]
    total: int
    has_immunity: bool
    negatives_blocked: int


@dataclass(frozen=True)
class HeldEffect:
    """One distinction effect a character holds, ready to be valued (#5206).

    ``rank`` is the held card's rank and ``value`` the stored value a ``CharacterModifier``
    carries (or would carry, for a character-creation draft that has no rows yet).
    ``value_held_effects`` in ``services.py`` values a list of these.
    """

    effect: DistinctionEffect
    rank: int
    value: int


@dataclass(frozen=True)
class HeldEffectsValuation:
    """What ``value_held_effects`` gives for one target's held effects (#5206).

    ``sources`` is in the same order as the held effects it was given.
    """

    sources: list[ModifierSourceDetail]
    total: int
    has_immunity: bool
    negatives_blocked: int


@dataclass(frozen=True)
class HeldCardBonus:
    """One card's effect on one target, named as the Bonuses band names it (#5206).

    ``bonus_groups`` in ``bonuses.py`` values these through ``value_held_effects``. The
    sheet builds them from its ``CharacterModifier`` rows; a character-creation draft
    builds them from the cards it holds.
    """

    label: str
    held: HeldEffect
    #: The card is relocated into a Secret (``CharacterDistinction.is_secret``): its source
    #: line is shown only to the owner and staff, while its value still counts in the total.
    secret: bool = False


@dataclass(frozen=True)
class BonusSource:
    """One thing that gives part of a bonus on the sheet's Bonuses band (#5206)."""

    label: str
    value: int
    #: A secret card's flat source (a path aspect grant, #5316): its line is shown only to
    #: the owner and staff, while its value still counts in the total, as for a card.
    secret: bool = False


@dataclass(frozen=True)
class LeverReading:
    """How a player reads one lever target (#5337): its words, and how its number reads.

    ``words`` name the target ("income"), or for a yes or no lever say the whole effect
    ("Can train magic skills without a mentor"). Built by ``world.mechanics.levers.lever_reading``.
    """

    words: str
    reads_as: str


@dataclass(frozen=True)
class BonusRow:
    """One thing a character's bonuses add to, with its total and its sources (#5206).

    ``immune`` is set when a source grants immunity to negative values on the target.
    ``reads_as`` is a ``ReadsAs`` value: how the total and each source's share read (#5337).
    """

    target_name: str
    label: str
    definition: str
    total: int
    sources: tuple[BonusSource, ...]
    immune: bool
    reads_as: str


@dataclass(frozen=True)
class BonusGroup:
    """One kind of bonus (a ``ModifierCategory``) and its rows, for the Bonuses band."""

    category_name: str
    heading: str
    rows: tuple[BonusRow, ...]


@dataclass
class PrerequisiteEvaluation:
    """Result of evaluating a Prerequisite against game state."""

    met: bool
    reason: str = ""


@dataclass
class CapabilitySource:
    """A single source of a Capability for a character."""

    capability_name: str
    capability_id: int
    value: int
    source_type: CapabilitySourceType
    source_name: str  # e.g., "Flame Lance", "Strength", "Torch"
    source_id: int  # an ITEM source's is the carried ItemInstance's pk
    effect_property_ids: list[int] = field(default_factory=list)
    prerequisite: Prerequisite | None = None
    # An ITEM source from a magical grant: the condition the item puts on its wearer, which
    # gates the grant and charges each use its anima cost (#4445, ADR-5074).
    gear_condition_id: int | None = None


@dataclass
class AvailableAction:
    """An Action available to a character for a specific Challenge.

    ``resolved_check_type`` and ``resolved_action_template`` carry the already-loaded
    model instances (populated from the prefetched ChallengeApproach by
    ``_match_approaches``).  They are excluded from wire serialization because
    DataclassSerializer cannot render arbitrary model instances — the unified
    ``get_player_actions`` adapter in ``actions.player_interface`` reads them
    directly to build ``PlayerAction`` descriptors.  ``check_type_name`` is kept
    as the wire-safe string representation for any consumer that reads the dataclass
    without going through the unified adapter.

    Bare-object affordances (#2503): when an ``Application`` with a
    ``default_template`` matches an ``ObjectProperty`` on an object at the
    location (rather than an authored, already-placed ``ChallengeInstance``),
    ``challenge_instance_id``/``resolved_challenge_instance`` are ``None`` —
    no instance exists yet — and ``target_object``/``resolved_default_template``
    carry what dispatch needs to mint one: ``instantiate_challenge(
    resolved_default_template, location, target_object)``. ``resolved_challenge_approach``
    is still populated (the default template's own matching approach), so
    check_type/consequences resolve identically whether or not an instance
    exists yet.
    """

    application_id: int
    application_name: str
    capability_source: CapabilitySource
    challenge_instance_id: int | None
    challenge_name: str
    approach_id: int | None
    check_type_name: str
    display_name: str
    custom_description: str
    check_card: CheckCard | None = None
    prerequisite_met: bool = True
    prerequisite_reasons: list[str] = field(default_factory=list)
    # Resolved model instances (populated from already-prefetched approach data).
    # Default None so existing construction sites that don't pass these still work.
    resolved_check_type: CheckType | None = field(default=None)
    resolved_action_template: ActionTemplate | None = field(default=None)
    # Challenge/approach instances for dispatch — populated from already-loaded prefetch
    # data in _match_approaches (no additional query).  Excluded from wire serialization.
    resolved_challenge_instance: ChallengeInstance | None = field(default=None)
    resolved_challenge_approach: ChallengeApproach | None = field(default=None)
    # Bare-object affordance fields (#2503) — populated instead of
    # resolved_challenge_instance when the action is synthesized from an
    # ObjectProperty match rather than an authored ChallengeInstance.
    target_object: ObjectDB | None = field(default=None)  # noqa: OBJECTDB_PARAM
    resolved_default_template: ChallengeTemplate | None = field(default=None)


@dataclass
class ChallengeGroup:
    """Available actions grouped by challenge for API response."""

    challenge_instance_id: int
    challenge_name: str
    actions: list[AvailableAction]


class ChallengeResolutionError(Exception):
    """Raised when challenge resolution is called with invalid state."""


@dataclass
class AppliedEffect:
    """Record of a single effect that was applied or skipped."""

    effect_type: str
    description: str
    applied: bool
    skip_reason: str = ""
    created_instance: Any | None = None  # optional ref for caller bookkeeping


@dataclass
class ChallengeResolutionResult:
    """Full result from resolve_challenge()."""

    challenge_instance_id: int
    challenge_name: str
    approach_name: str
    check_result: CheckResult
    consequence: Consequence
    applied_effects: list[AppliedEffect]
    resolution_type: str
    challenge_deactivated: bool
    display_consequences: list[OutcomeDisplay]
    # The roll as one line ("[Athletics · Hard (-1)] <who>: <success level>. <outcome>"): the
    # text of the roll's feed line, or what the roller alone reads when no scene is running.
    roll_line: str = ""


@dataclass(frozen=True)
class EquipmentWalkParts:
    """The equipment walk split by who supplies it (#4628).

    ``item_part`` is what the worn pieces carry through the character's threads (facet,
    facet crossing, mantle, mantle crossing and motif style passives): a worn-item
    modifier that tapers with the EQUIPMENT pile. ``vow_part`` is the covenant role,
    covenant level and vow stat scaling bonuses: the character's vow, never tapered
    (#4551 decision 1).
    """

    item_part: int = 0
    vow_part: int = 0

    @property
    def total(self) -> int:
        return self.item_part + self.vow_part


@dataclass(frozen=True)
class TechniqueEffectContext:
    """What a cast technique is, as a technique-scoped modifier target sees it (#4822).

    ``gift_ids`` holds the technique's gift and that gift's parent (the umbrella gift),
    so a target scoped to the umbrella reaches every child gift's techniques.
    ``functions`` holds ``TechniqueFunction`` values, ``resonance_ids`` the resonances
    the gift manifests as for this caster, and ``damage_type_id`` the resolved damage
    type (damage effects only). ``opponent_property_ids`` and ``opponent_condition_ids``
    (#4823) are who the effect lands on: the properties and the active conditions the
    opponent carries, read only when an opponent-scoped target is in the game.
    """

    technique_id: int
    gift_ids: frozenset[int]
    functions: frozenset[str]
    resonance_ids: frozenset[int]
    damage_type_id: int | None = None
    opponent_property_ids: frozenset[int] = frozenset()
    opponent_condition_ids: frozenset[int] = frozenset()

    def landing_on(
        self, facts: OpponentFacts, damage_type_id: int | None = None
    ) -> TechniqueEffectContext:
        """This cast as it lands on an opponent carrying ``facts`` (#4823), with the hit's
        resolved ``damage_type_id`` for damage (a condition's context has none)."""
        return TechniqueEffectContext(
            technique_id=self.technique_id,
            gift_ids=self.gift_ids,
            functions=self.functions,
            resonance_ids=self.resonance_ids,
            damage_type_id=damage_type_id,
            opponent_property_ids=facts.property_ids,
            opponent_condition_ids=facts.condition_ids,
        )


@dataclass(frozen=True)
class OpponentFacts:
    """What an opponent carries, as an opponent-scoped modifier target sees it (#4823).

    ``property_ids`` is every property the opponent has by any of the game's three routes
    (a stored ``ObjectProperty``, a property an active condition's template or current stage
    grants, a persona-authored tag); ``condition_ids`` the templates of its active,
    unsuppressed conditions.
    """

    property_ids: frozenset[int] = frozenset()
    condition_ids: frozenset[int] = frozenset()
