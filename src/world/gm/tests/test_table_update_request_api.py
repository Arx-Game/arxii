"""API tests for TableUpdateRequestViewSet (#2631)."""

from __future__ import annotations

from django.test import TestCase, tag
from rest_framework.test import APIClient

from evennia_extensions.factories import AccountFactory, CharacterFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.character_sheets.types import ProfileTextField
from world.distinctions.factories import DistinctionFactory
from world.distinctions.types import SheetUpdateRequestType
from world.gm.constants import TableRequestKind, TableRequestStatus
from world.gm.factories import GMTableFactory, GMTableMembershipFactory
from world.gm.services import submit_profile_text_request, table_update_requests_for
from world.scenes.factories import PersonaFactory
from world.stories.tests.played_by import play_as

BASE = "/api/gm/table-update-requests/"


def _linked_membership(account, table=None):
    """Create an active membership for a character ``account`` plays, with nobody logged in
    as it (#5288)."""
    char = CharacterFactory()
    sheet = CharacterSheetFactory(character=char)
    play_as(account, sheet)
    persona = PersonaFactory(character_sheet=sheet)
    if table is None:
        table = GMTableFactory()
    return GMTableMembershipFactory(table=table, persona=persona)


class TableUpdateRequestScopingTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.player = AccountFactory()
        cls.other_player = AccountFactory()
        cls.membership = _linked_membership(cls.player)
        cls.other_membership = _linked_membership(cls.other_player)
        cls.request = submit_profile_text_request(
            cls.membership,
            field=ProfileTextField.BACKGROUND,
            proposed_text="New text.",
            reasoning="Reason.",
        )
        cls.other_request = submit_profile_text_request(
            cls.other_membership,
            field=ProfileTextField.BACKGROUND,
            proposed_text="Other text.",
            reasoning="Reason.",
        )

    def setUp(self):
        self.client = APIClient()

    @tag("regression")
    def test_logged_out_member_sees_and_withdraws_their_request(self):
        """Regression for #5288. Nobody is logged in as the member's character."""
        assert self.membership.persona.character_sheet.character.db_account is None
        self.client.force_authenticate(user=self.player)
        listing = self.client.get(BASE, {"role": "mine"})
        assert [row["id"] for row in listing.data["results"]] == [self.request.pk]
        response = self.client.post(f"{BASE}{self.request.pk}/withdraw/")
        assert response.status_code == 200, response.data

    def test_player_sees_only_own_requests(self):
        self.client.force_authenticate(user=self.player)
        response = self.client.get(BASE)
        assert response.status_code == 200
        ids = [row["id"] for row in response.data["results"]]
        assert self.request.pk in ids
        assert self.other_request.pk not in ids

    def test_table_gm_sees_table_requests(self):
        gm_account = self.membership.table.gm.account
        self.client.force_authenticate(user=gm_account)
        response = self.client.get(BASE, {"role": "gm"})
        assert response.status_code == 200
        ids = [row["id"] for row in response.data["results"]]
        assert self.request.pk in ids
        assert self.other_request.pk not in ids

    def test_unauthenticated_rejected(self):
        response = self.client.get(BASE)
        assert response.status_code in (401, 403)


class TableUpdateRequestCreateTests(TestCase):
    def setUp(self):
        self.player = AccountFactory()
        self.membership = _linked_membership(self.player)
        self.client = APIClient()
        self.client.force_authenticate(user=self.player)

    def test_create_profile_text_request(self):
        response = self.client.post(
            BASE,
            {
                "membership": self.membership.pk,
                "kind": TableRequestKind.PROFILE_TEXT,
                "field": ProfileTextField.BACKGROUND,
                "proposed_text": "A new story.",
                "reasoning": "The arc happened.",
            },
            format="json",
        )
        assert response.status_code == 201, response.data
        assert response.data["status"] == TableRequestStatus.PENDING
        assert response.data["profile_text_details"]["proposed_text"] == "A new story."

    def test_create_distinction_request(self):
        distinction = DistinctionFactory(cost_per_rank=5, max_rank=1)
        response = self.client.post(
            BASE,
            {
                "membership": self.membership.pk,
                "kind": TableRequestKind.DISTINCTION_CHANGE,
                "action": SheetUpdateRequestType.DISTINCTION_ADD,
                "distinction": distinction.pk,
                "reasoning": "Earned in play.",
            },
            format="json",
        )
        assert response.status_code == 201, response.data
        assert response.data["distinction_details"]["distinction"] == distinction.pk

    def test_cannot_submit_on_anothers_membership(self):
        stranger_membership = _linked_membership(AccountFactory())
        response = self.client.post(
            BASE,
            {
                "membership": stranger_membership.pk,
                "kind": TableRequestKind.PROFILE_TEXT,
                "field": ProfileTextField.BACKGROUND,
                "proposed_text": "text",
                "reasoning": "reason",
            },
            format="json",
        )
        assert response.status_code == 400


