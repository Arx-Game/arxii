"""Mission after-action reporting (#1753).

The RESOLVED → COMPLETE step: a player reports a resolved mission's outcome to a
**Functionary** of the mission's report-to role (#1766), choosing a *style* that modulates
the payout. Money is delivered here (``apply_deed_rewards``), not at resolution — a mission
with no one to report to never reaches this path (it completes at resolution; legend spreads,
no coin).

Styles (Apostate's design):
- **Humble** — +1 Bene resonance, lower fame/prestige, baseline money.
- **Accurate** — baseline money + fame/prestige (the promised payout).
- **Embellished** — a manipulation check against the giver (charm + Persuasion, +Manipulation
  specialization if held; difficulty from the giver's standing). Success doubles the money and
  raises fame/prestige; failure keeps the baseline. Grants +1 Insidia. Only offered to a
  reporter who has the Persuasion skill.
- **Mostly-accurate** — a check to report around the truth (#1765): success dodges the criminal
  consequences (heat + the society sting) a CRIME_WATCH line would mint; failure applies them.
  Never grants the fame/prestige swing either way. Rides **Con** (charm + Persuasion +
  Manipulation — ratified 2026-07-03).

Reporting a masked deed barefaced (the run was accepted under a different persona than the one
reporting) risks the *association chance* (#1765): a failed check copies the mask's pursuit heat
onto the reporting persona — the rep-with-thieves-but-not-with-nobles tradeoff.

Magnitudes are PLACEHOLDER pending a tuning pass.
"""

from __future__ import annotations

from dataclasses import dataclass
from itertools import chain
from typing import TYPE_CHECKING

from django.db import transaction
from django.utils import timezone

from world import award_sizes
from world.missions.constants import (
    DeedRewardKind,
    DeedRewardSink,
    MissionStatus,
    ReportStyle,
)
from world.missions.models import MissionDeedRewardLine
from world.missions.services._situation import mission_situation_ctx
from world.missions.services.play import BeatActionError, participant_for
from world.missions.services.resolution import lock_run
from world.missions.services.rewards import apply_deed_rewards

if TYPE_CHECKING:
    from collections.abc import Iterable

    from evennia.objects.models import ObjectDB

    from world.missions.models import MissionDeedRecord, MissionInstance
    from world.npc_services.models import Functionary, NPCRole
    from world.skills.models import Specialization

# PLACEHOLDER tuning — fame/prestige swing per report style, and the resonance a style grants.
_FAME_PRESTIGE_DELTA = 5
_ERR_NOT_AWAITING_REPORT = "This mission is not awaiting a report."
_STYLE_RESONANCE = {ReportStyle.HUMBLE: "Bene", ReportStyle.EMBELLISHED: "Insidia"}


class MissionReportError(BeatActionError):
    """A report request that can't proceed (wrong state / no giver / not co-located / no skill)."""


@dataclass(frozen=True)
class MissionReportResult:
    """Outcome of a mission report."""

    instance: MissionInstance
    style: str
    functionary: Functionary
    # None unless the style was EMBELLISHED; then True/False for the manipulation check.
    embellish_success: bool | None = None
    # None unless the style was MOSTLY_ACCURATE; then True/False for the dodge check (#1765).
    dodge_success: bool | None = None
    # What the reporter was paid, in coppers.
    money: int = 0


def report_to_role_for(instance: MissionInstance) -> NPCRole | None:
    """The NPCRole a run reports to: the template's ``report_to_role``, else the giver's role.

    Returns ``None`` when there is no NPC to report to (a trigger/environment giver) — such a
    run completes at resolution instead of pausing at RESOLVED.
    """
    role = instance.template.report_to_role
    if role is not None:
        return role
    offer = instance.source_offer
    return offer.role if offer is not None else None


def _report_functionary(character: ObjectDB, role: NPCRole) -> Functionary | None:
    """A Functionary of ``role`` standing in ``character``'s current room, or None (#1766)."""
    from world.npc_services.functionaries import functionaries_in_location  # noqa: PLC0415

    return functionaries_in_location(character.location).filter(role=role).first()


