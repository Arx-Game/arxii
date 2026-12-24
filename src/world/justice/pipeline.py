"""The automated justice pipeline (#2378) — guards, arrest, trial, sentence.

Players are never the enforcement side (ratified 2026-07-14): guard pressure
is event-driven rolls against ACTIVE public play (never offline, never in
private rooms), arrest lands in captivity, the trial waits on the captive to
initiate, and helpers can only help. The lethal wall (ADR-0023) holds: PC
execution needs the target's OOC opt-in AND an exhausted case — never one roll.
"""

from __future__ import annotations

import random
from typing import TYPE_CHECKING

from django.db import transaction
from django.utils import timezone

from world.justice.constants import (
    ADVOCACY_CHECK_TYPE_NAME,
    ADVOCACY_WEIGHT_PER_LEVEL,
    BREACH_OF_EXILE_CRIME_SLUG,
    BREACH_WEIGHT_BONUS,
    BRIG_DAYS_PER_WEIGHT,
    EVASION_BOTCH_LEVEL,
    EVASION_CHECK_TYPE_NAME,
    EVASION_ESCAPE_HEAT_BUMP,
    EVIDENCE_TAMPERING_CRIME_SLUG,
    EVIDENCE_TAMPERING_SCALE,
    EVIDENCE_WEIGHT_MANUFACTURED_MAX,
    EVIDENCE_WEIGHT_REAL,
    EXECUTION_MIN_FAILED_OUTS,
    EXILE_TERM_DAYS_MIN,
    EXILE_TERM_DAYS_PER_WEIGHT_DIV,
    FINE_COPPERS_PER_WEIGHT,
    FORGE_EVIDENCE_CHECK_NAME,
    GUARD_ENCOUNTER_PCT_NPC_TRANSACTION,
    GUARD_ENCOUNTER_PCT_PUBLIC_INTERACTION,
    GUARD_ENCOUNTER_PCT_ROOM_ARRIVAL,
    HUNTED_VALUE_FLOOR,
    MAX_VALUE_FLOOR,
    RELEASE_THRESHOLD_FACTOR,
    VERDICT_ACQUIT_MARGIN,
    VERDICT_LESSER_MARGIN,
    WANTED_VALUE_FLOOR,
    CaseStatus,
    EncounterOutcome,
    GuardTrigger,
    SentenceKind,
    Verdict,
)
from world.justice.models import (
    CrimeKind,
    ExculpatoryEvidence,
    ExileDecree,
    GuardEncounter,
    JusticeCase,
    PersonaHeat,
    SentenceLadderRung,
)
from world.justice.notifications import notify_verdict_safely
from world.justice.sentences import (
    end_captivity,
    is_magically_concealed,
    schedule_sentence,
    terminal_kind_for,
)
from world.justice.services import enforcing_society_for

# Import shim: relocated to sentences.py (#2378) — kept so `_release` and existing
# tests that reach into `pipeline._end_captivity` keep working.
_end_captivity = end_captivity

if TYPE_CHECKING:
    from world.areas.models import Area
    from world.scenes.models import Persona


def public_room_profile(location):
    """The location's RoomProfile when it is a public room, else None."""
    from django.core.exceptions import ObjectDoesNotExist  # noqa: PLC0415

    if location is None:
        return None
    try:
        profile = location.room_profile
    except (AttributeError, ObjectDoesNotExist):
        return None
    return profile if profile.is_public else None


class JusticePipelineError(Exception):
    """A pipeline rule was violated. Carries a safe user message."""

    def __init__(self, msg: str, *, user_message: str) -> None:
        super().__init__(msg)
        self.user_message = user_message


_TRIGGER_PCT = {
    GuardTrigger.NPC_TRANSACTION: GUARD_ENCOUNTER_PCT_NPC_TRANSACTION,
    GuardTrigger.PUBLIC_INTERACTION: GUARD_ENCOUNTER_PCT_PUBLIC_INTERACTION,
    GuardTrigger.ROOM_ARRIVAL: GUARD_ENCOUNTER_PCT_ROOM_ARRIVAL,
}

