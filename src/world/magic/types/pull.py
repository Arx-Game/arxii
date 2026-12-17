from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from decimal import Decimal
from typing import TYPE_CHECKING

from django.utils.functional import cached_property

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from world.checks.models import CheckType
    from world.checks.types import ExtraTraitTerm
    from world.combat.models import CombatEncounter, CombatParticipant
    from world.conditions.models import CapabilityType, DamageType
    from world.forms.models import CharacterForm
    from world.magic.constants import PlaceStage, PowerLineKind
    from world.magic.models import KindledStrengthTier, Resonance, Thread
    from world.magic.types.burn import BurnPartRequest, BurnPreview, SafeAmount


def involved_rooms(location_id: int | None) -> tuple[int, ...]:
    """The ``involved_objects`` of an action done from the room ``location_id``.

    The caster's room is part of every action she takes, because a SANCTUM thread anchors
    to it. Every builder of a ``PullActionContext`` (a cast, a fight turn, a social action,
    a pull picked in the panel) sets ``involved_objects`` here, so the rule lives once.
    """
    return (location_id,) if location_id is not None else ()


@dataclass(frozen=True)
class PullActionContext:
    """Context describing the action the pull would attach to (Spec A §5.4).

    Combat-context pulls supply both ``combat_encounter`` and ``participant``;
    ephemeral (RP) pulls leave both ``None``. The ``involved_*`` tuples carry
    the typed-FK pks that describe which anchors the action engages, so
    ``_anchor_in_action`` can avoid introspecting the action graph from inside
    the service layer (caller is responsible for populating them).

    ``excluded_kinds`` (#1919): when set, threads whose ``target_kind`` is in
    the set fail the anchor-in-action check **before** the
    ``_ALWAYS_IN_ACTION_KINDS`` shortcut. Social-action pulls pass
    ``frozenset({TargetKind.GIFT})`` so a GIFT thread (which is always
    in-action for casts where the technique IS the gift anchor) is rejected
    for social pulls where no gift technique is involved. Cast pulls leave
    this ``None`` (default).

    Distinct from ``actions.types.ActionContext`` — that dataclass is the
    generic action-resolver context with totally different fields.
    """

    combat_encounter: CombatEncounter | None = None
    participant: CombatParticipant | None = None
    involved_traits: tuple[int, ...] = ()
    involved_techniques: tuple[int, ...] = ()
    involved_objects: tuple[int, ...] = ()
    # The live target this pull's action is directed at (#1831). Feeds
    # ``apply_target_modulation`` in ``resolve_pull_effects``; None for
    # ephemeral / untargeted actions.
    target: ObjectDB | None = None
    # #1919: kinds excluded from the always-in-action shortcut (social pulls
    # exclude GIFT — no gift technique is the anchor of a social action).
    excluded_kinds: frozenset[str] | None = None
    # #5308: the check the action rolls. Its heaviest stat is swapped into the worth check a
    # pull rolls (``act_stat``); None when the action rolls no one check (a pull declared on
    # its own), and the worth check then uses its own stat.
    check_type: CheckType | None = None
    # #5394: the terms the action's own roll adds to ``check_type`` at call time (a magic check
    # adds its Path's stats that way, which ``check_type`` alone cannot show). Building the
    # context reads no stat: the worth check works it out from ``check_type`` and these terms
    # (``act_stat``), and only when it rolls.
    extra_traits: tuple[ExtraTraitTerm, ...] = ()

    @cached_property
    def involved_technique_closure(self) -> frozenset[int]:
        """``involved_techniques`` plus their transitive prerequisites (#4097).

        Ratified spec: a thread woven into a technique also empowers the
        techniques it is a prerequisite for (including hidden ultimates), at
        the thread's full level. ``_anchor_in_action``'s TECHNIQUE branch
        tests membership here instead of the bare ``involved_techniques``
        tuple so a prerequisite's thread carries through to what it unlocks.

        This is a ``cached_property`` on a per-call value object (not a
        SharedMemoryModel), so it is safe to memoize: it is computed once per
        ``PullActionContext`` instance, not once per thread, even though
        ``_anchor_in_action`` runs once per TECHNIQUE-kind thread in a sweep.
        Frozen dataclasses still carry an instance ``__dict__`` (no
        ``slots=True`` here), which is what ``cached_property`` writes into.
        """
        from world.magic.services.technique_prerequisites import (  # noqa: PLC0415
            prerequisite_technique_ids,
        )

        return frozenset(self.involved_techniques) | prerequisite_technique_ids(
            self.involved_techniques
        )


