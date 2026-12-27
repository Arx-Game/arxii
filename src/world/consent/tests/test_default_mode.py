"""Category default_mode + the theft gate helper (#1909)."""

from django.test import TestCase

from world.consent.constants import ConsentMode
from world.consent.factories import (
    SocialConsentPreferenceFactory,
)
from world.consent.services import consent_blocks_targeting, theft_category
from world.roster.factories import RosterTenureFactory


class DefaultModeTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner_tenure = RosterTenureFactory()
        cls.actor_tenure = RosterTenureFactory()
        cls.pref = SocialConsentPreferenceFactory(tenure=cls.owner_tenure)

    def test_theft_category_lazy_created_default_deny(self):
        category = theft_category()
        self.assertEqual(category.key, "theft")
        self.assertEqual(category.default_mode, ConsentMode.ALLOWLIST)
        # Absent rule → nobody may steal from this tenure.
        self.assertTrue(
            consent_blocks_targeting(
                owner_tenure=self.owner_tenure, category=category, actor_tenure=self.actor_tenure
            )
        )
