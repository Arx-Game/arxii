"""Service functions for the projects framework.

See: docs/superpowers/specs/2026-05-30-projects-buildings-sanctum-design.md
(subsystem A — Project Framework).
"""

from __future__ import annotations

from collections.abc import Callable
import logging
from typing import TYPE_CHECKING

from django.db import transaction
from django.utils import timezone

from world.projects.constants import (
    TIERED_PERIOD_KINDS,
    CompletionMode,
    ContributionKind,
    ProjectStatus,
)
from world.projects.models import Contribution, ContributionMethod, Project

if TYPE_CHECKING:
    from datetime import datetime, timedelta

    from evennia.objects.models import ObjectDB

    from world.achievements.models import StatDefinition
    from world.items.models import ItemInstance
    from world.scenes.models import Persona
    from world.traits.models import CheckOutcome

logger = logging.getLogger(__name__)


class ProjectNotActiveError(ValueError):
    """Raised when a contribution targets a project that's not ACTIVE."""


def open_project(
    *,
    kind: str,
    owner_persona: Persona,
    lasts: timedelta,
    threshold_target: int | None,
    description: str = "",
) -> Project:
    """Open a project now. It can be funded at once, and it ends when ``lasts`` has passed.

    Every running project is created here (#5685). A row created by hand starts PLANNING,
    which ``add_contribution`` refuses and ``scan_active_projects`` never reads, so this
    function sets the status, ``started_at`` and ``time_limit`` and accepts none of them. The
    kind decides the completion mode (``TIERED_PERIOD_KINDS``).
    The one other writer is ``staff_install_feature``, whose row is COMPLETED from the start.

    ``threshold_target`` has no default, because a SINGLE_THRESHOLD project without one never
    finishes; ``Project.clean`` refuses it here with a ``ValidationError``. Pass ``None`` only
    for a TIERED_PERIOD project with no target.

    The caller then creates the kind's own details row.
    """
    now = timezone.now()
    project = Project(
        kind=kind,
        completion_mode=(
            CompletionMode.TIERED_PERIOD
            if kind in TIERED_PERIOD_KINDS
            else CompletionMode.SINGLE_THRESHOLD
        ),
        status=ProjectStatus.ACTIVE,
        owner_persona=owner_persona,
        started_at=now,
        time_limit=now + lasts,
        threshold_target=threshold_target,
        description=description,
    )
    project.clean()
    project.save()
    return project


