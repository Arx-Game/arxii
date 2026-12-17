"""Tests for the org lifecycle actions and telnet command (#1511)."""

from __future__ import annotations

from django.test import TestCase

from actions.definitions.organizations import (
    org_apply_action,
    org_demote_action,
    org_expel_action,
    org_invite_action,
    org_join_action,
    org_leave_action,
    org_promote_action,
)
from evennia_extensions.factories import RoomProfileFactory
from world.roster.factories import RosterEntryFactory
from world.societies.factories import (
    OrganizationFactory,
    OrganizationMembershipOfferFactory,
    OrganizationTypeFactory,
)
from world.societies.membership_services import active_membership_for_persona, join_organization
from world.societies.models import OrganizationMembershipOffer
from world.societies.offer_handlers import OrgInviteHandler


class OrganizationActionTests(TestCase):
    def setUp(self):
        self.org = OrganizationFactory()
        self.manager_rank = self.org.ranks.get(tier=1)
        self.base_rank = self.org.ranks.order_by("-tier").first()

        self.actor_roster = RosterEntryFactory()
        self.actor = self.actor_roster.character_sheet.character
        self.actor_persona = self.actor_roster.character_sheet.primary_persona

        self.target_roster = RosterEntryFactory()
        self.target = self.target_roster.character_sheet.character
        self.target_persona = self.target_roster.character_sheet.primary_persona

        self.room = RoomProfileFactory().objectdb
        self.actor.move_to(self.room, quiet=True)
        self.target.move_to(self.room, quiet=True)

        # Make actor a manager.
        self.actor_membership = join_organization(self.org, self.actor_persona)
        self.actor_membership.rank = self.manager_rank
        self.actor_membership.save()

    def test_invite_action(self):
        result = org_invite_action.run(
            self.actor,
            target_persona_id=self.target_persona.pk,
            organization_id=self.org.pk,
        )
        assert result.success is True
        assert "invite" in result.message.lower()

    def test_join_action(self):
        OrganizationMembershipOfferFactory(
            organization=self.org,
            from_persona=self.actor_persona,
            to_persona=self.target_persona,
            kind=OrganizationMembershipOffer.Kind.INVITE,
        )
        result = org_join_action.run(
            self.target,
            organization_id=self.org.pk,
        )
        assert result.success is True
        assert "join" in result.message.lower()

    def test_leave_action(self):
        membership = join_organization(self.org, self.target_persona)
        result = org_leave_action.run(
            self.target,
            organization_id=self.org.pk,
        )
        assert result.success is True
        membership.refresh_from_db()
        assert membership.left_at is not None

    def test_apply_action(self):
        result = org_apply_action.run(
            self.target,
            organization_id=self.org.pk,
        )
        assert result.success is True

    def test_promote_action(self):
        target_membership = join_organization(self.org, self.target_persona)
        result = org_promote_action.run(
            self.actor,
            target_persona_id=self.target_persona.pk,
            organization_id=self.org.pk,
        )
        assert result.success is True
        target_membership.refresh_from_db()
        assert target_membership.rank.tier == 4

    def test_demote_action(self):
        target_membership = join_organization(self.org, self.target_persona)
        target_membership.rank = self.org.ranks.get(tier=2)
        target_membership.save()
        result = org_demote_action.run(
            self.actor,
            target_persona_id=self.target_persona.pk,
            organization_id=self.org.pk,
        )
        assert result.success is True
        target_membership.refresh_from_db()
        assert target_membership.rank.tier == 3

    def test_expel_action(self):
        target_membership = join_organization(self.org, self.target_persona)
        result = org_expel_action.run(
            self.actor,
            target_persona_id=self.target_persona.pk,
            organization_id=self.org.pk,
        )
        assert result.success is True
        target_membership.refresh_from_db()
        assert target_membership.exiled_at is not None

    def test_invite_action_rejects_covenant_organization(self):
        covenant_org = OrganizationFactory(
            org_type=OrganizationTypeFactory(name="covenant"),
        )
        result = org_invite_action.run(
            self.actor,
            target_persona_id=self.target_persona.pk,
            organization_id=covenant_org.pk,
        )
        assert result.success is False
        assert "covenant" in result.message.lower()

    def test_apply_action_rejects_covenant_organization(self):
        covenant_org = OrganizationFactory(
            org_type=OrganizationTypeFactory(name="covenant"),
        )
        result = org_apply_action.run(
            self.target,
            organization_id=covenant_org.pk,
        )
        assert result.success is False
        assert "covenant" in result.message.lower()

    def test_join_action_rejects_covenant_organization(self):
        covenant_org = OrganizationFactory(
            org_type=OrganizationTypeFactory(name="covenant"),
        )
        invite = OrganizationMembershipOfferFactory(
            organization=covenant_org,
            from_persona=self.actor_persona,
            to_persona=self.target_persona,
            kind=OrganizationMembershipOffer.Kind.INVITE,
            status=OrganizationMembershipOffer.Status.PENDING,
        )
        result = org_join_action.run(
            self.target,
            organization_id=covenant_org.pk,
        )
        assert result.success is False
        assert "covenant" in result.message.lower()
        invite.refresh_from_db()
        assert invite.status == OrganizationMembershipOffer.Status.PENDING


class OrgInviteHandlerTests(TestCase):
    def setUp(self):
        self.org = OrganizationFactory()
        self.manager_rank = self.org.ranks.get(tier=1)

        self.actor_roster = RosterEntryFactory()
        self.actor = self.actor_roster.character_sheet.character
        self.actor_persona = self.actor_roster.character_sheet.primary_persona

        self.target_roster = RosterEntryFactory()
        self.target = self.target_roster.character_sheet.character
        self.target_persona = self.target_roster.character_sheet.primary_persona

        self.room = RoomProfileFactory().objectdb
        self.actor.move_to(self.room, quiet=True)
        self.target.move_to(self.room, quiet=True)

        self.actor_membership = join_organization(self.org, self.actor_persona)
        self.actor_membership.rank = self.manager_rank
        self.actor_membership.save()

        self.handler = OrgInviteHandler()

    def test_pending_for_returns_pending_invitation(self):
        invite = OrganizationMembershipOfferFactory(
            organization=self.org,
            from_persona=self.actor_persona,
            to_persona=self.target_persona,
            kind=OrganizationMembershipOffer.Kind.INVITE,
            status=OrganizationMembershipOffer.Status.PENDING,
        )
        found = self.handler.pending_for(self.target_roster.character_sheet)
        assert found == invite

    def test_accept_dispatches_join_action_and_resolves_offer(self):
        invite = OrganizationMembershipOfferFactory(
            organization=self.org,
            from_persona=self.actor_persona,
            to_persona=self.target_persona,
            kind=OrganizationMembershipOffer.Kind.INVITE,
            status=OrganizationMembershipOffer.Status.PENDING,
        )
        message = self.handler.accept(invite, self.target, "")
        assert "join" in message.lower()
        invite.refresh_from_db()
        assert invite.status == OrganizationMembershipOffer.Status.ACCEPTED
        assert active_membership_for_persona(self.org, self.target_persona) is not None

    def test_decline_resolves_offer(self):
        invite = OrganizationMembershipOfferFactory(
            organization=self.org,
            from_persona=self.actor_persona,
            to_persona=self.target_persona,
            kind=OrganizationMembershipOffer.Kind.INVITE,
            status=OrganizationMembershipOffer.Status.PENDING,
        )
        message = self.handler.decline(invite, self.target)
        assert "decline" in message.lower()
        invite.refresh_from_db()
        assert invite.status == OrganizationMembershipOffer.Status.DECLINED
