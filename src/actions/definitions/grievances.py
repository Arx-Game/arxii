"""Grievances (#1429): a secret's victim answers the wrong done to them.

Thin over ``world.secrets.services.register_secret_grievance``. When a secret you are the
wronged party to becomes known to you, you register your chosen response toward whoever it is
about. The web offers the same choice; both converge on the one service.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from actions.base import Action
from actions.definitions.row_inputs import RowByNumber
from actions.errors import TARGET_UNAVAILABLE_MESSAGE
from actions.inputs.kinds import InputKind, Record
from actions.inputs.shapes import NamedRow
from actions.prerequisites import HasCharacterSheetPrerequisite, Prerequisite
from actions.types import ActionResult, TargetType
from world.relationships.models import GrievanceOption
from world.roster.models import RosterEntry
from world.secrets.models import Secret

if TYPE_CHECKING:
    from django.db.models import QuerySet
    from evennia.objects.models import ObjectDB

    from actions.types import ActionContext


def _entry_of(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
) -> RosterEntry | None:
    return RosterEntry.objects.filter(character_sheet_id=actor.pk).first()


def _grievable_secrets(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
) -> QuerySet[Secret]:
    """Secrets the actor may still answer: a ``SecretVictim`` and a knower, not yet grieved."""
    entry = _entry_of(actor)
    if entry is None:
        return Secret.objects.none()
    return (
        Secret.objects.filter(
            victims__persona__character_sheet=entry.character_sheet,
            known_by__roster_entry=entry,
        )
        .exclude(grievances__victim_sheet=entry.character_sheet)
        .distinct()
        .order_by("-created_date")
    )


def _active_options(
    _actor: ObjectDB,  # noqa: OBJECTDB_PARAM - a scope takes the actor
) -> QuerySet[GrievanceOption]:
    return GrievanceOption.objects.filter(is_active=True)


# A secret she may answer, by the number the listing prints.
GRIEVABLE_SECRET = RowByNumber(Secret, _grievable_secrets)
# A response, by its label (any case, else the start of one) or its number.
GRIEVANCE_RESPONSE = NamedRow(GrievanceOption, _active_options, name_field="label")


@dataclass
class ListGrievancesAction(Action):
    """List the secrets the actor may answer with a grievance and the responses on offer."""

    key: str = "list_grievances"
    name: str = "Grievances"
    icon: str = "list"
    category: str = "social"
    target_type: TargetType = TargetType.SELF

    def get_prerequisites(self) -> list[Prerequisite]:
        return [HasCharacterSheetPrerequisite()]

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        secrets = list(_grievable_secrets(actor))
        if not secrets:
            return ActionResult(
                success=True,
                message="There are no secrets you may answer with a grievance right now.",
            )
        lines = ["|wSecrets you may answer:|n"]
        lines.extend(f"  [{s.pk}] {s.content}" for s in secrets)
        lines.append("|wResponses:|n")
        lines.extend(f"  [{o.pk}] {o.label}" for o in _active_options(actor))
        lines.append("Use: +grievance <secret #> = <response # or name>")
        return ActionResult(success=True, message="\n".join(lines))


@dataclass
class RegisterGrievanceAction(Action):
    """Register a grievance against the one a secret is about."""

    key: str = "register_grievance"
    name: str = "Register Grievance"
    icon: str = "scale"
    category: str = "social"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {
        "secret": Record(GRIEVABLE_SECRET),
        "response": Record(GRIEVANCE_RESPONSE),
    }

    def get_prerequisites(self) -> list[Prerequisite]:
        return [HasCharacterSheetPrerequisite()]

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from world.secrets.services import SecretError, register_secret_grievance  # noqa: PLC0415

        entry = _entry_of(actor)
        if entry is None:
            return ActionResult(success=False, message=TARGET_UNAVAILABLE_MESSAGE)
        option = kwargs["response"]
        try:
            register_secret_grievance(roster_entry=entry, secret=kwargs["secret"], option=option)
        except SecretError as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(
            success=True, message=f"Grievance registered. Your answer: |c{option.label}|n."
        )