class TableUpdateRequestActionTests(TestCase):
    def setUp(self):
        self.player = AccountFactory()
        self.membership = _linked_membership(self.player)
        self.gm_account = self.membership.table.gm.account
        self.request_obj = submit_profile_text_request(
            self.membership,
            field=ProfileTextField.BACKGROUND,
            proposed_text="New text.",
            reasoning="Reason.",
        )
        self.client = APIClient()

    def test_gm_signoff_approve(self):
        self.client.force_authenticate(user=self.gm_account)
        response = self.client.post(
            f"{BASE}{self.request_obj.pk}/signoff/",
            {"approve": True, "notes": "Fits."},
            format="json",
        )
        assert response.status_code == 200, response.data
        assert response.data["status"] == TableRequestStatus.COMPLETED

    def test_player_cannot_signoff(self):
        self.client.force_authenticate(user=self.player)
        response = self.client.post(
            f"{BASE}{self.request_obj.pk}/signoff/",
            {"approve": True},
            format="json",
        )
        assert response.status_code == 400

    def test_player_withdraw(self):
        self.client.force_authenticate(user=self.player)
        response = self.client.post(f"{BASE}{self.request_obj.pk}/withdraw/")
        assert response.status_code == 200, response.data
        assert response.data["status"] == TableRequestStatus.WITHDRAWN

    @tag("regression")
    def test_a_gm_cannot_sign_off_their_own_characters_request(self):
        """Regression for #5034. A GM's character at the GM's own table approved itself."""
        own = submit_profile_text_request(
            _linked_membership(self.gm_account, table=self.membership.table),
            field=ProfileTextField.BACKGROUND,
            proposed_text="I was always a duke.",
            reasoning="Reason.",
        )
        self.client.force_authenticate(user=self.gm_account)
        url = f"{BASE}{own.pk}/signoff/"
        response = self.client.post(url, {"approve": True}, format="json")
        assert response.status_code == 400, response.data
        own.refresh_from_db()
        assert own.status == TableRequestStatus.PENDING
        # It is not work waiting on them either.
        assert own not in table_update_requests_for(self.gm_account)
        assert self.request_obj in table_update_requests_for(self.gm_account)
        listing = self.client.get(BASE, {"role": "gm"})
        assert [row["id"] for row in listing.data["results"]] == [self.request_obj.pk]
        mine = self.client.get(BASE, {"role": "mine"})
        assert [row["id"] for row in mine.data["results"]] == [own.pk]

    @tag("regression")
    def test_a_staff_gm_answers_for_their_own_character(self):
        """Regression for #5034. The list and the count hid a request staff may answer."""
        self.gm_account.is_staff = True
        self.gm_account.save()
        own = submit_profile_text_request(
            _linked_membership(self.gm_account, table=self.membership.table),
            field=ProfileTextField.BACKGROUND,
            proposed_text="I was always a duke.",
            reasoning="Reason.",
        )
        self.client.force_authenticate(user=self.gm_account)
        assert own in table_update_requests_for(self.gm_account)
        listing = self.client.get(BASE, {"role": "gm"})
        assert own.pk in [row["id"] for row in listing.data["results"]]
        response = self.client.post(f"{BASE}{own.pk}/signoff/", {"approve": True}, format="json")
        assert response.status_code == 200, response.data

    @tag("regression")
    def test_another_gm_signs_off_a_gms_own_character(self):
        """Regression for #5034. The character's request goes to a GM they also sit with."""
        membership = _linked_membership(self.gm_account, table=self.membership.table)
        other_table = GMTableFactory()
        GMTableMembershipFactory(table=other_table, persona=membership.persona)
        own = submit_profile_text_request(
            membership,
            field=ProfileTextField.BACKGROUND,
            proposed_text="I was always a duke.",
            reasoning="Reason.",
        )
        self.client.force_authenticate(user=other_table.gm.account)
        response = self.client.post(f"{BASE}{own.pk}/signoff/", {"approve": True}, format="json")
        assert response.status_code == 200, response.data
