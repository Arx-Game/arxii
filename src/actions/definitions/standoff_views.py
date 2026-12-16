"""What the standoff summary reads out: the player's view, the GM's view and the public one (#4145).

Plain-text renderers of the web payloads in ``world.standoffs.services.view`` and ``gm_view``,
used by ``StandoffSummaryAction`` (``actions.definitions.standoff``). No game logic lives here.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from world.checks.text import check_head

if TYPE_CHECKING:
    from world.checks.display import CheckCard
    from world.combat.models import CombatEncounter
    from world.standoffs.services.gm_view import GMGroupView, GMStandoffView
    from world.standoffs.services.view import ApproachView, GroupView, LeverView, StandoffView

#: The verbs a player in a standoff may type, as the summary lists them.
PLAYER_VERBS = ("read", "press", "display", "terms", "fight", "share")


def _lever_suffix(levers: list[LeverView]) -> str:
    return f" ({'; '.join(lever.text for lever in levers)})" if levers else ""


def room_standoff_encounter(caller: Any) -> CombatEncounter | None:
    """The newest encounter in the caller's room that is in its standoff, if any."""
    from world.combat.models import CombatEncounter  # noqa: PLC0415
    from world.standoffs.services.state import is_in_standoff  # noqa: PLC0415

    room = caller.location
    if room is None:
        return None
    candidates = CombatEncounter.objects.filter(room=room, round_number=0).order_by("-created_at")
    return next((e for e in candidates if is_in_standoff(e)), None)


def _render_outside_view(caller: Any, encounter: CombatEncounter) -> list[str] | None:
    """The GM view for a scene GM or staff; the public summary for anyone else; None when the
    encounter has no summary."""
    from commands.utils.gm_resolution import resolve_account_or_none  # noqa: PLC0415
    from world.standoffs.services.gm_view import (  # noqa: PLC0415
        build_gm_standoff_view,
        build_standoff_summary,
    )

    # A puppeting session sets ``account``; a character played off a tenure resolves
    # through ``active_account``.
    account = caller.account or resolve_account_or_none(caller)
    is_gm = account is not None and (
        account.is_staff or (encounter.scene is not None and encounter.scene.is_gm(account))
    )
    if is_gm:
        gm_view = build_gm_standoff_view(encounter)
        if gm_view is not None:
            return render_gm_view(gm_view)
    summary = build_standoff_summary(encounter)
    if summary is None:
        return None
    lines = [f"Standoff at {summary.place}:" if summary.place else "Standoff:"]
    lines.extend(
        f"  {group.name} ({group.member_count}) - "
        + _state_words(group.state, group.morale_state, emboldened=group.emboldened)
        for group in summary.groups
    )
    if summary.participants:
        lines.append(f"In the standoff: {', '.join(summary.participants)}.")
    return lines


def _gm_profile_lines(group: GMGroupView) -> list[str]:
    """A group's cause, affiliation and drives for the GM, with what the placement edited."""
    status = f"fires: {group.cause_reason}" if group.cause_fires else "holds"
    edited = " - edited here" if group.cause_edited else ""
    lines = [f"    Cause: {group.cause} ({status}){edited}"]
    if group.cause_clock:
        lines.append(f"    {group.cause_clock}")
    if group.affiliation:
        set_here = " - set on this line" if group.affiliation_edited else ""
        lines.append(f"    Affiliation: {group.affiliation}{set_here}")
    if group.pending_prompt_id is not None:
        lines.append(
            f"    Proposal [{group.pending_prompt_id}]: {group.proposal_reason} "
            f"(gm prompt confirm, hold or override {group.pending_prompt_id})"
        )
    lines.extend(
        f"    Drive: {drive.label} ({drive.strength})"
        f"{' - edited here' if drive.edited else ''}{' - read' if drive.revealed else ''}"
        for drive in group.drives
    )
    lines.append(f"    Speaks: {', '.join(group.speaks) or 'no language'}")
    lines.extend(
        f"    Their regard: {regard.participant} {regard.label} ({regard.regard})"
        for regard in group.regards
    )
    return lines


def _progress_line(group: GroupView | GMGroupView) -> str:
    meter = group.progress
    return (
        f"    {meter['label']}: {meter['lower_label']} ({meter['low']}) "
        f"— {meter['value']} — {meter['upper_label']} ({meter['high']})"
    )


def _render_gm_group(group: GMGroupView) -> list[str]:
    """One group of the GM's view, as plain text."""
    named = " - named NPC" if group.is_named_npc else ""
    lines = [
        f"  [{group.group_id}] {group.name} ({group.member_count}){named} - "
        + _state_words(group.state, group.morale_state, emboldened=group.emboldened_bands > 0),
        *_gm_profile_lines(group),
        _progress_line(group),
    ]
    lines.extend(
        f"    Faction rule: {rule.label} (from {rule.source}){_effect_words(rule.cause_effect)}"
        f" - matches {', '.join(rule.matched_by) or 'nobody'}{' - read' if rule.revealed else ''}"
        for rule in group.faction_rules
    )
    lines.append(
        f"    Force: party {group.effective_party_force}, them {group.group_force} "
        f"(margin {group.effective_margin_percent}%)"
    )
    lines.append(
        "    Morale: " + ", ".join(f"{m.name} {m.morale} ({m.morale_state})" for m in group.members)
    )
    return lines


def _effect_words(cause_effect: str) -> str:
    """The words beside a faction rule that provokes the group or keeps it back."""
    from world.standoffs.constants import CauseEffect  # noqa: PLC0415

    if cause_effect == CauseEffect.PROVOKE:
        return " - provokes them"
    if cause_effect == CauseEffect.SUPPRESS:
        return " - keeps them back"
    return ""


