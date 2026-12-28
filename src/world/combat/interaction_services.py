"""Interaction-creation service for resolved combat actions.

When the resolve_round pipeline finishes a PC action or a clash contribution,
it creates an ACTION-mode ``Interaction`` row so the pose log can link to it.
The ``Interaction.content`` carries the **declaration label** of the action
(e.g. "Frost Bolt at Pyromancer") — not pre-rendered outcome text. Outcome
details are derived live by ``views_outcome_details`` from existing model
state (combo, conditions, vitals).

Phase 3 — combat-resolution-loop PR.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, NamedTuple

from world.checks.text import outcome_words
from world.combat.constants import ClashResolution, EncounterOutcome
from world.magic.narration import (
    fill_narration_placeholders,
    power_outcome_clause,
    render_unattributed_cast_narration,
    signature_clause,
)
from world.scenes.constants import InteractionMode, InteractionVisibility
from world.scenes.models import Interaction

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable

    from evennia.objects.models import ObjectDB

    from world.character_sheets.models import CharacterSheet
    from world.checks.types import CheckResult, ModifierBreakdown
    from world.combat.models import (
        ClashContribution,
        CombatEncounter,
        CombatOpponentAction,
        CombatParticipant,
        CombatRoundAction,
    )
    from world.combat.types import ActionOutcome
    from world.conditions.models import ConditionDamageInteraction
    from world.conditions.types import DamageInteractionResult
    from world.magic.models import FuryTier
    from world.magic.services.cast_observation import CastAudience
    from world.magic.types.power_ledger import PowerLedger
    from world.scenes.models import Persona
    from world.scenes.types import InteractionPayload


def personas_for_participants(participants: Iterable[CombatParticipant]) -> list[Persona]:
    """Batch-resolve the personas these participants present (#3787, #4802).

    One ``personas_for_sheets`` read for every participant passed, never one per
    target (no queries in a loop). Used when a single NPC action's hit can land on
    several PC participants at once, so the shared ACTION/OUTCOME rows for that action
    can record every one of them as a target. The face each presents is recorded (the
    active persona, else PRIMARY), so a masked fighter is tagged as the mask, never by
    the face behind it. A participant whose sheet has neither (legacy fixture content)
    is silently skipped, same as ``create_action_interaction``'s own resolution.
    """
    from world.scenes.services import personas_for_sheets  # noqa: PLC0415

    return list(personas_for_sheets([p.character_sheet_id for p in participants]).values())


def target_persona_for_round_action(action: CombatRoundAction) -> Persona | None:
    """The PC persona a resolved ``CombatRoundAction`` targeted, or None (#3787).

    At most one of ``focused_opponent_target``/``focused_ally_target``/
    ``volatile_object_target`` is ever populated. An object target (#4154) is no one, so
    it records no target. An opponent target is an NPC with no Persona -- that records no
    target, which is correct (there is no player behind an NPC), not a gap. An ally
    target is the face that ally presents (#4802), one read for the action's one
    target; an ally sheet with no persona at all (legacy fixture content) records
    no target, the same way ``create_action_interaction`` treats the actor.
    """
    if action.focused_ally_target_id is None:
        return None

    from world.scenes.services import personas_for_sheets  # noqa: PLC0415

    sheet_id = action.focused_ally_target.character_sheet_id
    return personas_for_sheets([sheet_id]).get(sheet_id)


def create_action_interaction(  # noqa: PLR0913 - one arg per resolved-action field recorded
    *,
    participant: CombatParticipant,
    round_number: int,
    summary_label: str,
    strain_committed: int = 0,
    strain_effective: int = 0,
    strain_power_bonus: int = 0,
    fury_committed: FuryTier | None = None,
    target_personas: list[Persona] | None = None,
) -> Interaction | None:
    """Create one ACTION-mode Interaction for a resolved action.

    Args:
        participant: The PC participant whose action resolved.
        round_number: The encounter round this resolution happened in. Currently
            informational; the Interaction itself carries timestamp via
            auto_now_add.
        summary_label: Short label for ``Interaction.content`` — the action's
            declaration text. Examples: "Frost Bolt at Pyromancer",
            "Strain commitment to Suppress vs Pyromancer".
        strain_committed: Strain the participant actually committed for this
            action. Recorded on the resulting Interaction's canonical
            ``strain_committed`` audit column. Defaults to 0 for non-clash
            actions that do not commit strain.
        target_personas: Who this action was about (#3787 Task 5) - PC personas
            only. An action with no PC target (an NPC opponent target, or no
            target at all, e.g. a flee or a clash contribution) passes None.

    Returns:
        The newly-created Interaction row, signed by the persona the participant
        presents (active persona, else PRIMARY), or ``None`` if the sheet has
        neither (legacy fixture content predating
        the create_character_with_sheet invariant — skipped silently to allow
        the resolve loop to continue without writing a pose-log link).
    """
    from world.scenes.services import personas_for_sheets  # noqa: PLC0415

    # Signed with the face the fighter presents (#4802), the same answer the combat
    # roster and the room lines use, so a masked fighter's card never names him.
    persona = personas_for_sheets([participant.character_sheet_id]).get(
        participant.character_sheet_id
    )
    if persona is None:
        # Legacy fixture content; skip Interaction creation. The action still
        # resolves; it just won't have a pose-log link.
        return None

    encounter = participant.encounter
    scene = encounter.scene  # always set since #1236; passed through to Interaction.scene

    # The round_number parameter is currently informational — it's encoded in
    # the action row that calls this, and Interaction.timestamp gives temporal
    # ordering. Kept in the signature so callers can pass it without having to
    # walk back through the action.
    del round_number

    from world.scenes.interaction_services import create_action_interaction_core  # noqa: PLC0415

    return create_action_interaction_core(
        persona=persona,
        scene=scene,
        summary_label=summary_label,
        strain_committed=strain_committed,
        strain_effective=strain_effective,
        strain_power_bonus=strain_power_bonus,
        fury_committed=fury_committed,
        target_personas=target_personas,
    )


def link_round_action(action: CombatRoundAction, interaction: Interaction) -> None:
    """Record on ``action`` the ACTION row it resolved into.

    A row that is never stored (an ephemeral scene's) leaves the link empty and keeps the
    time, which is what the turn panel reads a fight's rolls together by.
    """
    action.interaction = interaction.stored
    action.interaction_timestamp = interaction.timestamp
    action.save(update_fields=["interaction", "interaction_timestamp"])


def create_npc_action_interaction(
    *,
    opponent_action: CombatOpponentAction,
    target_label: str | None = None,
    target_personas: list[Persona] | None = None,
    push: bool = True,
) -> Interaction:
    """Create one ACTION-mode Interaction for a resolving NPC action.

    NPC opponents have no PRIMARY persona, so the interaction is authored by the
    Narrator persona (same persona used for OUTCOME narration). It anchors the
    survivability ConsequenceOutcome records (#850) created when the NPC's hit
    drives a PC toward knockout/death/wound, so those outcomes link back to a
    real pose-log row.

    The encounter's scene is always set since #1236; it is passed through to
    Interaction.scene (which remains nullable for non-combat interactions). In an
    ephemeral scene the row is held in memory and never stored (``create_interaction``).

    ``target_personas`` (#3787 Task 5) records which PC(s) this NPC action struck
    -- one shared row may need several, since an NPC action can hit multiple PC
    participants at once (see ``_resolve_npc_action``'s lazy, memoised factory).
    Written unvalidated via ``write_target_personas`` -- see that function's
    docstring for why combat's own targets skip the narrative reachability check.

    ``push=False`` leaves the row unpushed: the caller records the rolls that belong on
    it (each target's defense roll, each survivability save) and then pushes it once with
    ``push_interaction(interaction, location=encounter.room)``, so the live payload carries
    every check line.
    """
    from world.combat.narrator import get_or_create_narrator_persona  # noqa: PLC0415
    from world.scenes.interaction_services import create_action_interaction_core  # noqa: PLC0415

    threat = opponent_action.threat_entry
    content = f"{threat.name} at {target_label}" if target_label else threat.name
    narrator = get_or_create_narrator_persona()
    interaction = create_action_interaction_core(
        persona=narrator,
        scene=opponent_action.opponent.encounter.scene,
        summary_label=content,
        target_personas=target_personas,
    )
    # Delivered live like a PC's action row (#4884): since the defender's roll is
    # recorded on it, every defended blow mints this row, and a row only the refetch
    # showed would appear in the log after the fact. Its content is the action's label
    # ("Blade strike at Mira"), the counterpart of a PC's "Strike at Bandit"; the round's
    # narration of what happened is a separate OUTCOME row.
    if push:
        from world.scenes.interaction_services import push_interaction  # noqa: PLC0415

        push_interaction(interaction, location=opponent_action.opponent.encounter.room)
    return interaction


def render_action_declaration_label(
    action: CombatRoundAction, *, ally_persona: Persona | None = None
) -> str:
    """Render a one-line declaration label for an ACTION Interaction's content.

    Format: ``<TechniqueName> at <TargetName>`` for targeted attacks;
    ``<TechniqueName>`` alone when no target. Falls back to ``"passives only"``
    when ``focused_action`` is null (which the resolver normally skips, but
    surfacing a non-empty string is safer than empty content).

    ``<TechniqueName>`` is the declaring caster's own display name (#4099 fix
    round 1) — the same ``technique_display_name`` resolution the outcome
    narration uses, so the declaration and the outcome agree on what to call it
    within the same round.

    An ally target is named by the face that ally presents (#4802), never the
    character's key: ``ally_persona`` is the persona the caller already resolved
    for the card's target tag (``target_persona_for_round_action``), so the label
    and the tag agree and cost one read between them. Left out, it is resolved here.
    """
    from world.combat.constants import CombatManeuver  # noqa: PLC0415

    technique = action.focused_action
    if action.maneuver == CombatManeuver.STRIKE and action.volatile_object_target_id:
        return f"Strike at {action.volatile_object_target.key}"
    if action.maneuver == CombatManeuver.STRIKE and action.focused_opponent_target_id:
        # A basic Strike (#4858); a technique cast into it is its enchantment (#5026).
        return f"Strike at {action.focused_opponent_target.name}"
    if technique is None:
        return "passives only"

    from world.magic.services.technique_personalization import (  # noqa: PLC0415
        technique_display_name,
    )

    caster_character = action.participant.character_sheet.character
    display_name = technique_display_name(caster_character, technique)

    if action.focused_opponent_target_id is not None:
        target_name = action.focused_opponent_target.name
        return f"{display_name} at {target_name}"
    if action.focused_ally_target_id is not None:
        persona = ally_persona or target_persona_for_round_action(action)
        target_name = persona.name if persona is not None else "an ally"
        return f"{display_name} at {target_name}"
    if action.volatile_object_target_id is not None:
        from world.combat.services.detonation import volatile_target_name  # noqa: PLC0415

        object_name = volatile_target_name(action)
        return f"{display_name} at {object_name}" if object_name else display_name
    return display_name


def render_clash_contribution_label(contribution: ClashContribution) -> str:
    """Render a one-line declaration label for a clash contribution.

    Format: ``<DisplayName> → <ClashFlavor> vs <OpponentName>``.

    ``<DisplayName>`` is the caster's own display name (#4099 fix round), the same
    resolution ``render_action_declaration_label`` uses. Like that label it carries
    no price clause: whether a cast pays its price is decided only when the cast
    resolves (``use_technique``, #4099), and a ``ClashContribution`` row does not
    record that decision. The resolved contribution's own ACTION interaction
    (``commit_to_clash``) carries the clause of the price it actually paid.
    """
    from world.magic.services.technique_personalization import (  # noqa: PLC0415
        technique_display_name,
    )

    technique = contribution.technique
    clash = contribution.clash_round.clash
    flavor = clash.get_flavor_display()
    opponent_name = clash.npc_opponent.name if clash.npc_opponent_id else "?"
    caster_character = contribution.character.character
    display_name = technique_display_name(caster_character, technique)
    return f"{display_name} → {flavor} vs {opponent_name}"


def _build_tail_clauses(
    *,
    wounds: list[str],
    defeated: bool,
    dying: bool,
    knocked_out: bool,
    defeated_labels: list[str] | None = None,
) -> list[str]:
    """Collect the consequence tail clauses for a damage hit.

    ``defeated_labels`` names who fell when the line speaks of several opponents (#4842);
    without it the clause is the single-target "defeating them".
    """
    tail: list[str] = []
    if wounds:
        tail.append("leaving them " + ", ".join(wounds))
    if defeated:
        tail.append(
            f"defeating {join_labels(defeated_labels)}" if defeated_labels else "defeating them"
        )
    elif dying:
        tail.append("leaving them dying")
    elif knocked_out:
        tail.append("knocking them out")
    return tail


def _assemble_hit_line(head: str, tail_clauses: list[str], power_clause: str) -> str:
    """Compose the damage-hit narration line from its constituent parts."""
    body = head + (", " + ", ".join(tail_clauses) if tail_clauses else "")
    return f"{body} {power_clause}." if power_clause else f"{body}."


def _interaction_transition_text(interaction: ConditionDamageInteraction) -> str:
    """Describe one condition transition for damage narration."""
    if interaction.narration_snippet:
        return interaction.narration_snippet
    if interaction.removes_condition:
        return f"{interaction.condition.name} shatters"
    if interaction.applies_condition is not None:
        return f"{interaction.condition.name} transforms into {interaction.applies_condition.name}"
    return ""


def synergy_clause(interaction_result: DamageInteractionResult | None) -> str | None:
    """Compose a suffix clause for condition-damage interactions that fired.

    Returns None (no clause) when:
    - No interaction result (None).
    - Only a silent modifier applied (no condition removed or applied).

    Returns a clause when an interaction caused a condition transition
    (removal or application). If the interaction has an authored
    ``narration_snippet``, it is used; otherwise a deterministic fallback is
    composed from the condition name + interaction kind.

    When the modifier is non-zero and a transition occurred, the modifier
    percentage is appended (e.g. " (+50%)").
    """
    if interaction_result is None:
        return None

    # Only narrate transitions — a pure modifier with no removal/apply is
    # silent math (anti-spam rule, spec decision #1).
    transition_interactions = [
        i
        for i in interaction_result.fired_interactions
        if i.removes_condition or i.applies_condition is not None
    ]
    if not transition_interactions:
        return None

    clause = " — ".join(_interaction_transition_text(i) for i in transition_interactions)

    # Append the modifier if non-zero.
    if interaction_result.damage_modifier_percent != 0:
        sign = "+" if interaction_result.damage_modifier_percent > 0 else ""
        clause += f" ({sign}{interaction_result.damage_modifier_percent}%)"

    return f"— {clause}" if clause else None


class _AreaSplit(NamedTuple):
    """An area hit split per opponent: who took what, and who fell (#4842)."""

    damage: list[tuple[str, int]]
    defeated: list[str]


def _damage_by_opponent(
    *,
    outcome: ActionOutcome,
    target_label: str,
    target_opponent_id: int | None,
    opponent_labels: dict[int, str] | None,
) -> _AreaSplit | None:
    """Split an area hit's damage per opponent, the focused target first (#4842).

    Returns ``(label, damage)`` for each opponent that took damage plus the labels of those
    defeated (so the tail can say who fell, not "them"), or ``None`` when the
    line should stay one summed figure: no labels supplied (the NPC caller, which damages
    participants), a result that is not a labelled opponent's, or fewer than two distinct
    opponents hit. Several results for one opponent (one per damage profile) are added up.
    """
    from world.combat.types import OpponentDamageResult  # noqa: PLC0415

    if not opponent_labels:
        return None
    totals: dict[int, int] = {}
    fallen: set[int] = set()
    for dr in outcome.damage_results:
        if not isinstance(dr, OpponentDamageResult) or dr.opponent_id not in opponent_labels:
            return None
        totals[dr.opponent_id] = totals.get(dr.opponent_id, 0) + dr.damage_dealt
        if dr.defeated:
            fallen.add(dr.opponent_id)
    if len(totals) < 2:  # noqa: PLR2004 - one opponent is the single-target line
        return None
    ordered = sorted(totals, key=lambda oid: oid != target_opponent_id)

    def label_of(oid: int) -> str:
        return target_label if oid == target_opponent_id else opponent_labels[oid]

    return _AreaSplit(
        damage=[(label_of(oid), totals[oid]) for oid in ordered if totals[oid] > 0],
        defeated=[label_of(oid) for oid in ordered if oid in fallen],
    )


def _damage_figure(split: _AreaSplit) -> str:
    """The figures after the first opponent's name: "6 damage and Wyrm for 11 damage"."""
    first = f"{split.damage[0][1]} damage"
    rest = [f"{label} for {damage} damage" for label, damage in split.damage[1:]]
    return join_labels([first, *rest])


def _lead_and_figure(
    split: _AreaSplit | None, target_label: str, total_damage: int
) -> tuple[str, str]:
    """Who the head names and the figure after "for" (#4842).

    A split line leads with its first hurt opponent (the focused target, unless it took
    nothing) and lists each figure; otherwise the target and the one summed figure.
    """
    if split and split.damage:
        return split.damage[0][0], _damage_figure(split)
    return target_label, f"{total_damage} damage"


def _authored_head(text: str, actor_label: str, target_label: str) -> str:
    """An authored outcome line with its names, ready for the rest of the sentence."""
    line = fill_narration_placeholders(text, actor=actor_label, target=target_label)
    return line.rstrip().removesuffix(".")


def _render_no_damage_line(
    actor_label: str,
    technique_name: str,
    target_label: str,
    *,
    authored: str,
    landed: bool,
) -> str:
    """Render a targeted action that missed or landed without inflicting damage."""
    if authored:
        base = _authored_head(authored, actor_label, target_label)
    else:
        verb = "lands on" if landed else "misses"
        base = f"{actor_label}’s {technique_name} {verb} {target_label}"
    return base


def render_action_outcome_narration(  # noqa: PLR0913 - all params describe one narration; cohesive
    *,
    actor_label: str,
    technique_name: str,
    target_label: str | None,
    outcome: ActionOutcome,
    power_ledger: PowerLedger | None = None,
    price_snippet: str | None = None,
    interaction_result: DamageInteractionResult | None = None,
    hit_text: str = "",
    miss_text: str = "",
    target_opponent_id: int | None = None,
    opponent_labels: dict[int, str] | None = None,
    landed_without_damage: bool = False,
) -> str:
    """Render a one-line, deterministic outcome narration from resolved data.

    Pure function — no DB access, no randomness. Composes clauses from the
    ActionOutcome’s damage results and consequences. Absent data → omitted
    clause. Used as the content of an OUTCOME-mode Interaction authored by the
    Narrator persona.

    When ``power_ledger`` is supplied (magic-pipeline actions only), a concise
    ward/environment clause is appended to the OUTCOME line: e.g.
    "— the ward turns it aside" for a full bounce, "— it tears through the ward"
    for clean penetration, or "— the place’s resonance swells the working" for
    an environment amplification. Combo and non-magic paths pass ``None`` and
    get no clause, preserving backward compatibility.

    When ``price_snippet`` is supplied (the caster's hold carries a chosen PRICE,
    #4099), its cosmetic "— <snippet>" clause is appended alongside the others —
    the combat-narration sibling of ``render_cast_outcome_narration``'s price handling.

    When ``hit_text`` / ``miss_text`` are supplied (the technique's or threat entry's
    authored lines, #3554), the authored line replaces the HEAD sentence only:
    ``{actor}`` and ``{target}`` are filled in, then the damage figure, tail clauses
    and suffix clauses are appended exactly as for the default head. Blank means
    "use the default sentence". The untargeted branch never uses them. A full stop at the
    end of an authored line is dropped, because the sentence goes on.

    ``landed_without_damage`` is True for a technique that deals no damage and whose roll
    succeeded: it lands (or shows its ``hit_text``) and is not told as a miss.

    When ``opponent_labels`` (opponent id to player-facing name) is supplied and the
    action hit two or more opponents (an area cast, #4842), the figure is split per
    opponent: the focused target (``target_opponent_id``) first with its own total, then
    each other opponent that took damage, in result order. Without labels, or with one
    opponent hit, the line carries a single summed figure as before.

    Examples:
        "Kira’s Frost Bolt strikes the Pyromancer for 24 damage."
        "Kira’s Sweep strikes Hound for 6 damage and Wyrm for 11 damage."
        "Kira’s Frost Bolt strikes the Pyromancer for 40 damage, defeating them."
        "Kira’s Frost Bolt misses the Pyromancer — the ward turns it aside."
        "Garruk uses Guard Stance."
    """
    from world.combat.types import OpponentDamageResult  # noqa: PLC0415

    total_damage = sum(dr.damage_dealt for dr in outcome.damage_results)
    # Only opponent results carry `defeated`; participant results never do.
    defeated = any(
        isinstance(dr, OpponentDamageResult) and dr.defeated for dr in outcome.damage_results
    )
    knocked_out = any(c.knocked_out for c in outcome.damage_consequences)
    dying = any(c.dying for c in outcome.damage_consequences)
    wounds = [ct.name for c in outcome.damage_consequences for ct in c.wounds_applied]

    # No target → self/utility action.
    if target_label is None:
        if outcome.combo_used is not None:
            return f"{actor_label} unleashes {outcome.combo_used.name}."
        return f"{actor_label} uses {technique_name}."

    power_clause = power_outcome_clause(power_ledger)
    price_clause_text = signature_clause(price_snippet)
    synergy = synergy_clause(interaction_result)
    suffix_parts = [c for c in (power_clause, price_clause_text, synergy) if c]
    suffix = " ".join(suffix_parts)

    # Targeted action with no damage and no wounds → miss (or warded bounce).
    if total_damage <= 0 and not wounds:
        base = _render_no_damage_line(
            actor_label,
            technique_name,
            target_label,
            authored=hit_text if landed_without_damage else miss_text,
            landed=landed_without_damage,
        )
        return f"{base} {suffix}." if suffix else f"{base}."

    split = _damage_by_opponent(
        outcome=outcome,
        target_label=target_label,
        target_opponent_id=target_opponent_id,
        opponent_labels=opponent_labels,
    )
    lead_label, figure = _lead_and_figure(split, target_label, total_damage)
    if hit_text:
        blow = _authored_head(hit_text, actor_label, lead_label)
    else:
        blow = f"{actor_label}’s {technique_name} strikes {lead_label}"
    head = f"{blow} for {figure}"
    tail = _build_tail_clauses(
        wounds=wounds,
        defeated=defeated,
        dying=dying,
        knocked_out=knocked_out,
        defeated_labels=split.defeated if split else None,
    )
    return _assemble_hit_line(head, tail, suffix)


def render_taunt_narration(
    *,
    actor_label: str,
    target_label: str | None,
    hit_text: str = "",
) -> str:
    """One plain outcome line for an NPC taunt entry (#4737).

    A taunt deals no damage, so the damage-shaped sentence ("misses", "strikes for N")
    does not fit it. The entry's authored ``hit_narration`` fills in ``{actor}`` and
    ``{target}`` when it has one; otherwise the line is "<actor> taunts <target>." It
    never says how the target's roll went: the room gets only the generic surge line.
    """
    if hit_text and target_label is not None:
        return fill_narration_placeholders(hit_text, actor=actor_label, target=target_label)
    if target_label is None:
        return f"{actor_label} taunts."
    return f"{actor_label} taunts {target_label}."


def render_unattributed_action_narration(
    *,
    target_label: str | None,
    outcome: ActionOutcome,
    target_opponent_id: int | None = None,
    opponent_labels: dict[int, str] | None = None,
    landed_without_damage: bool = False,
) -> str:
    """Render what a concealed action *did*, with nothing that names who did it (#2734).

    The effect-only sibling of ``render_action_outcome_narration``. Concealment hides
    attribution, not the event: an observer who fails the detection roll still sees the
    blow land, they just cannot say where it came from. Pure — no DB, no randomness.

    Deliberately carries **none** of the three suffix clauses the attributed line
    appends, each of which would give the game away:

    * the price clause is the cost this caster chose for the technique — a personal
      attribution tell (#4099);
    * the power clause names "the working" / "the ward", telling an observer at this
      tier that magic was involved when the whole point is that they cannot tell;
    * the synergy clause narrates condition interplay that reads as authored magic.

    Returns ``""`` for a target-less action (a self-buff has no outward event to
    narrate); callers must skip emitting a pose on an empty string.

    Examples:
        "Corvin is struck for 24 damage."
        "Corvin is struck for 6 damage and Wyrm for 11 damage."
        "Corvin is struck for 40 damage, defeating them."
        "Something lashes at Corvin and misses."
        "Something takes hold of Corvin." (``landed_without_damage``, as in a scene)
    """
    from world.combat.types import OpponentDamageResult  # noqa: PLC0415

    if target_label is None:
        return ""

    total_damage = sum(dr.damage_dealt for dr in outcome.damage_results)
    defeated = any(
        isinstance(dr, OpponentDamageResult) and dr.defeated for dr in outcome.damage_results
    )
    knocked_out = any(c.knocked_out for c in outcome.damage_consequences)
    dying = any(c.dying for c in outcome.damage_consequences)
    wounds = [ct.name for c in outcome.damage_consequences for ct in c.wounds_applied]

    if total_damage <= 0 and not wounds:
        if landed_without_damage:
            return render_unattributed_cast_narration(target_label)
        return f"Something lashes at {target_label} and misses."

    split = _damage_by_opponent(
        outcome=outcome,
        target_label=target_label,
        target_opponent_id=target_opponent_id,
        opponent_labels=opponent_labels,
    )
    if split and split.damage:
        head = f"{split.damage[0][0]} is struck for {_damage_figure(split)}"
    else:
        head = f"{target_label} is struck for {total_damage} damage"
    tail = _build_tail_clauses(
        wounds=wounds,
        defeated=defeated,
        dying=dying,
        knocked_out=knocked_out,
        defeated_labels=split.defeated if split else None,
    )
    return _assemble_hit_line(head, tail, "")


def render_combo_finisher_narration(
    *,
    combo_name: str,
    contributor_labels: list[str],
    target_label: str | None,
    total_damage: int,
    signature_clause: str | None = None,
) -> str:
    """Render a joint finisher narration for a multi-PC combo.

    Pure function — no DB access, no randomness. Names all contributors and
    the combo, sums total damage across all contributors' outcomes, and
    appends an optional signature flourish clause.

    Examples:
        "Kira and Garruk unleash Firestorm Fusion on the Pyromancer for 85 damage."
        "Kira, Garruk and Vex unleash Storm Call on the Ogre for 120 damage — their signature move."
    """
    actors = join_labels(contributor_labels)
    if target_label is None:
        base = f"{actors} unleash {combo_name}"
    else:
        base = f"{actors} unleash {combo_name} on {target_label} for {total_damage} damage"
    if signature_clause:
        return f"{base} — {signature_clause}."
    return f"{base}."


def render_flee_outcome_narration(
    *,
    actor_label: str,
    escaped: bool,
    at_cost: bool,
) -> str:
    """Render a one-line, deterministic outcome narration for a flee attempt.

    Pure function — no DB access, no randomness. Sibling of
    ``render_action_outcome_narration`` for the flee-maneuver path (#878).
    Three cases: clean escape, escape at a cost (PARTIAL — the selected pool
    consequence landed on the way out), and failed escape.

    Examples:
        "Kira breaks away and escapes the fight."
        "Kira escapes the fight, but not unscathed."
        "Kira tries to break away but cannot escape."
    """
    if escaped and at_cost:
        return f"{actor_label} escapes the fight, but not unscathed."
    if escaped:
        return f"{actor_label} breaks away and escapes the fight."
    return f"{actor_label} tries to break away but cannot escape."


# Per-tier resolution clause for clash-outcome narration. Keys are
# ``ClashResolution`` members (str-valued TextChoices, so a raw value string
# from a resolved clash matches the same key). ``{opponent}`` is interpolated
# at render time for NPC-favored tiers.
_CLASH_TIER_CLAUSES: dict[str, str] = {
    ClashResolution.PC_DECISIVE: "resolves decisively in the casters' favor",
    ClashResolution.PC_MARGINAL: "resolves narrowly in the casters' favor",
    ClashResolution.MUTUAL: "ends in a mutual stalemate",
    ClashResolution.NPC_MARGINAL: "resolves narrowly in {opponent}'s favor",
    ClashResolution.NPC_DECISIVE: "resolves decisively in {opponent}'s favor",
    ClashResolution.ABANDONED: "is abandoned",
}


def render_clash_outcome_narration(
    *,
    flavor_label: str,
    opponent_label: str,
    resolution_tier: str,
    consequence_label: str | None = None,
) -> str:
    """Render a one-line, deterministic outcome narration for a resolved clash.

    Pure function — no DB access, no randomness. Primitives in (the caller
    extracts them from the ``ClashResolutionResult`` + its ``Clash``) so this
    stays DB-free and unit-testable like ``render_action_outcome_narration``.

    Examples:
        "The Break with the Pyromancer resolves decisively in the casters' favor."
        "The Ward with the Pyromancer resolves decisively in the Pyromancer's "
        "favor, leaving Stagger."
    """
    clause = _CLASH_TIER_CLAUSES.get(resolution_tier, "resolves").format(opponent=opponent_label)
    head = f"The {flavor_label} with {opponent_label} {clause}"
    words = outcome_words(consequence_label or "")
    if not words:
        return f"{head}."
    if words.endswith("."):
        return f"{head}. {words}"
    return f"{head}, leaving {words}."


_ENCOUNTER_OUTCOME_HEADLINES: dict[str, str] = {
    "victory": "The field falls silent — victory.",
    "defeat": "The field falls silent — the defenders lie broken.",
    "fled": "The field falls silent — the survivors have scattered.",
    "abandoned": "The encounter disperses, its ending unwritten.",
}


def join_labels(labels: list[str]) -> str:
    """Format labels as a natural-language series: "A", "A and B", "A, B and C".

    Public (not module-private) since #2642's break-celebration narration
    reuses this from services.py — the shared contributor-naming primitive.
    """
    if len(labels) <= 1:
        return labels[0] if labels else ""
    return ", ".join(labels[:-1]) + " and " + labels[-1]


def render_encounter_outcome_narration(
    *,
    outcome: str,
    active_labels: list[str],
    fled_labels: list[str],
    defeated_opponent_labels: list[str],
    won_over: list[tuple[str, str]] | None = None,
) -> str:
    """Ceremonial encounter-level OUTCOME line (#876).

    ``won_over`` is ``(name, verb)`` pairs for opponents won over rather than
    beaten down — charmed, turned or calmed (#4091 Decision 7). A field won
    over this way ends in an ordinary VICTORY line; no violence is implied.
    """
    # Fail-loud on unknown outcomes: values are the closed EncounterOutcome enum.
    clauses: list[str] = [_ENCOUNTER_OUTCOME_HEADLINES[outcome]]
    if outcome == EncounterOutcome.VICTORY:
        clauses.extend(_victory_outcome_clauses(defeated_opponent_labels, won_over, active_labels))
    elif outcome == EncounterOutcome.DEFEAT and active_labels:
        clauses.append(f"{join_labels(active_labels)} can fight no longer.")
    if fled_labels:
        clauses.append(f"{join_labels(fled_labels)} fled the field.")
    return " ".join(clauses)


def _victory_outcome_clauses(
    defeated_opponent_labels: list[str],
    won_over: list[tuple[str, str]] | None,
    active_labels: list[str],
) -> list[str]:
    """Build the clauses specific to a victory outcome."""
    clauses: list[str] = []
    if defeated_opponent_labels:
        clauses.append(f"{join_labels(defeated_opponent_labels)} will trouble no one further.")
    if won_over:
        by_verb: dict[str, list[str]] = {}
        for name, verb in won_over:
            by_verb.setdefault(verb, []).append(name)
        parts = [
            f"{join_labels(names)} {'is' if len(names) == 1 else 'are'} {verb}"
            for verb, names in by_verb.items()
        ]
        clauses.append(f"{join_labels(parts)}.")
    if active_labels:
        verb = "stands" if len(active_labels) == 1 else "stand"
        clauses.append(f"{join_labels(active_labels)} {verb} victorious.")
    return clauses


def combat_roll_recorder(
    character_sheet: CharacterSheet,
    result: CheckResult,
    *,
    breakdown: ModifierBreakdown | None = None,
    tell_in: ObjectDB | None = None,  # noqa: OBJECTDB_PARAM - the room the line is told in
    is_cast: bool = False,
) -> Callable[[Interaction], None]:
    """An ``on_created`` callback that records ``result`` against the round's Interaction.

    Wraps ``record_consequence_outcome``: one ``ConsequenceOutcome`` with no pool and no
    selected consequence, carrying the roll's modifier breakdown (``breakdown``, else the one
    the result carries) and its result, linked through ``combat_interaction`` to the outcome
    line the roll printed. The sibling of ``actions.definitions.scene_checks.roll_recorder``,
    which links ``action_interaction``.

    ``tell_in`` is the room to tell: once recorded, the roll's line goes to the telnet
    sessions the row reaches there, now, so it arrives ahead of the row's own text. Leave it
    out for a row whose text already carries the roll's line.

    ``is_cast`` marks a cast's own roll, whose caller tells its spectacle to those who noticed
    the cast (#5618).
    """

    def record(interaction: Interaction) -> None:
        from world.checks.services import record_consequence_outcome  # noqa: PLC0415
        from world.checks.types import ModifierBreakdown as EmptyBreakdown  # noqa: PLC0415
        from world.mechanics.reactions import tell_recorded_rolls_to_non_web  # noqa: PLC0415

        record_consequence_outcome(
            character_sheet,
            result.check_type,
            None,
            None,
            breakdown or result.breakdown or EmptyBreakdown(),
            combat_interaction=interaction,
            summary=interaction.content[:255],
            check_result=result,
            is_cast=is_cast,
        )
        if tell_in is not None:
            tell_recorded_rolls_to_non_web(interaction, location=tell_in, immediate=True)

    return record


def broadcast_action_outcome(  # noqa: PLR0913 - keyword-only delivery options
    *,
    encounter: CombatEncounter,
    narration: str,
    audience: CastAudience | None = None,
    unattributed_narration: str = "",
    target_personas: list[Persona] | None = None,
    telnet_exclude: Iterable[ObjectDB] = (),  # noqa: OBJECTDB_PARAM - room characters
    on_created: Callable[[Interaction], None] | None = None,
) -> Interaction | None:
    """Persist a Narrator-authored OUTCOME interaction and broadcast it.

    ``on_created``, if given, is called with the Interaction once it and its target rows
    exist and before the first push, on the concealed branch too. It is the seam
    ``record_interaction`` offers under the same name.

    ``telnet_exclude`` (#4858) names characters whose telnet sessions skip this line
    because the caller tells them the same event in their own words; the web row and the
    scene log are unchanged.

    Returns the created Interaction, or None when there is no narration
    text (empty string -> nothing to say). The OUTCOME is persisted in
    the encounter's scene so it appears in the scene log on re-read;
    broadcast goes to every object in the encounter room via the existing
    interaction WebSocket payload. When the encounter has no room, the
    interaction is still persisted (durable) but not broadcast.

    In an ephemeral scene nothing is stored: the same readers are sent the same lines,
    and the returned row exists only in memory (``Interaction.is_unstored``).

    Every row also goes to the non-web (telnet/ssh) sessions it reaches as plain
    text (``send_outcome_text_to_non_web``, #3807), synchronously, right after its
    web push. Telnet is the secondary interface, but a telnet player in a fight
    still reads each outcome line the web log shows (#4640), so callers never add
    a ``room.msg_contents`` companion of their own: that would reach telnet twice
    and web sessions a second time as raw text.

    Args:
        audience: Who perceived this outcome, from ``resolve_cast_audience``
            (#2734). ``None`` -- the default, and what every non-cast caller
            passes -- keeps the room-wide broadcast byte-identical to its
            pre-#2734 behaviour. A concealed audience instead fans the outcome
            out as up to three PERCEIVED_ONLY poses, one per attribution tier,
            with no observer receiving more than one. Mirrors
            ``scenes.cast_services``' ``create_cast_outcome_pose``.
        unattributed_narration: The same event with nothing that names who did
            it, from ``render_unattributed_action_narration``. Concealment hides
            attribution, not the event, so this is what the lower two tiers read.
            Empty means the working left nothing to perceive, and those tiers get
            no pose at all.
        target_personas: Who this outcome was about (#3787 Task 5) - PC personas
            only, recorded on the top-tier row only (see the "Concealed" branch
            below for why the lower tiers never get one). Attached with
            ``write_target_personas`` directly, NOT via ``create_interaction``'s
            own validated ``target_personas`` kwarg: that kwarg runs
            ``persona_can_receive``, which answers a live-presence "is this
            persona standing somewhere this pose reaches" question anchored on
            the WRITER's own location (the Narrator persona here, whose
            character is never physically placed in any encounter room) with a
            room-heard fallback to ``scene.location`` -- and a Battle-backed
            encounter's scene is created with ``location=None`` by construction
            (``Battle.save()``, ``world/battles/models.py``), so that check
            would raise ``UnreachableError`` for every targeted action in every
            Battle-scale fight, not merely an occasional edge case. Combat's own
            targets are already governed by the encounter's own targeting rules
            (see ``write_target_personas``'s docstring), so this call skips that
            check entirely rather than let a purely cosmetic attribution feature
            crash round resolution.
    """
    if not narration:
        return None

    from world.combat.narrator import get_or_create_narrator_persona  # noqa: PLC0415
    from world.scenes.interaction_services import (  # noqa: PLC0415
        _broadcast_to_location,
        _build_interaction_payload,
        create_interaction,
        send_outcome_text_to_non_web,
        write_target_personas,
    )

    narrator = get_or_create_narrator_persona()
    concealed = audience is not None and audience.concealed
    interaction = create_interaction(
        persona=narrator,
        content=narration,
        mode=InteractionMode.OUTCOME,
        scene=encounter.scene,
        receivers=audience.full if concealed else None,
        visibility=(
            InteractionVisibility.PERCEIVED_ONLY if concealed else InteractionVisibility.DEFAULT
        ),
    )
    if target_personas and not concealed:
        # Non-concealed only (#3787 Task 5 + ADR-0170): the concealed tiers below
        # (_emit_tier's vague/effect_only poses) deliberately record no target at
        # all, and the top-tier concealed row here is skipped too -- audience.full
        # is who could pin the CASTER's identity, which is a different question
        # from who the blow landed on, so a struck PC is not guaranteed to be a
        # member of it and naming them here would be no more principled than
        # naming them on the lower tiers.
        write_target_personas(interaction, target_personas)
    if on_created is not None:
        on_created(interaction)

    room = encounter.room
    if room is None:
        return interaction

    def _payload(source: Interaction) -> InteractionPayload:
        return _build_interaction_payload(
            interaction_id=source.pk,
            persona=narrator,
            content=source.content,
            mode=source.mode,
            timestamp=source.timestamp.isoformat(),
            scene_id=source.scene_id,
            interaction=source,
        )

    if not concealed:
        _broadcast_to_location(room, _payload(interaction))
        # Synchronous, right after the synchronous web push (#4091 fix round 4):
        # deliver_outcome_interaction would defer BOTH channels to on_commit,
        # landing the OUTCOME line after the aftermath digest that
        # complete_encounter pushes immediately. _broadcast_to_location only
        # reaches webclient sessions with the structured payload, so this adds
        # the plain-text line for non-web sessions only -- nothing twice.
        send_outcome_text_to_non_web(interaction, location=room, exclude=telnet_exclude)
        return interaction

    # Concealed: deliberately NOT _broadcast_to_location. Live delivery has to match
    # the persisted receiver rows, or the scene log would hide what the WebSocket
    # already showed. push_interaction can't do it here -- it keys off the writer's
    # location, and the Narrator persona has no presence in the room.
    from world.magic.narration import render_vague_cast_narration  # noqa: PLC0415
    from world.scenes.interaction_services import _send_to_objects  # noqa: PLC0415

    _send_to_objects(_characters_for(audience.full), _payload(interaction))
    # Receiver-scoped rows: the telnet line reaches the same receivers, not the room.
    send_outcome_text_to_non_web(interaction, location=room)

    # No target_personas on either lower-tier pose: the FK drives "this pose is about
    # you" surfacing, and naming the target alongside an unattributed line re-opens the
    # attribution this tier exists to withhold (ADR-0170).
    def _emit_tier(recipients: list[Persona], content: str) -> None:
        if not recipients or not content:
            return
        tier_interaction = create_interaction(
            persona=narrator,
            content=content,
            mode=InteractionMode.OUTCOME,
            scene=encounter.scene,
            receivers=recipients,
            visibility=InteractionVisibility.PERCEIVED_ONLY,
        )
        _send_to_objects(_characters_for(recipients), _payload(tier_interaction))
        send_outcome_text_to_non_web(tier_interaction, location=room)

    _emit_tier(audience.vague, render_vague_cast_narration(unattributed_narration))
    _emit_tier(audience.effect_only, unattributed_narration)

    return interaction


def _characters_for(personas: list[Persona]) -> list[ObjectDB]:  # noqa: OBJECTDB_PARAM
    """The characters behind these personas, for direct WebSocket delivery.

    Skips personas whose sheet has no character object rather than failing the
    whole broadcast for one unbacked persona.
    """
    characters = []
    for persona in personas:
        character = persona.character_sheet.character
        if character is not None:
            characters.append(character)
    return characters
