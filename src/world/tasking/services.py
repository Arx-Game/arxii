"""Tasking service functions (#2820 phase 1).

The NPC fulfillment path: an org leader issues an `OrgTask`, a handler
dispatches an owned `NPCAsset` (rolling the dispatch check immediately),
and the game clock resolves the job at deadline with the agent's own check.

Double-check semantics: the handler's dispatch check models briefing
quality — its success level shifts the agent's roll by
`DISPATCH_MARGIN_STEP` tenths of a rank (a gain at the handler's level, a loss at the agent's),
never replacing it.
The agent's resolution check is the tradecraft; its outcome tier selects the payout
route and grades the risk pool (ADR-0092).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from world.assets.constants import AssetStatus
from world.checks.services import (
    difficulty_points,
    difficulty_step_points,
    load_difficulty_tables,
    own_level_points,
)
from world.predicates.validation import validate_predicate_tree
from world.progression.services.skill_development import get_character_path_level
from world.tasking.constants import (
    BRIEFING_TENTHS_PER_SUCCESS,
    DISPATCH_MARGIN_STEP,
    TaskStatus,
    TaskTargetKind,
)
from world.tasking.exceptions import (
    AgentUnavailableError,
    ForeignAgentError,
    HandlerNotMemberError,
    NoActiveFulfillmentError,
    TargetConsentError,
    TaskNotEligibleError,
    TaskNotOpenError,
    TaskResolutionError,
)
from world.tasking.models import OrgTask, TaskFulfillment, TaskTemplate

if TYPE_CHECKING:
    from django.db.models import QuerySet

    from world.areas.models import Area
    from world.assets.models import NPCAsset
    from world.character_sheets.models import CharacterSheet
    from world.checks.types import CheckResult
    from world.roster.models import RosterTenure
    from world.scenes.models import Persona
    from world.societies.models import Organization
    from world.tasking.models import TaskOutcomeRoute

_DEFAULT_REPORT = "{agent} reports back on {task}: nothing worth passing along."

# Tenths of a rank, at the agent's own level (#6099), per aptitude band (#2827 phase 4).
APTITUDE_STEP = 5
_APTITUDE_BAND_RANGE = (-1, 2)


def aptitude_band(persona, category: str) -> int:
    """The agent's band for a job family, minted lazily on first read."""
    import random  # noqa: PLC0415

    from world.tasking.models import NpcTaskAptitude  # noqa: PLC0415

    row = NpcTaskAptitude.objects.filter(persona=persona, category=category).first()
    if row is None:
        # S311/NOSONAR: game RNG for NPC flavor, not crypto.
        band = random.randint(*_APTITUDE_BAND_RANGE)  # noqa: S311 # NOSONAR
        row, _ = NpcTaskAptitude.objects.get_or_create(
            persona=persona, category=category, defaults={"band": band}
        )
    return row.band


def _pc_tenure_for_sheet(sheet_id):
    from world.roster.models import RosterTenure  # noqa: PLC0415

    return RosterTenure.objects.filter(
        roster_entry__character_sheet_id=sheet_id,
        end_date__isnull=True,
    ).first()


def _whose_affair(task: OrgTask) -> tuple[list[Persona], list[Organization | None]]:
    """The people and the organizations a job's target belongs to (#2833 addendum).

    Land that nobody holds has None for its organization.
    """
    target = task.get_active_target()
    if target is None:
        return [], []
    if task.target_kind == TaskTargetKind.PERSONA:
        return [target], []
    if task.target_kind == TaskTargetKind.ORG:
        return [], [target]
    if task.target_kind == TaskTargetKind.DOMAIN:
        return [], [target.owner_org]
    if task.target_kind == TaskTargetKind.CRISIS:
        return [], [target.target_org]
    return [], []


