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

No perk text is on the cast line the room reads (#5403). :func:`tell_perk_sights_of_cast`
tells it privately to each onlooker whose magical sight reads perks, from the non-combat cast
(``world/scenes/cast_services.py``) and the combat action line (``pc_broadcast``).

A perk is active under the rule in ``world.magic.services.perks``; a refunded, inactive or
retired-thread perk adds nothing. The thread is found through the cached ``character.threads``
handler (no query); the held rows and each payload are read fresh, so a buy or refund shows on
the next cast.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from django.db import transaction

from world.conditions.consent import NudgeOffer
from world.conditions.constants import NudgeSource
from world.conditions.sight import sight_values_by_sheet
from world.magic.constants import TargetKind
from world.magic.models.perks import ThreadPerkAppliedCondition, ThreadPerkDamageProfile
from world.magic.services.condition_application import apply_technique_conditions
from world.magic.services.perks import active_perk_holdings, shown_perk_text

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from world.conditions.types import AppliedConditionResult, CastApplied
    from world.magic.models import Thread
    from world.magic.models.perks import ThreadPerkHolding
    from world.magic.models.techniques import Technique
    from world.magic.services.cast_observation import CastAudience
    from world.magic.types.perks import PerkSightLine
    from world.scenes.models import Persona, Scene


def _live_thread(character, technique: Technique) -> Thread | None:
    """The character's live thread on ``technique``, from the cached handler (no query)."""
    return next(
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


def _active_holdings(character, technique: Technique) -> list[ThreadPerkHolding]:
    """The active perk holdings on the character's thread for ``technique``, or ``[]``.

    A technique with no live thread costs no query at all. A thread with perks costs one query
    for its held rows (two more when a held perk needs resonance points).
    """
    thread = _live_thread(character, technique)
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


def tell_perk_sights_of_cast(
    *,
    caster_persona: Persona,
    technique: Technique,
    audience: CastAudience,
    location: ObjectDB | None,  # noqa: OBJECTDB_PARAM - any room may host a cast
    scene: Scene | None,
) -> None:
    """Tell each onlooker whose perk sight is above 0 what this cast's perks show (#5403, #5423).

    Only the perks on the technique's thread that are active and switched on for
    ``caster_persona`` are told, under their staff names. Only a viewer who can attribute the
    cast is told: everyone in ``location`` for an overt cast, ``audience.full`` for a
    concealed one, less anyone the broadcast-exclusion registry keeps room lines from (a
    dreamside sleeper). The caster is not told, and no sight is used up. The line carries the
    caster player's words under the Narrator, which no feed filter catches, so a viewer who
    blocked or IC-muted ``caster_persona`` (or was blocked by it) is not told.

    Each viewer gets one private line after the cast commits, so it follows the cast's own
    line; a send that fails is logged and reaches neither the cast nor the other viewers. The
    player's words are joined as plain text and never run or formatted. A technique with no
    thread costs no query, and the perks are read only once someone is there to be told.

    Args:
        caster_persona: The persona the cast line names.
        technique: The technique that was cast.
        audience: Who perceived the cast, from ``resolve_cast_audience``.
        location: The room the cast line was heard in. None, when no room heard it, tells
            nobody.
        scene: The scene the cast line belongs to.
    """
    if location is None:
        return
    thread = _live_thread(caster_persona.character_sheet.character, technique)
    if thread is None:
        return
    if audience.concealed:
        onlookers = [persona.character_sheet.character for persona in audience.full]
    else:
        onlookers = location.contents
    # CharacterSheet shares ObjectDB's pk; an object with no sheet bears no condition.
    viewers = {obj.pk: obj for obj in onlookers if obj.pk != caster_persona.character_sheet_id}
    from flows.service_functions.perception_registry import (  # noqa: PLC0415
        resolve_broadcast_exclusions,
    )
    from world.scenes.mute_services import account_ids_hiding_ic_rows  # noqa: PLC0415

    sheets = [obj.character_sheet for obj in viewers.values()]
    values = sight_values_by_sheet(sheet for sheet in sheets if sheet is not None)
    readers = [viewers[pk] for pk, sight in values.items() if sight.perk_sight > 0]
    if not readers:
        return
    excluded = resolve_broadcast_exclusions(location)
    readers = [reader for reader in readers if reader not in excluded]
    if not readers:
        return
    lines = _cast_sight_lines(caster_persona, thread)
    if not lines:
        return
    hiding = account_ids_hiding_ic_rows(caster_persona)
    text = _sight_message(caster_persona.name, lines)
    for reader in readers:
        if reader.db_account_id not in hiding:
            _tell_after_commit(reader, text, scene)


def _tell_after_commit(
    reader: ObjectDB,  # noqa: OBJECTDB_PARAM - whoever read the cast, any puppet
    text: str,
    scene: Scene | None,
) -> None:
    """Send ``reader`` the private line once the cast has committed.

    A named function, not a ``partial``: Django reads ``__qualname__`` to log a robust
    callback that raised.
    """
    from world.scenes.interaction_services import narrate_privately  # noqa: PLC0415

    def _send() -> None:
        narrate_privately(reader, text, scene=scene)

    transaction.on_commit(_send, robust=True)


def _cast_sight_lines(caster_persona: Persona, thread: Thread) -> list[PerkSightLine]:
    """What a sight reads of the perks on ``thread``, for the persona the cast shows."""
    return shown_perk_text(caster_persona, caster_persona.name, thread_id=thread.pk).sight_lines


def _sight_message(name: str, lines: list[PerkSightLine]) -> str:
    """The persona's name, then each perk as a look with a sight lists it."""
    from flows.object_states.character_look import SIGHT_TEXT_LABEL  # noqa: PLC0415

    rows = [name]
    for perk in lines:
        rows.append(perk.staff_name)
        if perk.line:
            rows.append(f"{SIGHT_TEXT_LABEL} {perk.line}")
    return "\n".join(rows)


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
    effective_power: int,
    targets_by_kind: dict[str, list[ObjectDB]],  # noqa: OBJECTDB_PARAM
    source_character: ObjectDB,  # noqa: OBJECTDB_PARAM
    soulfray_consented: bool = False,
    cast_applied: CastApplied | None = None,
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
        effective_power: The cast's power (post-PowerLedger).
        targets_by_kind: Pre-resolved ``{ConditionTargetKind: [ObjectDB, ...]}``
            map the caller already built for the technique's own conditions.
        source_character: The caster's ``ObjectDB``.
        soulfray_consented: The caster's consent, at cast time, to keep the resulting
            conditions' reactive cost and upkeep firing past zero anima at the price
            of Soulfray (#3573). Forwarded to ``apply_technique_conditions``.
        cast_applied: The set the cast shares with the technique's own rows, so a perk row
            is never read as a later cast (#5403).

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
                effective_power=effective_power,
                targets_by_kind=targets_by_kind,
                source_character=source_character,
                applied_condition_rows=perk_rows,
                soulfray_consented=soulfray_consented,
                offer=NudgeOffer(source=NudgeSource.THREAD_PERK, name=holding.perk.name),
                cast_applied=cast_applied,
            )
        )
    return results