def _due_lines(instance: MissionInstance) -> dict[MissionDeedRecord, list[MissionDeedRewardLine]]:
    """The reward lines the run's report pays, by deed, in the order they were done (#5780).

    A random turn halfway pays on its own deed and the ending on another. A mission can come
    back to a beat, and a random turn that comes up again there is the same reward: each
    recipient is due it from the first deed that names them, so a friend who joined between
    the two visits is paid too. A line has no paid mark of its own: the run's status is the
    mark. ``report_mission`` pays the lines of a RESOLVED run and makes it COMPLETE in one
    transaction, under a lock.
    """
    due: dict[MissionDeedRecord, list[MissionDeedRewardLine]] = {}
    first_deed: dict[tuple[int, int], int] = {}
    for line in (
        MissionDeedRewardLine.objects.filter(deed__instance=instance)
        .select_related("deed")
        .order_by("deed_id", "pk")
    ):
        turn_id = line.deed.route_candidate_id
        if (
            turn_id is not None
            and first_deed.setdefault((turn_id, line.recipient_id), line.deed_id) != line.deed_id
        ):
            continue
        due.setdefault(line.deed, []).append(line)
    return due


def _base_money_for(lines: Iterable[MissionDeedRewardLine], reporter: ObjectDB) -> int:
    """Total authored IMMEDIATE/MONEY the reporter is due on ``lines``."""
    return sum(
        line.amount or 0
        for line in lines
        if line.recipient_id == reporter.pk
        and line.kind == DeedRewardKind.IMMEDIATE
        and line.sink == DeedRewardSink.MONEY
    )


# ---------------------------------------------------------------------------
# Embellished — the manipulation check
# ---------------------------------------------------------------------------


def reporter_can_embellish(reporter: ObjectDB) -> bool:
    """True when the reporter has the Persuasion skill (the gate that offers Embellished)."""
    return reporter.traits.get_base_trait_value("Persuasion") > 0


def _manipulation_specialization(reporter: ObjectDB) -> Specialization | None:
    """The Manipulation specialization if the reporter holds it (folds into the check)."""
    from world.skills.models import CharacterSpecializationValue  # noqa: PLC0415

    held = (
        CharacterSpecializationValue.objects.filter(
            character_id=reporter.pk, specialization__name__iexact="Manipulation", value__gt=0
        )
        .select_related("specialization")
        .first()
    )
    return held.specialization if held is not None else None


def _embellish_difficulty(functionary: Functionary, instance: MissionInstance) -> int:  # noqa: ARG001
    """Difficulty of the embellish check, from the giver's standing toward the reporter (#1697).

    Class-1 Functionaries carry no persistent standing, so this is Normal at the mission's level
    today (#5405); when class-2 Standing NPCs become report targets the difficulty reads their
    ``NPCStanding.affection``.
    """
    from world.checks.gm_words import gm_word_difficulty  # noqa: PLC0415
    from world.missions.services.resolution import mission_level  # noqa: PLC0415
    from world.scenes.action_constants import DifficultyChoice  # noqa: PLC0415

    return gm_word_difficulty(DifficultyChoice.NORMAL, mission_level(instance.template))


def _run_embellish_check(
    reporter: ObjectDB, functionary: Functionary, instance: MissionInstance
) -> bool:
    """Roll the manipulation check against the giver. Raises if the reporter can't embellish."""
    from world.checks.models import CheckType  # noqa: PLC0415
    from world.checks.services import perform_check_with_modifiers  # noqa: PLC0415

    if not reporter_can_embellish(reporter):
        msg = "You lack the Persuasion to embellish your account."
        raise MissionReportError(msg)
    check_type = CheckType.objects.filter(name__iexact="Persuasion").first()
    if check_type is None:
        msg = "There is no one here who will hear an embellished account."
        raise MissionReportError(msg)
    result = perform_check_with_modifiers(
        reporter,
        check_type,
        target_difficulty=_embellish_difficulty(functionary, instance),
        specialization=_manipulation_specialization(reporter),
        situation_ctx=mission_situation_ctx(reporter, instance),
    )
    return result.outcome is not None and result.outcome.success_level >= 0


def _run_consequence_dodge_check(
    reporter: ObjectDB, functionary: Functionary, instance: MissionInstance
) -> bool:
    """The mostly-accurate check: report around the truth to dodge the criminal fallout (#1765).

    Ratified (Apostate 2026-07-03): rides **Con** (charm + Persuasion +
    Manipulation — talking someone into a curated version of events) against
    the giver-standing difficulty. Unlike Embellished there is no skill gate —
    anyone may try to talk around the truth; the dice decide. Unseeded worlds
    fail closed (falls back to the bare Persuasion check when Con is absent).
    """
    from world.checks.models import CheckType  # noqa: PLC0415
    from world.checks.services import perform_check_with_modifiers  # noqa: PLC0415

    check_type = (
        CheckType.objects.filter(name__iexact="Con").first()
        or CheckType.objects.filter(name__iexact="Persuasion").first()
    )
    if check_type is None:
        return False  # unseeded world: the dodge simply fails, consequences apply.
    result = perform_check_with_modifiers(
        reporter,
        check_type,
        target_difficulty=_embellish_difficulty(functionary, instance),
        situation_ctx=mission_situation_ctx(reporter, instance),
    )
    return result.outcome is not None and result.outcome.success_level >= 0