# The tier floor each trigger kind requires (the ratified ladder).
_TRIGGER_FLOOR = {
    GuardTrigger.NPC_TRANSACTION: WANTED_VALUE_FLOOR,
    GuardTrigger.PUBLIC_INTERACTION: HUNTED_VALUE_FLOOR,
    GuardTrigger.ROOM_ARRIVAL: MAX_VALUE_FLOOR,
}


def heat_value_for(persona: Persona, area: Area) -> int:
    return sum(row.value for row in persona.cached_heat_rows if row.area_id == area.pk)


def maybe_guard_encounter(
    persona: Persona,
    area: Area | None,
    trigger: str,
    *,
    rng: random.Random | None = None,
) -> GuardEncounter | None:
    """Roll the trigger ladder. Only fires against active play in public space.

    Below each trigger's tier floor: nothing, UNLESS an active exile decree
    covers this persona/area — a breach is always pressure-eligible regardless
    of current heat (#2378 Task 3). An already-open encounter or an open case
    still suppresses new pressure either way (they're already caught or
    cornered).
    """
    if area is None:
        return None
    below_floor = heat_value_for(persona, area) < _TRIGGER_FLOOR.get(trigger, MAX_VALUE_FLOOR)
    if below_floor and ExileDecree.active_for(persona, area) is None:
        return None
    if GuardEncounter.objects.filter(persona=persona, area=area, resolved_at__isnull=True).exists():
        return None
    if JusticeCase.objects.filter(
        persona=persona, area=area, status=CaseStatus.AWAITING_TRIAL
    ).exists():
        return None
    rng = rng or random
    # #2862: neighborhood crime pressure scales guard attention — the CRIME
    # cascade stat (written by turf control) finally gets its reader. A grip-50
    # neighborhood (+25 CRIME) fires 25% more often.
    from world.locations.constants import StatKey  # noqa: PLC0415
    from world.locations.services import area_stat_total  # noqa: PLC0415

    crime = max(0, area_stat_total(area, StatKey.CRIME))
    pct = _TRIGGER_PCT.get(trigger, 0) * (100 + crime) / 100
    if rng.random() * 100 >= pct:
        return None
    return GuardEncounter.objects.create(persona=persona, area=area, trigger=trigger)


def _resolve_evasion_level(encounter: GuardEncounter, check_level: int | None) -> int:
    """Determine the evasion check success level for an encounter.

    An active, still-pinned exile decree on this persona/area forces a near-auto
    botch (mundane evasion vs a pinned warrant) — UNLESS the persona is magically
    concealed, in which case the existing rolled level (below) applies untouched
    (#2378 Task 3). Otherwise ``check_level`` injects a band for tests; unset, the
    evasion check type rolls (degrading to a plain escape when unseeded — pressure
    never lands without the content in place).
    """
    decree = ExileDecree.active_for(encounter.persona, encounter.area)
    if (
        decree is not None
        and decree.pin_until > timezone.now()
        and not is_magically_concealed(encounter.persona)
    ):
        return EVASION_BOTCH_LEVEL
    if check_level is not None:
        return check_level
    from world.checks.models import CheckType  # noqa: PLC0415
    from world.checks.services import perform_check_with_modifiers  # noqa: PLC0415

    sheet = encounter.persona.character_sheet
    character = sheet.character if sheet is not None else None
    check_type = CheckType.objects.filter(name=EVASION_CHECK_TYPE_NAME).first()
    if character is None or check_type is None:
        return 1  # unseeded world / bodiless persona: escape clean
    result = perform_check_with_modifiers(character, check_type)
    return result.outcome.success_level if result.outcome else 0


