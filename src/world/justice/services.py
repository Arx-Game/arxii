"""Justice services — law cascade, jurisdiction, heat accrual/read/decay (#1765).

Feudal shape (ADR: heat jurisdiction): laws live on the ``areas.Area`` tree and
resolve most-specific-wins; criminality is judged once, at the commit/allegation
location; the winning law's nearest ``dominant_society`` is the enforcing
society, and heat only ever mints where that society is dominant. Falloff is
emergent from knowledge locality — no distance math by design.

Area chains are walked via ``parent`` FKs directly (≤ 9 levels, identity-map
cached) — deliberately NOT the ``AreaClosure`` materialized view, so every read
works identically on the SQLite fast tier.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from django.db import transaction
from django.db.models import F
from django.db.models.functions import Greatest
from django.utils import timezone

from world.justice.constants import (
    DISPOSED_EVIDENCE_HEAT_FACTOR,
    HEAT_DECAY_PER_DAY,
    EvidenceState,
    tier_for_value,
)
from world.justice.models import (
    AccusationCrimeClaim,
    AreaLaw,
    CrimeKind,
    DeedCrimeTag,
    HeatSource,
    PersonaHeat,
)
from world.justice.types import HeatReading
from world.secrets.constants import SecretLevel

if TYPE_CHECKING:
    from collections.abc import Iterable

    from evennia.objects.models import ObjectDB

    from world.areas.models import Area
    from world.scenes.models import Persona
    from world.secrets.models import Secret
    from world.societies.models import LegendEntry, Society


def _chain(area: Area | None) -> list[Area]:
    """Self-first ancestor chain via parent FKs (cycle-safe)."""
    chain: list[Area] = []
    seen: set[int] = set()
    node = area
    while node is not None and node.pk not in seen:
        chain.append(node)
        seen.add(node.pk)
        node = node.parent
    return chain


def area_for_room(room: ObjectDB) -> Area | None:
    from world.areas.services import get_room_profile  # noqa: PLC0415

    profile = get_room_profile(room)
    return profile.area if profile is not None else None


def law_for(area: Area | None, crime_kind: CrimeKind) -> AreaLaw | None:
    """The law governing ``crime_kind`` at ``area`` — most-specific-wins.

    Walks self→ancestors; the first row found wins (a barony row beats the
    kingdom default). An ``exempts`` row means "explicitly legal here" and
    short-circuits to None. No row anywhere → None (not a crime here).
    """
    chain = _chain(area)
    if not chain:
        return None
    laws_by_area = {
        law.area_id: law
        for law in AreaLaw.objects.filter(area_id__in=[a.pk for a in chain], crime_kind=crime_kind)
    }
    for node in chain:
        law = laws_by_area.get(node.pk)
        if law is None:
            continue
        return None if law.exempts else law
    return None


def enforcing_society_for(area: Area | None) -> Society | None:
    """Nearest ``dominant_society`` walking up from ``area`` (self first)."""
    for node in _chain(area):
        if node.dominant_society_id is not None:
            return node.dominant_society
    return None


def report_witnessed_crime(
    *, persona: Persona, crime_kind: CrimeKind, room: ObjectDB
) -> PersonaHeat | None:
    """Mint one report's worth of consequence for ``crime_kind`` at ``room`` (#1765, #2987).

    The shared report core: heat via :func:`accrue_heat`, then the enforcing
    society's regard for ``persona`` drops by the winning law's weight
    (established/primary personas only). Two callers share this exactly:
    a mission's ``PROPAGATION/CRIME_WATCH`` reward line
    (:func:`world.missions.integrations.crime_watch.flag_crime`) and a WITNESS
    reaction window's "report" choice. Both mint pursuit heat against the
    accused persona and sting the same society's opinion by the same amount,
    so a scene-witnessed deed reported here is judged no differently than a
    mission deed reported the old way. Returns None when nothing minted
    (legal here / out of jurisdiction): the caller's report has no effect.
    """
    from world.societies.renown import bump_society_reputation  # noqa: PLC0415

    area = area_for_room(room)
    row = accrue_heat(persona=persona, crime_kind=crime_kind, area=area, scale=1)
    if row is None:
        return None  # legal here / out of jurisdiction, no consequence.
    law = law_for(area, crime_kind)
    society = enforcing_society_for(law.area) if law is not None else None
    if society is not None:
        # PLACEHOLDER magnitude: the reputation sting mirrors the heat weight.
        bump_society_reputation(persona, society, -law.heat_weight)
    return row


def tag_deed_crimes(deed: LegendEntry, crime_kinds: Iterable[CrimeKind]) -> int:
    """Idempotently mark ``deed`` as an instance of each crime kind; returns rows created.

    A crime-tagged deed with a located scene also leaves physical evidence there
    (#1825) — the counter-play's raw material (gather → dispose/tamper).
    """
    from world.justice.evidence import generate_crime_evidence  # noqa: PLC0415

    created = 0
    for kind in crime_kinds:
        _, was_created = DeedCrimeTag.objects.get_or_create(deed=deed, crime_kind=kind)
        created += int(was_created)
    if created:
        generate_crime_evidence(deed)
    return created


def accrue_heat(
    *,
    persona: Persona,
    crime_kind: CrimeKind,
    area: Area | None,
    deed: LegendEntry | None = None,
    scale: int = 1,
) -> PersonaHeat | None:
    """Mint pursuit heat for ``persona`` at ``area``, if the act is criminal there.

    ``area`` is where the knowledge/allegation landed. The law resolves at that
    spot (most-specific-wins); the enforcing society is the nearest dominant
    society of the *winning law's* area; and the knowledge location must itself
    fall inside that society's dominion, else no warrant reaches it (no
    extradition). Returns the touched row, or None when nothing mints.

    ``deed`` is the *alleged* deed — recorded on the provenance row and never
    verified against actorship (false accusations are first-class, #1765).
    """
    if scale <= 0:
        return None
    law = law_for(area, crime_kind)
    if law is None:
        return None
    society = enforcing_society_for(law.area)
    if society is None or enforcing_society_for(area) != society:
        return None
    amount = law.heat_weight * scale
    if amount <= 0:
        return None
    with transaction.atomic():
        row, _ = PersonaHeat.objects.get_or_create(persona=persona, area=area, society=society)
        # Plain add (not F()): identity-mapped instances must never hold a
        # CombinedExpression, and the enclosing transaction covers the race.
        row.value = row.value + amount
        row.save(update_fields=["value", "updated_date"])
        HeatSource.objects.create(heat=row, deed=deed, amount=amount)
    # #1889 — crime erodes area quality (deferred import to avoid circular).
    if area is not None:
        from world.areas.cleanup_services import erode_area_quality  # noqa: PLC0415

        erode_area_quality(area)
    # #1826 — fresh heat in the area is IC action: an active lie-low breaks.
    from world.justice.lifecycle import break_lie_low_for_ic_action  # noqa: PLC0415

    break_lie_low_for_ic_action(persona, area)
    return row


def accrue_for_deed_knowledge(*, deed: LegendEntry, room: ObjectDB, new_knower_count: int) -> None:
    """The deed-knowledge accrual writer: word landed at ``room`` for ``new_knower_count`` ears.

    For each crime kind the deed is tagged with, heat mints against the deed's
    own persona at the room's area (scaled by how many newly learned of it).
    Untagged deeds are the common case and cost one indexed query.
    """
    if new_knower_count <= 0 or deed.persona_id is None:
        return
    kinds = [tag.crime_kind for tag in deed.crime_tags.all()]
    if not kinds:
        return
    area = area_for_room(room)
    if area is None:
        return
    scale = _evidence_dampened_scale(deed, new_knower_count)
    for kind in kinds:
        accrue_heat(
            persona=deed.persona,
            crime_kind=kind,
            area=area,
            deed=deed,
            scale=scale,
        )


def _evidence_dampened_scale(deed: LegendEntry, scale: int) -> int:
    """Dampen heat spread when every piece of the deed's evidence was disposed of (#1825).

    Destroying the trail is the criminal's reward for cleaning up: with ALL
    evidence DISPOSED, accrual scale drops to ``DISPOSED_EVIDENCE_HEAT_FACTOR``
    percent (floored at 1 — word of mouth never goes fully cold). A deed that
    left no evidence (no located scene) is unaffected.
    """
    from world.justice.models import CrimeEvidence  # noqa: PLC0415

    rows = list(CrimeEvidence.objects.filter(deed=deed))
    if not rows or any(row.state != EvidenceState.DISPOSED for row in rows):
        return scale
    return max(1, scale * DISPOSED_EVIDENCE_HEAT_FACTOR // 100)


def heat_for(persona: Persona, room: ObjectDB, *, include_sources: bool = False) -> HeatReading:
    """The pursuit picture for ``persona`` standing in ``room`` — the one read seam.

    Sums this persona's heat rows whose area lies on the room's ancestor chain
    AND whose warrant society is the room's own nearest dominant society.
    Sanctuary (a guild hall whose building-level area declares a different
    dominant society) and cross-border immunity are the same mismatch.
    """
    area = area_for_room(room)
    local_society = enforcing_society_for(area)
    if area is None or local_society is None:
        return HeatReading(value=0, tier=tier_for_value(0))
    rows = PersonaHeat.objects.filter(
        persona=persona,
        area_id__in=[a.pk for a in _chain(area)],
        society=local_society,
    )
    total = sum(row.value for row in rows)
    sources: list[HeatSource] = []
    if include_sources and total:
        sources = list(
            HeatSource.objects.filter(heat__in=rows).select_related("deed", "heat__area")
        )
    return HeatReading(value=total, tier=tier_for_value(total), sources=sources)


def associate_heat(*, from_persona: Persona, to_persona: Persona) -> int:
    """Re-apply one persona's heat onto another — the outing/identification seam.

    The first caller is the mission-report association chance (a masked deed
    reported barefaced); the #1334 secrets-outing writer calls the same seam
    later. Copies (adds) each warrant row; the mask keeps its own heat. Returns
    rows touched.
    """
    touched = 0
    for source_row in PersonaHeat.objects.filter(persona=from_persona, value__gt=0):
        with transaction.atomic():
            row, _ = PersonaHeat.objects.get_or_create(
                persona=to_persona, area=source_row.area, society=source_row.society
            )
            row.value = row.value + source_row.value
            row.save(update_fields=["value", "updated_date"])
            HeatSource.objects.create(heat=row, deed=None, amount=source_row.value)
        touched += 1
    return touched


def heat_decay_tick() -> int:
    """Daily tick: decay every heat row toward zero and drop the cold ones.

    Registered as a ``game_clock`` CronDefinition (clone of the gossip decay
    shape). Returns rows touched. Decay magnitude is PLACEHOLDER.

    Rows currently pinned (``pinned_until`` in the future — an exile decree's
    heat floor, #2378) are excluded from decay AND from the zero-delete: the
    pin holds the value, so it is never zero while pinned. A row whose pin has
    expired decays normally again on the next tick.
    """
    now = timezone.now()
    touched = (
        PersonaHeat.objects.filter(value__gt=0)
        .exclude(pinned_until__gt=now)
        .update_with_reason(
            reason="issue #3817: intentional atomic write",
            value=Greatest(F("value") - HEAT_DECAY_PER_DAY, 0),
        )
    )
    # Lying low (#1826): declared go-to-ground rows cool faster in that area.
    from world.justice.constants import LIE_LOW_DECAY_MULT  # noqa: PLC0415
    from world.justice.lifecycle import lie_low_extra_decay  # noqa: PLC0415
    from world.justice.models import LieLowState  # noqa: PLC0415

    extra = lie_low_extra_decay(base_decay=HEAT_DECAY_PER_DAY, multiplier=LIE_LOW_DECAY_MULT)
    if extra:
        for state in LieLowState.objects.filter(ended_at__isnull=True):
            (
                PersonaHeat.objects.filter(persona=state.persona, area=state.area, value__gt=0)
                .exclude(pinned_until__gt=now)
                .update_with_reason(
                    reason="issue #3817: intentional atomic write",
                    value=Greatest(F("value") - extra, 0),
                )
            )
    _copy_decayed_heat_onto_rows_in_memory()
    PersonaHeat.objects.filter(value=0).exclude(pinned_until__gt=now).delete()
    return touched


def _copy_decayed_heat_onto_rows_in_memory() -> None:
    """Give every heat row this process already holds the value the decay just wrote.

    The decay is one UPDATE with an ``F()`` expression, which changes the table and never
    the identity-mapped rows. Without this, a guard reads heat that never cooled, and the
    next crime adds to the old value and saves it back over the cooled one (#5557).
    """
    in_memory = {row.pk: row for row in PersonaHeat.get_all_cached_instances()}
    if not in_memory:
        return
    for pk, value in PersonaHeat.objects.filter(pk__in=in_memory).values_list("pk", "value"):
        in_memory[pk].value = value


def record_accusation_crime(
    *, secret: Secret, crime_kind: CrimeKind, real_deed: LegendEntry | None = None
) -> AccusationCrimeClaim:
    """Attach the alleged crime to an accusation secret — the heat bridge's data.

    ``real_deed`` set = an L3 frame (a real crime pinned on the subject); null =
    a wild L2 accusation (a named crime with nothing underneath). Idempotent per
    secret (one claim per accusation).
    """
    claim, _ = AccusationCrimeClaim.objects.update_or_create(
        secret=secret,
        defaults={"crime_kind": crime_kind, "real_deed": real_deed},
    )
    return claim


def accrue_accusation_heat(
    *, secret: Secret, area: Area | None, scale: int = 1
) -> PersonaHeat | None:
    """Mint pursuit heat on an accusation's subject, where the allegation landed.

    Reads the secret's ``AccusationCrimeClaim`` and defers to ``accrue_heat`` — so
    the same jurisdiction rules apply: heat only mints where ``area``'s law
    criminalizes the alleged ``crime_kind``. Returns None when the secret carries
    no crime claim, or nothing is criminal there.
    """
    claim = AccusationCrimeClaim.objects.filter(secret=secret).first()
    if claim is None or claim.retracted_at is not None:
        return None
    # The law hunts the face the accusation names, never the person under a mask (#5403).
    return accrue_heat(
        persona=secret.subject_face,
        crime_kind=claim.crime_kind,
        area=area,
        deed=claim.real_deed,
        scale=scale,
    )


def file_criminal_accusation(  # noqa: PLR0913 — keyword-only; distinct accusation fields
    *,
    accuser_persona: Persona,
    subject_persona: Persona,
    content: str,
    crime_kind: CrimeKind,
    level: int = SecretLevel.WHISPERS,
    real_deed: LegendEntry | None = None,
    area: Area | None = None,
    scale: int = 1,
) -> Secret:
    """Author a criminal accusation and land its heat in one move.

    Composes the frame-job primitive (``secrets.mint_accusation``) with the crime
    claim and the heat bridge. Lives justice-side because it depends on both
    systems (justice → secrets is the allowed direction; ADR-0010), keeping
    ``secrets`` unaware of justice. When ``area`` is given, heat mints there
    immediately (the accusation is "filed"); otherwise the claim is recorded and
    heat can be accrued later via ``accrue_accusation_heat``.
    """
    from world.secrets.services import mint_accusation  # noqa: PLC0415

    secret = mint_accusation(
        accuser_persona=accuser_persona,
        subject_persona=subject_persona,
        content=content,
        level=level,
    )
    record_accusation_crime(secret=secret, crime_kind=crime_kind, real_deed=real_deed)
    if area is not None:
        accrue_accusation_heat(secret=secret, area=area, scale=scale)
    return secret