@transaction.atomic
def add_contribution(  # noqa: PLR0913
    *,
    project: Project,
    contributor_persona: Persona,
    kind: str,
    ap_amount: int | None = None,
    money_amount: int | None = None,
    item_instance: ItemInstance | None = None,
    check_outcome: CheckOutcome | None = None,
    contribution_method: ContributionMethod | None = None,
    intent_text: str = "",
    privacy_setting: str = "PRIVATE",
) -> Contribution:
    """Add a contribution to an ACTIVE Project and advance current_progress.

    Validates the project is ACTIVE. AP/MONEY/ITEM contributions advance
    progress immediately by their amount (AP) or value (money/100, item=1).
    CHECK contributions are recorded; cron tick applies their progress effect
    after the check resolves.

    Also increments the contributor's `projects.total_contributed` stat for
    achievement tracking (if the StatDefinition exists).
    """
    if project.status != ProjectStatus.ACTIVE:
        msg = (
            f"Project #{project.pk} status is {project.status}, not ACTIVE — "
            "cannot accept contributions."
        )
        raise ProjectNotActiveError(msg)
    if item_instance is not None and item_instance.natural_weapon_gift_id is not None:
        # A natural weapon (#4898) is part of the body; it is never given to a project.
        from django.core.exceptions import ValidationError  # noqa: PLC0415

        from world.items.exceptions import NaturalWeaponNotRemovable  # noqa: PLC0415

        raise ValidationError({"item_instance": NaturalWeaponNotRemovable.user_message})

    contribution = Contribution(
        project=project,
        contributor_persona=contributor_persona,
        kind=kind,
        ap_amount=ap_amount,
        money_amount=money_amount,
        item_instance=item_instance,
        check_outcome=check_outcome,
        contribution_method=contribution_method,
        intent_text=intent_text,
        privacy_setting=privacy_setting,
    )
    contribution.full_clean()
    contribution.save()

    # Immediate progress advancement for non-CHECK kinds.
    progress_delta = 0
    if kind == ContributionKind.AP and ap_amount is not None:
        progress_delta = ap_amount
    elif kind == ContributionKind.MONEY and money_amount is not None:
        # 1 progress per 100 gold (per-kind details may override later).
        progress_delta = money_amount // 100
    elif kind == ContributionKind.ITEM:
        # Placeholder: 1 progress per item. Per-kind details may override.
        progress_delta = 1
    elif kind == ContributionKind.MISSION and ap_amount is not None:
        # MISSION contributions carry the progress amount in ap_amount
        # (the mission reward line's ``amount`` field, #2045).
        progress_delta = ap_amount
    # CHECK contributions have their progress applied by the cron scan
    # after the check outcome is resolved.

    if progress_delta > 0:
        # Use save() so the in-memory SharedMemoryModel instance updates.
        # The F-expression path with .filter().update() leaves callers reading
        # stale current_progress because refresh_from_db doesn't re-fetch
        # cached SMM rows reliably.
        project.current_progress += progress_delta
        project.save(update_fields=["current_progress", "updated_at"])

    # Increment the contributor's project-contribution achievement stat.
    _increment_contribution_stat(contributor_persona)

    _maybe_grant_project_contribution_resonance(project, contributor_persona)

    return contribution


def _maybe_grant_project_contribution_resonance(
    project: Project, contributor_persona: Persona
) -> None:
    """Grant PROJECT_CONTRIBUTION resonance if this project's kind opts in (#2038).

    No-op (logged) if the kind has no ProjectKindResonanceAward row, the row's
    amount is 0, or project.resonance is unset — a contribution always succeeds
    regardless; this is a bonus layered on top, never a gate.
    """
    from world.magic.constants import GainSource  # noqa: PLC0415
    from world.magic.services.resonance import grant_resonance  # noqa: PLC0415
    from world.projects.models import ProjectKindResonanceAward  # noqa: PLC0415

    award = ProjectKindResonanceAward.objects.filter(kind=project.kind).first()
    if award is None or award.resonance_award_amount <= 0:
        return
    if project.resonance_id is None:
        logger.warning(
            "Project #%s (kind=%s) opts into PROJECT_CONTRIBUTION payout but has "
            "no resonance set — skipping grant.",
            project.pk,
            project.kind,
        )
        return
    try:
        # Savepoint: without it, a DATABASE error inside the grant would mark
        # the enclosing add_contribution/donate_to_project transaction as
        # rolled-back even though we swallow the exception here (#2386 t4).
        with transaction.atomic():
            grant_resonance(
                contributor_persona.character_sheet,
                project.resonance,
                award.resonance_award_amount,
                source=GainSource.PROJECT_CONTRIBUTION,
                project=project,
            )
    except Exception:
        # A failed bonus forfeits only the bonus, never the contribution it's
        # layered on top of (see docstring above). This runs inside
        # add_contribution's @transaction.atomic — and, via donate_to_project,
        # inside the shared atomic block that also debits the donor's purse —
        # so an uncaught exception here would roll back the whole contribution
        # (and the money already spent) for what should be a non-gating bonus.
        logger.exception(
            "PROJECT_CONTRIBUTION resonance grant failed for project #%s (kind=%s) — "
            "contribution stands, bonus forfeited.",
            project.pk,
            project.kind,
        )


