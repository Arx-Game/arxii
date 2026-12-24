"""Tests for world.consent.services."""

from django.test import TestCase

from world.consent.factories import (
    SocialConsentCategoryFactory,
    SocialConsentPreferenceFactory,
)
from world.consent.models import SocialConsentBlacklist, SocialConsentWhitelist
from world.consent.services import (
    add_social_consent_blacklist,
    add_social_consent_whitelist,
    get_social_consent_summary,
    remove_social_consent_blacklist,
    remove_social_consent_whitelist,
    set_social_consent_preference,
)
from world.roster.factories import RosterTenureFactory


class ConsentServicesTests(TestCase):
    def setUp(self):
        self.owner = RosterTenureFactory()
        self.allowed = RosterTenureFactory()
        self.category = SocialConsentCategoryFactory(key="romantic")

    def test_add_and_remove_whitelist(self):
        entry = add_social_consent_whitelist(self.owner, self.allowed, self.category)
        assert SocialConsentWhitelist.objects.filter(pk=entry.pk).exists()
        removed = remove_social_consent_whitelist(self.owner, self.allowed, self.category)
        assert removed is True
        assert not SocialConsentWhitelist.objects.exists()

    def test_add_and_remove_blacklist(self):
        entry = add_social_consent_blacklist(self.owner, self.allowed, self.category)
        assert SocialConsentBlacklist.objects.filter(pk=entry.pk).exists()
        # Idempotent add returns the same row.
        again = add_social_consent_blacklist(self.owner, self.allowed, self.category)
        assert again.pk == entry.pk
        removed = remove_social_consent_blacklist(self.owner, self.allowed, self.category)
        assert removed is True
        assert not SocialConsentBlacklist.objects.exists()

    def test_get_social_consent_summary_scopes_to_tenure(self):
        other = RosterTenureFactory()
        SocialConsentPreferenceFactory(tenure=other, allow_social_actions=False)
        own_pref = set_social_consent_preference(self.owner, True)
        summary = get_social_consent_summary(self.owner)
        assert summary["preference"] == own_pref
        assert len(summary["rules"]) == 0
