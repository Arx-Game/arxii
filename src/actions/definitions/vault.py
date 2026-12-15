"""Vault access-list management actions (#2179) and the vault status listing (#5350).

All are REGISTRY actions, ``target_type=SELF``, ``category="items"``. The access verbs are
owner-gated via ``can_modify_room_features``. The vault is resolved from the actor's current
room location. A person is a face the actor can contact (to add) or any face on the list's
record (to remove); an organization is found by its name.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from evennia.objects.models import ObjectDB

from actions.base import Action
from actions.definitions.state_refusals import cannot_now
from actions.errors import (
    NOT_ABLE_MESSAGE,
    TARGET_INVALID_MESSAGE,
    TARGET_MISSING_MESSAGE,
    InputRefused,
    RefusalReason,
)
from actions.inputs.kinds import InputKind, Target
from actions.inputs.shapes import FaceScope, KnownFace, NamedRow
from actions.types import ActionCategory, ActionResult, TargetType
from world.societies.models import Organization

if TYPE_CHECKING:
    from django.db.models import QuerySet

    from actions.types import PersonInput
    from world.room_features.models import VaultDetails
    from world.scenes.models import Persona


def _every_organization(_actor: ObjectDB) -> QuerySet[Organization]:  # noqa: OBJECTDB_PARAM - a scope
    return Organization.objects.all()


# The organization, by its name (any case, else the start of one) or its number.
_ORGANIZATION = Target(NamedRow(Organization, _every_organization), optional=True)
_ADD_INPUTS: dict[str, InputKind] = {
    "person": Target(KnownFace(FaceScope.CONTACT), optional=True),
    "organization": _ORGANIZATION,
}
_REMOVE_INPUTS: dict[str, InputKind] = {
    "person": Target(KnownFace(FaceScope.RECORD), optional=True),
    "organization": _ORGANIZATION,
}


def _controlled_vault(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
) -> tuple[Persona, VaultDetails] | ActionResult:
    """The actor's persona and the vault here she controls, or the refusal that says why not."""
    from world.room_features.services import can_modify_room_features  # noqa: PLC0415
    from world.room_features.vault_services import vault_for_location  # noqa: PLC0415

    persona = _resolve_active_persona(actor)
    if persona is None:
        return ActionResult(success=False, message=NOT_ABLE_MESSAGE)
    vault = vault_for_location(actor.location)
    if vault is None:
        return cannot_now(RefusalReason.NO_VAULT)
    if not can_modify_room_features(persona, actor.location):
        return ActionResult(success=False, message=NOT_ABLE_MESSAGE)
    return persona, vault


def _holder(kwargs: dict[str, Any]) -> tuple[Persona | None, Organization | None] | ActionResult:
    """The one persona or organization the line named, or the refusal when it named none or
    both."""
    person: PersonInput | None = kwargs.get("person")
    organization: Organization | None = kwargs.get("organization")
    if person is None and organization is None:
        return ActionResult(success=False, message=TARGET_MISSING_MESSAGE)
    if person is not None and organization is not None:
        return ActionResult(success=False, message=TARGET_INVALID_MESSAGE)
    return (None if person is None else person.persona), organization


def _resolve_active_persona(actor: ObjectDB) -> Any:
    """Resolve the actor's active persona, or None for sheet-less actors."""
    try:
        sheet = actor.sheet_data
    except AttributeError:
        return None
    from world.scenes.models import Persona  # noqa: PLC0415

    try:
        return sheet.active_persona or sheet.primary_persona
    except Persona.DoesNotExist:
        return None


