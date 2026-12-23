"""Tests for world.consent.services."""

from django.test import TestCase

from world.consent.factories import (
    SocialConsentCategoryFactory,
    SocialConsentPreferenceFactory,
)
from world.consent.services import (
    get_social_consent_summary,
    set_social_consent_preference,
)
from world.roster.factories import RosterTenureFactory


class ConsentServicesTests(TestCase):
    def setUp(self):
        self.owner = RosterTenureFactory()
        self.allowed = RosterTenureFactory()
        self.category = SocialConsentCategoryFactory(key="romantic")

    def test_get_social_consent_summary_scopes_to_tenure(self):
        other = RosterTenureFactory()
        SocialConsentPreferenceFactory(tenure=other, allow_social_actions=False)
        own_pref = set_social_consent_preference(self.owner, True)
        summary = get_social_consent_summary(self.owner)
        assert summary["preference"] == own_pref
        assert len(summary["rules"]) == 0