def _apply_encounter_outcome(encounter: GuardEncounter, level: int) -> None:
    """Set the encounter outcome based on the evasion level and bump heat if seen."""
    if level > 0:
        encounter.outcome = EncounterOutcome.ESCAPED
    elif level > EVASION_BOTCH_LEVEL:
        encounter.outcome = EncounterOutcome.ESCAPED_SEEN
        _bump_heat_for_seen_escape(encounter)
    else:
        encounter.outcome = EncounterOutcome.CAPTURED


def _bump_heat_for_seen_escape(encounter: GuardEncounter) -> None:
    """Increase heat on the persona's top heat row for the encounter area."""
    row = (
        PersonaHeat.objects.filter(persona=encounter.persona, area=encounter.area)
        .order_by("-value")
        .first()
    )
    if row is not None:
        row.value += EVASION_ESCAPE_HEAT_BUMP
        row.save(update_fields=["value"])


def resolve_guard_encounter(
    encounter: GuardEncounter, *, check_level: int | None = None
) -> GuardEncounter:
    """Evasion check: slip away clean / seen (heat bump) / captured (botch too).

    ``check_level`` injects a band for tests; otherwise the evasion check type
    rolls (degrading to a plain escape when unseeded — pressure never lands
    without the content in place).
    """
    if encounter.resolved_at is not None:
        return encounter

    level = _resolve_evasion_level(encounter, check_level)
    _apply_encounter_outcome(encounter, level)
    encounter.resolved_at = timezone.now()
    encounter.save(update_fields=["outcome", "resolved_at"])

    if encounter.outcome == EncounterOutcome.CAPTURED:
        _open_case_for_capture(encounter)
    return encounter


def _open_case_for_capture(encounter: GuardEncounter) -> JusticeCase | None:
    society = enforcing_society_for(encounter.area)
    if society is None:
        return None
    weight = heat_value_for(encounter.persona, encounter.area)
    if ExileDecree.active_for(encounter.persona, encounter.area) is not None:
        weight += _mint_breach_heat(encounter)
    case = JusticeCase.objects.create(
        persona=encounter.persona,
        area=encounter.area,
        society=society,
        prosecution_weight=weight,
        failed_outs=_prior_conviction_count(encounter.persona, encounter.area),
    )
    case.captivity = _take_into_custody(encounter, society)
    if case.captivity is not None:
        case.save(update_fields=["captivity"])
    return case


def _prior_conviction_count(persona: Persona, area: Area) -> int:
    """Seed a freshly captured case's ``failed_outs`` from the persona's history.

    Fix (#2378 final review): every case previously opened at ``failed_outs=0``
    regardless of history — the field only ever incremented once per case (the
    +1 in :func:`initiate_trial`), so organically it was always 0→1. That made
    the sentence ladder's rungs above level 0, breach-of-exile escalation past
    re-exile, and both terminal kinds (``EXECUTION_MIN_FAILED_OUTS``) reachable
    only when a test injected ``failed_outs`` by hand. Counting prior TRIED,
    non-acquitted cases in this area gives each repeat offense its own out spent
    — an acquittal never counts against the accused.
    """
    return (
        JusticeCase.objects.filter(persona=persona, area=area, status=CaseStatus.TRIED)
        .exclude(verdict=Verdict.ACQUITTED)
        .count()
    )


def _mint_breach_heat(encounter: GuardEncounter) -> int:
    """Breach of Exile: mint its own crime heat and return the ladder-climbing bonus.

    Returning to an area under an active decree is its own offense — a higher
    prosecution weight (``BREACH_WEIGHT_BONUS``) plus the incremented
    ``failed_outs`` at the next trial climbs the sentencing ladder naturally.
    """
    from world.justice.services import accrue_heat  # noqa: PLC0415

    kind, _ = CrimeKind.objects.get_or_create(
        slug=BREACH_OF_EXILE_CRIME_SLUG,
        defaults={
            "name": "Breach of Exile",
            "description": "PLACEHOLDER: returning to an area under an active decree.",
        },
    )
    accrue_heat(persona=encounter.persona, crime_kind=kind, area=encounter.area)
    return BREACH_WEIGHT_BONUS


