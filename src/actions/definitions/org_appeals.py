"""Appeals to organizations (#3293).

Four REGISTRY backend singletons sharing the same seam used by the web
(`dispatch_player_action` / direct `action.run()`) and telnet (`CmdAppeal`).
Mirrors `organizations.py`'s membership-lifecycle actions: each is a thin
wrapper over `world.societies.appeal_services`, translating typed exceptions
into failure `ActionResult`s.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from django.core.exceptions import ObjectDoesNotExist
from django.db.models import Q

from actions.base import Action
from actions.constants import ActionCategory
from actions.definitions.organizations import ORGANIZATION
from actions.inputs.kinds import Choice, InputKind, Record, Text
from actions.inputs.shapes import NamedRow
from actions.types import ActionContext, ActionResult, TargetType
from world.societies.models import OrgAppeal

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from world.scenes.models import Persona

from world.societies.appeal_services import (
    appeals_hidden_from_members,
    lodge_appeal,
    resolve_appeal,
    signon_appeal,
    withdraw_appeal,
)
from world.societies.constants import AppealVerdict, OrgAppealState
from world.societies.exceptions import (
    AppealNotOpenError,
    InvalidAppealVerdictError,
    NotAppealPetitionerError,
    NotAuthorizedToResolveAppealError,
    NotOrganizationMemberError,
)

_MSG_NO_CHARACTER_IDENTITY = "You have no character identity."
_MSG_TITLE_REQUIRED = "An appeal needs a title."
_MSG_BODY_REQUIRED = "An appeal needs a body."
_MSG_ALREADY_OPEN = "You already have an open appeal with that organization."

_VERDICT_STATE: dict[str, str] = {
    AppealVerdict.GRANT: OrgAppealState.GRANTED,
    AppealVerdict.DECLINE: OrgAppealState.DECLINED,
}


def _actor_sheet(actor: ObjectDB) -> Any:
    try:
        return actor.sheet_data
    except (AttributeError, ObjectDoesNotExist):
        return None


def _actor_persona(actor: ObjectDB) -> Persona | None:
    from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

    sheet = _actor_sheet(actor)
    if sheet is None:
        return None
    try:
        return active_persona_for_sheet(sheet)
    except ObjectDoesNotExist:
        return None


def _actor_is_staff(actor: ObjectDB) -> bool:
    from world.scenes.scene_admin_services import resolve_actor_account  # noqa: PLC0415

    account = resolve_actor_account(actor)
    return bool(account and account.is_staff)


def _visible_appeals(actor: ObjectDB) -> Any:  # noqa: OBJECTDB_PARAM - the acting character
    """The appeals the actor may read: any for staff, else her own and her organizations'."""
    if _actor_is_staff(actor):
        return OrgAppeal.objects.select_related("organization").order_by("pk")
    sheet = _actor_sheet(actor)
    if sheet is None:
        return OrgAppeal.objects.none()
    own = Q(petitioner_persona__character_sheet_id=sheet.pk)
    held = Q(
        organization__memberships__persona__character_sheet_id=sheet.pk,
        organization__memberships__left_at__isnull=True,
        organization__memberships__exiled_at__isnull=True,
    )
    return (
        OrgAppeal.objects.filter(own | held)
        .select_related("organization")
        .distinct()
        .order_by("pk")
    )


# An appeal the actor may read, by its number or its title. The web sends ``appeal_id``.
APPEAL = NamedRow(OrgAppeal, _visible_appeals, name_field="title")


@dataclass
class LodgeAppealAction(Action):
    """Lodge a free-text appeal with an organization. Any character may — no
    membership required."""

    key: str = "org_appeal_lodge"
    name: str = "Lodge Appeal"
    icon: str = "hand-raised"
    category: str = "social"
    action_category: ActionCategory = ActionCategory.SOCIAL
    target_type: TargetType = TargetType.SELF
    costs_turn: bool = False

    inputs: ClassVar[dict[str, InputKind]] = {
        "organization": Record(ORGANIZATION),
        "title": Text(),
        "body": Text(),
    }

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        actor_persona = _actor_persona(actor)
        if actor_persona is None:
            return ActionResult(success=False, message=_MSG_NO_CHARACTER_IDENTITY)

        organization = kwargs["organization"]

        title = (kwargs.get("title") or "").strip()
        if not title:
            return ActionResult(success=False, message=_MSG_TITLE_REQUIRED)
        body = (kwargs.get("body") or "").strip()
        if not body:
            return ActionResult(success=False, message=_MSG_BODY_REQUIRED)

        from django.db import IntegrityError, transaction  # noqa: PLC0415

        try:
            # The inner atomic() gives the partial-unique-constraint violation
            # its own savepoint: catching IntegrityError without one would
            # otherwise leave the connection's outer transaction aborted for
            # every query that follows (a well-known Django/Postgres trap).
            with transaction.atomic():
                appeal = lodge_appeal(
                    organization=organization,
                    petitioner_persona=actor_persona,
                    title=title,
                    body=body,
                )
        except IntegrityError:
            return ActionResult(success=False, message=_MSG_ALREADY_OPEN)
        return ActionResult(
            success=True,
            message=f"You lodge an appeal with {organization.name}: {title}",
            data={"appeal_id": appeal.pk},
        )


