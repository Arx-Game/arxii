"""GM trust-ladder actions (#2000, #5350): show a GM's standing, weigh the evidence, change it.

Thin over ``world.gm.services`` (``gm_evidence_summary`` and ``promote_gm``), the same functions
the web ``GMProfileViewSet.evidence`` and ``promote`` actions call. Showing your own level is
open to a GM; naming another account, the evidence and the level change are staff's. A GM is
found by account name among the accounts that hold a GM profile, and only staff may name one, so
a player cannot probe which usernames are GMs. The input is called ``gm`` because ``account`` is
a kwarg only the server may set.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from evennia.accounts.models import AccountDB

from actions.base import Action
from actions.errors import NOT_ABLE_MESSAGE
from actions.inputs.kinds import Choice, InputKind, Record, Text
from actions.inputs.shapes import NamedRow
from actions.prerequisites import Prerequisite, StaffOnlyPrerequisite
from actions.types import ActionResult, TargetType
from commands.utils.gm_resolution import resolve_account_or_none
from world.gm.constants import GMLevel

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from actions.types import ActionContext
    from world.gm.models import GMProfile
    from world.gm.types import GMEvidenceSummary


def _gm_accounts(actor: ObjectDB) -> Any:  # noqa: OBJECTDB_PARAM - the acting character
    """Staff may name any account that holds a GM profile; anyone else names none."""
    account = resolve_account_or_none(actor)
    if account is None or not account.is_staff:
        return AccountDB.objects.none()
    return AccountDB.objects.filter(gm_profile__isnull=False)


_GM_ACCOUNT = NamedRow(AccountDB, _gm_accounts, name_field="username")


def _render_profile(profile: GMProfile) -> str:
    from world.gm.models import GMLevelCap  # noqa: PLC0415

    lines = [f"{profile.account.username}: {profile.get_level_display()}"]
    cap = GMLevelCap.objects.filter(level=profile.level).first()
    if cap is None:
        lines.append("  (no level-cap data configured for this level)")
    else:
        lines.append(f"  Max beat risk: {cap.get_max_beat_risk_display()}")
        lines.append(f"  Custom stakes allowed: {cap.allow_custom_stakes}")
        lines.append(f"  Global-scope authoring allowed: {cap.allow_global_scope_authoring}")
    return "\n".join(lines)


def _render_evidence(account: AccountDB, summary: GMEvidenceSummary) -> str:
    lines = [
        f"GM evidence for {account.username}:",
        f"  Level: {summary.level}",
        f"  GM since: {summary.approved_at}",
        f"  Last active: {summary.last_active_at if summary.last_active_at else 'never'}",
        f"  Stories running: {summary.stories_running}",
    ]
    if summary.beats_completed_by_risk:
        lines.append("  Beats completed by risk:")
        lines.extend(
            f"    {risk}: {count}" for risk, count in summary.beats_completed_by_risk.items()
        )
    else:
        lines.append("  Beats completed by risk: none")
    if summary.feedback_by_category:
        lines.append("  Feedback by category:")
        lines.extend(
            f"    {feedback.category_name}: {feedback.average_rating:.2f} "
            f"({feedback.rating_count} ratings)"
            for feedback in summary.feedback_by_category
        )
    else:
        lines.append("  Feedback by category: none")
    if summary.level_changes:
        lines.append("  Recent level changes:")
        lines.extend(
            f"    {change.get_old_level_display()} → {change.get_new_level_display()} "
            f"by {change.changed_by.username} — {change.reason}"
            for change in summary.level_changes
        )
    else:
        lines.append("  Recent level changes: none")
    return "\n".join(lines)


@dataclass
class ShowGMTrustAction(Action):
    """Show a GM level and what that level allows: your own, or (staff) another account's."""

    key: str = "gm_trust_show"
    name: str = "GM trust level"
    icon: str = "shield"
    category: str = "gm"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {"gm": Record(_GM_ACCOUNT, optional=True)}

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.gm.models import GMProfile  # noqa: PLC0415

        named = kwargs.get("gm")
        account = named if named is not None else resolve_account_or_none(actor)
        profile = GMProfile.objects.filter(account=account).select_related("account").first()
        if profile is None:
            return ActionResult(success=False, message=NOT_ABLE_MESSAGE)
        return ActionResult(success=True, message=_render_profile(profile))


@dataclass
class ShowGMEvidenceAction(Action):
    """Show a GM's aggregate track record. Staff only."""

    key: str = "gm_trust_evidence"
    name: str = "GM evidence"
    icon: str = "shield"
    category: str = "gm"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {"gm": Record(_GM_ACCOUNT)}

    def get_prerequisites(self) -> list[Prerequisite]:
        return [StaffOnlyPrerequisite()]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.gm.services import gm_evidence_summary  # noqa: PLC0415

        account = kwargs["gm"]
        summary = gm_evidence_summary(account.gm_profile)
        return ActionResult(success=True, message=_render_evidence(account, summary))


@dataclass
class PromoteGMAction(Action):
    """Change a GM's trust level, up or down, with the reason on record. Staff only."""

    key: str = "gm_trust_promote"
    name: str = "Change a GM's trust level"
    icon: str = "shield"
    category: str = "gm"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {
        "gm": Record(_GM_ACCOUNT),
        "level": Choice(GMLevel),
        "reason": Text(),
    }

    def get_prerequisites(self) -> list[Prerequisite]:
        return [StaffOnlyPrerequisite()]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.gm.services import promote_gm  # noqa: PLC0415

        account = kwargs["gm"]
        profile = account.gm_profile
        level = kwargs["level"]
        if level == profile.level:
            return ActionResult(
                success=False,
                message=f"{account.username} is already at level {profile.get_level_display()}.",
            )
        change = promote_gm(
            profile, level, changed_by=resolve_account_or_none(actor), reason=kwargs["reason"]
        )
        return ActionResult(
            success=True,
            message=(
                f"Changed {account.username}: "
                f"{change.get_old_level_display()} → {change.get_new_level_display()}."
            ),
        )
