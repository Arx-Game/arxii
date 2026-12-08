"""Applicable-pull computation for the unified combat UI thread-pull picker.

See docs/superpowers/specs/2026-05-23-unified-combat-ui-design.md §5.
"""

import copy
from dataclasses import dataclass

from world.character_sheets.models import CharacterSheet
from world.magic.constants import InapplicabilityReason, TargetKind
from world.magic.models import Thread
from world.magic.models.techniques import Technique
from world.magic.services.resonance import _anchor_in_action, anchor_refusal_reason
from world.magic.types.pull import PullActionContext as AnchorContext


@dataclass(frozen=True)
class PullActionContext:
    """Caller-supplied context describing the action a pull is being chosen for."""

    technique: Technique | None
    effect_type_id: int | None
    target_persona_id: int | None
    scene_id: int | None
    # The kinds the action's own charge refuses (a social action's, #5363); None for any other.
    excluded_kinds: frozenset[str] | None = None


@dataclass(frozen=True)
class ThreadApplicability:
    """Per-thread applicability row returned to the API layer."""

    thread: Thread
    applicable: bool
    reason: str | None  # InapplicabilityReason value; None when applicable

    @property
    def reason_label(self) -> str | None:
        """The reason's player-facing sentence, from the enum's one label; None when applicable."""
        return InapplicabilityReason(self.reason).label if self.reason else None


def compute_thread_applicability(
    sheet: CharacterSheet,
    context: PullActionContext,
) -> list[ThreadApplicability]:
    """Return per-thread applicability + reason for the given action context.

    Returns one row per active (non-retired) Thread owned by the character sheet.

    Current rule set (first match wins):
    - The anchor rule (#5363): a thread whose anchor is not in the action is
      inapplicable. The action is the one the cast or the fight turn charges
      against (``_anchor_in_action`` over the same context the charge builds), so the
      picker and the charge cannot disagree. A TECHNIQUE thread is in the action when
      its anchor is the technique or one of its transitive prerequisites (#4097); a
      TRAIT thread when the roll uses its skill or stat. With no technique in
      context the roll is unknown, so a TRAIT thread is not judged. The reason is
      ``anchor_refusal_reason``'s, which the charge's refusal also uses.
    - COURT_LEADER_NO_STAKE: COVENANT_ROLE threads (#1831) with a target_persona_id
      in context are inapplicable when no candidate ThreadPullEffect would be
      empowered by the Court leader's signed regard for that target (leader
      indifferent, or every candidate effect's polarity mismatches the regard
      sign). No-op when no leader is resolvable — the base pull is unmodulated.
      Gated on perception: the requester must be able to perceive the target
      persona's character or this never fires (nothing leaks about the
      leader's private regard for an unperceivable target — see
      ``_court_pull_would_have_effect``).
    - RELATIONSHIP_NO_STAKE: RELATIONSHIP_TRACK threads (#1849) with a
      target_persona_id in context are inapplicable unless the live target IS
      the threaded person, or is hostile toward them, AND the owner has an
      active, mutually-consented ``CharacterRelationship`` to the threaded
      person to reward. Gated on perception for the indirect (hostile-third-party)
      case — see ``_relationship_pull_would_have_effect``.

    The following InapplicabilityReason values are defined in the enum for future
    phases but not yet wired here (their data dependencies are not yet available):
    - WRONG_AFFINITY: requires an affinity on Technique (not yet modelled).
    - ANCHOR_TARGET_NOT_PRESENT: requires scene-presence query.
    - PREREQUISITE_UNMET: requires prerequisite evaluation infrastructure.
    - THREAD_RETIRED: filtered out by the queryset below; never returned.
    """
    threads = (
        Thread.objects.filter(owner=sheet, retired_at__isnull=True)
        .select_related("resonance", "target_technique")
        .order_by("pk")
    )
    anchors = _anchor_context(sheet, context.technique, context.excluded_kinds)
    out: list[ThreadApplicability] = []
    for thread in threads:
        applicable, reason = _check_applicability(thread, context, anchors)
        out.append(ThreadApplicability(thread=thread, applicable=applicable, reason=reason))
    return out