def _take_into_custody(encounter: GuardEncounter, society):
    """Brig the captive via the existing captivity machinery. Best-effort:
    a bodiless persona (no character) stays uncaptured but the case opens.

    Routes to the area's Brig room feature when one exists with capacity
    (#2378 Task 4, mirrors the CAPTURE consequence-effect's #1862 routing) —
    falls back to the instanced-cell default (``holding_room=None``) otherwise.
    """
    from world.captivity.services import capture_character  # noqa: PLC0415
    from world.room_features.brig_services import (  # noqa: PLC0415
        brig_has_capacity,
        find_brig_for_area,
    )
    from world.societies.models import Organization  # noqa: PLC0415

    sheet = encounter.persona.character_sheet
    if sheet is None or sheet.character is None:
        return None
    captor = Organization.objects.filter(society=society).first()
    from world.captivity.services import AlreadyCapturedError  # noqa: PLC0415

    brig_room = find_brig_for_area(encounter.area)
    holding_room = brig_room if brig_room is not None and brig_has_capacity(brig_room) else None

    try:
        return capture_character(
            captive=sheet, captor_organization=captor, holding_room=holding_room
        )
    except AlreadyCapturedError:
        return None


# ---------------------------------------------------------------------------
# Exculpatory evidence — helpers can only help
# ---------------------------------------------------------------------------