def donate_to_project(project: Project, *, donor_persona: Persona, amount: int) -> Contribution:
    """Debit ``amount`` coppers from the donor's purse and record a MONEY contribution.

    Atomic: the spend and the contribution land together, or neither. ``transfer``
    validates funds — a non-positive ``amount`` or an empty purse raises Django's
    ``ValidationError``; an inactive project raises ``ProjectNotActiveError``. The money
    is sunk (the project consumes it); the contribution advances ``current_progress`` at
    one progress per 100 coppers (see ``add_contribution``).
    """
    from world.currency.services import get_or_create_purse, transfer  # noqa: PLC0415

    # Fail fast before debiting: never take the donor's money for a contribution that
    # would then be rejected (add_contribution also guards this).
    if project.status != ProjectStatus.ACTIVE:
        msg = (
            f"Project #{project.pk} status is {project.status}, not ACTIVE — "
            "cannot accept contributions."
        )
        raise ProjectNotActiveError(msg)

    with transaction.atomic():
        purse = get_or_create_purse(donor_persona.character_sheet)
        transfer(amount=amount, reason="project_donation", from_purse=purse)
        contribution = add_contribution(
            project=project,
            contributor_persona=donor_persona,
            kind=ContributionKind.MONEY,
            money_amount=amount,
        )

    # Post-commit: an instant-completion kind (RANSOM) resolves the moment it's
    # fully funded — frees the captive now rather than on the next cron tick.
    maybe_complete_immediately(project)
    return contribution


class ContributionMethodError(ValueError):
    """Raised when a check-based contribution can't proceed (wrong kind, inactive, or AP)."""


def contribute_check_to_project(
    project: Project,
    *,
    actor: ObjectDB,
    contributor_persona: Persona,
    method: ContributionMethod,
) -> Contribution:
    """Make a check-based contribution: spend AP, roll the check, advance on success (#1574).

    The method must belong to the project's ``kind`` and be active. Atomic: spends
    ``method.ap_cost`` AP (raising ``ContributionMethodError`` if unaffordable), rolls
    ``method.check_type``, records the CHECK contribution, and adds
    ``method.progress_on_success`` when the check succeeds (``success_level >= 0``). The AP
    spend rolls back with the contribution if anything downstream fails.
    """
    from world.action_points.models import ActionPointPool  # noqa: PLC0415
    from world.checks.services import perform_check_with_modifiers  # noqa: PLC0415

    if project.status != ProjectStatus.ACTIVE:
        msg = f"Project #{project.pk} is not accepting contributions."
        raise ProjectNotActiveError(msg)
    if not method.is_active or method.kind != project.kind:
        msg = "That contribution method isn't available for this project."
        raise ContributionMethodError(msg)

    with transaction.atomic():
        if method.ap_cost > 0:
            pool = ActionPointPool.get_or_create_for_character(actor)
            if not pool.spend(method.ap_cost):
                msg = "You don't have enough action points for that."
                raise ContributionMethodError(msg)

        result = perform_check_with_modifiers(actor, method.check_type)
        if result.outcome is None:
            msg = "The check could not be resolved."
            raise ContributionMethodError(msg)

        contribution = add_contribution(
            project=project,
            contributor_persona=contributor_persona,
            kind=ContributionKind.CHECK,
            check_outcome=result.outcome,
            contribution_method=method,
        )
        if result.success_level >= 0:
            project.current_progress += method.progress_on_success
            project.save(update_fields=["current_progress", "updated_at"])

    # Post-commit: instant-completion kinds resolve the moment their threshold is
    # met (no RANSOM check methods today, but keep the seam uniform across paths).
    maybe_complete_immediately(project)
    return contribution