def _consent_owner_tenures(task: OrgTask) -> list[RosterTenure]:
    """PC tenures whose espionage consent gates this job (#2833 addendum).

    A person is asked themselves; an organization is asked through its PC leadership. An NPC,
    or an organization no PC leads, has no tenure and is always-on. An organization's work on
    itself, its own land or its own crisis is nobody else's affair, so nobody is asked, and
    the issuer is never asked for their own leave (#5709).
    """
    from world.societies.models import OrganizationMembership  # noqa: PLC0415

    people, orgs = _whose_affair(task)
    sheet_ids = {persona.character_sheet_id for persona in people}
    sheet_ids.update(
        OrganizationMembership.objects.filter(
            organization__in=[org for org in orgs if org is not None and org.pk != task.org_id],
            left_at__isnull=True,
            exiled_at__isnull=True,
            rank__can_manage_ranks=True,
        ).values_list("persona__character_sheet_id", flat=True)
    )
    sheet_ids.discard(task.issued_by.character_sheet_id)
    tenures = [_pc_tenure_for_sheet(sheet_id) for sheet_id in sheet_ids]
    return [tenure for tenure in tenures if tenure is not None]


def _assert_target_consent(task: OrgTask) -> None:
    """#2833: offensive jobs against a PC (or PC-led org/domain) route through
    the espionage consent category AT ISSUE TIME: the task refuses creation,
    so there is never an offscreen surprise. NPC targets and defensive jobs
    (quash/soothe-only templates) are ungated."""
    from world.consent.models import SocialConsentCategory  # noqa: PLC0415
    from world.consent.services import consent_blocks_targeting  # noqa: PLC0415
    from world.tasking.spy_payouts import template_is_offensive  # noqa: PLC0415

    if not template_is_offensive(task.template):
        return
    owner_tenures = _consent_owner_tenures(task)
    if not owner_tenures:
        return  # NPC target / NPC-led org: always-on
    issuer_tenure = _pc_tenure_for_sheet(task.issued_by.character_sheet_id)
    category = SocialConsentCategory.objects.filter(key="espionage").first()
    for owner_tenure in owner_tenures:
        if consent_blocks_targeting(
            owner_tenure=owner_tenure, category=category, actor_tenure=issuer_tenure
        ):
            raise TargetConsentError


def _is_active_member(persona: Persona, org: Organization) -> bool:
    from world.societies.models import OrganizationMembership  # noqa: PLC0415

    return OrganizationMembership.objects.filter(
        organization=org,
        persona=persona,
        left_at__isnull=True,
        exiled_at__isnull=True,
    ).exists()


def _is_eligible(template: TaskTemplate, persona: Persona) -> bool:
    """``template.eligibility_rule`` says who may issue and who may take; empty stops nobody.

    A saved rule the game cannot read lets nobody through, so it never breaks the board.
    """
    from world.predicates.predicates import CharacterPredicateContext, evaluate  # noqa: PLC0415

    rule = template.eligibility_rule or {}
    if validate_predicate_tree(rule):
        return False
    context = CharacterPredicateContext(
        persona.character_sheet.character, presented_persona=persona
    )
    return evaluate(rule, context)


def _assert_eligible(template: TaskTemplate, persona: Persona) -> None:
    if not _is_eligible(template, persona):
        raise TaskNotEligibleError


def tasks_on_board(tasks: QuerySet[OrgTask], persona: Persona) -> QuerySet[OrgTask]:
    """``tasks`` without the open ones ``persona`` may not take (ADR-0027).

    The issuer, and whoever oversees the organization, still see them to follow progress.
    """
    from world.societies.office_services import overseen_org_ids  # noqa: PLC0415

    on_offer = tasks.filter(status=TaskStatus.OPEN).values("template_id")
    ruled = TaskTemplate.objects.filter(pk__in=on_offer).exclude(eligibility_rule={})
    closed = [template.pk for template in ruled if not _is_eligible(template, persona)]
    if not closed:
        return tasks
    return tasks.exclude(
        Q(status=TaskStatus.OPEN, template_id__in=closed)
        & ~Q(issued_by=persona)
        & ~Q(org_id__in=overseen_org_ids(persona))
    )


def create_task(  # noqa: PLR0913 - the six target kwargs are co-equal discriminator legs
    template: TaskTemplate,
    org: Organization,
    issued_by: Persona,
    *,
    target_room=None,
    target_org=None,
    target_domain=None,
    target_persona=None,
    target_crisis=None,
    target_band=None,
) -> OrgTask:
    """Create an OPEN task instance. Caller (view/action) gates leadership."""
    _assert_eligible(template, issued_by)
    task = OrgTask(
        template=template,
        org=org,
        issued_by=issued_by,
        target_kind=template.target_kind,
        target_room=target_room,
        target_org=target_org,
        target_domain=target_domain,
        target_persona=target_persona,
        target_crisis=target_crisis,
        target_band=target_band,
    )
    _assert_target_consent(task)
    task.derived_difficulty = _steward_difficulty(task)
    task.full_clean()
    task.save()
    return task