def release_threshold(case: JusticeCase) -> int:
    return max(10, case.prosecution_weight // RELEASE_THRESHOLD_FACTOR)


def exculpatory_total(case: JusticeCase) -> int:
    return sum(row.weight for row in ExculpatoryEvidence.objects.filter(case=case, exposed=False))


def _lock_open_case(case: JusticeCase) -> None:
    """Hold the case's row until the transaction ends, and refuse a case that is closed (#5728).

    Evidence and a trial can arrive at the same moment. The second waits here for the first,
    and goes by the status the first one left, which ``case`` in hand may not show.
    """
    status = (
        JusticeCase.objects.select_for_update()
        .filter(pk=case.pk)
        .values_list("status", flat=True)
        .get()
    )
    if status != CaseStatus.AWAITING_TRIAL:
        msg = f"case {case.pk} is not awaiting trial"
        raise JusticePipelineError(msg, user_message="That case is closed.")


def submit_exculpatory(
    case: JusticeCase, submitter: Persona, *, manufactured: bool = False
) -> ExculpatoryEvidence:
    """Add evidence FOR release. Past the threshold, the captive walks — no trial.

    A character submits once in a case, real or manufactured, whatever face they wear, and
    a player's other characters submit nothing for the one who is accused (#5728). Real
    evidence carries fixed weight. Manufactured evidence is worth what the submitter's
    "Forge Evidence" check comes to and risks later exposure — on the SUBMITTER.
    """
    from world.roster.services.npc_lending import played_by_one_account  # noqa: PLC0415

    helper, accused = submitter.character_sheet, case.persona.character_sheet
    if helper != accused and played_by_one_account(helper, accused):
        msg = f"persona {submitter.pk} is played by the accused's player on case {case.pk}"
        raise JusticePipelineError(
            msg, user_message="You play the accused, so your other characters cannot help."
        )
    with transaction.atomic():
        _lock_open_case(case)
        if ExculpatoryEvidence.objects.filter(
            case=case, submitter_persona__character_sheet=helper
        ).exists():
            msg = f"persona {submitter.pk} already submitted evidence on case {case.pk}"
            raise JusticePipelineError(
                msg, user_message="You have already submitted evidence in this case."
            )
        weight = EVIDENCE_WEIGHT_REAL
        if manufactured:
            (level,) = _roll_levels([submitter], FORGE_EVIDENCE_CHECK_NAME)
            weight = max(0, min(EVIDENCE_WEIGHT_MANUFACTURED_MAX, (level + 1) * 4))
        evidence = ExculpatoryEvidence.objects.create(
            case=case, submitter_persona=submitter, weight=weight, manufactured=manufactured
        )
        if exculpatory_total(case) >= release_threshold(case):
            _release(case, CaseStatus.RELEASED_EVIDENCE)
    return evidence


def expose_exculpatory(evidence: ExculpatoryEvidence) -> None:
    """Manufactured evidence unmasked: the SUBMITTER answers for it.

    Never worsens the accused's case (a completed release stands).
    """
    if evidence.exposed or not evidence.manufactured:
        return
    evidence.exposed = True
    evidence.save(update_fields=["exposed"])
    from world.justice.services import accrue_heat  # noqa: PLC0415

    kind, _ = CrimeKind.objects.get_or_create(
        slug=EVIDENCE_TAMPERING_CRIME_SLUG, defaults={"name": "Evidence Tampering"}
    )
    accrue_heat(
        persona=evidence.submitter_persona,
        crime_kind=kind,
        area=evidence.case.area,
        scale=EVIDENCE_TAMPERING_SCALE,
    )


def _release(case: JusticeCase, status: str) -> None:
    case.status = status
    case.resolved_at = timezone.now()
    case.save(update_fields=["status", "resolved_at"])
    _end_captivity(case)


# ---------------------------------------------------------------------------
# Trial — captive-initiated, defense-only agency
# ---------------------------------------------------------------------------


def initiate_trial(
    case: JusticeCase,
    initiator: Persona,
    helpers: list[Persona] | None = None,
    *,
    check_levels: list[int] | None = None,
) -> JusticeCase:
    """The captive chooses their moment. Nobody prosecutes — the evidence does.

    ``helpers`` are characters who have agreed to speak for the accused. No caller passes
    any yet, because nothing asks a character to agree; never fill it from a request (#5690).

    Defense weight = argument checks (accused + helpers) + surviving
    exculpatory submissions. Verdict bands map the margin against the
    prosecution weight; sentence scales with that weight. The case is held from before the
    first roll until the verdict is written, so evidence that comes meanwhile is late (#5728).
    """
    if initiator.pk != case.persona_id:
        msg = f"persona {initiator.pk} is not the accused on case {case.pk}"
        raise JusticePipelineError(msg, user_message="Only the accused may call for their trial.")

    participants: list[Persona] = [case.persona, *(helpers or [])]
    with transaction.atomic():
        _lock_open_case(case)
        levels = (
            check_levels
            if check_levels is not None
            else _roll_levels(participants, ADVOCACY_CHECK_TYPE_NAME)
        )
        defense = sum(max(0, level) * ADVOCACY_WEIGHT_PER_LEVEL for level in levels)
        defense += exculpatory_total(case)
        margin = defense - case.prosecution_weight

        if margin >= VERDICT_ACQUIT_MARGIN:
            case.verdict = Verdict.ACQUITTED
        elif margin >= VERDICT_LESSER_MARGIN:
            case.verdict = Verdict.LESSER
        else:
            case.verdict = Verdict.FULL

        case.status = CaseStatus.TRIED
        case.resolved_at = timezone.now()
        if case.verdict != Verdict.ACQUITTED:
            case.failed_outs += 1
            _apply_sentence(case)
        case.save(
            update_fields=[
                "status",
                "verdict",
                "resolved_at",
                "failed_outs",
                "sentence_kind",
                "sentence_amount",
            ]
        )
    if case.verdict == Verdict.ACQUITTED:
        _end_captivity(case)
    else:
        schedule_sentence(case)
    notify_verdict_safely(case)
    return case


def _roll_levels(participants: list[Persona], check_name: str) -> list[int]:
    """How well each character does at the named check: 0 where nobody has authored it."""
    from world.checks.models import CheckType  # noqa: PLC0415
    from world.checks.services import perform_check_with_modifiers  # noqa: PLC0415

    check_type = CheckType.objects.filter(name=check_name).first()
    levels: list[int] = []
    for persona in participants:
        sheet = persona.character_sheet
        character = sheet.character if sheet is not None else None
        if check_type is None or character is None:
            levels.append(0)
            continue
        result = perform_check_with_modifiers(character, check_type)
        levels.append(result.outcome.success_level if result.outcome else 0)
    return levels


def _apply_sentence(case: JusticeCase) -> None:
    """Sentence scales with prosecution weight; the lethal wall holds.

    Full-verdict catastrophic cases reach EXECUTION only when the accused is
    an NPC (no account) or a PC who opted in AND whose case is exhausted
    (>= EXECUTION_MIN_FAILED_OUTS spent outs). Everyone else caps at
    BRIG_TERM. Lesser verdicts fine or humiliate.
    """
    weight = case.prosecution_weight
    if case.verdict == Verdict.LESSER:
        if weight >= MAX_VALUE_FLOOR:
            case.sentence_kind = SentenceKind.BRIG_TERM
            case.sentence_amount = max(1, weight * BRIG_DAYS_PER_WEIGHT // 20)
        elif weight >= HUNTED_VALUE_FLOOR:
            case.sentence_kind = SentenceKind.HUMILIATION
            case.sentence_amount = 0
        else:
            case.sentence_kind = SentenceKind.FINE
            case.sentence_amount = weight * FINE_COPPERS_PER_WEIGHT
        _collect_fine(case)
        return

    # Full verdict — ladder rung (Task 4) overrides the default kind, subject to
    # the lethal wall; see _ladder_kind_and_amount's docstring.
    case.sentence_kind, case.sentence_amount = _ladder_kind_and_amount(case, weight)
    _collect_fine(case)


def _default_kind_and_amount(case: JusticeCase, weight: int) -> tuple[str, int]:
    """Pure kind/amount selection for a FULL verdict — no saves inside.

    Terminal (EXECUTION/BANISHMENT) requires BOTH max weight AND an exhausted
    case (spec #2378 §9: a terminal sentence is never a surprise from a single
    catastrophic roll — it needs weight AND spent chances). Max weight alone,
    with outs not yet exhausted, falls through to the EXILE/BRIG band below
    (treated as weight >= HUNTED). Task 4's ladder consult wraps this helper.
    """
    if weight >= MAX_VALUE_FLOOR and case.failed_outs >= EXECUTION_MIN_FAILED_OUTS:
        return terminal_kind_for(case), 0
    if weight >= HUNTED_VALUE_FLOOR:
        if case.failed_outs <= 1:
            term = max(EXILE_TERM_DAYS_MIN, weight // EXILE_TERM_DAYS_PER_WEIGHT_DIV)
            return SentenceKind.EXILE, term
        return SentenceKind.BRIG_TERM, max(1, weight * BRIG_DAYS_PER_WEIGHT // 10)
    return SentenceKind.FINE, weight * FINE_COPPERS_PER_WEIGHT * 2


def _amount_for_kind(weight: int, kind: str) -> int:
    """Per-kind amount formula, mirroring :func:`_default_kind_and_amount`'s bands.

    Task 4's ladder consult: once a rung has decided the FINAL kind, the amount
    still comes from the same magnitude a default sentence of that kind would
    carry — never a fresh formula per rung. HUMILIATION/EXECUTION/BANISHMENT/
    CONFISCATION carry no numeric term (0); ARENA_TRIAL is never passed in here
    (the caller substitutes it for BRIG_TERM first).
    """
    if kind == SentenceKind.EXILE:
        return max(EXILE_TERM_DAYS_MIN, weight // EXILE_TERM_DAYS_PER_WEIGHT_DIV)
    if kind == SentenceKind.BRIG_TERM:
        return max(1, weight * BRIG_DAYS_PER_WEIGHT // 10)
    if kind == SentenceKind.FINE:
        return weight * FINE_COPPERS_PER_WEIGHT * 2
    return 0


def _ladder_kind(case: JusticeCase) -> str | None:
    """The society's highest sentence-ladder rung at/under the case's failed-outs.

    ``level`` is matched against ``failed_outs - 1`` (SentenceLadderRung's own
    convention): each additional failed-out climbs toward the next authored
    rung. Returns ``None`` when the society has no matching rung — the default
    band stands untouched.
    """
    rung = (
        SentenceLadderRung.objects.filter(
            society=case.society,
            level__lte=max(0, case.failed_outs - 1),
        )
        .order_by("-level")
        .first()
    )
    return rung.sentence_kind if rung else None


def _ladder_kind_and_amount(case: JusticeCase, weight: int) -> tuple[str, int]:
    """FULL-verdict kind/amount: the default band, overridden by a ladder rung.

    A matching rung overrides the default sentence kind EXCEPT the lethal wall
    (ADR-0023) — a rung can NEVER produce EXECUTION/BANISHMENT unless the
    Task 2 terminal conditions independently hold (``weight >= MAX_VALUE_FLOOR``
    AND ``failed_outs >= EXECUTION_MIN_FAILED_OUTS``); when they don't, the rung
    is ignored outright and the default band stands. When they DO hold, a rung
    naming EXECUTION still runs through :func:`terminal_kind_for` — a PC who
    hasn't opted into lethal consequences gets BANISHMENT instead, same as the
    Task 2 default path; a rung naming BANISHMENT needs no opt-in and applies
    directly. ARENA_TRIAL rungs are INERT — a schema stub pending the combat
    substrate (spec §8) — and are substituted with BRIG_TERM unconditionally
    (not gated behind the wall; it's not lethal). Amounts come from
    :func:`_amount_for_kind` so an overridden kind lands the same magnitude a
    default sentence of that kind would.
    """
    default_kind, default_amount = _default_kind_and_amount(case, weight)
    ladder_kind = _ladder_kind(case)
    if ladder_kind is None:
        return default_kind, default_amount

    if ladder_kind == SentenceKind.ARENA_TRIAL:
        # ARENA_TRIAL is a schema stub pending the combat substrate (spec §8).
        ladder_kind = SentenceKind.BRIG_TERM

    if ladder_kind in (SentenceKind.EXECUTION, SentenceKind.BANISHMENT):
        terminal_reachable = (
            weight >= MAX_VALUE_FLOOR and case.failed_outs >= EXECUTION_MIN_FAILED_OUTS
        )
        if not terminal_reachable:
            return default_kind, default_amount
        if ladder_kind == SentenceKind.EXECUTION:
            ladder_kind = terminal_kind_for(case)  # opt-in check may downgrade to BANISHMENT

    return ladder_kind, _amount_for_kind(weight, ladder_kind)


def _execution_reachable(case: JusticeCase) -> bool:
    """ADR-0023's wall: NPCs yes; PCs only with opt-in + an exhausted case."""
    account = _account_for(case.persona)
    if account is None:
        return True  # an NPC persona — execution is a legal terminal sentence
    from django.core.exceptions import ObjectDoesNotExist  # noqa: PLC0415

    try:
        player_data = account.player_data
    except (AttributeError, ObjectDoesNotExist):
        player_data = None
    if player_data is None or not player_data.lethal_consequences_opt_in:
        return False
    return case.failed_outs >= EXECUTION_MIN_FAILED_OUTS


def _account_for(persona: Persona):
    sheet = persona.character_sheet
    if sheet is None:
        return None
    from world.magic.services.gain import account_for_sheet  # noqa: PLC0415

    return account_for_sheet(sheet)


def _collect_fine(case: JusticeCase) -> None:
    if case.sentence_kind != SentenceKind.FINE or case.sentence_amount <= 0:
        return
    from world.currency.services import get_or_create_purse  # noqa: PLC0415

    sheet = case.persona.character_sheet
    if sheet is None:
        return
    purse = get_or_create_purse(sheet)
    debit = min(purse.balance, case.sentence_amount)
    purse.balance -= debit
    purse.save(update_fields=["balance"])
