"""Tests for narrative read API — my-messages and acknowledge endpoints."""

from django.test import tag
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from core_management.test_utils import suppress_permission_errors
from evennia_extensions.factories import AccountFactory, CharacterFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.narrative.factories import (
    NarrativeMessageDeliveryFactory,
    NarrativeMessageFactory,
)
from world.stories.tests.played_by import play_as

MY_MESSAGES_URL = reverse("narrative-my-messages")


def _sheet_for_account(account, *, select=True):
    """A sheet the account plays through a current tenure, with nobody logged in as it."""
    sheet = CharacterSheetFactory(character=CharacterFactory())
    play_as(account, sheet, select=select)
    return sheet


class MyNarrativeMessagesAuthTest(APITestCase):
    @suppress_permission_errors
    def test_unauthenticated_rejected(self):
        response = self.client.get(MY_MESSAGES_URL)
        assert response.status_code in (
            status.HTTP_401_UNAUTHORIZED,
            status.HTTP_403_FORBIDDEN,
        )


class MyNarrativeMessagesListTest(APITestCase):
    def test_lists_only_own_deliveries(self):
        user = AccountFactory()
        other = AccountFactory()
        mine = _sheet_for_account(user)
        not_mine = _sheet_for_account(other)
        my_delivery = NarrativeMessageDeliveryFactory(
            recipient_character_sheet=mine,
        )
        NarrativeMessageDeliveryFactory(recipient_character_sheet=not_mine)

        self.client.force_authenticate(user=user)
        response = self.client.get(MY_MESSAGES_URL, {"character_sheet": mine.pk})
        assert response.status_code == status.HTTP_200_OK
        assert response.data["count"] == 1
        assert response.data["results"][0]["id"] == my_delivery.pk

    @tag("regression")
    def test_lists_the_named_characters_deliveries_only(self):
        """Regression for #5288. Deliveries are found through the roster tenure, so a
        character nobody is logged in as keeps its messages and the account's other
        character's messages stay out."""
        user = AccountFactory()
        selected = _sheet_for_account(user)
        other = _sheet_for_account(user, select=False)
        assert selected.character.db_account is None
        delivery = NarrativeMessageDeliveryFactory(recipient_character_sheet=selected)
        NarrativeMessageDeliveryFactory(recipient_character_sheet=other)
        self.client.force_authenticate(user=user)
        response = self.client.get(MY_MESSAGES_URL, {"character_sheet": selected.pk})
        assert response.status_code == status.HTTP_200_OK
        assert [row["id"] for row in response.data["results"]] == [delivery.pk]

    def test_excludes_ooc_note_from_player_payload(self):
        user = AccountFactory()
        sheet = _sheet_for_account(user)
        msg = NarrativeMessageFactory(ooc_note="Staff only")
        NarrativeMessageDeliveryFactory(
            message=msg,
            recipient_character_sheet=sheet,
        )
        self.client.force_authenticate(user=user)
        response = self.client.get(MY_MESSAGES_URL, {"character_sheet": sheet.pk})
        assert response.status_code == status.HTTP_200_OK
        assert "ooc_note" not in response.data["results"][0]["message"]


class AcknowledgeDeliveryTest(APITestCase):
    @tag("regression")
    def test_recipient_nobody_is_logged_in_as_can_acknowledge(self):
        """Regression for #5288. Ownership is checked through the roster tenure, so the
        player of a character with no puppeting session is not refused."""
        user = AccountFactory()
        sheet = _sheet_for_account(user)
        assert sheet.character.db_account is None
        delivery = NarrativeMessageDeliveryFactory(recipient_character_sheet=sheet)
        url = reverse("narrative-delivery-acknowledge", kwargs={"pk": delivery.pk})
        self.client.force_authenticate(user=user)
        assert self.client.post(url).status_code == status.HTTP_200_OK

    @suppress_permission_errors
    def test_non_recipient_rejected(self):
        owner = AccountFactory()
        other = AccountFactory()
        sheet = _sheet_for_account(owner)
        delivery = NarrativeMessageDeliveryFactory(recipient_character_sheet=sheet)
        url = reverse("narrative-delivery-acknowledge", kwargs={"pk": delivery.pk})
        self.client.force_authenticate(user=other)
        response = self.client.post(url)
        assert response.status_code in (
            status.HTTP_403_FORBIDDEN,
            status.HTTP_404_NOT_FOUND,
        )
