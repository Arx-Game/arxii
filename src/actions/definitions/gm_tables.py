"""GM table actions: a GM's tables and their members, and the staff listing of idle tables.

#1505 gave telnet the basic table administration the web tables panel has, and #5350 put it on
the shared command syntax: one thin action per sub-verb over ``world.gm.services``. Authorization
mirrors the web: create, list, members, invite and kick are table-owner (GM) operations, and
archive and transfer are staff-only. What a name or number may find is what the actor may manage
(staff: every table; a GM: their own), so a table that is not theirs is not found.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from django.core.exceptions import ValidationError as DjangoValidationError

from actions.base import Action
from actions.errors import NOT_ABLE_MESSAGE
from actions.inputs.kinds import InputKind, Record, Target, Text
from actions.inputs.shapes import KnownFace, NamedRow
from actions.prerequisites import Prerequisite, StaffOnlyPrerequisite
from actions.types import ActionResult, PersonInput, TargetType
from commands.utils.gm_resolution import resolve_account_or_none
from world.gm.models import GMProfile, GMTable, GMTableMembership

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from actions.types import ActionContext

NO_IDLE_TABLES = "No idle tables."
NO_TABLES = "You own no tables. Create one with: gm table create <name>"


def _gm_profile_of(actor: ObjectDB) -> GMProfile | None:  # noqa: OBJECTDB_PARAM - the actor
    """The GM profile of the account behind ``actor``, or None."""
    account = resolve_account_or_none(actor)
    if account is None:
        return None
    return GMProfile.objects.filter(account=account).first()


def _is_staff(actor: ObjectDB) -> bool:  # noqa: OBJECTDB_PARAM - the actor
    account = resolve_account_or_none(actor)
    return bool(account and account.is_staff)


def _managed_tables(actor: ObjectDB) -> Any:  # noqa: OBJECTDB_PARAM - the actor
    """The tables the actor may manage: every table for staff, their own for a GM, else none."""
    if _is_staff(actor):
        return GMTable.objects.all()
    profile = _gm_profile_of(actor)
    if profile is None:
        return GMTable.objects.none()
    return GMTable.objects.filter(gm=profile)


def _managed_memberships(actor: ObjectDB) -> Any:  # noqa: OBJECTDB_PARAM - the actor
    """The members still seated at a table the actor manages."""
    return GMTableMembership.objects.filter(
        table__in=_managed_tables(actor), left_at__isnull=True
    ).select_related("table", "persona")


def _staff_gm_profiles(actor: ObjectDB) -> Any:  # noqa: OBJECTDB_PARAM - the actor
    """The GM profiles a staff member may hand a table to, found by account name."""
    if not _is_staff(actor):
        return GMProfile.objects.none()
    return GMProfile.objects.select_related("account")


_TABLE = NamedRow(GMTable, _managed_tables)
_MEMBERSHIP = NamedRow(GMTableMembership, _managed_memberships, name_field="persona.name")
_NEW_GM = NamedRow(GMProfile, _staff_gm_profiles, name_field="account.username")


class HasGMProfilePrerequisite(Prerequisite):
    """The actor's account owns a GM profile (to own a table)."""

    def is_met(
        self,
        actor: ObjectDB,
        target: ObjectDB | None = None,
        context: dict | None = None,
    ) -> tuple[bool, str]:
        return (True, "") if _gm_profile_of(actor) is not None else (False, NOT_ABLE_MESSAGE)


class ManagesTablesPrerequisite(Prerequisite):
    """The actor is a GM or staff, as the web gates its tables panel."""

    def is_met(
        self,
        actor: ObjectDB,
        target: ObjectDB | None = None,
        context: dict | None = None,
    ) -> tuple[bool, str]:
        if _is_staff(actor) or _gm_profile_of(actor) is not None:
            return True, ""
        return False, NOT_ABLE_MESSAGE


@dataclass
class ListIdleTablesAction(Action):
    """List the GM tables whose GM has not been active recently. Staff only."""

    key: str = "list_idle_tables"
    name: str = "Idle tables"
    icon: str = "list"
    category: str = "gm"
    target_type: TargetType = TargetType.SELF

    def get_prerequisites(self) -> list[Prerequisite]:
        return [StaffOnlyPrerequisite()]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.gm.services import idle_tables  # noqa: PLC0415

        tables = list(idle_tables())
        if not tables:
            return ActionResult(success=True, message=NO_IDLE_TABLES)
        lines = [f"Idle tables ({len(tables)}):"]
        for table in tables:
            last = table.gm.last_active_at
            last_str = last.strftime("%Y-%m-%d") if last else "never"
            lines.append(
                f"  [{table.pk}] {table.name} — GM: {table.gm.account.username}"
                f" (last active: {last_str})"
            )
        return ActionResult(success=True, message="\n".join(lines))


