"""The action request list shows a check card only to who plays the initiator now."""

from __future__ import annotations

from django.test import tag
from django.urls import reverse
from rest_framework.test import APITestCase

from actions.constants import ActionCategory, ActionTargetType
from actions.factories import ActionTemplateFactory
from evennia_extensions.factories import AccountFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.factories import CheckTypeFactory
from world.roster.factories import PlayerDataFactory, RosterEntryFactory, RosterTenureFactory
from world.roster.models import RosterTenure
from world.roster.models.choices import RosterType
from world.roster.services.npc_lending import current_player_of
from world.scenes.factories import SceneActionRequestFactory, SceneFactory


@tag("regression")
class TheCardFollowsTheTenure(APITestCase):
    def test_a_queryset_deleted_tenure_takes_the_card_away(self) -> None:
        """Regression for #5373. The cached playable entries kept showing the card."""
        account = AccountFactory()
        sheet = CharacterSheetFactory()
        tenure = RosterTenureFactory(
            player_data=PlayerDataFactory(account=account),
            roster_entry=RosterEntryFactory(character_sheet=sheet),
            end_date=None,
        )
        target = RosterEntryFactory(roster__roster_type=RosterType.NPC).character_sheet
        request = SceneActionRequestFactory(
            scene=SceneFactory(),
            initiator_persona=sheet.primary_persona,
            target_persona=target.primary_persona,
            action_key="deceive",
            action_template=ActionTemplateFactory(
                category=ActionCategory.SOCIAL,
                target_type=ActionTargetType.SINGLE,
                check_type=CheckTypeFactory(),
            ),
        )
        self.client.force_authenticate(user=account)

        def listed_card() -> object:
            response = self.client.get(reverse("sceneactionrequest-list"))
            self.assertEqual(response.status_code, 200)
            (row,) = [row for row in response.data["results"] if row["id"] == request.pk]
            return row["check_card"]

        self.assertIsNotNone(listed_card())

        RosterTenure.objects.filter(pk=tenure.pk).delete()

        self.assertIsNone(current_player_of(sheet))
        self.assertIsNone(listed_card())
