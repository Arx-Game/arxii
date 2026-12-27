"""Offer handlers for the societies app (#1511)."""

from __future__ import annotations

from typing import Any

from django.core.exceptions import ObjectDoesNotExist

from actions.definitions.organizations import org_join_action
from world.scenes.block_services import closed_waiting_ids
from world.scenes.services import active_persona_for_sheet
from world.societies.membership_services import decline_invitation
from world.societies.models import OrganizationMembershipOffer


class OrgInviteHandler:
    """Handles `accept org` / `decline org` for pending invitations."""

    keyword = "org"
    label = "organization invitation"

    def pending_for(self, sheet: Any) -> OrganizationMembershipOffer | None:
        """The first pending invitation for the sheet's active persona, none from across a
        block or mute (#5846)."""
        try:
            persona = active_persona_for_sheet(sheet)
        except ObjectDoesNotExist:
            return None

        waiting = OrganizationMembershipOffer.objects.filter(
            to_persona=persona,
            kind=OrganizationMembershipOffer.Kind.INVITE,
            status=OrganizationMembershipOffer.Status.PENDING,
        ).select_related("organization", "from_persona")
        hidden = closed_waiting_ids((row.pk, row.from_persona, persona) for row in waiting)
        return next((row for row in waiting if row.pk not in hidden), None)

    def describe(self, offer: OrganizationMembershipOffer) -> str:
        """Human-readable line shown in `accept` / `decline` listings."""
        return f"invitation to join {offer.organization.name} from {offer.from_persona.name}"

    def accept(
        self,
        offer: OrganizationMembershipOffer,
        caller: Any,
        _args: str,
    ) -> str:
        """Accept the invitation by dispatching the shared org_join action."""
        sheet = caller.sheet_data if hasattr(caller, "sheet_data") else None
        if sheet is None:
            return "You need a character sheet for that."
        try:
            active_persona_for_sheet(sheet)
        except ObjectDoesNotExist:
            return "You have no character identity."

        result = org_join_action.run(caller, organization_id=offer.organization.pk)
        return result.message or f"You join {offer.organization.name}."

    def decline(
        self,
        offer: OrganizationMembershipOffer,
        caller: Any,
    ) -> str:
        """Decline the invitation."""
        sheet = caller.sheet_data if hasattr(caller, "sheet_data") else None
        if sheet is None:
            return "You need a character sheet for that."
        try:
            persona = active_persona_for_sheet(sheet)
        except ObjectDoesNotExist:
            return "You have no character identity."

        decline_invitation(offer, persona)
        return f"You decline the invitation to join {offer.organization.name}."