@dataclass(frozen=True)
class ResolvedPullEffect:
    """One resolved pull effect (per-thread × per-tier; Spec A §5.4 step 3).

    ``inactive`` flags VITAL_BONUS and RESISTANCE rows in ephemeral context —
    the cost is still paid in full but ``scaled_value`` is zeroed since there
    is no combat consumer for the bonus. CAPABILITY_GRANT is active in
    non-combat context (#2840). ``inactive_reason`` carries the player-facing
    explanation.
    """

    kind: str
    authored_value: int | None
    level_multiplier: int
    scaled_value: int | None
    vital_target: str | None
    source_thread: Thread
    source_thread_level: int
    source_tier: int
    granted_capability: CapabilityType | None
    narrative_snippet: str
    inactive: bool = False
    inactive_reason: str | None = None
    target_form: CharacterForm | None = None
    # RESISTANCE only: the damage type this resistance mitigates (null = all types) (#1580).
    resistance_damage_type: DamageType | None = None
    # CAPABILITY_GRANT only: the frozen curved magnitude (#2730). None for
    # every other kind. Computed at resolve time via grant_points_from_power.
    capability_grant_value: int | None = None
    # The thread-level multiplier before ``level_multiplier`` rounds it to the int a combat
    # row stores (0.9 at level 9). The pull preview shows this, so "authored x multiplier"
    # reads the same as the scaled value (#5123).
    level_multiplier_exact: Decimal = Decimal(1)


@dataclass(frozen=True)
class ResonancePullResult:
    """Result of ``spend_resonance_for_pull`` (Spec A §5.4 step 8)."""

    resonance_spent: int
    anima_spent: int
    resolved_effects: list[ResolvedPullEffect]
    resonance_burned: int = 0
    # #5308: the worth in percent each paying affinity's check gave this pull, keyed by
    # affinity id. Every pull effect a thread bought was scaled by its payer's worth.
    worth_by_affinity: Mapping[int, int] = field(default_factory=dict)


def pull_payer(thread: Thread, payers: Mapping[int, Resonance] | None) -> Resonance:
    """The resonance that pays for ``thread`` in a pull (#5123).

    The one the player picked for it (``payers`` is keyed by thread id), else the thread's
    leading resonance. A payer may be a resonance the thread holds no row for: the
    character holds it, so it pays, and it brings no perks.
    """
    if payers:
        picked = payers.get(thread.pk)
        if picked is not None:
            return picked
    return thread.resonance


@dataclass(frozen=True)
class CastPullDeclaration:
    """A paid thread pull declared with a cast, a clash, or on its own (#768, #5066).

    The caster pulls ``threads`` at ``tier``; charged via ``spend_resonance_for_pull``
    only after the cast clears its soulfray/pre-cast gates. Each thread is paid by a
    resonance the caster picks for it (``payers``, keyed by thread id; the thread's
    leading resonance when none is named), at the tier's cost (maintainer ruling
    2026-11-11, #5123). Every thread must pass the anchor-in-action check.
    """

    tier: int
    threads: tuple[Thread, ...]
    beseech_bonus: int = 0
    """Emergency thread-bond draw bonus (#1718): added to the single COVENANT_ROLE
    thread's effective level for this pull's multiplier only — never persisted to
    Thread.level. 0 (default) means no emergency draw was invoked."""
    burn_parts: tuple[BurnPartRequest, ...] = ()
    """The resonances the caster asks to burn on top of the pull, for strain (#4736, #5347),
    one part each with the points asked. Empty (default) means no burn. The reached amount
    is resolved at cast time, under one ceiling and one strain roll."""
    payers: Mapping[int, Resonance] = field(default_factory=dict)
    """Thread id -> the resonance paying for that thread (#5123). A thread not named here
    is paid by its leading resonance."""

    def payer_for(self, thread: Thread) -> Resonance:
        """The resonance paying for ``thread`` in this pull."""
        return pull_payer(thread, self.payers)

    @property
    def resonances(self) -> tuple[Resonance, ...]:
        """The distinct paying resonances of the pulled threads, in thread order."""
        seen: dict[int, Resonance] = {}
        for thread in self.threads:
            payer = self.payer_for(thread)
            seen.setdefault(payer.pk, payer)
        return tuple(seen.values())

    @property
    def burn_total(self) -> int:
        """The points asked across every burn part."""
        return sum(part.points for part in self.burn_parts)


