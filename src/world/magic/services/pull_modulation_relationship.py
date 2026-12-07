"""Relationship-bond (RELATIONSHIP_TRACK) pull modulation: scale by the owner's
own bond strength to the thread's threaded person, when the live target IS that
person or is hostile toward them (#1849).

Deliberately different in shape from Court modulation
(`pull_modulation_court.py`): no `RegardPolarity` gate on the base term (this
rewards ANY PC-to-PC relationship investment unconditionally — rival or lover
alike — unlike Court's NPC-preference sign-matching), and a saturating curve
rather than a fixed ratio (CharacterRelationship values are unbounded, unlike
NpcRegard's 0..REGARD_MAX).

The base term is keyed on `pair_depth()` — the tie's depth summed across both sides
(#3957). Two additive, valence-aware terms (#2034) sit on top of it:

- **Fraught** — a bond that has moved BOTH the Affection and Conflict gauges (a
  love/hate dynamic) earns a bonus keyed on the smaller of the two
  (`min(affection, conflict)`). A bond lopsided entirely in one direction earns
  nothing here, no matter how large.
- **Devotion** — a bond so overwhelmingly deep its `pair_depth()` clears a
  threshold well past the base curve's own half-saturation point earns a
  second-wind bonus on the excess above that threshold.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from world.magic.constants import TargetKind

if TYPE_CHECKING:
    from evennia_extensions.models import ObjectDB
    from world.character_sheets.models import CharacterSheet
    from world.magic.models import RelationshipBondPullTuning, Thread, ThreadPullEffect
    from world.relationships.models import CharacterRelationship
    from world.scenes.models import Persona


def get_relationship_bond_pull_tuning() -> RelationshipBondPullTuning:
    """Get-or-create the relationship-bond pull tuning config singleton (pk=1)."""
    from world.magic.models import RelationshipBondPullTuning  # noqa: PLC0415

    cfg = RelationshipBondPullTuning.objects.cached_singleton()
    if cfg is None:
        cfg, _ = RelationshipBondPullTuning.objects.get_or_create(pk=1)
    return cfg


def _relationship_pull_would_trigger(
    x_sheet: CharacterSheet, side: CharacterRelationship, *, x_face: Persona | None = None
) -> bool:
    """Whether a relationship-bond pull directed at ``x_sheet`` should be
    empowered, given the thread is woven on ``side``.

    ``x_face`` is the face the target was picked by, else the one worn now. A face the
    tie does not reach never triggers, or the pull would say who is under it (#5403).

    Shared by ``relationship_bond_modulation`` and the picker's
    ``_relationship_pull_would_have_effect`` (#1849) so the trigger rule can't
    diverge between the two call sites — mirrors ``_regard_polarity_matches``'s
    role for Court modulation.

    True when:
    - the live target IS the person the tie is with (direct), or
    - the target holds an active, net-negative side toward the face the tie is about
      (indirect: X is hostile to Y). Each side is independent (#3957) —
      no reciprocity is required from Y's own side.
    """
    from world.relationships.faces import counting_side, side_holds_for  # noqa: PLC0415

    if x_sheet.pk == side.target_id:
        return side_holds_for(side, x_sheet, other_face=x_face)
    if side.target_persona is None:
        return False
    hostile = counting_side(
        x_sheet, side.target, holder_face=x_face, other_face=side.target_persona
    )
    return hostile is not None and hostile.conflict > hostile.affection


def _thread_relationship_side(thread: Thread) -> CharacterRelationship:
    """The weaver's own side from either RELATIONSHIP_TRACK or CAPSTONE FK.

    RELATIONSHIP_TRACK threads store the relationship directly via
    ``target_relationship`` (the weaver's own side, #3957); RELATIONSHIP_CAPSTONE
    threads store it via ``target_capstone.relationship``. Both point at the same
    ``CharacterRelationship``; only the FK access path differs (#2021). The side's
    ``target`` is None when the bond is with a Companion (#3575): a companion is not a
    threadable person, so the bond terms below do not apply.
    """
    if thread.target_kind == TargetKind.RELATIONSHIP_CAPSTONE:
        return thread.target_capstone.relationship
    return thread.target_relationship


#: The two kinds of thread anchored on a relationship: the tie itself and a capstone of it.
RELATIONSHIP_THREAD_KINDS: frozenset[str] = frozenset(
    {TargetKind.RELATIONSHIP_TRACK, TargetKind.RELATIONSHIP_CAPSTONE}
)


def is_relationship_thread(thread: Thread) -> bool:
    """Whether ``thread`` is anchored on a relationship, the tie itself or a capstone of it."""
    return thread.target_kind in RELATIONSHIP_THREAD_KINDS


def holds_relationship_thread_toward(
    owner_sheet: CharacterSheet, other_sheet: CharacterSheet
) -> bool:
    """Whether ``owner_sheet`` holds a live thread anchored on their own relationship toward
    ``other_sheet`` (#5381): the tie itself or a capstone of it, not retired. One query.
    The tie must reach the face ``other_sheet`` shows (``side_holds_for``, #5403).

    The thread is one the owner wove; a thread ``other_sheet`` wove toward the owner does
    not count. Read by ``world.checks.social_target.social_defense_tiers`` for the card
    Trusting, whose social checks are easier for someone its holder has such a thread with.
    """
    from django.db.models import Q  # noqa: PLC0415

    from world.magic.models import Thread  # noqa: PLC0415
    from world.relationships.faces import side_holds_for  # noqa: PLC0415

    threads = (
        Thread.objects.filter(owner=owner_sheet, retired_at__isnull=True)
        .filter(
            Q(
                target_kind=TargetKind.RELATIONSHIP_TRACK,
                target_relationship__target=other_sheet,
            )
            | Q(
                target_kind=TargetKind.RELATIONSHIP_CAPSTONE,
                target_capstone__relationship__target=other_sheet,
            )
        )
        .select_related("target_relationship", "target_capstone__relationship")
    )
    return any(side_holds_for(_thread_relationship_side(t), other_sheet) for t in threads)


def relationship_bond_modulation(
    thread: Thread,
    target: ObjectDB,
    effect_row: ThreadPullEffect,  # noqa: ARG001 (no polarity read; kept for call-site parity)
    base_scaled: int,
) -> int:
    """Empower ``base_scaled`` by the owner's own bond to the thread's threaded
    person, when the live ``target`` IS that person or is hostile toward them.

    Returns ``base_scaled`` unchanged when there is no resolvable target sheet,
    neither trigger condition holds, or the owner has no active bond to the
    threaded person.

    Three additive terms are layered on ``base_scaled`` when a bond is found
    (#2034, #3957):

    - ``bonus`` — the base term, keyed on the tie's ``pair_depth()`` (both
      sides' depth, summed).
    - ``fraught_bonus`` — a love/hate term keyed on ``min(bond.affection,
      bond.conflict)``: nonzero only when the bond has moved BOTH gauges at once.
    - ``devotion_bonus`` — a second-wind term keyed on how far ``pair_depth()``
      clears ``devotion_threshold``: nonzero only for bonds overwhelmingly deep
      enough to exceed that threshold.

    No ``can_perceive`` gate here, deliberately — mirrors ``court_regard_modulation``,
    which also has none. The privacy concern (#1849, #1831) is specific to the
    ADVISORY PICKER (`_relationship_pull_would_have_effect` / `_court_pull_would_have_effect`),
    which can be probed for free against arbitrary personas without committing to a
    cast. By the time THIS function runs, the caster has already committed a real
    technique cast against an already-resolved live target — not a free enumeration
    vector — so gating resolution too would be redundant, and Court's own resolution
    path (`court_regard_modulation`) confirms this is the established precedent.
    """
    from world.magic.services.threads import _soft_cap  # noqa: PLC0415

    x_sheet = target.character_sheet
    if x_sheet is None:
        return base_scaled

    bond = _thread_relationship_side(thread)

    if bond.target_id is None:
        return base_scaled

    if not _relationship_pull_would_trigger(x_sheet, bond):
        return base_scaled

    if not bond.is_active:
        return base_scaled

    tuning = get_relationship_bond_pull_tuning()
    depth = bond.pair_depth()
    score = tuning.coefficient * depth
    bonus = _soft_cap(score, tuning.cap, tuning.half_saturation)

    fraught_score = tuning.fraught_coefficient * min(bond.affection, bond.conflict)
    fraught_bonus = _soft_cap(fraught_score, tuning.fraught_cap, tuning.fraught_half_saturation)

    devotion_score = tuning.devotion_coefficient * max(0, depth - tuning.devotion_threshold)
    devotion_bonus = _soft_cap(devotion_score, tuning.devotion_cap, tuning.devotion_half_saturation)

    return base_scaled + bonus + fraught_bonus + devotion_bonus
