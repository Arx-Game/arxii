"""A social action in the available-actions list carries its check card (#5373)."""

from django.test import TestCase, tag
from django.utils import timezone
from evennia.objects.models import ObjectDB
from rest_framework import status
from rest_framework.test import APIClient

from actions.constants import ActionCategory
from actions.factories import (
    ActionTemplateFactory,
    ConsequencePoolEntryFactory,
    ConsequencePoolFactory,
)
from evennia_extensions.factories import AccountFactory, ObjectDBFactory
from world.checks.factories import ConsequenceFactory
from world.roster.factories import PlayerDataFactory, RosterEntryFactory, RosterTenureFactory
from world.seeds.checks import seed_check_resolution_tables
from world.traits.models import CheckOutcome, ResultChart


@tag("regression")
class SocialActionCardRegressionTests(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        seed_check_resolution_tables()
        ResultChart.clear_cache()
        cls.account = AccountFactory()
        cls.roster_entry = RosterEntryFactory()
        RosterTenureFactory(
            player_data=PlayerDataFactory(account=cls.account),
            roster_entry=cls.roster_entry,
            start_date=timezone.now(),
            end_date=None,
        )
        cls.character = cls.roster_entry.character_sheet.character
        cls.room = ObjectDBFactory(db_key="<Hall>")
        ObjectDB.objects.filter(pk=cls.character.pk).update(db_location=cls.room)
        pool = ConsequencePoolFactory()
        ConsequencePoolEntryFactory(
            pool=pool,
            consequence=ConsequenceFactory(
                outcome_tier=CheckOutcome.objects.get(name="Critical Failure"),
                label="<Struck down>",
                character_loss=True,
            ),
        )
        ConsequencePoolEntryFactory(
            pool=pool,
            consequence=ConsequenceFactory(
                outcome_tier=CheckOutcome.objects.get(name="Success"), label="<Talked round>"
            ),
        )
        cls.template = ActionTemplateFactory(
            name="<Parley>", category=ActionCategory.SOCIAL, consequence_pool=pool
        )

    def test_the_listing_gives_a_social_action_the_card_with_its_results(self) -> None:
        """Regression for #5373."""
        client = APIClient()
        client.force_authenticate(user=self.account)

        response = client.get(
            f"/api/actions/characters/{self.character.pk}/available/?page_size=100"
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        parley = next(a for a in response.data["results"] if a["display_name"] == "<Parley>")
        card = parley["check_card"]
        self.assertIsNotNone(card)
        self.assertTrue(card["can_kill"])
        self.assertIsNone(card["difficulty_word"])
        labels = {o["label"] for r in card["results"] for o in r["outcomes"]}
        self.assertEqual(labels, {"<Struck down>", "<Talked round>"})
