"""Cast-time effects of the thread perks held on a technique's thread (#4458, was #1582).

When a character casts a technique whose active TECHNIQUE-kind Thread holds perks, every
ACTIVE perk's payload applies on top of the technique's own payload. Two perks on one thread
both reach the cast:

- ``flat_intensity_delta`` adds up and folds into the resolved cast intensity at the power
  computation, exposed via :func:`perk_intensity_delta`, which both cast paths add to
  ``use_technique(power_intensity_bonus=...)`` (so it flows through the PowerLedger into the
  effective intensity used for damage + conditions).
- ``ThreadPerkAppliedCondition`` rows apply through the SAME
  :func:`world.magic.services.condition_application.apply_technique_conditions` seam the
  technique's own conditions use, exposed via :func:`apply_perk_conditions`. No parallel apply
  path.

``ThreadPerkDamageProfile`` rows are applied at the combat damage seam via
:func:`perk_damage_profiles`, consumed by ``CombatTechniqueResolver._apply_damage``, which
appends them to the technique's own before resolving damage. There is no cast-time damage seam
(standalone casts deal no damage).

The cosmetic "- <snippet>" clause of the cast line is :func:`resolve_perk_snippet`, shared by
the non-combat cast pose (``world/scenes/cast_services.py``) and the combat OUTCOME narration
(``pc_broadcast``). It is the staff ``narrative_snippet`` of the costliest perk, never the
player's own text, because the whole room reads it.

A perk is active under the rule in ``world.magic.services.perks``; a refunded, inactive or
retired-thread perk adds nothing. The thread is found through the cached ``character.threads``
handler (no query); the held rows and each payload are read fresh, so a buy or refund shows on
the next cast.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from world.conditions.consent import NudgeOffer
from world.conditions.constants import NudgeSource
from world.magic.constants import TargetKind
from world.magic.models.perks import ThreadPerkAppliedCondition, ThreadPerkDamageProfile
from world.magic.services.condition_application import apply_technique_conditions
from world.magic.services.perks import active_perk_holdings

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from world.conditions.types import AppliedConditionResult
    from world.magic.models.perks import ThreadPerk, ThreadPerkHolding
    from world.magic.models.techniques import Technique


def _active_holdings(character, technique: Technique) -> list[ThreadPerkHolding]:
    """The active perk holdings on the character's thread for ``technique``, or ``[]``.

    The thread comes from the cached ``character.threads`` handler, never a fresh query; a
    technique with no live thread costs no query at all. A thread with perks costs one query for
    its held rows (two more when a held perk needs resonance points).
    """
    thread = next(
        (
            t
            for t in character.threads.all()
            if (
                t.target_kind == TargetKind.TECHNIQUE
                and t.target_technique_id == technique.pk
                and t.retired_at is None
            )
        ),
        None,
    )
    if thread is None:
        return []
    return active_perk_holdings(thread)


def perk_intensity_delta(character, technique: Technique) -> int:
    """Return the sum of ``flat_intensity_delta`` over the active perks on the thread, or 0.

    Callers add the result to ``use_technique(power_intensity_bonus=...)`` so it folds into the
    resolved cast intensity at the power computation.

    Args:
        character: The casting game Character (not CharacterSheet).
        technique: The technique being cast.
    """
    return sum(
        holding.perk.flat_intensity_delta for holding in _active_holdings(character, technique)
    )


def perk_damage_profiles(character, technique: Technique) -> list:
    """Return every active perk's ``ThreadPerkDamageProfile`` rows on the thread, joined.

    The combat damage seam (``_apply_damage``) appends these to the technique's own profiles so
    the perks' authored damage lands alongside it. ``[]`` when the thread holds no active perk
    with a damage profile.

    Args:
        character: The casting game Character (not CharacterSheet).
        technique: The technique being cast.
    """
    holdings = _active_holdings(character, technique)
    if not holdings:
        return []
    rows = ThreadPerkDamageProfile.objects.filter(
        perk_id__in=[h.perk_id for h in holdings]
    ).select_related("damage_type")
    by_perk: dict[int, list[ThreadPerkDamageProfile]] = {}
    for row in rows:
        by_perk.setdefault(row.perk_id, []).append(row)
    return [row for h in holdings for row in by_perk.get(h.perk_id, ())]


def resolve_perk_snippet(character, technique: Technique) -> str | None:
    """Return the staff narration snippet of the costliest active perk that has one, or None.

    Cost is ``points_spent``; a tie goes to the perk whose name sorts first. The snippet is the
    perk's staff ``narrative_snippet`` and never the player's custom text, since the room reads
    it. Shared by both cast paths: non-combat (``world/scenes/cast_services.py``) and combat
    (``pc_broadcast``).

    Args:
        character: The casting game Character (not CharacterSheet).
        technique: The technique being cast.
    """
    with_snippet = [h for h in _active_holdings(character, technique) if h.perk.narrative_snippet]
    if not with_snippet:
        return None
    return min(with_snippet, key=lambda h: (-h.points_spent, h.perk.name)).perk.narrative_snippet


def costliest_active_perk(character, technique: Technique) -> tuple[ThreadPerk, int] | None:
    """Return the costliest active perk on the technique's thread and every active perk's
    summed ``flat_intensity_delta``, or None when no perk is active.

    Cost is ``points_spent``; a tie goes to the perk whose name sorts first, the same order
    ``resolve_perk_snippet`` reads. The spellbook names this perk beside the technique and
    shows the summed change. One read of the held rows answers both.

    Args:
        character: The game Character (not CharacterSheet) whose threads are read.
        technique: The technique whose thread to look up.
    """
    holdings = _active_holdings(character, technique)
    if not holdings:
        return None
    costliest = min(holdings, key=lambda h: (-h.points_spent, h.perk.name)).perk
    return costliest, sum(holding.perk.flat_intensity_delta for holding in holdings)


def perk_offering_condition(character, technique: Technique, condition_id: int) -> str | None:
    """The staff name of the active perk whose cast payload applies ``condition_id``, or None.

    Reads back which perk offered a held condition (``world.conditions.consent.offer_of``).
    """
    holdings = _active_holdings(character, technique)
    if not holdings:
        return None
    offering = set(
        ThreadPerkAppliedCondition.objects.filter(
            perk_id__in=[h.perk_id for h in holdings], condition_id=condition_id
        ).values_list("perk_id", flat=True)
    )
    return next((h.perk.name for h in holdings if h.perk_id in offering), None)


def apply_perk_conditions(  # noqa: PLR0913 - cohesive condition-application params
    *,
    character,
    technique: Technique,
    success_level: int,
    eff_intensity: int,
    targets_by_kind: dict[str, list[ObjectDB]],  # noqa: OBJECTDB_PARAM
    source_character: ObjectDB,  # noqa: OBJECTDB_PARAM
    soulfray_consented: bool = False,
) -> list[AppliedConditionResult]:
    """Apply every active perk's cast conditions to the pre-resolved targets.

    NO-OP (returns ``[]``) when the thread holds no active perk or none carries a condition
    row. Otherwise each perk's ``ThreadPerkAppliedCondition`` rows are applied through the
    shared ``apply_technique_conditions`` seam, one call per perk, with the same target map,
    success level, and effective intensity the technique's own conditions used and provenance
    pointing at the cast *technique*. A behaviour-changing condition among them that lands on
    another player character is held for her answer and offered as that perk's (#5347); the
    rest of the cast does not wait for it.

    Args:
        character: The casting game Character (used to find the thread).
        technique: The technique being cast (provenance for the applied conditions).
        success_level: The cast roll's success level.
        eff_intensity: The effective intensity (post-PowerLedger).
        targets_by_kind: Pre-resolved ``{ConditionTargetKind: [ObjectDB, ...]}``
            map the caller already built for the technique's own conditions.
        source_character: The caster's ``ObjectDB``.
        soulfray_consented: The caster's consent, at cast time, to keep the resulting
            conditions' reactive cost and upkeep firing past zero anima at the price
            of Soulfray (#3573). Forwarded to ``apply_technique_conditions``.

    Returns:
        The list of ``AppliedConditionResult`` from the shared seam (empty on no-op).
    """
    holdings = _active_holdings(character, technique)
    if not holdings:
        return []
    rows = ThreadPerkAppliedCondition.objects.filter(
        perk_id__in=[h.perk_id for h in holdings]
    ).select_related("condition__category")
    by_perk: dict[int, list[ThreadPerkAppliedCondition]] = {}
    for row in rows:
        by_perk.setdefault(row.perk_id, []).append(row)
    results: list[AppliedConditionResult] = []
    for holding in holdings:
        perk_rows = by_perk.get(holding.perk_id)
        if not perk_rows:
            continue
        results.extend(
            apply_technique_conditions(
                technique=technique,
                success_level=success_level,
                eff_intensity=eff_intensity,
                targets_by_kind=targets_by_kind,
                source_character=source_character,
                applied_condition_rows=perk_rows,
                soulfray_consented=soulfray_consented,
                offer=NudgeOffer(source=NudgeSource.THREAD_PERK, name=holding.perk.name),
            )
        )
    return results