@dataclass
class SignonAppealAction(Action):
    """Sign onto an org member's open appeal to show support."""

    key: str = "org_appeal_signon"
    name: str = "Sign Onto Appeal"
    icon: str = "user-check"
    category: str = "social"
    action_category: ActionCategory = ActionCategory.SOCIAL
    target_type: TargetType = TargetType.SELF
    costs_turn: bool = False

    inputs: ClassVar[dict[str, InputKind]] = {
        "appeal": Record(APPEAL),
        "note": Text(optional=True),
    }

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        actor_persona = _actor_persona(actor)
        if actor_persona is None:
            return ActionResult(success=False, message=_MSG_NO_CHARACTER_IDENTITY)

        appeal = kwargs["appeal"]

        note = (kwargs.get("note") or "").strip()
        try:
            signon_appeal(appeal=appeal, member_persona=actor_persona, note=note)
        except (AppealNotOpenError, NotOrganizationMemberError) as exc:
            return ActionResult(success=False, message=exc.user_message)

        return ActionResult(
            success=True,
            message=f"You sign onto the appeal '{appeal.title}'.",
        )


@dataclass
class ResolveAppealAction(Action):
    """Leadership grants or declines an open appeal with a written answer."""

    key: str = "org_appeal_resolve"
    name: str = "Resolve Appeal"
    icon: str = "gavel"
    category: str = "social"
    action_category: ActionCategory = ActionCategory.SOCIAL
    target_type: TargetType = TargetType.SELF
    costs_turn: bool = False

    inputs: ClassVar[dict[str, InputKind]] = {
        "appeal": Record(APPEAL),
        "verdict": Choice(AppealVerdict),
        "answer": Text(optional=True),
    }

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        appeal = kwargs["appeal"]
        verdict = _VERDICT_STATE[kwargs["verdict"]]

        actor_persona = _actor_persona(actor)
        is_staff = _actor_is_staff(actor)
        answer = (kwargs.get("answer") or "").strip()

        try:
            resolve_appeal(
                appeal=appeal,
                verdict=verdict,
                resolution_text=answer,
                resolver_persona=actor_persona,
                is_staff=is_staff,
            )
        except (
            AppealNotOpenError,
            InvalidAppealVerdictError,
            NotAuthorizedToResolveAppealError,
        ) as exc:
            return ActionResult(success=False, message=exc.user_message)

        verb = "grant" if verdict == OrgAppealState.GRANTED else "decline"
        return ActionResult(
            success=True,
            message=f"You {verb} the appeal '{appeal.title}'.",
        )


@dataclass
class WithdrawAppealAction(Action):
    """Withdraw your own open appeal."""

    key: str = "org_appeal_withdraw"
    name: str = "Withdraw Appeal"
    icon: str = "x-circle"
    category: str = "social"
    action_category: ActionCategory = ActionCategory.SOCIAL
    target_type: TargetType = TargetType.SELF
    costs_turn: bool = False

    inputs: ClassVar[dict[str, InputKind]] = {"appeal": Record(APPEAL)}

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        actor_persona = _actor_persona(actor)
        if actor_persona is None:
            return ActionResult(success=False, message=_MSG_NO_CHARACTER_IDENTITY)

        appeal = kwargs["appeal"]

        try:
            withdraw_appeal(appeal=appeal, petitioner_persona=actor_persona)
        except (AppealNotOpenError, NotAppealPetitionerError) as exc:
            return ActionResult(success=False, message=exc.user_message)

        return ActionResult(
            success=True,
            message=f"You withdraw your appeal '{appeal.title}'.",
        )


@dataclass
class ListAppealsAction(Action):
    """List the appeals to an organization that the actor may read."""

    key: str = "org_appeal_list"
    name: str = "List Appeals"
    icon: str = "list"
    category: str = "social"
    action_category: ActionCategory = ActionCategory.SOCIAL
    target_type: TargetType = TargetType.SELF
    costs_turn: bool = False

    inputs: ClassVar[dict[str, InputKind]] = {"organization": Record(ORGANIZATION)}

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.societies.membership_services import (  # noqa: PLC0415
            active_membership_for_persona,
        )

        organization = kwargs["organization"]
        actor_persona = _actor_persona(actor)
        is_staff = _actor_is_staff(actor)
        if actor_persona is None and not is_staff:
            return ActionResult(success=False, message=_MSG_NO_CHARACTER_IDENTITY)

        appeals_here = OrgAppeal.objects.filter(organization=organization)
        if not is_staff:
            membership = (
                None
                if actor_persona is None
                else active_membership_for_persona(organization, actor_persona)
            )
            if membership is None:
                appeals_here = appeals_here.filter(petitioner_persona=actor_persona)
            else:
                # A member is not shown an open appeal from across a block or mute (#5846).
                waiting = appeals_here.filter(state=OrgAppealState.OPEN)
                hidden = appeals_hidden_from_members(
                    waiting.select_related("petitioner_persona"), [membership]
                )
                appeals_here = appeals_here.exclude(pk__in=hidden)

        appeals = list(
            appeals_here.select_related("petitioner_persona").order_by("-created_at")[:20]
        )
        if not appeals:
            return ActionResult(
                success=True, message=f"No visible appeals for {organization.name}."
            )
        lines = [f"Appeals to {organization.name}:"]
        lines.extend(
            f"  #{appeal.pk} [{appeal.get_state_display()}] {appeal.title} "
            f"(by {appeal.petitioner_persona.name})"
            for appeal in appeals
        )
        return ActionResult(success=True, message="\n".join(lines))


# Module-level singletons registered in actions.registry.
org_appeal_lodge_action = LodgeAppealAction()
org_appeal_signon_action = SignonAppealAction()
org_appeal_resolve_action = ResolveAppealAction()
org_appeal_withdraw_action = WithdrawAppealAction()