def _anchor_context(
    sheet: CharacterSheet, technique: Technique | None, excluded_kinds: frozenset[str] | None
) -> AnchorContext:
    """The action the picker's threads are matched against: the one the charge builds.

    A fight turn is matched as the combat charge matches it, any other cast as the cast
    charge does; both builders are the charge's own, so this adds no rule of its own. With
    no technique the action is the character's room alone, plus the kinds its charge
    excludes (``excluded_kinds``, a social action's).
    """
    from world.magic.types.pull import involved_rooms  # noqa: PLC0415

    character = sheet.character
    if technique is None:
        return AnchorContext(
            involved_objects=involved_rooms(character.db_location_id),
            excluded_kinds=excluded_kinds,
        )
    from world.combat.pull_helpers import pull_action_context  # noqa: PLC0415
    from world.combat.services.movement_budget import active_combat_participant  # noqa: PLC0415
    from world.magic.services.magic_skills import resolve_cast_check  # noqa: PLC0415
    from world.magic.services.techniques import cast_pull_context  # noqa: PLC0415

    cast_check = resolve_cast_check(character, technique)
    participant = active_combat_participant(character)
    if participant is not None:
        anchors = pull_action_context(
            participant,
            encounter=participant.encounter,
            technique_id=technique.pk,
            cast_check=cast_check,
        )
    else:
        anchors = cast_pull_context(technique, cast_check, None, character.db_location_id)
    return copy.replace(anchors, excluded_kinds=excluded_kinds)


def _check_applicability(
    thread: Thread,
    context: PullActionContext,
    anchors: AnchorContext,
) -> tuple[bool, str | None]:
    """Run the applicability rules for one thread. Returns (applicable, reason)."""
    # Rule: the anchor must be in the action, by the charge's own test (see
    # ``compute_thread_applicability``). With no technique the roll is unknown, so a
    # TRAIT thread is left to the charge.
    judged = not (thread.target_kind == TargetKind.TRAIT and context.technique is None)
    if judged and not _anchor_in_action(thread, anchors):
        return False, anchor_refusal_reason(thread).value

    # Rule: Court-leader-no-stake (#1831). A COVENANT_ROLE thread's pull only
    # gets a Court-leader-regard empowerment bonus when some candidate effect's
    # polarity matches the leader's signed regard sign for the live target
    # (see court_regard_modulation). When no candidate effect would ever be
    # empowered against this target, flag the thread inapplicable so the
    # player doesn't spend resonance expecting a boost that won't happen.
    if (
        thread.target_kind == TargetKind.COVENANT_ROLE
        and context.target_persona_id is not None
        and not _court_pull_would_have_effect(thread, context.target_persona_id)
    ):
        return False, InapplicabilityReason.COURT_LEADER_NO_STAKE.value

    # Rule: relationship-no-stake (#1849). A RELATIONSHIP_TRACK thread's pull only
    # gets a relationship-bond empowerment bonus when the live target IS the
    # threaded person, or is hostile toward them, AND the owner has an active,
    # rewardable bond to the threaded person. When neither holds, flag the thread
    # inapplicable so the player doesn't spend resonance expecting a boost that
    # won't happen.
    if (
        thread.target_kind == TargetKind.RELATIONSHIP_TRACK
        and context.target_persona_id is not None
    ) and not _relationship_pull_would_have_effect(thread, context.target_persona_id):
        return False, InapplicabilityReason.RELATIONSHIP_NO_STAKE.value

    return True, None