@dataclass(frozen=True)
class PayerOption:
    """One resonance that could pay for one pulled thread, with what paying would cost (#5123).

    ``effects`` are the perks the thread would resolve with this payer and ``level_read``
    the thread level those perks are read at; both are filled by the perk lookup by payer.
    ``kindled_strength`` (#5124) is the strength tier this resonance is kindled at when the
    pull is read, or None; the effects are already read at the higher level it gives.
    ``stronger`` (#5231) is True for the one option whose kindled boost raised it to the
    strictly highest level read on this thread; a tie, or no boost, marks none.
    ``place_hint`` (#3771) is the sentence about a place that tests this resonance's affinity
    here, or blank, and ``place_hint_stage`` the stage it speaks about, or None.
    """

    resonance: Resonance
    cost: int
    balance: int
    affordable: bool
    effects: list[ResolvedPullEffect] = field(default_factory=list)
    level_read: int = 0
    kindled_strength: KindledStrengthTier | None = None
    stronger: bool = False
    place_hint: str = ""
    place_hint_stage: PlaceStage | None = None


@dataclass(frozen=True)
class ThreadPayerPreview:
    """Every resonance the character holds, as a payer option for one pulled thread."""

    thread_id: int
    options: list[PayerOption]


@dataclass(frozen=True)
class PowerPreviewLine:
    """One line of the cast panel's power preview (#5347).

    ``kind`` says what the line is for. ``label`` is the sentence the line reads as. ``value``
    is the power it adds. ``detail`` is the formula behind it when it has one (an edge's), and
    ``name`` is the resonance or affinity the line belongs to, blank for a line that has none.
    """

    kind: PowerLineKind
    label: str
    value: int
    detail: str = ""
    name: str = ""


@dataclass(frozen=True)
class PowerPart:
    """One row of a finished cast's power: what the part is called and the power it added.

    ``label`` is a short name with no comma and no aside ("Technique", "Pull", "Burned
    Cruelty", "Abyssal edge"); ``value`` is the power it adds (the technique's own is the
    rest of the total).
    """

    label: str
    value: int


@dataclass(frozen=True)
class CastPowerPreview:
    """What the cast would be worth, line by line, with every roll taken at its middle (#5347).

    ``lines`` add up to ``total``. ``primal_alone_total`` is the total if every burned point
    were moved to the cast's own resonance (``primal_alone_affinity_name`` names its affinity,
    ``primal_alone_points`` is the points moved), or None when no burned part is of another
    affinity. ``safe`` is the safe amount of the Abyss and the surplus past it, and
    ``surplus_waived`` is True in a non-lethal fight where the surplus costs nothing.
    ``corruption_percent`` is the part of an ordinary tick of corruption the cast leaves her.
    ``place_lines`` are the warnings a place that tests the cast's affinity gives, the same
    words the cast card and the pull picker read (#3771), and ``place_stage`` the stage they
    speak about, which the web colours them by. ``place_forces_abyss`` is True where a failed
    resist would force the place's Abyss into the cast, all of it past the safe margin
    (#5347), so the preview warns of it as it warns of a surplus.
    """

    lines: tuple[PowerPreviewLine, ...]
    total: int
    primal_alone_total: int | None
    safe: SafeAmount
    surplus_waived: bool
    corruption_percent: int
    primal_alone_affinity_name: str | None = None
    primal_alone_points: int = 0
    place_lines: tuple[str, ...] = ()
    place_stage: str | None = None
    place_forces_abyss: bool = False


@dataclass(frozen=True)
class PullPreviewResult:
    """Read-only preview of a resonance pull (Spec A §5.6).

    Returned by ``preview_resonance_pull`` for the pre-commit UI. Contains
    everything the client needs to render the pull panel without mutating
    any state. ``capped_intensity`` is True when the summed INTENSITY_BUMP
    across ``resolved_effects`` would exceed the highest authored
    IntensityTier threshold.
    """

    resonance_cost: int
    anima_cost: int
    affordable: bool
    resolved_effects: list[ResolvedPullEffect]
    capped_intensity: bool
    #: The burn ceiling and per-point value for the technique the pull rides (#4736);
    #: None when the preview names no technique.
    burn: BurnPreview | None = None
    #: Per pulled thread, every held resonance as a payer option (#5123).
    per_thread: list[ThreadPayerPreview] = field(default_factory=list)
    #: The cast's power line by line, its safe amount of the Abyss and its corruption (#5347);
    #: None when the preview names no technique.
    power: CastPowerPreview | None = None