def _apply_masked_deed_association(
    instance: MissionInstance, reporter: ObjectDB, functionary: Functionary
) -> None:
    """The association chance (#1765): reporting a masked run barefaced risks the link.

    When the run was accepted under one persona (the mask) and the report is collected under
    another (the face taking the renown), a failed check copies the mask's pursuit heat onto
    the reporting persona via :func:`world.justice.services.associate_heat` — the same seam
    the #1334 secrets-outing writer uses later. Success means nobody made the connection.
    Ratified (Apostate 2026-07-03): **Deceive** (presence + Persuasion + Manipulation) —
    fooling people in the moment is the disguise-adjacent frame; the full crafted-disguise
    quality/identification loop is the appearance epic's later scope. Unseeded worlds fail
    harsh (association happens without a roll) — consistent with the dodge failing closed.
    """
    from world.checks.models import CheckType  # noqa: PLC0415
    from world.checks.services import perform_check_with_modifiers  # noqa: PLC0415
    from world.justice.services import associate_heat  # noqa: PLC0415
    from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

    mask = instance.accepted_as_persona
    sheet = reporter.character_sheet
    if mask is None or sheet is None or mask.character_sheet_id != sheet.pk:
        return
    reporting_persona = active_persona_for_sheet(sheet)
    if reporting_persona is None or reporting_persona.pk == mask.pk:
        return
    check_type = (
        CheckType.objects.filter(name__iexact="Deceive").first()
        or CheckType.objects.filter(name__iexact="Persuasion").first()
    )
    if check_type is not None:
        result = perform_check_with_modifiers(
            reporter,
            check_type,
            target_difficulty=_embellish_difficulty(functionary, instance),
            situation_ctx=mission_situation_ctx(reporter, instance),
        )
        if result.outcome is not None and result.outcome.success_level >= 0:
            return  # slipped away clean — nobody connected the faces.
    associate_heat(from_persona=mask, to_persona=reporting_persona)


# ---------------------------------------------------------------------------
# Style effects
# ---------------------------------------------------------------------------


def _deliver_bonus_money(reporter: ObjectDB, amount: int) -> None:
    from world.currency.services import deliver_mission_money  # noqa: PLC0415

    sheet = reporter.character_sheet
    if sheet is not None and amount > 0:
        deliver_mission_money(recipient_sheet=sheet, amount=amount, ref="mission-embellish-bonus")


def _apply_fame_prestige(reporter: ObjectDB, delta: int) -> None:
    if delta == 0:
        return
    from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415
    from world.societies.renown import (  # noqa: PLC0415
        award_deed_prestige,
        fame_gain_for,
        set_persona_fame,
    )

    sheet = reporter.character_sheet
    if sheet is None:
        return
    # The renown lands on the face that reports it (#5403).
    persona = active_persona_for_sheet(sheet)
    # #5381: a gain takes the character's fame lever; a humble report's loss does not.
    set_persona_fame(persona, persona.fame_points + fame_gain_for(persona, delta))
    award_deed_prestige(persona, delta)


def _grant_style_resonance(reporter: ObjectDB, style: str) -> None:
    name = _STYLE_RESONANCE.get(style)
    if name is None:
        return
    sheet = reporter.character_sheet
    if sheet is None:
        return
    from world.magic.constants import GainSource  # noqa: PLC0415
    from world.magic.models import Resonance  # noqa: PLC0415
    from world.magic.services.resonance import grant_resonance  # noqa: PLC0415

    resonance = Resonance.objects.filter(name__iexact=name).first()
    if resonance is None:
        return  # not seeded — skip the thematic flourish
    grant_resonance(sheet, resonance, award_sizes.RESONANCE_SMALL, source=GainSource.MISSION_REPORT)