def _court_pull_would_have_effect(thread: Thread, target_persona_id: int) -> bool:
    """Whether some candidate pull effect on ``thread`` would be Court-empowered
    against the persona identified by ``target_persona_id``.

    Returns True (don't block) when no Court leader is resolvable — the base
    pull is unmodulated in that case, so there is no "no stake" signal to give.
    Returns False only when a leader IS resolvable and every candidate effect's
    polarity mismatches the sign of the leader's regard for the target (or the
    leader is indifferent — regard 0).

    Perception gate (#1831 security fix): the leader's signed regard for a
    target is private (ADR-0033/#1717). Before any regard/polarity logic runs,
    the target persona must resolve to a character the requester can actually
    perceive (``world.conditions.services.can_perceive`` — same-location and
    not concealed-and-undetected). When the target can't be resolved, has no
    character, or isn't perceivable, this returns True (treat as applicable,
    no special reason) so nothing about the leader's regard leaks through the
    picker's inapplicability signal.
    """
    from world.conditions.services import can_perceive  # noqa: PLC0415
    from world.magic.services.pull_effects import get_pull_effects_for_thread  # noqa: PLC0415
    from world.magic.services.pull_modulation_court import (  # noqa: PLC0415
        _regard_polarity_matches,
        _resolve_court_leader_persona,
    )
    from world.magic.services.thread_rows import payer_level_read  # noqa: PLC0415
    from world.npc_services.regard import get_regard  # noqa: PLC0415
    from world.scenes.known_faces import known_persona  # noqa: PLC0415
    from world.scenes.name_search import face_reaches  # noqa: PLC0415

    requester_character = thread.owner.character
    target_persona = known_persona(target_persona_id)
    # A face not worn now is read like one nobody has (#5403).
    if target_persona is None or not face_reaches(requester_character, target_persona):
        return True
    # character_sheet is a non-null FK and character is its non-null OneToOne PK,
    # so a resolvable persona always has a character (same access as cast_services).
    target_character = target_persona.character_sheet.character

    if not can_perceive(requester_character, target_character):
        return True

    leader_persona = _resolve_court_leader_persona(thread)
    if leader_persona is None:
        return True
    regard = get_regard(leader_persona, target_persona)
    if regard == 0:
        return False

    # The player may pick any resonance the thread holds as its payer (#5123), so the thread
    # is applicable when any of them has an effect that would be empowered.
    for payer in thread.owner.character.threads.resonances_of(thread) or [thread.resonance]:
        level_read = payer_level_read(thread, payer)
        if level_read is None:
            continue
        rows = get_pull_effects_for_thread(thread, payer, min_thread_level__lte=level_read)
        if any(_regard_polarity_matches(row.regard_polarity, regard) for row in rows):
            return True
    return False


def _relationship_pull_would_have_effect(thread: Thread, target_persona_id: int) -> bool:
    """Whether a relationship-bond pull on ``thread`` would be empowered against
    the persona identified by ``target_persona_id`` (#1849).

    Returns True (don't block) when the target persona can't be resolved, has no
    character, or isn't perceivable by the owner (privacy — mirrors
    ``_court_pull_would_have_effect``'s gate). Returns False when the shared
    trigger check fails, or when the trigger holds but the owner has no active,
    mutually-consented bond to the threaded person to reward.
    """
    from world.conditions.services import can_perceive  # noqa: PLC0415
    from world.magic.services.pull_modulation_relationship import (  # noqa: PLC0415
        _relationship_pull_would_trigger,
        _thread_relationship_side,
    )
    from world.scenes.known_faces import known_persona  # noqa: PLC0415
    from world.scenes.name_search import face_reaches  # noqa: PLC0415

    target_persona = known_persona(target_persona_id)
    if target_persona is None or not face_reaches(thread.owner.character, target_persona):
        return True
    target_character = target_persona.character_sheet.character
    x_sheet = target_persona.character_sheet

    bond = _thread_relationship_side(thread)

    if bond.target_id is None:
        return False  # a companion bond has no threaded person to have a stake in (#3575)

    if x_sheet.pk != bond.target_id:
        requester_character = thread.owner.character
        if not can_perceive(requester_character, target_character):
            return True

    if not _relationship_pull_would_trigger(x_sheet, bond, x_face=target_persona):
        return False

    return bond.is_active
