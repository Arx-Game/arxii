"""Applicable-pull computation for the unified combat UI thread-pull picker.

See docs/superpowers/specs/2026-05-23-unified-combat-ui-design.md §5.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from world.character_sheets.models import CharacterSheet
from world.magic.constants import InapplicabilityReason, TargetKind
from world.magic.models import Thread
from world.magic.models.techniques import Technique

if TYPE_CHECKING:
    from world.magic.types.pull import PullActionContext as MagicPullContext


@dataclass(frozen=True)
class PullActionContext:
    """Caller-supplied context describing the action a pull is being chosen for."""

    technique: Technique | None
    effect_type_id: int | None
    target_persona_id: int | None
    scene_id: int | None


@dataclass(frozen=True)
class ThreadApplicability:
    """Per-thread applicability row returned to the API layer."""

    thread: Thread
    applicable: bool
    reason: str | None  # InapplicabilityReason value; None when applicable


def compute_thread_applicability(
    sheet: CharacterSheet,
    context: PullActionContext,
) -> list[ThreadApplicability]:
    """Return per-thread applicability + reason for the given action context.

    Returns one row per active (non-retired) Thread owned by the character sheet.

    Current rule set (first match wins):
    - Not in this cast (#5347): with a technique in context, the context is the cast's own
      (``cast_pull_action_context``: the technique and its prerequisites, the traits its
      check rolls, the room she stands in) and a thread is applicable only when
      ``pull_anchor_refusal`` - the test the cast's charge applies - finds no reason to refuse
      it. Its reason is the one the cast would refuse with: TRAIT_NOT_ROLLED,
      ANCHORED_ON_OTHER_TECHNIQUE, ROLE_NOT_ENGAGED or LOCATION_MISMATCH. With no technique
      in context there is no cast, and only a TECHNIQUE-kind thread is inapplicable
      (ANCHORED_ON_OTHER_TECHNIQUE).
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
    cast_context = _cast_context(sheet, context.technique)
    out: list[ThreadApplicability] = []
    for thread in threads:
        applicable, reason = _check_applicability(thread, context, cast_context)
        out.append(ThreadApplicability(thread=thread, applicable=applicable, reason=reason))
    return out


def _cast_context(sheet: CharacterSheet, technique: Technique | None) -> MagicPullContext | None:
    """The context the cast of ``technique`` charges its pull against; None with no technique.

    Built once per ``compute_thread_applicability`` call by the same function the cast's charge
    uses (#5347), so the panel and the cast cannot disagree about a thread.
    """
    if technique is None:
        return None
    from world.magic.services.cast_threads import cast_pull_action_context  # noqa: PLC0415
    from world.magic.services.magic_skills import resolve_cast_check  # noqa: PLC0415

    character = sheet.character
    location = character.location
    return cast_pull_action_context(
        technique,
        resolve_cast_check(character, technique),
        location_id=location.pk if location is not None else None,
    )


def _check_applicability(
    thread: Thread,
    context: PullActionContext,
    cast_context: MagicPullContext | None,
) -> tuple[bool, str | None]:
    """Run the applicability rules for one thread. Returns (applicable, reason)."""
    from world.magic.services.resonance import pull_anchor_refusal  # noqa: PLC0415

    # Rule: not in this cast (#5347). The cast's own test, so the panel never offers a
    # thread the cast will refuse. With no technique there is no cast, and a TECHNIQUE-kind
    # thread relates to nothing.
    if cast_context is not None:
        refusal = pull_anchor_refusal(thread, cast_context)
        if refusal is not None:
            return False, refusal
    elif thread.target_kind == TargetKind.TECHNIQUE:
        return False, InapplicabilityReason.ANCHORED_ON_OTHER_TECHNIQUE.value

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
    from world.scenes.models import Persona  # noqa: PLC0415

    target_persona = Persona.objects.filter(pk=target_persona_id).first()
    if target_persona is None:
        return True
    # character_sheet is a non-null FK and character is its non-null OneToOne PK,
    # so a resolvable persona always has a character (same access as cast_services).
    target_character = target_persona.character_sheet.character

    requester_character = thread.owner.character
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
    )
    from world.relationships.models import CharacterRelationship  # noqa: PLC0415
    from world.scenes.models import Persona  # noqa: PLC0415

    target_persona = Persona.objects.filter(pk=target_persona_id).first()
    if target_persona is None:
        return True
    target_character = target_persona.character_sheet.character
    x_sheet = target_persona.character_sheet

    y_sheet = thread.target_relationship.target

    if y_sheet is None:
        return False  # a companion bond has no threaded person to have a stake in (#3575)

    if x_sheet.pk != y_sheet.pk:
        requester_character = thread.owner.character
        if not can_perceive(requester_character, target_character):
            return True

    if not _relationship_pull_would_trigger(x_sheet, y_sheet):
        return False

    bond = CharacterRelationship.objects.filter(
        source=thread.owner, target=y_sheet, is_active=True
    ).first()
    return bond is not None