def set_contribution_story(
    project: Project, *, contributor_persona: Persona, text: str
) -> Contribution | None:
    """Attach the narrative of how a contributor helped to their most recent contribution (#1574).

    Sets ``intent_text`` on the persona's latest contribution to ``project``. Returns the
    updated contribution, or ``None`` if they haven't contributed yet.
    """
    contribution = (
        Contribution.objects.filter(project=project, contributor_persona=contributor_persona)
        .order_by("-occurred_at")
        .first()
    )
    if contribution is None:
        return None
    contribution.intent_text = text
    contribution.save(update_fields=["intent_text"])
    return contribution


def _ensure_contribution_stat_def() -> StatDefinition:
    """Get or create the projects.total_contributed StatDefinition row (#2724).

    Extracted so both the lazy call site below and the CONFIG_PREREQUISITES
    registry (`world.seeds.config_prerequisites`) share one literal.
    """
    from world.achievements.models import StatDefinition  # noqa: PLC0415

    stat_def, _ = StatDefinition.objects.get_or_create(
        key="projects.total_contributed",
        defaults={
            "name": "Total Project Contributions",
            "description": "Total contributions made across all projects.",
        },
    )
    return stat_def


def _increment_contribution_stat(persona: Persona) -> None:
    """Increment the projects.total_contributed StatTracker for this persona.

    Lazily creates the StatDefinition row if it does not exist yet, matching the
    pattern used by combat achievement counters. No import-time / app-ready DB
    queries are performed here.
    """
    stat_def = _ensure_contribution_stat_def()
    # The stats handler API varies — best to call via the persona's character_sheet.
    # Defensive guard: if the API doesn't exist as assumed, skip silently.
    import contextlib  # noqa: PLC0415

    with contextlib.suppress(AttributeError):
        persona.character_sheet.stats.increment(stat_def, 1)


# ---------------------------------------------------------------------------
# Kind handler registry — maps ProjectKind values to per-kind resolvers.
# Per-kind details models (e.g., BuildingConstructionDetails in Plan 3)
# register their resolver here at app-ready time.
# ---------------------------------------------------------------------------

KindHandler = Callable[[Project, "CheckOutcome | None"], None]

_KIND_HANDLERS: dict[str, KindHandler] = {}
# Kinds whose handler ignores the outcome tier; resolve_project never runs them for a failure.
_SUCCESS_ONLY_KINDS: set[str] = set()


def register_kind_handler(kind: str, handler: KindHandler, *, success_only: bool = False) -> None:
    """Register a per-kind resolution handler. Re-registration overwrites.

    ``success_only=True`` is for a handler that applies its effect unconditionally and
    ignores ``outcome_tier`` (it was written assuming a funded threshold, e.g. "build the
    building"). Since #4325 a SINGLE_THRESHOLD project that runs out of time unfunded
    resolves with a failure tier, and such a handler must not run for it:
    ``resolve_project`` skips it for any tier with ``success_level < 0``. A handler that grades or
    unwinds a failure itself (research, frame jobs, domain improvement) registers
    without the flag and receives the failure tier.
    """
    _KIND_HANDLERS[kind] = handler
    if success_only:
        _SUCCESS_ONLY_KINDS.add(kind)
    else:
        _SUCCESS_ONLY_KINDS.discard(kind)


def has_kind_handler(kind: str) -> bool:
    """True when a handler is registered for ``kind``."""
    return kind in _KIND_HANDLERS


def get_kind_handler(kind: str) -> KindHandler:
    """Return the registered handler for `kind`, or raise LookupError."""
    try:
        return _KIND_HANDLERS[kind]
    except KeyError as exc:
        msg = f"No handler registered for ProjectKind={kind!r}"
        raise LookupError(msg) from exc


def clear_kind_handlers() -> None:
    """Test-only: clear the handler registry.

    Both registries are process-global and populated at app-ready, so a test
    that clears one MUST restore it afterward or every later test in the
    process that relies on app-ready registrations breaks (surfaced when the
    CI shard rebalance put world.battles before world.areas). Pair with
    snapshot_registries()/restore_registries() via addCleanup.
    """
    _KIND_HANDLERS.clear()
    _SUCCESS_ONLY_KINDS.clear()