def task_difficulty(task: OrgTask) -> int:
    """The target difficulty every roll on ``task`` uses (#696 gap 8).

    The steward-set ``derived_difficulty`` when it exists, else the template's
    static ``check_difficulty_level``: the handler's dispatch check, the agent's
    resolution check and a PC pickup's AUTHORED CHECKs all read this one
    number, so a well-briefed job is easier however it is run.
    """
    if task.derived_difficulty is not None:
        return task.derived_difficulty
    return difficulty_points(task.template.check_difficulty_level)


def _target_area(task: OrgTask) -> Area | None:
    """The Area a task's target sits in, for the local-order read (#696 gap 8).

    A room target reads its profile's area, a domain target its domain's; the
    other target kinds (org, persona, crisis, band, none) have no one place,
    so they read as a quiet area.
    """
    if task.target_room is not None:
        return task.target_room.area
    if task.target_domain is not None:
        return task.target_domain.area
    return None


def _steward_difficulty(task: OrgTask) -> int:
    """Issue-time difficulty for a PC run of ``task`` (#696 gap 8).

    The base is the template's level (a level 0 template reads as level 1),
    moved by the local order at the target's area (``area_order_pressure``,
    a tenth of a level per point). The steward's own check against the
    template's check type rolls against that base and then shifts it by
    ``BRIEFING_TENTHS_PER_SUCCESS`` per success level: a well-briefed
    job is easier, a botched briefing harder. No difficulty word bounds the
    result (#5405). The roll is spent here and never stored; only the number
    survives on ``OrgTask.derived_difficulty``.
    """
    from world.checks.services import perform_check_with_modifiers  # noqa: PLC0415
    from world.locations.services import area_order_pressure  # noqa: PLC0415

    level = max(1, task.template.check_difficulty_level)
    tables = load_difficulty_tables()
    pressure = area_order_pressure(_target_area(task))
    base = difficulty_points(level, tables) + difficulty_step_points(pressure, level, tables)
    result = perform_check_with_modifiers(
        task.issued_by.character_sheet.character,
        task.template.check_type,
        target_difficulty=base,
    )
    eased = BRIEFING_TENTHS_PER_SUCCESS * result.success_level
    return base - difficulty_step_points(eased, level, tables)


@transaction.atomic
def assign_agent(task: OrgTask, npc_asset: NPCAsset, handler: Persona) -> TaskFulfillment:
    """Dispatch an owned, active agent on an OPEN task.

    Rolls the handler's dispatch check now (with condition/equipment
    modifiers — the handler is a live PC) and stores its margin for the
    agent's resolution roll. Sets the deadline from the template duration.
    """
    from world.checks.services import perform_check_with_modifiers  # noqa: PLC0415

    if task.status != TaskStatus.OPEN:
        raise TaskNotOpenError
    if npc_asset.status != AssetStatus.ACTIVE:
        raise AgentUnavailableError
    # Dispatchable agents: the handler's own, or the issuing org's roster
    # (#2820 phase 2 — org-held rows; membership is checked below either way).
    owns_personally = npc_asset.promoter_persona_id == handler.pk
    org_held_by_issuer = (
        npc_asset.promoter_org_id is not None and npc_asset.promoter_org_id == task.org_id
    )
    if not (owns_personally or org_held_by_issuer):
        raise ForeignAgentError
    if not _is_active_member(handler, task.org):
        raise HandlerNotMemberError
    _assert_eligible(task.template, handler)

    handler_character = handler.character_sheet.character
    dispatch_result = perform_check_with_modifiers(
        handler_character,
        task.template.check_type,
        target_difficulty=task_difficulty(task),
    )
    fulfillment = TaskFulfillment(
        task=task,
        npc_asset=npc_asset,
        handler=handler,
        handler_check_outcome=dispatch_result.outcome,
        handler_margin=dispatch_result.success_level * DISPATCH_MARGIN_STEP,
    )
    fulfillment.full_clean()
    fulfillment.save()

    task.status = TaskStatus.ASSIGNED
    task.deadline = timezone.now() + task.template.duration
    task.save(update_fields=["status", "deadline"])
    return fulfillment