def _apply_style_payout(
    *,
    instance: MissionInstance,
    style: str,
    reporter: ObjectDB,
    functionary: Functionary,
) -> tuple[bool | None, bool | None, int]:
    """Deliver money / fame-prestige / resonance for the style.

    Returns ``(embellish_success, dodge_success, money)``: the first two are None unless their
    style ran, and the money is what the reporter was paid.
    """
    due = _due_lines(instance)
    base_money = _base_money_for(chain.from_iterable(due.values()), reporter)

    embellish_success: bool | None = None
    if style == ReportStyle.EMBELLISHED:
        embellish_success = _run_embellish_check(reporter, functionary, instance)
    dodge_success: bool | None = None
    if style == ReportStyle.MOSTLY_ACCURATE:
        dodge_success = _run_consequence_dodge_check(reporter, functionary, instance)

    # Baseline money (all styles) — the authored lines of every deed of the run. CRIME_WATCH is live
    # (#1765): it mints at the report room unless the dodge succeeded; RUMOR
    # stays skip_unbuilt. The association chance runs regardless of style —
    # dodging the *new* consequence doesn't erase the risk of being connected
    # to the mask that already carries the heat.
    for deed, lines in due.items():
        apply_deed_rewards(
            deed,
            lines=lines,
            skip_unbuilt=True,
            room=reporter.location,
            skip_criminal=bool(dodge_success),
        )
    if due:
        _apply_masked_deed_association(instance, reporter, functionary)

    # Scale the embellishment bonus with the authored base payout.
    bonus = 0
    if style == ReportStyle.EMBELLISHED and embellish_success and base_money > 0:
        bonus = base_money * award_sizes.MONEY_FULL_BONUS
        _deliver_bonus_money(reporter, bonus)

    # Fame/prestige: humble lower, embellish-success higher, accurate flat.
    if style == ReportStyle.HUMBLE:
        _apply_fame_prestige(reporter, -_FAME_PRESTIGE_DELTA)
    elif style == ReportStyle.EMBELLISHED and embellish_success:
        _apply_fame_prestige(reporter, _FAME_PRESTIGE_DELTA)

    _grant_style_resonance(reporter, style)
    # NOTE: a failed embellish should sting the giver's affection toward the reporter; class-1
    # Functionaries carry no persistent NPCStanding, so that's a no-op until class-2 Standing
    # NPCs become report targets — the seam lives here for then.
    return embellish_success, dodge_success, base_money + bonus


def report_mission(
    *, instance: MissionInstance, style: str, reporter: ObjectDB
) -> MissionReportResult:
    """Report a RESOLVED mission to its report-to Functionary and deliver the styled payout.

    Gates: *reporter* is a participant (404 otherwise); the run is RESOLVED; a Functionary of
    the report-to role stands in the reporter's room; the style is offerable (Embellished needs
    Persuasion). On success, delivers the style's money / fame-prestige / resonance, records the
    style, and transitions RESOLVED → COMPLETE. Any participant may report for the group: every
    line pays its own recipient, and the run is reported once.
    """
    if style not in ReportStyle.values:
        msg = f"Unknown reporting style '{style}'."
        raise MissionReportError(msg)
    participant_for(instance, reporter)  # NotParticipantError (404) if not on this mission
    if instance.status != MissionStatus.RESOLVED:
        raise MissionReportError(_ERR_NOT_AWAITING_REPORT)
    role = report_to_role_for(instance)
    if role is None:
        msg = "There is no one to report this mission to."
        raise MissionReportError(msg)
    functionary = _report_functionary(reporter, role)
    if functionary is None:
        msg = f"You must find a {role.name} to report to."
        raise MissionReportError(msg)

    with transaction.atomic():
        # Two players may report at once: the second reads what the first one wrote (#5780).
        status, _node_id, _is_paused = lock_run(instance)
        if status != MissionStatus.RESOLVED:
            raise MissionReportError(_ERR_NOT_AWAITING_REPORT)
        embellish_success, dodge_success, money = _apply_style_payout(
            instance=instance, style=style, reporter=reporter, functionary=functionary
        )
        instance.report_style = style
        instance.reported_at = timezone.now()
        instance.status = MissionStatus.COMPLETE
        instance.completed_at = timezone.now()
        instance.save(update_fields=["report_style", "reported_at", "status", "completed_at"])
    return MissionReportResult(
        instance=instance,
        style=style,
        functionary=functionary,
        embellish_success=embellish_success,
        dodge_success=dodge_success,
        money=money,
    )
