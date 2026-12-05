"""The Distinction list's "Offer in the personality grid" action (#5381, built by #5255).

The personality chapter takes no opener, so staff place many cards there at once from the
Distinction list instead of opening the Distinction Builder once per card. A migration may
not create these rows (content is authored by a person), so this action is how the
personality cards production already holds reach the grid on Final Touches.
"""

from __future__ import annotations

from django.contrib.admin.models import CHANGE, LogEntry
from django.contrib.messages import get_messages
from django.test import TestCase
from django.urls import reverse

from evennia_extensions.factories import AccountFactory
from web.admin.authoring.contributors import current_contributor, link_contributor
from web.admin.tuning import required_content as rc
from world.character_creation.constants import OfferArrival, OfferChapter
from world.character_creation.factories import DistinctionOfferFactory
from world.character_creation.models import DistinctionOffer
from world.distinctions.factories import DistinctionFactory


class OfferInPersonalityGridActionTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.author = AccountFactory(is_staff=True, is_superuser=True)
        cls.writer = link_contributor(cls.author, name="Scribe")
        cls.indolent = DistinctionFactory(name="Indolent")
        cls.tireless = DistinctionFactory(name="Tireless")
        cls.proud = DistinctionFactory(name="Proud")
        cls.url = reverse("admin:arxii_distinction_changelist")

    def _run(self, *cards):
        return self.client.post(
            self.url,
            {
                "action": "offer_in_personality_grid",
                "_selected_action": [card.pk for card in cards],
            },
            follow=True,
        )

    def _said(self, response) -> list[str]:
        return [str(message) for message in get_messages(response.wsgi_request)]

    def test_the_selected_cards_get_a_personality_line_each_credited_logged_and_in_name_order(self):
        self.client.force_login(self.author)
        response = self._run(self.tireless, self.indolent)
        self.assertEqual(response.status_code, 200)
        lines = list(DistinctionOffer.objects.filter(chapter=OfferChapter.PERSONALITY))
        self.assertEqual([line.distinction.name for line in lines], ["Indolent", "Tireless"])
        for line in lines:
            self.assertEqual(line.arrives_as, OfferArrival.CHOICE)
            self.assertEqual(line.set_openers, [])
            self.assertTrue(line.is_active)
            self.assertEqual(line.written_by, self.writer)
        self.assertFalse(DistinctionOffer.objects.filter(distinction=self.proud).exists())
        self.assertEqual(
            self._said(response), ["Now offered in the personality grid: Indolent, Tireless."]
        )
        logged = LogEntry.objects.filter(user=self.author, action_flag=CHANGE)
        self.assertEqual(sorted(entry.object_repr for entry in logged), ["Indolent", "Tireless"])

    def test_a_card_the_glimpse_gives_is_not_placed(self):
        """#5292: no other stage offers a Glimpse card, and the action says so."""
        from world.magic.factories import GlimpseTagFactory

        DistinctionOfferFactory(
            distinction=self.proud, chapter=OfferChapter.GLIMPSE, glimpse_tag=GlimpseTagFactory()
        )
        self.client.force_login(self.author)
        response = self._run(self.proud, self.indolent)
        self.assertEqual(
            self._said(response),
            [
                "Now offered in the personality grid: Indolent.",
                "Given by the Glimpse, so not placed: Proud.",
            ],
        )
        self.assertFalse(
            DistinctionOffer.objects.filter(
                distinction=self.proud, chapter=OfferChapter.PERSONALITY
            ).exists()
        )

    def test_a_card_already_placed_switched_off_or_inactive_is_left_alone_and_named(self):
        """A line staff switched off stays off: running the action again is no way round it."""
        DistinctionOfferFactory(distinction=self.tireless, chapter=OfferChapter.PERSONALITY)
        switched_off = DistinctionOfferFactory(
            distinction=self.indolent,
            chapter=OfferChapter.PERSONALITY,
            is_active=False,
            sort_order=4,
        )
        retired = DistinctionFactory(name="Retired", is_active=False)
        self.client.force_login(self.author)
        response = self._run(self.indolent, self.proud, self.tireless, retired)
        lines = DistinctionOffer.objects.filter(chapter=OfferChapter.PERSONALITY)
        self.assertEqual(lines.count(), 3)
        switched_off.refresh_from_db()
        self.assertFalse(switched_off.is_active)
        # The new line sorts after the ones already there.
        self.assertEqual(lines.get(distinction=self.proud).sort_order, 5)
        self.assertEqual(
            self._said(response),
            [
                "Now offered in the personality grid: Proud.",
                "Already offered in the personality grid: Tireless.",
                "In the personality grid and switched off: Indolent.",
                "Not active, so not placed: Retired.",
            ],
        )

    def test_only_a_superuser_is_offered_the_action_and_one_with_no_contributor_is_linked(self):
        """The Builder and the paste write offer lines for superusers only; so does this."""
        staff = AccountFactory(is_staff=True, is_superuser=False)
        self.client.force_login(staff)
        self._run(self.proud)
        self.assertFalse(DistinctionOffer.objects.filter(chapter=OfferChapter.PERSONALITY).exists())

        fresh = AccountFactory(is_staff=True, is_superuser=True, username="newscribe")
        self.assertIsNone(current_contributor(fresh))
        self.client.force_login(fresh)
        response = self._run(self.proud)
        self.assertEqual(self._said(response), ["Now offered in the personality grid: Proud."])
        line = DistinctionOffer.objects.get(chapter=OfferChapter.PERSONALITY)
        self.assertEqual(line.written_by.name, "newscribe")

    def test_the_content_dashboard_flags_a_personality_grid_with_no_card_on_offer(self):
        rows = {dep.key: dep for dep in rc.build_registry(rc._declarations())}
        row = rows["character_creation.personality_cards"]
        self.assertEqual(row.tier, rc.DependencyTier.REQUIRED)
        self.assertFalse(row.probe.resolve(None).present)
        DistinctionOfferFactory(
            distinction=self.indolent, chapter=OfferChapter.PERSONALITY, is_active=False
        )
        self.assertFalse(row.probe.resolve(None).present)
        self.client.force_login(self.author)
        self._run(self.proud)
        self.assertTrue(row.probe.resolve(None).present)