def target_label(task: OrgTask) -> str:
    """What a reader calls the job's target: its name, where it has one (#5709).

    A crisis has none and reads "Trouble on The March", its own ``str()``. A persona's
    ``str()`` adds its type, and a predator band's adds the stage a scout is sent to learn.
    """
    target = task.get_active_target()
    if target is None:
        return "the job"
    if task.target_kind == TaskTargetKind.ROOM:
        return target.objectdb.db_key
    return task.get_active_target_name()


def _write_report(
    route: TaskOutcomeRoute | None,
    task: OrgTask,
    fulfillment: TaskFulfillment,
) -> str:
    agent_name = fulfillment.npc_asset.asset_persona.name
    if route is None or not route.report_template:
        return _DEFAULT_REPORT.format(agent=agent_name, task=task.template.name)
    return route.report_template.format(
        task=task.template.name,
        target=target_label(task),
        agent=agent_name,
    )


def _apply_route_payouts(
    route: TaskOutcomeRoute, task: OrgTask, fulfillment: TaskFulfillment
) -> list[str]:
    """Money/clue payouts land on the handler; spy payouts (#2833) apply per
    target kind. Returns extra report lines from the spy payouts."""
    from world.assets.services import draw_clue_from_pool  # noqa: PLC0415
    from world.clues.services import find_clue  # noqa: PLC0415
    from world.currency.services import deliver_mission_money  # noqa: PLC0415
    from world.roster.models import RosterEntry  # noqa: PLC0415
    from world.tasking.spy_payouts import apply_spy_payouts  # noqa: PLC0415

    handler_sheet = fulfillment.handler.character_sheet
    if route.money_reward > 0:
        deliver_mission_money(
            recipient_sheet=handler_sheet,
            amount=route.money_reward,
            ref=f"task:{fulfillment.task_id}",
            reason_label="task reward",
        )
    if route.clue_pool_id is not None:
        roster_entry = RosterEntry.objects.filter(character_sheet=handler_sheet).first()
        if roster_entry is not None:
            drawn = draw_clue_from_pool(route.clue_pool, roster_entry)
            if drawn is not None:
                find_clue(roster_entry, drawn)
    lines = apply_spy_payouts(route, task, fulfillment)
    if route.collection_success_level is not None:
        lines.extend(_land_route_collection(route, task, handler_sheet))
    lines.extend(_flag_pact_betrayal(task))
    return lines


def _land_route_collection(
    route: TaskOutcomeRoute, task: OrgTask, handler_sheet: CharacterSheet
) -> list[str]:
    """Lands the issuing org's income collection at the route's authored grade (#696 item 2).

    Catastrophe (a very negative authored level mapping through
    ``_collection_band_pct`` to None) is the authored Critical Failure route: the
    pools are lost and ``collect_org_income`` raises ``ValidationError`` when
    there was nothing to gather in the first place — either way this stays a
    report line, never a hard failure of the task resolution itself. The debt-first
    + member-allowance + materials-allowance legs ride along via ``collect_and_distribute``
    (#2540), so a route-graded landing also services the org's debt principal and pays its
    active members coin and (per category) raw materials before the remainders settle in
    the treasury / ``OrgMaterialStock``.
    """
    from django.core.exceptions import ValidationError  # noqa: PLC0415

    from world.currency.services import collect_and_distribute  # noqa: PLC0415

    try:
        dispatch = collect_and_distribute(
            organization=task.org,
            character=handler_sheet.character,
            success_level_override=route.collection_success_level,
        )
    except ValidationError:
        return ["The coffers held nothing worth collecting."]
    lines = [f"The levy run brought in {dispatch.collection.landed} coppers."]
    if dispatch.debt_principal_paid > 0:
        lines.append(f"{dispatch.debt_principal_paid} coppers went to the house's creditors.")
    if dispatch.allowance.member_count > 0:
        lines.append(f"Allowances went out to {dispatch.allowance.member_count} members.")
    if dispatch.material_allowance.total_by_category:
        lines.append(
            f"Raw materials went out to {dispatch.material_allowance.member_count} members."
        )
    if dispatch.auto_sold > 0:
        lines.append(f"Extra stores were sold off for {dispatch.auto_sold} coppers.")
    return lines


