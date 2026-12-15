"""Core types for the action system."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum
from typing import TYPE_CHECKING, Any

from actions.constants import ActionBackend, ActionCategory, CombatActionSlot, TargetKind
from world.magic.types.techniques import CastResonanceOption, SoulfrayWarning

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from actions.base import Action
    from actions.models import ActionEnhancement
    from actions.models.action_templates import ActionTemplate
    from actions.models.consequence_pools import ConsequencePoolEntry
    from flows.scene_data_manager import SceneDataManager
    from world.checks.display import CheckCard
    from world.checks.models import CheckType, Consequence
    from world.checks.types import CheckResult, ExtraTraitTerm, ModifierBreakdown
    from world.combat.services.detonation import VolatileCastTarget
    from world.magic.types.substance import SurroundingsLine
    from world.mechanics.types import ChallengeResolutionResult
    from world.scenes.action_availability import AvailableEnhancement
    from world.scenes.models import Persona, Scene
    from world.traits.models import CheckOutcome


@dataclass(frozen=True)
class PersonInput:
    """A person an input resolved to: the character, and the face the actor named (#5350).

    The face is what a record about the person is about (``name_search.face_called``): the face
    worn now, or the one the actor typed and may know to be the same person.
    """

    character: ObjectDB
    persona: Persona


def character_of(value: Any) -> Any:
    """The game object a bound input names: the character behind a ``PersonInput``, else
    ``value`` as it is.

    A person bound under the name ``target`` reaches the action lifecycle (the intent event,
    the prerequisites, the result event), which reads ``target`` as a game object.
    """
    return value.character if isinstance(value, PersonInput) else value


class TargetType(StrEnum):
    """What kind of target an action operates on."""

    SELF = "self"
    SINGLE = "single"
    AREA = "area"
    FILTERED_GROUP = "filtered_group"


@dataclass
class ActionResult:
    """Structured result from action execution."""

    success: bool
    message: str | None = None
    broadcast: str | None = None
    data: dict[str, Any] = field(default_factory=dict)


@dataclass
class SceneActionResult:
    """Result of a scene-based social action check."""

    success: bool
    action_key: str
    difficulty: int
    message: str | None = None
    interaction_id: int | None = None
    action_request_id: int | None = None
    check_outcome: str | None = None


@dataclass
class ActionContext:
    """Mutable execution context passed to enhancement sources.

    Sources can read and modify anything here. The action's ``execute()``
    decides what to do with the modifications.

    Attributes:
        action: The action being executed.
        actor: The character performing the action, or ``None`` for
            account-authorized actions with no character context.
        target: Optional target of the action, as dispatched. NOT rewritten
            when an intent flow redirects the target — read
            ``kwargs["target"]`` for the live value (#3418).
        kwargs: The action's keyword arguments — enhancements can modify these.
        scene_data: Full scene state access.
        modifiers: Unstructured modifier bag — actions interpret specific keys.
            E.g. a combat action reads ``modifiers["check_bonus"]``.
        post_effects: Callables run after execution, each receiving the context.
        result: Set after execution completes.
    """

    action: Action
    actor: ObjectDB | None
    target: ObjectDB | None
    kwargs: dict[str, Any]
    scene_data: SceneDataManager

    modifiers: dict[str, Any] = field(default_factory=dict)
    post_effects: list[Callable[[ActionContext], None]] = field(default_factory=list)
    result: ActionResult | None = None


@dataclass
class ActionAvailability:
    """Result of checking whether an action is available."""

    action_key: str
    available: bool
    reasons: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class PersonaMenuCondition:
    """One condition a Rally may name: its template id and what an observer reads (#3771)."""

    id: int
    name: str
    stage_name: str | None


@dataclass(frozen=True)
class PersonaMenuItem:
    """One persona-menu entry: can the viewer use it on this persona now, and if not, why."""

    key: str
    label: str
    group: str  # PersonaMenuGroupKey
    available: bool
    reason: str = ""
    # The conditions the ``rally`` item offers (#3771); empty on every other item.
    # Empty on that item too when it is the combat Rally, which takes none.
    conditions: tuple[PersonaMenuCondition, ...] = ()


@dataclass(frozen=True)
class PersonaMenuGroup:
    """A persona-menu group and, when it has nothing to offer, the line saying why."""

    key: str  # PersonaMenuGroupKey
    empty_state: str = ""


@dataclass(frozen=True)
class PersonaMenu:
    """Everything the persona menu shows for one viewer and one target persona (#4030)."""

    persona: Persona
    is_self: bool
    scene: Scene | None
    viewer_persona: Persona | None
    items: list[PersonaMenuItem]
    groups: list[PersonaMenuGroup]
    scene_actions: list[PlayerAction]
    notice: str = ""
    # Owner-only (#5181): the viewer has an Anima ritual set up and has not performed it in
    # this scene, so the menu offers "Anima ritual" against this persona.
    anima_ritual_available: bool = False


@dataclass(frozen=True)
class ActionRef:
    """Typed, round-trippable dispatch reference echoed back by clients.

    This is the ONLY piece serialized over the wire. All identifying ids are
    optional; the relevant one(s) are populated per backend.

    - CHALLENGE: challenge_instance_id + approach_id
    - COMBAT (technique): technique_id
    - COMBAT (clash contribution): clash_id + clash_action_slot
    - REGISTRY: registry_key
    - WORLD_INTERACTION: application_id + target_object_id

    WORLD_INTERACTION backend (#2503)
    ----------------------------------
    A bare-object affordance surfaced by ``get_available_actions`` with no
    ``ChallengeInstance`` yet (``challenge_instance_id`` / ``resolved_challenge_instance``
    are ``None`` on the source ``AvailableAction``). ``application_id`` and
    ``target_object_id`` are both stable *before* any instance exists — they identify
    the ``Application`` and the ``ObjectDB`` the affordance is about, which is enough
    for the dispatcher to re-validate (recomputing ``get_available_actions`` and
    matching on this pair) and then mint a ``ChallengeInstance`` via
    ``instantiate_challenge(resolved_default_template, location, target_object)``
    before resolving through the unchanged ``resolve_challenge`` path. Never carries
    ``challenge_instance_id`` — that field stays ``None`` for this backend by
    construction (there is nothing to mint against yet at ref-build time).

    COMBAT ActionRef encoding
    -------------------------
    Two mutually exclusive COMBAT variants:

    1. Technique declaration: ``technique_id`` is set, ``clash_id`` / ``clash_action_slot``
       are ``None``.  Used by the normal round-declaration path.  ``action_slot`` is a
       ``CombatActionSlot`` value naming which round-action slot the technique fills:
       ``"focused"`` (the actor's primary action) or ``"passive-physical"`` /
       ``"passive-social"`` / ``"passive-mental"`` (the per-arena passive slots).  The
       frontend dispatches the focused action and each passive as separate calls; the
       backend reads-merges them onto one row by ``action_slot``.  Absent ``action_slot``
       defaults to ``FOCUSED``.

    2. Clash contribution: ``clash_id`` + ``clash_action_slot`` are both set,
       ``technique_id`` is ``None``.  A future dispatcher reads these two fields to
       route to ``declare_clash_contribution``.  ``clash_action_slot`` is a
       ``ClashActionSlot`` string value (``"FOCUSED"`` or ``"PASSIVE"``).

    Reversibility contract
    ----------------------
    A future dispatch handler can recover ``(clash_id, action_slot)`` from this ref
    via ``ref.clash_id`` and ``ref.clash_action_slot``.  No encoding/decoding step
    needed — the ids are stored as plain ints/strings.
    """

    backend: ActionBackend
    challenge_instance_id: int | None = None
    approach_id: int | None = None
    technique_id: int | None = None
    registry_key: str | None = None
    clash_id: int | None = None
    clash_action_slot: str | None = None
    action_slot: str | None = None
    # Non-ObjectDB target pk for REGISTRY actions that operate on non-ObjectDB models
    # (e.g. move_to_position uses position_id to identify the target Position).
    position_id: int | None = None
    # Blueprint pk for set_the_stage: identifies which PositionBlueprint to instantiate.
    blueprint_id: int | None = None
    # PositionFeature pk for perform_stunt (#4675): which feature in her place is used.
    feature_id: int | None = None
    # WORLD_INTERACTION (#2503): identifies the Application + target ObjectDB for a
    # bare-object affordance that has no ChallengeInstance yet. Both ints are stable
    # before any instance is minted.
    application_id: int | None = None
    target_object_id: int | None = None
    # The face a web client names instead of ``target_object_id`` for a character whose
    # number would say who is under it (#5403).
    target_persona_id: int | None = None

    def _validate_combat(self) -> None:
        """Validate the COMBAT-backend invariants (technique vs clash, passive slots)."""
        has_technique = self.technique_id is not None
        has_clash = self.clash_id is not None and self.clash_action_slot is not None
        if not has_technique and not has_clash:
            msg = "COMBAT ActionRef requires either technique_id or (clash_id + clash_action_slot)"
            raise ValueError(msg)
        if has_technique and has_clash:
            msg = "COMBAT ActionRef must not set both technique_id and clash_id"
            raise ValueError(msg)
        passive_slots = {
            CombatActionSlot.PASSIVE_PHYSICAL,
            CombatActionSlot.PASSIVE_SOCIAL,
            CombatActionSlot.PASSIVE_MENTAL,
        }
        if self.action_slot in passive_slots and self.technique_id is None:
            msg = "Passive COMBAT ActionRef requires technique_id"
            raise ValueError(msg)

    def __post_init__(self) -> None:
        if self.backend == ActionBackend.CHALLENGE and self.challenge_instance_id is None:
            msg = "CHALLENGE ActionRef requires challenge_instance_id"
            raise ValueError(msg)
        if self.backend == ActionBackend.COMBAT:
            self._validate_combat()
        if self.backend == ActionBackend.REGISTRY and self.registry_key is None:
            msg = "REGISTRY ActionRef requires registry_key"
            raise ValueError(msg)
        if self.backend == ActionBackend.SCENE_ADAPTIVE and not self.registry_key:
            msg = "SCENE_ADAPTIVE ActionRef requires registry_key"
            raise ValueError(msg)
        if self.backend == ActionBackend.WORLD_INTERACTION and (
            self.application_id is None
            or (self.target_object_id is None and self.target_persona_id is None)
        ):
            msg = "WORLD_INTERACTION ActionRef requires application_id and target_object_id"
            raise ValueError(msg)


@dataclass
class DispatchResult:
    """Result of a ``dispatch_player_action`` call.

    ``deferred`` is True when the action was recorded as a round declaration
    (waiting for ``resolve_round`` to resolve it) rather than executed immediately.
    ``backend`` identifies which pipeline handled the dispatch.
    ``detail`` carries the immediate result object when ``deferred`` is False:
    - CHALLENGE → ``ChallengeResolutionResult``
    - REGISTRY  → ``ActionResult``
    - WORLD_INTERACTION → ``ChallengeResolutionResult`` (mints then resolves; #2503)
    - COMBAT (deferred) → None (deferred; resolved later by resolve_round)
    - CHALLENGE (deferred) → None (deferred; resolved later by resolve_round)
    """

    backend: ActionBackend
    deferred: bool
    detail: ChallengeResolutionResult | ActionResult | None = None


@dataclass
class PlayerAction:
    """Homogeneous descriptor for a single player-actionable action.

    Emitted by the merged availability service across challenge/combat/registry
    backends. Carries model instances (not bare PKs) per project convention;
    only ActionRef holds primitive ids for wire serialization.

    ``check_type`` is present for most actions — it is the unifying resolution
    anchor resolved per-backend before this descriptor is constructed.  For
    clash-contribution actions, ``check_type`` is ``None`` because the check
    type is determined by the technique the PC selects at declaration time, not
    at opportunity-surfacing time.

    ``action_template`` is optional: present for combat techniques, registry
    templates, and override challenge approaches; None for plain
    check_type-direct challenge approaches and clash contributions.

    When ``action_template`` is present, ``PlayerAction.check_type`` remains
    authoritative; ``action_template.check_type`` may differ for override approaches.
    """

    # --- required fields (no defaults) ---
    backend: ActionBackend
    display_name: str
    ref: ActionRef

    # --- optional fields (with defaults) ---
    # None for clash contributions: technique chosen at declaration time determines the check.
    check_type: CheckType | None = None
    action_template: ActionTemplate | None = None
    description: str = ""
    check_card: CheckCard | None = None
    prerequisite_met: bool = True
    prerequisite_reasons: list[str] = field(default_factory=list)

    # Targeting / enhancement descriptors for the frontend.
    # ``target_spec=None`` means a self-action; otherwise it describes the
    # entity-type axis plus cardinality and filters. ``enhancements`` reuses
    # the existing ``AvailableEnhancement`` shape from scenes/action_availability.
    target_spec: TargetSpec | None = None
    enhancements: tuple[AvailableEnhancement, ...] = ()

    # Physical/social/mental arena (set from the technique for combat actions;
    # None when no backend supplies one yet — non-magical actions classify later).
    action_category: ActionCategory | None = None

    # Technique reach for combat actions (TechniqueReach value string: "same" /
    # "adjacent" / "any"). None for non-combat actions. Carried so the frontend
    # can pre-filter selectable targets by position before declaring.
    reach: str | None = None

    # Guardian-declaration flavor for combat cast techniques (#2207):
    # PROTECTIVE_FLAVOR_BARRIER / _BLINK / _REDIRECT (world.magic.services.targeting),
    # or None when the technique carries no protective reactive-trigger handler (or
    # for non-combat actions). Lets the frontend Guard panel offer only techniques
    # that actually protect a ward.
    protective_flavor: str | None = None

    # Flat reactive anima fee of the protective condition (#3573); None when not
    # protective. Resolved alongside protective_flavor from the same
    # protective_condition_and_flavor traversal (world.magic.services.targeting) so
    # the frontend Guard panel can show the fee before the guardian commits to it.
    reactive_anima_cost: int | None = None

    # Which cast-position input (if any) the technique's effects consume:
    # "pair" (origin+destination), "single" (destination only), or "none" (default).
    # Carried so the frontend knows whether to prompt for battlefield position(s)
    # before declaring a combat cast (#2206).
    position_target_shape: str = "none"

    # Whether this entry represents a movement option, including blocked crossings.
    is_movement: bool = False

    # Soulfray + fury declaration context for combat cast techniques (#1543).
    # None/empty for non-cast actions; populated by _combat_actions for casts.
    soulfray_warning: SoulfrayWarning | None = None
    available_fury_tiers: tuple[FuryTierOption, ...] = ()
    eligible_fury_resonances: tuple[FuryResonanceOption, ...] = ()
    # #5231: the resonances a cast may be worked in, as the combat declaration lists them;
    # empty for non-cast actions. The picker sends the choice as ``preferred_resonance_id``.
    cast_resonance_options: tuple[CastResonanceOption, ...] = ()
    # Runtime stats and cost the cast card shows (#4799); None for non-cast actions.
    cast_preview: CastPreview | None = None
    # #4154: the volatile objects in the fight's room this cast can be aimed at, as "Set off"
    # rows: the technique grants a capability with an Application on the object's volatile
    # property and its reach covers the object's spot. The picker sends the chosen
    # ``object_id`` back as ``volatile_object_target_id``. Empty for any other action.
    volatile_object_options: tuple[VolatileCastTarget, ...] = ()
    # #4154: the object a challenge or world-interaction action is aimed at (an ObjectDB pk), so
    # the combat screen can tell a "Set off" action from any other by the volatile object it
    # names, whichever backend carries it. None for any action with no object.
    target_object_id: int | None = None
    # Set for a web client in place of ``target_object_id`` when that number would say who is
    # under a face (``actions.target_resolution.named_by_face``, #5403).
    target_persona_id: int | None = None

    # #4098: a readied Audere ultimate (only ever a COMBAT action)
    is_ultimate: bool = False

    # #5026: a weapon technique, cast into a Strike from its "Enchant with" row and never
    # declared on its own; with the damage types its profiles add ("fire").
    enchants_strike: bool = False
    enchant_damage_types: tuple[str, ...] = ()

    # #5436: a technique tagged Mend. Aimed at an ally, the combat screen lists the ally's
    # wounds so the healer names the one it mends.
    mends: bool = False


class ActionInterrupted(Exception):
    """Raised when a trigger stops an action's intent event."""

    def __init__(self, reason: str) -> None:
        self.reason = reason
        super().__init__(reason)


class EnhancementSource:
    """Mixin for models that can be ActionEnhancement sources.

    Source models (techniques, distinctions, conditions) inherit this mixin
    to participate in the enhancement system. Sources only answer one question:
    "does this actor have me right now?" The *effect* of the enhancement lives
    on the ``ActionEnhancement`` record's ``effect_parameters``, not here.

    Example::

        class Distinction(EnhancementSource, SharedMemoryModel):
            name = models.CharField(max_length=100)

            def should_apply_enhancement(self, actor, enhancement):
                return CharacterDistinction.objects.filter(
                    character=actor, distinction=self,
                ).exists()
    """

    def should_apply_enhancement(
        self,
        actor: ObjectDB,
        enhancement: ActionEnhancement,
    ) -> bool:
        """Return True if this source's enhancement applies to actor right now.

        Called for involuntary enhancements to filter which ones activate.
        Voluntary enhancements skip this check — the player chose them.
        """
        raise NotImplementedError


@dataclass
class WeightedConsequence:
    """A Consequence with its effective weight for a specific pool.

    Uses 'weight' attribute name so select_weighted() and filter_character_loss()
    can read it via getattr(item, "weight").
    """

    consequence: Consequence
    weight: int
    character_loss: bool  # forwarded from consequence for filter_character_loss()

    @property
    def outcome_tier(self) -> CheckOutcome:
        return self.consequence.outcome_tier

    @property
    def label(self) -> str:
        return self.consequence.label

    @property
    def pk(self) -> int | None:
        return self.consequence.pk


def _entry_to_weighted(entry: ConsequencePoolEntry) -> WeightedConsequence:
    """Convert a single ConsequencePoolEntry to a WeightedConsequence.

    Uses weight_override when set; falls back to the consequence's own weight.
    """
    consequence = entry.consequence
    weight_override = entry.weight_override
    return WeightedConsequence(
        consequence=consequence,
        weight=weight_override if weight_override is not None else consequence.weight,
        character_loss=consequence.character_loss,
    )


@dataclass
class StepResult:
    """Outcome of a single resolution step."""

    step_label: str
    check_result: CheckResult
    consequence_id: int | None  # PK of selected Consequence (None for no-op)
    consequence_pool_id: int | None = None  # Pool used to select this consequence, if any
    applied_effect_ids: list[int] | None = None  # PKs of created instances, None until applied
    was_rerolled: bool = False
    # #4418: the roll the wheel shows when it is not ``check_result``. A resisted action's
    # ``check_result`` is the resister's roll mirrored to the actor's side (it drives the
    # consequence pool); this is the resister's own roll, on their own chart.
    rolled_check_result: CheckResult | None = None
    # The sheet that rolled this step when it is not the action's initiator: a resisted
    # action's resister (a character sheet shares its character's primary key). ``None``
    # means the initiator rolled.
    roller_sheet_id: int | None = None
    # The ids of the pool rows whose condition nobody has discovered yet; the wheel and
    # the card show them without a label.
    hidden_consequence_ids: frozenset[int] = frozenset()


@dataclass
class PendingActionResolution:
    """State of an in-progress action template resolution."""

    template_id: int
    character_id: int
    target_difficulty: int
    resolution_context_data: dict[str, int | None]

    current_phase: str  # ResolutionPhase value
    gate_results: list[StepResult] = field(default_factory=list)
    main_result: StepResult | None = None
    context_results: list[StepResult] = field(default_factory=list)

    awaiting_confirmation: bool = False
    awaiting_intervention: bool = False
    intervention_options: list[str] = field(default_factory=list)
    # Roller-side check bonus (effort + specialization etc.), carried so the
    # resume path can re-apply it after a confirmation pause.
    extra_modifiers: int = 0
    # EffortLevel string value, or None for no-effort checks (#3066). Threaded
    # straight into perform_check's own effort_level parameter rather than
    # pre-folded into extra_modifiers, so it also drives perform_check's
    # check-based development-point accrual (#3039). Carried the same way as
    # extra_modifiers so a paused GATED pipeline's resume still applies it.
    effort_level: str | None = None
    # Skill terms the main check adds at call time (#4450), carried like
    # extra_modifiers so a paused GATED pipeline's resume rolls the same terms.
    extra_traits: tuple[ExtraTraitTerm, ...] = ()
    # The modifier breakdown the caller gathered for the main check, carried like
    # extra_traits so a paused GATED pipeline's resume rolls with the same one.
    breakdown: ModifierBreakdown | None = None
    # Tiers the main check's result is lifted after it lands (#5381: 1 when the roller
    # spent a reverie), carried like extra_modifiers so a paused GATED pipeline's resume
    # lifts the same roll. 0 lifts nothing.
    outcome_lift: int = 0
    # Once-only condition instances whose terms are folded into ``extra_modifiers`` but
    # whose roll has not happened yet (#4584). Set by the scene sites when the resolution
    # paused before its main check; the resume spends them right after that check rolls.
    contributing_condition_ids: tuple[int, ...] = ()


@dataclass(frozen=True)
class TargetFilters:
    """Boolean filter flags applied client-side to candidate targets."""

    in_same_scene: bool = False
    exclude_self: bool = False
    must_be_conscious: bool = False


@dataclass(frozen=True)
class TargetSpec:
    """Describes what a targeted action accepts as its target.

    ``cardinality`` is the existing ``TargetType`` enum (SINGLE / AREA /
    FILTERED_GROUP); self-actions have ``target_spec=None`` on
    ``PlayerAction`` rather than ``cardinality=SELF``.
    """

    kind: TargetKind
    cardinality: TargetType
    filters: TargetFilters


@dataclass(frozen=True)
class CastPreview:
    """What a combat cast would run at for this character right now (#4799).

    Runtime intensity and control (the engagement's process modifiers, identity and
    social safety included) and the anima cost they make, all computed server-side.
    """

    intensity: int
    control: int
    effective_anima_cost: int
    #: #5018: her gift's substance here: the conjuring this cast makes and its power line,
    #: and any surroundings restriction it fails. Shown under the cost.
    surroundings: tuple[SurroundingsLine, ...] = ()
    #: #5397: the Soulfray stage this cast would leave her in (a cast that costs more anima than
    #: she has starts Soulfray), else the stage she is in now; None when she has none.
    soulfray_warning: SoulfrayWarning | None = None


@dataclass(frozen=True)
class FuryTierOption:
    """One selectable Fury tier for the declaration picker (#1543, #4738).

    A tier is a preset amount of control surrendered for the rest of the engagement.
    ``id`` is the FuryTier PK sent as ``fury_commitment_id``. ``full_intensity`` is the most
    the trade can buy (the highest authored degree share) with no strength scaling, computed
    server-side.
    """

    id: int
    name: str
    depth: int
    control_surrendered: int
    is_berserk: bool
    full_intensity: int


@dataclass(frozen=True)
class FuryResonanceTierIntensity:
    """The most one Fury tier can buy at this resonance's strength (#4738, #5124)."""

    tier_id: int
    full_intensity: int


@dataclass(frozen=True)
class FuryResonanceOption:
    """One resonance the character can give in to, for the fury declaration picker (#5124).

    ``id`` is the Resonance PK sent as ``fury_resonance_id``.
    ``strength_name`` is its kindled strength's name (the word the player reads).
    ``control_check_name`` is the player name of the control roll (the configured trait).
    ``provocation_cap`` is the deepest tier depth its strength allows, pre-computed
    server-side so the client can gate tiers without a round-trip.
    ``tier_full_intensities`` carries, per tier, the full-share intensity scaled by this
    resonance's strength, so the preview never does tuning math on the client.
    ``weakest_strength_name`` and ``weakest_depth_name`` say how far the weakest strength goes
    ("A faint passion goes only as far as Let it in"): its name and the deepest tier it reaches
    (blank when it reaches none).
    """

    id: int
    name: str
    provocation_cap: int
    strength_name: str = ""
    control_check_name: str = ""
    tier_full_intensities: tuple[FuryResonanceTierIntensity, ...] = ()
    weakest_strength_name: str = ""
    weakest_depth_name: str = ""