@dataclass
class VaultAccessAddAction(Action):
    """Add a persona or organization to the vault's access list (#2179)."""

    key: str = "vault_access_add"
    name: str = "Grant Vault Access"
    icon: str = "key"
    category: str = "items"
    action_category: ActionCategory = ActionCategory.PHYSICAL
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = _ADD_INPUTS

    def execute(self, actor: ObjectDB, context: Any = None, **kwargs: Any) -> ActionResult:
        from world.room_features.vault_services import add_vault_access  # noqa: PLC0415

        held = _controlled_vault(actor)
        if isinstance(held, ActionResult):
            return held
        persona, vault = held
        holder = _holder(kwargs)
        if isinstance(holder, ActionResult):
            return holder
        holder_persona, holder_organization = holder
        add_vault_access(
            vault,
            holder_persona=holder_persona,
            holder_organization=holder_organization,
            added_by=persona,
        )
        # The name alone: str() of a persona carries its type ("Hobb (Primary)")
        # and of an organization its realm, neither of which the reply is about.
        target_name = holder_persona.name if holder_persona else holder_organization.name
        return ActionResult(success=True, message=f"Access granted to {target_name}.")


@dataclass
class VaultAccessRemoveAction(Action):
    """Remove a persona or organization from the vault's access list (#2179)."""

    key: str = "vault_access_remove"
    name: str = "Revoke Vault Access"
    icon: str = "key-off"
    category: str = "items"
    action_category: ActionCategory = ActionCategory.PHYSICAL
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = _REMOVE_INPUTS

    def execute(self, actor: ObjectDB, context: Any = None, **kwargs: Any) -> ActionResult:
        from world.room_features.vault_services import remove_vault_access  # noqa: PLC0415

        held = _controlled_vault(actor)
        if isinstance(held, ActionResult):
            return held
        _persona, vault = held
        holder = _holder(kwargs)
        if isinstance(holder, ActionResult):
            return holder
        holder_persona, holder_organization = holder
        # The name alone: str() of a persona carries its type ("Hobb (Primary)")
        # and of an organization its realm, neither of which the reply is about.
        target_name = holder_persona.name if holder_persona else holder_organization.name
        count = remove_vault_access(
            vault, holder_persona=holder_persona, holder_organization=holder_organization
        )
        if count == 0:
            refused = InputRefused(
                TARGET_INVALID_MESSAGE,
                RefusalReason.LACKS_PROPERTY,
                {"target": target_name, "property": "on the access list"},
            )
            return ActionResult(success=False, message=refused.user_message)
        return ActionResult(success=True, message=f"Access revoked from {target_name}.")


@dataclass
class VaultAccessListAction(Action):
    """List the vault's access entries (#2179)."""

    key: str = "vault_access_list"
    name: str = "List Vault Access"
    icon: str = "list"
    category: str = "items"
    action_category: ActionCategory = ActionCategory.PHYSICAL
    target_type: TargetType = TargetType.SELF

    def execute(self, actor: ObjectDB, context: Any = None, **kwargs: Any) -> ActionResult:
        from world.room_features.vault_services import list_vault_access  # noqa: PLC0415

        held = _controlled_vault(actor)
        if isinstance(held, ActionResult):
            return held
        _persona, vault = held
        entries = list_vault_access(vault)
        return ActionResult(
            success=True,
            message=f"Vault access list ({len(entries)} entries):",
            data={"entries": entries, "founder": vault.founder_persona},
        )


@dataclass
class VaultStatusAction(Action):
    """Show the vault's level, how full it is, and who founded it."""

    key: str = "vault_status"
    name: str = "Vault Status"
    icon: str = "vault"
    category: str = "items"
    action_category: ActionCategory = ActionCategory.PHYSICAL
    target_type: TargetType = TargetType.SELF

    def execute(self, actor: ObjectDB, context: Any = None, **kwargs: Any) -> ActionResult:
        from world.room_features.vault_services import (  # noqa: PLC0415
            vault_capacity_remaining,
            vault_for_location,
        )

        vault = vault_for_location(actor.location)
        if vault is None:
            return cannot_now(RefusalReason.NO_VAULT)
        remaining = vault_capacity_remaining(vault)
        instance = vault.feature_instance
        return ActionResult(
            success=True,
            message=(
                f"Vault (Level {instance.level}): "
                f"{vault.max_items - remaining}/{vault.max_items} items. "
                f"Founder: {vault.founder_persona.name}."
            ),
        )