def _flag_pact_betrayal(task: OrgTask) -> list[str]:
    """A hostile job against a pact partner stamps BETRAYAL (#2999).

    Runs after the payouts land so the knife is real before the world hears
    of it. Only offensive templates against an org target qualify.
    """
    from world.societies.houses.pact_services import flag_betrayal_between  # noqa: PLC0415
    from world.tasking.spy_payouts import template_is_offensive  # noqa: PLC0415

    if task.target_org_id is None or not template_is_offensive(task.template):
        return []
    betrayed = flag_betrayal_between(task.org, task.target_org)
    if betrayed == 0:
        return []
    return [
        f"Word will spread: {task.org.name} moved against a sworn partner. "
        f"{betrayed} pact(s) lie broken."
    ]


def _apply_risk_pool(
    task: OrgTask,
    fulfillment: TaskFulfillment,
    agent_character,
    check_result: CheckResult,
) -> CheckResult:
    """Grade the template's consequence pool with the agent's roll (ADR-0092).

    The pool's ASSET_STATUS effects are the only path by which tasking ever
    compromises or loses an agent; the dispatched asset rides the context so
    the effect scopes to it alone. Returns the roll with its resolved success level, or
    ``check_result`` itself when the template has no pool.
    """
    from world.checks.consequence_resolution import (  # noqa: PLC0415
        apply_resolution,
        select_consequence_from_result,
    )
    from world.checks.types import ResolutionContext  # noqa: PLC0415

    pool = task.template.consequence_pool
    if pool is None:
        return check_result
    pending = select_consequence_from_result(
        agent_character,
        check_result,
        pool.cached_consequences,
    )
    apply_resolution(
        pending,
        ResolutionContext(character=agent_character, npc_asset=fulfillment.npc_asset),
    )
    return pending.check_result


@transaction.atomic
def resolve_task(task: OrgTask) -> TaskFulfillment:
    """Resolve an ASSIGNED task now: agent check -> route payouts + risk pool."""
    from world.checks.services import perform_check  # noqa: PLC0415

    if task.status != TaskStatus.ASSIGNED:
        raise TaskResolutionError
    fulfillment = task.fulfillments.filter(is_active=True, npc_asset__isnull=False).first()
    if fulfillment is None:
        raise NoActiveFulfillmentError

    agent_persona = fulfillment.npc_asset.asset_persona
    agent_character = agent_persona.character_sheet.character
    # A good briefing counts at the handler's level. A bad one costs at the agent's, so a
    # stronger handler's slip is no worse than a weaker one's.
    handler_character = fulfillment.handler.character_sheet.character
    briefer = handler_character if fulfillment.handler_margin > 0 else agent_character
    check_result = perform_check(
        agent_character,
        task.template.check_type,
        task_difficulty(task),
        extra_modifiers=own_level_points(
            fulfillment.handler_margin, get_character_path_level(briefer)
        )
        + own_level_points(
            APTITUDE_STEP * aptitude_band(agent_persona, task.template.category),
            get_character_path_level(agent_character),
        ),
    )

    route = task.template.outcome_routes.filter(outcome_tier=check_result.outcome).first()
    spy_lines: list[str] = []
    if route is not None:
        spy_lines = _apply_route_payouts(route, task, fulfillment)
    check_result = _apply_risk_pool(task, fulfillment, agent_character, check_result)

    now = timezone.now()
    fulfillment.resolved_outcome = check_result.outcome
    fulfillment.report = "\n".join([_write_report(route, task, fulfillment), *spy_lines])
    fulfillment.resolved_at = now
    fulfillment.save(update_fields=["resolved_outcome", "report", "resolved_at"])

    task.status = TaskStatus.COMPLETED if check_result.success_level > 0 else TaskStatus.FAILED
    task.resolved_at = now
    task.save(update_fields=["status", "resolved_at"])
    return fulfillment


def resolve_due_tasks() -> int:
    """Game-clock sweep: resolve every ASSIGNED task whose deadline has passed.

    Also fails out tasks whose PC mission fulfillment was abandoned or
    expired (#2820 phase 5) — the mission walked away, so the job did too.
    """
    due = OrgTask.objects.filter(
        status=TaskStatus.ASSIGNED,
        deadline__lte=timezone.now(),
    )
    count = 0
    for task in due:
        resolve_task(task)
        count += 1
    count += _sweep_dead_pc_fulfillments()
    return count