RegistrySnapshot = tuple[dict[str, KindHandler], dict[str, "TieredResolver"], set[str], set[str]]


def snapshot_registries() -> RegistrySnapshot:
    """Test-only: copy the registries for restore_registries()."""
    return (
        dict(_KIND_HANDLERS),
        dict(_TIERED_RESOLVERS),
        set(_SUCCESS_ONLY_KINDS),
        set(_EXPIRY_ONLY_KINDS),
    )


def restore_registries(snapshot: RegistrySnapshot) -> None:
    """Test-only: reset the registries to a snapshot_registries() copy."""
    kind_handlers, tiered_resolvers, success_only_kinds, expiry_only_kinds = snapshot
    _KIND_HANDLERS.clear()
    _KIND_HANDLERS.update(kind_handlers)
    _SUCCESS_ONLY_KINDS.clear()
    _SUCCESS_ONLY_KINDS.update(success_only_kinds)
    _TIERED_RESOLVERS.clear()
    _TIERED_RESOLVERS.update(tiered_resolvers)
    _EXPIRY_ONLY_KINDS.clear()
    _EXPIRY_ONLY_KINDS.update(expiry_only_kinds)


# ---------------------------------------------------------------------------
# Instant-completion kinds (#1500)
# ---------------------------------------------------------------------------
# Most kinds resolve on a cron tick: scan_active_projects moves a
# completion-ready project to RESOLVING and finalizes it in the same tick
# (SINGLE_THRESHOLD via _resolve_single_threshold, TIERED_PERIOD via its
# registered tiered resolver). A few — RANSOM — must resolve the *instant* their
# threshold is funded: a ransom that's fully paid frees the captive now, not on
# the next 15-minute tick. A kind registered here is checked after every
# progress-advancing contribution; when it crosses its SINGLE_THRESHOLD it runs
# its kind handler immediately and is marked COMPLETED. The handler gets
# ``outcome_tier=None`` (a funded threshold *is* the success — there is no
# check roll to tier).

_INSTANT_COMPLETION_KINDS: set[str] = set()


def register_instant_completion_kind(kind: str) -> None:
    """Mark a ProjectKind as completing immediately on threshold (re-register safe)."""
    _INSTANT_COMPLETION_KINDS.add(kind)


def clear_instant_completion_kinds() -> None:
    """Test-only: clear the instant-completion registry."""
    _INSTANT_COMPLETION_KINDS.clear()


# ---------------------------------------------------------------------------
# Expiry-only kinds (#4333)
# ---------------------------------------------------------------------------
# A SINGLE_THRESHOLD project normally becomes completion-ready the moment its
# threshold is met. An expiry-only kind does not: meeting the target only makes
# it eligible for its own closing act (a pledge's closing rite), which resolves
# it directly. The tick resolves it only when its time limit passes.

_EXPIRY_ONLY_KINDS: set[str] = set()


def register_expiry_only_kind(kind: str) -> None:
    """Mark a SINGLE_THRESHOLD kind as completion-ready only at its time limit."""
    _EXPIRY_ONLY_KINDS.add(kind)


def is_expiry_only_kind(kind: str) -> bool:
    """True when ``kind`` was registered with :func:`register_expiry_only_kind`."""
    return kind in _EXPIRY_ONLY_KINDS


# ---------------------------------------------------------------------------
# Tiered-period resolvers (#1891)
# ---------------------------------------------------------------------------
# A TIERED_PERIOD project has no single threshold to cross — it grades at its
# deadline by how much progress was banked. Each TIERED_PERIOD kind registers
# a resolver here that reads its own per-kind details, selects the outcome
# tier from progress, and calls ``resolve_project``. ``scan_active_projects``
# invokes the registered resolver the same tick it transitions the project to
# RESOLVING, so graded projects don't linger. A kind with no registered
# resolver (a not-yet-implemented future kind) is left RESOLVING — today's
# behavior, no regression.

