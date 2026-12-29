"""Regression evidence: staff can see and set a Beginning's first mission."""

from django.test import TestCase, tag
from django.urls import reverse

from evennia_extensions.factories import AccountFactory
from world.character_creation.factories import BeginningsFactory
from world.missions.factories import MissionTemplateFactory


class BeginningsFirstMissionAdminTests(TestCase):
    @tag("regression")
    def test_the_page_shows_the_mission_a_new_character_is_given(self) -> None:
        """Regression for #6091. ``prelude_mission`` was granted at approval and on no page."""
        mission = MissionTemplateFactory(name="First Steps")
        beginning = BeginningsFactory(prelude_mission=mission)
        self.client.force_login(AccountFactory(is_staff=True, is_superuser=True))
        page = self.client.get(reverse("admin:arxii_beginnings_change", args=[beginning.pk]))
        self.assertContains(page, 'name="prelude_mission"')
        self.assertContains(page, "First Steps")