@dataclass
class ListGMTablesAction(Action):
    """List the tables the actor owns, with their active members."""

    key: str = "list_gm_tables"
    name: str = "Your GM tables"
    icon: str = "list"
    category: str = "gm"
    target_type: TargetType = TargetType.SELF

    def get_prerequisites(self) -> list[Prerequisite]:
        return [HasGMProfilePrerequisite()]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from django.db.models import Count, Q  # noqa: PLC0415

        profile = _gm_profile_of(actor)
        tables = profile.tables.annotate(
            active_members=Count("memberships", filter=Q(memberships__left_at__isnull=True))
        ).order_by("-created_at")
        if not tables:
            return ActionResult(success=True, message=NO_TABLES)
        lines = ["|wYour GM tables:|n"]
        lines += [f"  #{t.pk} {t.name} [{t.status}] — {t.active_members} member(s)" for t in tables]
        return ActionResult(success=True, message="\n".join(lines))


@dataclass
class CreateGMTableAction(Action):
    """Create a table the actor's GM profile owns."""

    key: str = "create_gm_table"
    name: str = "Create a GM table"
    icon: str = "plus"
    category: str = "gm"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {
        "name": Text(),
        "description": Text(optional=True),
    }

    def get_prerequisites(self) -> list[Prerequisite]:
        return [HasGMProfilePrerequisite()]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.gm.services import create_table  # noqa: PLC0415

        table = create_table(
            _gm_profile_of(actor), kwargs["name"].strip(), (kwargs.get("description") or "").strip()
        )
        return ActionResult(success=True, message=f"Created table #{table.pk}: {table.name}")


@dataclass
class ListGMTableMembersAction(Action):
    """List the members of a table the actor manages."""

    key: str = "list_gm_table_members"
    name: str = "GM table members"
    icon: str = "list"
    category: str = "gm"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {"table": Record(_TABLE)}

    def get_prerequisites(self) -> list[Prerequisite]:
        return [ManagesTablesPrerequisite()]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        table = kwargs["table"]
        memberships = (
            GMTableMembership.objects.filter(table=table, left_at__isnull=True)
            .select_related("persona")
            .order_by("pk")
        )
        if not memberships:
            return ActionResult(
                success=True, message=f"Table #{table.pk} ({table.name}) has no active members."
            )
        lines = [f"|wMembers of #{table.pk} {table.name}:|n"]
        lines += [f"  membership #{m.pk}: {m.persona.name}" for m in memberships]
        return ActionResult(success=True, message="\n".join(lines))


@dataclass
class InviteToGMTableAction(Action):
    """Seat a persona at a table the actor manages."""

    key: str = "invite_to_gm_table"
    name: str = "Seat a persona at a GM table"
    icon: str = "user-plus"
    category: str = "gm"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {
        "table": Record(_TABLE),
        "persona": Target(KnownFace()),
    }

    def get_prerequisites(self) -> list[Prerequisite]:
        return [ManagesTablesPrerequisite()]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.gm.services import join_table  # noqa: PLC0415

        table = kwargs["table"]
        face: PersonInput = kwargs["persona"]
        try:
            membership = join_table(table, face.persona)
        except DjangoValidationError as exc:
            return ActionResult(success=False, message=" ".join(exc.messages))
        return ActionResult(
            success=True,
            message=(
                f"Added {face.persona.name} to #{table.pk} ({table.name}) "
                f"— membership #{membership.pk}."
            ),
        )


@dataclass
class RemoveFromGMTableAction(Action):
    """Remove a member from a table the actor manages."""

    key: str = "remove_from_gm_table"
    name: str = "Remove a member from a GM table"
    icon: str = "user-minus"
    category: str = "gm"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {"membership": Record(_MEMBERSHIP)}

    def get_prerequisites(self) -> list[Prerequisite]:
        return [ManagesTablesPrerequisite()]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.gm.services import leave_table  # noqa: PLC0415

        membership = kwargs["membership"]
        name = membership.persona.name
        table = membership.table
        leave_table(membership)
        return ActionResult(
            success=True, message=f"Removed {name} from #{table.pk} ({table.name})."
        )


@dataclass
class ArchiveGMTableAction(Action):
    """Archive a table. Staff only, as the web gates it."""

    key: str = "archive_gm_table"
    name: str = "Archive a GM table"
    icon: str = "archive"
    category: str = "gm"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {"table": Record(_TABLE)}

    def get_prerequisites(self) -> list[Prerequisite]:
        return [StaffOnlyPrerequisite()]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.gm.services import archive_table  # noqa: PLC0415

        table = kwargs["table"]
        archive_table(table)
        return ActionResult(success=True, message=f"Archived #{table.pk} ({table.name}).")


@dataclass
class TransferGMTableAction(Action):
    """Hand a table to another GM, found by account name. Staff only, as the web gates it."""

    key: str = "transfer_gm_table"
    name: str = "Transfer a GM table"
    icon: str = "arrow-right"
    category: str = "gm"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {
        "table": Record(_TABLE),
        "gm": Record(_NEW_GM),
    }

    def get_prerequisites(self) -> list[Prerequisite]:
        return [StaffOnlyPrerequisite()]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.gm.services import transfer_ownership  # noqa: PLC0415

        table = kwargs["table"]
        new_gm = kwargs["gm"]
        transfer_ownership(table, new_gm)
        return ActionResult(
            success=True,
            message=f"Transferred #{table.pk} ({table.name}) to {new_gm.account.username}.",
        )