TieredResolver = Callable[[Project], None]

_TIERED_RESOLVERS: dict[str, TieredResolver] = {}


def register_tiered_resolver(kind: str, resolver: TieredResolver) -> None:
    """Register a TIERED_PERIOD kind's tier-grading resolver. Re-registration overwrites."""
    _TIERED_RESOLVERS[kind] = resolver


def get_tiered_resolver(kind: str) -> TieredResolver:
    """Return the registered tiered resolver for ``kind``, or raise LookupError."""
    try:
        return _TIERED_RESOLVERS[kind]
    except KeyError as exc:
        msg = f"No tiered resolver registered for ProjectKind={kind!r}"
        raise LookupError(msg) from exc


def clear_tiered_resolvers() -> None:
    """Test-only: clear the tiered-resolver registry."""
    _TIERED_RESOLVERS.clear()


def maybe_complete_immediately(project: Project) -> bool:
    """Resolve an instant-completion project the moment its threshold is funded (#1500).

    A no-op unless ``project.kind`` is registered via
    :func:`register_instant_completion_kind`, the project is still ACTIVE, and its
    SINGLE_THRESHOLD progress has reached ``threshold_target``. When all hold, runs
    the kind handler (``outcome_tier=None``) and marks the project COMPLETED. Returns
    ``True`` if it completed the project. Call this **after** the contribution's
    transaction commits — the handler may have heavy side effects (the RANSOM handler
    relocates the freed captive and tears down their cell).
    """
    if project.kind not in _INSTANT_COMPLETION_KINDS:
        return False
    if project.status != ProjectStatus.ACTIVE:
        return False
    if project.completion_mode != CompletionMode.SINGLE_THRESHOLD:
        return False
    if project.threshold_target is None or project.current_progress < project.threshold_target:
        return False

    get_kind_handler(project.kind)(project, None)
    project.status = ProjectStatus.COMPLETED
    project.save(update_fields=["status", "updated_at"])
    return True


# ---------------------------------------------------------------------------
# Cron lifecycle services
# ---------------------------------------------------------------------------


@transaction.atomic
def resolve_project(project: Project, *, outcome_tier: CheckOutcome) -> None:
    """Finalize a RESOLVING project: dispatch to per-kind handler, set outcome.

    Marks COMPLETED if outcome_tier.success_level >= 0, otherwise FAILED. A handler
    registered ``success_only`` is skipped for a failure tier.
    Per-kind handlers run BEFORE status is updated so they can read the
    pre-resolution state.
    """
    if project.status != ProjectStatus.RESOLVING:
        msg = (
            f"resolve_project requires status=RESOLVING, got {project.status} "
            f"for project #{project.pk}"
        )
        raise ValueError(msg)

    handler = get_kind_handler(project.kind)
    if outcome_tier.success_level >= 0 or project.kind not in _SUCCESS_ONLY_KINDS:
        handler(project, outcome_tier)

    project.outcome_tier = outcome_tier
    project.status = (
        ProjectStatus.COMPLETED if outcome_tier.success_level >= 0 else ProjectStatus.FAILED
    )
    project.save(update_fields=["outcome_tier", "status", "updated_at"])


def _project_is_completion_ready(project: Project, now: datetime) -> bool:
    """Return True if an ACTIVE project meets its completion condition.

    SINGLE_THRESHOLD: completion = (current_progress >= threshold_target)
                                   OR (now >= time_limit).
                      An expiry-only kind (#4333): completion = (now >= time_limit).
    TIERED_PERIOD:    completion = (now >= time_limit).
    """
    if project.completion_mode == CompletionMode.SINGLE_THRESHOLD:
        if project.kind in _EXPIRY_ONLY_KINDS:
            return now >= project.time_limit
        if project.threshold_target is None:
            return False
        return project.current_progress >= project.threshold_target or now >= project.time_limit
    if project.completion_mode == CompletionMode.TIERED_PERIOD:
        return now >= project.time_limit
    return False


