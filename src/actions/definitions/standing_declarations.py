"""Leader favor/disfavor declaration action (#3290).

A single action, ``DeclareStandingAction``, backs both the ``org favor`` and
``org disfavor`` telnet subverbs and the equivalent web dispatch — the direction
is a kwarg, not a separate action, mirroring how ``_run_membership_management``
in ``organizations.py`` shares one code path for promote/demote.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, ClassVar

from django.core.exceptions import ObjectDoesNotExist

from actions.base import Action
from actions.constants import ActionCategory, TargetKind
from actions.definitions.organizations import ORGANIZATION
from actions.inputs.kinds import InputKind, Record, Target, Text
from actions.inputs.shapes import FaceScope, KnownFace
from actions.types import ActionContext, ActionResult, TargetFilters, TargetType
from world.societies.constants import StandingDirection
from world.societies.exceptions import StandingDeclarationError

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from world.scenes.models import Persona

_TARGET_FILTERS = TargetFilters(in_same_scene=False, exclude_self=True)

_MSG_NO_CHARACTER_IDENTITY = "You have no character identity."
_MSG_NO_CITATION = "A public citation is required."


def _actor_persona(actor: ObjectDB) -> Persona | None:
    from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

    try:
        sheet = actor.sheet_data
    except (AttributeError, ObjectDoesNotExist):
        return None
    if sheet is None:
        return None
    try:
        return active_persona_for_sheet(sheet)
    except ObjectDoesNotExist:
        return None


@dataclass
class DeclareStandingAction(Action):
    """Officially declare a persona favored or disfavored with an organization.

    Inputs: ``target`` (a face the actor knows, by name or ``target_persona_id``),
    ``organization`` (its name or number; the web sends ``organization_id``) and ``citation``.
    ``direction`` (``StandingDirection.FAVOR``/``DISFAVOR``) is a kwarg the web sends and the
    ``favor`` and ``disfavor`` verbs fix. Not room-scoped — a leader's declaration is an
    official act, not a face-to-face interaction, so the target need not be co-located.
    """

    key: str = "declare_standing"
    name: str = "Declare Standing"
    icon: str = "gavel"
    category: str = "social"
    action_category: ActionCategory = ActionCategory.SOCIAL
    target_type: TargetType = TargetType.SINGLE
    target_kind: TargetKind = TargetKind.PERSONA
    target_filters: TargetFilters = field(default=_TARGET_FILTERS)
    costs_turn: bool = True

    inputs: ClassVar[dict[str, InputKind]] = {
        # A bare number as ``target`` is a persona's number: what a tab opened before the move
        # to the shared syntax still sends.
        "target": Target(KnownFace(FaceScope.RECORD), id_keys=("target",)),
        "organization": Record(ORGANIZATION),
        "citation": Text(),
    }
    # The direction this verb fixes; None leaves it to the ``direction`` kwarg the web sends.
    fixed_direction: ClassVar[str | None] = None

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.societies.standing_services import declare_standing  # noqa: PLC0415

        actor_persona = _actor_persona(actor)
        if actor_persona is None:
            return ActionResult(success=False, message=_MSG_NO_CHARACTER_IDENTITY)

        target_persona = kwargs["target"].persona
        organization = kwargs["organization"]

        direction = self.fixed_direction or kwargs.get("direction")
        if direction not in StandingDirection.values:
            return ActionResult(success=False, message="Favor or disfavor?")

        citation = (kwargs.get("citation") or "").strip()
        if not citation:
            return ActionResult(success=False, message=_MSG_NO_CITATION)

        try:
            declaration = declare_standing(
                organization=organization,
                target_persona=target_persona,
                declared_by_persona=actor_persona,
                direction=direction,
                citation=citation,
            )
        except StandingDeclarationError as exc:
            return ActionResult(success=False, message=exc.user_message)

        verb = "favored" if declaration.direction == StandingDirection.FAVOR else "disfavored"
        return ActionResult(
            success=True,
            message=(
                f"You declare {target_persona.name} {verb} by {organization.name}: {citation}"
            ),
        )


@dataclass
class FavorMemberAction(DeclareStandingAction):
    """``org favor``: declare a person favored by an organization."""

    key: str = "favor_member"
    name: str = "Declare Favored"
    fixed_direction: ClassVar[str | None] = StandingDirection.FAVOR


@dataclass
class DisfavorMemberAction(DeclareStandingAction):
    """``org disfavor``: declare a person disfavored by an organization."""

    key: str = "disfavor_member"
    name: str = "Declare Disfavored"
    fixed_direction: ClassVar[str | None] = StandingDirection.DISFAVOR


# Module-level singleton — registered in actions/registry.py
declare_standing_action = DeclareStandingAction()
