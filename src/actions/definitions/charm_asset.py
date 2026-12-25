"""Charm-sourced NPCAsset acquisition action (#2502).

``CharmAssetAction`` (key ``charm_asset``) mirrors ``CoerceAssetAction``: a
charmed NPC is extracted as a CHARM ``NPCAsset`` of the charmer's chosen
role_context. Auto-succeeds against an un-played NPC; a PC or actively-piloted
NPC is never auto-acquired. The charm condition is NOT consumed — it is the
leverage gate, and the asset persists beyond the condition's duration.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, Any, ClassVar

from actions.base import Action
from actions.constants import CANNOT_SEE_THEM_MESSAGE, ActionCategory
from actions.errors import TARGET_MISSING_MESSAGE
from actions.inputs.kinds import Choice, InputKind, Target
from actions.inputs.shapes import PersonSeen
from actions.prerequisites import Prerequisite
from actions.types import PersonInput, TargetType

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from actions.types import ActionContext, ActionResult


class CharmRole(StrEnum):
    """The roles a charmed NPC may serve: the same role contexts as coercion."""

    INFORMANT = "informant"
    CONTACT = "contact"
    PERSONAL_FAVOR = "personal_favor"


#: A character that answers for itself can't be "taken into service" like an NPC
#: (#4091 task 12, #5439). The test is ``answers_for_itself``
#: (``world/roster/services/activity.py``): a player character, or a story NPC a staff
#: account plays. A story NPC a GM or Guide plays can still be taken into service
#: (ADR-4418). Never matched on a name.
_NOT_AN_NPC_RETAIN_MESSAGE = "They have a will of their own; you cannot take them into service."


@dataclass
class CharmedByActorPrerequisite(Prerequisite):
    """The target carries a charm (ALLY_OF_CASTER) the actor applied and is
    present (#4091; presence check added task 12 fix round 1 ruling 1 — it was
    missing here, which is why ``retain`` could reach a target the digest's
    ``can_send_away`` flag would already call gone).

    Mirrors the gate ``charm_into_asset`` itself enforces — this exists so the
    persona menu can show a reason; the service call stays the authority.
    """

    def is_met(
        self,
        actor: ObjectDB,
        target: ObjectDB | None = None,
        context: dict | None = None,
    ) -> tuple[bool, str]:
        from world.conditions.constants import Allegiance  # noqa: PLC0415
        from world.npc_services.allegiance import actor_holds_sway_present  # noqa: PLC0415
        from world.roster.services.activity import answers_for_itself  # noqa: PLC0415
        from world.scenes.known_faces import known_persona  # noqa: PLC0415
        from world.scenes.name_search import face_reaches  # noqa: PLC0415

        kwargs = (context or {}).get("kwargs", {})
        person = kwargs.get("target")
        if isinstance(person, PersonInput):
            persona = person.persona
        elif kwargs.get("target_persona_id") is None:
            return False, TARGET_MISSING_MESSAGE
        else:
            persona = known_persona(kwargs.get("target_persona_id"))
        body = persona.character_sheet.character if persona else None
        # A face not worn now is as far off as anybody in another room (#5403).
        if (
            body is None
            or body.db_location_id is None
            or body.db_location_id != actor.db_location_id
            or not face_reaches(actor, persona)
        ):
            return False, CANNOT_SEE_THEM_MESSAGE
        if answers_for_itself(persona.character_sheet):
            return False, _NOT_AN_NPC_RETAIN_MESSAGE
        kinds = frozenset({Allegiance.ALLY_OF_CASTER})
        if not actor_holds_sway_present(actor, body, kinds=kinds):
            return False, "They are not charmed by you."
        return True, ""


@dataclass
class CharmAssetAction(Action):
    """Extract a charmed NPC as a charm-acquired asset (#2502)."""

    key: str = "charm_asset"
    name: str = "Charm into Asset"
    icon: str = "heart"
    category: str = "social"
    action_category: ActionCategory = ActionCategory.SOCIAL
    target_type: TargetType = TargetType.SINGLE

    # The charmed person, and the role they are taken into service as: the web sends them as
    # ``target_persona_id`` and ``role_context``.
    inputs: ClassVar[dict[str, InputKind]] = {
        "target": Target(PersonSeen()),
        "role_context": Choice(CharmRole, label="role"),
    }

    def get_prerequisites(self) -> list[Prerequisite]:
        return [CharmedByActorPrerequisite()]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from actions.types import ActionResult as _ActionResult  # noqa: PLC0415
        from world.assets.services import CharmError, charm_into_asset  # noqa: PLC0415
        from world.scenes.services import persona_for_character  # noqa: PLC0415

        role_context = kwargs.get("role_context")
        person = kwargs.get("target")
        if not isinstance(person, PersonInput) or role_context is None:
            return _ActionResult(success=False, message=TARGET_MISSING_MESSAGE)
        target_persona = person.persona

        target_character = target_persona.character_sheet.character
        if target_character is None:
            return _ActionResult(
                success=False,
                message="There's no one there to charm into service.",
            )
        # A player character is never auto-acquired -- they retain full agency
        # (ADR-0024). A story NPC is acquirable even while a GM or Guide plays it:
        # NPC-ness follows the character, not who holds it (#4418, ADR-4418).
        from world.roster.services.activity import answers_for_itself  # noqa: PLC0415

        if answers_for_itself(target_persona.character_sheet):
            return _ActionResult(
                success=False,
                message="They're being played; you can't charm them into service.",
            )

        try:
            asset = charm_into_asset(
                charmer_persona=persona_for_character(actor),
                target_persona=target_persona,
                role_context=str(role_context),
            )
        except CharmError as exc:
            return _ActionResult(success=False, message=exc.user_message)
        kind = asset.get_role_context_display().lower()
        return _ActionResult(
            success=True,
            message=f"You now hold {target_persona.name} as a charmed {kind}.",
        )


charm_asset = CharmAssetAction()