_SUCCESS_OUTCOME_NAME = "Success"
_FAILURE_OUTCOME_NAME = "Failure"


def _resolve_single_threshold(project: Project) -> None:
    """Finalize a RESOLVING SINGLE_THRESHOLD project with the canonical outcome (#4325).

    A funded target is a success, a lapsed time limit with the target unmet is a
    failure. The canonical "Success" / "Failure" ``CheckOutcome`` rows (seeded by
    ``world.seeds.checks``) carry the verdict into the kind handler via
    ``resolve_project``.
    """
    from world.traits.models import CheckOutcome  # noqa: PLC0415

    funded = (
        project.threshold_target is not None
        and project.current_progress >= project.threshold_target
    )
    outcome = CheckOutcome.objects.get(
        name=_SUCCESS_OUTCOME_NAME if funded else _FAILURE_OUTCOME_NAME
    )
    resolve_project(project, outcome_tier=outcome)


def _finalize_resolving(project: Project) -> None:
    """Run the same-tick resolution for a project already in RESOLVING.

    TIERED_PERIOD runs its registered tiered resolver; SINGLE_THRESHOLD resolves via
    :func:`_resolve_single_threshold`. A kind with no handler / resolver (a
    not-yet-implemented future kind) is left RESOLVING untouched.
    """
    if project.completion_mode == CompletionMode.TIERED_PERIOD:
        resolver = _TIERED_RESOLVERS.get(project.kind)
        if resolver is not None:
            resolver(project)
    elif project.completion_mode == CompletionMode.SINGLE_THRESHOLD and has_kind_handler(
        project.kind
    ):
        _resolve_single_threshold(project)


def _resolve_isolated(project: Project, *, entering: bool) -> bool:
    """Run one project's tick work atomically; a failure rolls it back and is logged.

    ``entering`` is True for an ACTIVE project being moved to RESOLVING (a failure
    leaves it ACTIVE for retry next tick) and False for one already stranded in
    RESOLVING (a failure leaves it RESOLVING). A kind with no registered handler /
    tiered resolver is left RESOLVING. Returns True if the work committed.
    """
    try:
        with transaction.atomic():
            if entering:
                project.status = ProjectStatus.RESOLVING
                project.save(update_fields=["status", "updated_at"])
            _finalize_resolving(project)
    except Exception:
        # The atomic rollback restored the DB; reset the stale in-memory instance to
        # match (SharedMemoryModel's identity map would otherwise keep the
        # rolled-back value on this reference).
        project.status = ProjectStatus.ACTIVE if entering else ProjectStatus.RESOLVING
        logger.exception(
            "Resolution failed for project #%s; leaving it %s for retry.",
            project.pk,
            project.status,
        )
        return False
    return True


def scan_active_projects() -> int:
    """Cron tick: move completion-ready ACTIVE projects to RESOLVING and finalize them.

    Resolution happens in the same tick (#4325): TIERED_PERIOD via its registered
    tiered resolver, SINGLE_THRESHOLD via :func:`_resolve_single_threshold`. Projects
    already stranded in RESOLVING by an earlier tick (before single-threshold kinds
    resolved in-tick) are finalized too, so nothing stays stuck. Each project runs in
    its own atomic block (:func:`_resolve_isolated`), so one failure never affects
    the rest of the tick.

    Returns count of ACTIVE projects transitioned.
    """
    now = timezone.now()
    transitioned = 0
    stranded = list(Project.objects.filter(status=ProjectStatus.RESOLVING))
    for project in Project.objects.filter(status=ProjectStatus.ACTIVE):
        if _project_is_completion_ready(project, now) and _resolve_isolated(project, entering=True):
            transitioned += 1
    for project in stranded:
        _resolve_isolated(project, entering=False)
    return transitioned