def _sweep_dead_pc_fulfillments() -> int:
    from world.missions.constants import MissionStatus  # noqa: PLC0415

    dead = TaskFulfillment.objects.filter(
        is_active=True,
        task__status=TaskStatus.ASSIGNED,
        mission_instance__isnull=False,
        mission_instance__status__in=[MissionStatus.ABANDONED, MissionStatus.EXPIRED],
    ).select_related("task")
    count = 0
    now = timezone.now()
    for fulfillment in dead:
        task = fulfillment.task
        fulfillment.report = "The job was left unfinished."
        fulfillment.resolved_at = now
        fulfillment.save(update_fields=["report", "resolved_at"])
        task.status = TaskStatus.FAILED
        task.resolved_at = now
        task.save(update_fields=["status", "resolved_at"])
        count += 1
    return count


@transaction.atomic
def accept_task(task: OrgTask, handler: Persona) -> TaskFulfillment:
    """A member picks up a PC-fulfillable task as a mission (#2820 phase 5).

    Spawns a normal MissionInstance from the template's linked mission
    (`staff_assign_mission`, the same giver-less primitive board takes use);
    the run's terminal route grades into the task's own outcome-route table
    via `resolve_task_for_mission`.
    """
    from world.missions.services.run import staff_assign_mission  # noqa: PLC0415

    if task.status != TaskStatus.OPEN:
        raise TaskNotOpenError
    if task.template.mission_template_id is None:
        raise TaskResolutionError
    if not _is_active_member(handler, task.org):
        raise HandlerNotMemberError
    _assert_eligible(task.template, handler)

    character = handler.character_sheet.character
    instance = staff_assign_mission(
        task.template.mission_template,
        character,
        persona=handler,
    )
    fulfillment = TaskFulfillment(
        task=task,
        mission_instance=instance,
        handler=handler,
    )
    fulfillment.full_clean()
    fulfillment.save()
    task.status = TaskStatus.ASSIGNED
    task.save(update_fields=["status"])
    return fulfillment


def resolve_task_for_mission(instance, route=None) -> None:
    """Terminal-completion seam (#2820 phase 5) — mirrors the crisis seam.

    Called from missions' ``_finish_terminal``; a cheap no-op for every run
    that isn't fulfilling an OrgTask. The mission's terminal route tier
    lands on the SAME TaskOutcomeRoute table the NPC path uses — one
    authored payout surface, two execution engines. No risk pool here: the
    PC ran the job themselves; asset exposure is the NPC path's stake.
    """
    fulfillment = (
        TaskFulfillment.objects.filter(mission_instance=instance, is_active=True)
        .select_related("task")
        .first()
    )
    if fulfillment is None:
        return
    task = fulfillment.task
    if task.status != TaskStatus.ASSIGNED:
        return

    outcome_tier = route.outcome_tier if route is not None else None
    task_route = None
    spy_lines: list[str] = []
    if outcome_tier is not None:
        task_route = task.template.outcome_routes.filter(outcome_tier=outcome_tier).first()
    if task_route is not None:
        spy_lines = _apply_route_payouts(task_route, task, fulfillment)

    # A BRANCH terminal (route=None) or a success-tier route completes the
    # task; a failure-tier terminal fails it.
    succeeded = outcome_tier is None or outcome_tier.success_level > 0
    now = timezone.now()
    fulfillment.resolved_outcome = outcome_tier
    if task_route is not None and task_route.report_template:
        fulfillment.report = task_route.report_template.format(
            task=task.template.name,
            target=target_label(task),
            agent=fulfillment.handler.name,
        )
    else:
        fulfillment.report = f"{fulfillment.handler.name} saw to {task.template.name} personally."
    if spy_lines:
        fulfillment.report = "\n".join([fulfillment.report, *spy_lines])
    fulfillment.resolved_at = now
    fulfillment.save(update_fields=["resolved_outcome", "report", "resolved_at"])
    task.status = TaskStatus.COMPLETED if succeeded else TaskStatus.FAILED
    task.resolved_at = now
    task.save(update_fields=["status", "resolved_at"])