def render_gm_view(view: GMStandoffView) -> list[str]:
    """The GM's whole view of a standoff, as plain text."""
    lines = [f"Standoff at {view.place} (GM):" if view.place else "Standoff (GM):"]
    for group in view.groups:
        lines.extend(_render_gm_group(group))
    # No pipe characters: on telnet "|" starts a colour code.
    lines.append("GM: gm standoff shake <group>=<reason> (or steady)")
    return lines


def _state_words(state: str, morale_state: str, *, emboldened: bool) -> str:
    """A group's state for a reader: PROPOSED reads as open plus deciding."""
    from world.combat.morale import OpponentMoraleState  # noqa: PLC0415
    from world.standoffs.constants import StandoffGroupState  # noqa: PLC0415

    deciding = state == StandoffGroupState.PROPOSED
    words = [StandoffGroupState.OPEN.label if deciding else StandoffGroupState(state).label]
    if emboldened:
        words.append("emboldened")
    if morale_state == OpponentMoraleState.FALTER:
        words.append("faltering")
    elif morale_state == OpponentMoraleState.BREAK:
        words.append("broken")
    if deciding:
        words.append("deciding")
    return ", ".join(words)


def _render_view(view: StandoffView) -> list[str]:
    """Text lines for a ``StandoffView``: the web payload's content, as plain text."""
    lines = [f"Standoff at {view.place}:" if view.place else "Standoff:"]
    for group in view.groups:
        lines.extend(_render_group(view, group))
    # The profile is locked while you stand in a standoff, so it is not an action here.
    lines.append(f"You can: {', '.join(PLAYER_VERBS)}.")
    return lines


def _render_group(view: StandoffView, group: GroupView) -> list[str]:
    """Render one group's visible lines in the summary."""
    lines = _group_status_lines(view, group)
    lines.extend(f"    Drive: {drive.label} ({drive.strength})." for drive in group.drives)
    lines.extend(f"    {line}" for line in group.revealed_faction_rules)
    lines.extend(
        f"    You feel: {angle.text}{' (shared)' if angle.shared else ''}"
        for angle in view.angles
        if angle.group_id == group.group_id and angle.text
    )
    lines.extend(
        f"    Shared: {angle.text}"
        for angle in view.shared_angles
        if angle.group_id == group.group_id and angle.text
    )
    for approach in view.approaches:
        if approach.group_id == group.group_id and not group.ready:
            lines.extend(_render_approach(view, approach))
    lines.extend(
        f"    terms {terms.name}: {terms.description}"
        + (f" (on a critical: {terms.critical_label})" if terms.critical_label else "")
        + _lever_suffix(terms.levers)
        + _refusal_suffix(terms.refusal)
        for terms in view.terms
        if terms.group_id == group.group_id
    )
    return lines


def _group_status_lines(view: StandoffView, group: GroupView) -> list[str]:
    """A group's name and state, its progress, what it can be asked, what is read of it and its
    cause."""
    lines = [
        f"  {group.name} ({group.member_count}) - "
        + _state_words(group.state, group.morale_state, emboldened=group.emboldened)
    ]
    lines.append(_progress_line(group))
    if group.ready:
        lines.append(
            "    Choose terms."
            if any(t.group_id == group.group_id for t in view.terms)
            else "    No known terms fit. Read the group or withdraw."
        )
    if group.read_card is not None:
        lines.append(f"    read {_card_head(group.read_card)}")
    if group.hidden_count:
        lines.append(f"    There is more to read here ({group.hidden_count} unread).")
    if group.cause is not None:
        gloss = f" {group.cause_gloss}" if group.cause_gloss else ""
        lines.append(f"    Cause: {group.cause}.{gloss}")
    return lines


def _render_approach(view: StandoffView, approach: ApproachView) -> list[str]:
    """The press line(s) for one approach.

    A casting approach reads differently per technique (its skill joins the roll), so it
    prints one line per display technique; any other approach prints the single grade.
    """
    suffix = _lever_suffix(approach.levers) + _refusal_suffix(approach.refusal)
    if not approach.technique_grades:
        return [f"    press {approach.name}: {_card_head(approach.card)}{suffix}"]
    names = {t.technique_id: t.name for t in view.display_techniques}
    return [
        f"    press {approach.name} with {names[grade.technique_id]}: {_card_head(grade.card)}"
        f"{suffix}"
        for grade in approach.technique_grades
    ]


def _card_head(card: CheckCard) -> str:
    """A card's bracketed head: its check, the difficulty word and the gap."""
    return check_head(card.check_name, card.difficulty_word, card.rank_gap)


def _refusal_suffix(refusal: str) -> str:
    """A language-gated entry is listed with why it is closed (#4373)."""
    return f" - refused: {refusal}" if refusal else ""


def render_summary(caller: Any) -> str | None:
    """The standoff as the caller may see it: as a participant, a GM or an onlooker.

    A participant gets their own view. Anyone else in a room whose encounter is in its standoff
    gets the GM view when they GM that scene (or are staff), else the public summary (#4354).
    None when the caller stands at no standoff.
    """
    from actions.definitions.standoff import _standoff_participant  # noqa: PLC0415
    from world.standoffs.services.view import build_standoff_view  # noqa: PLC0415

    participant = _standoff_participant(caller)
    if participant is not None:
        view = build_standoff_view(participant.encounter, participant.character_sheet)
        if view is not None:
            return "\n".join(_render_view(view))
    encounter = room_standoff_encounter(caller)
    if encounter is None:
        return None
    lines = _render_outside_view(caller, encounter)
    return None if lines is None else "\n".join(lines)
