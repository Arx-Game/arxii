"""``consent_outcome``: the three-valued decision for categories that act on the target (#4187)."""

from django.test import TestCase, tag

from world.consent.constants import ConsentMode, ConsentOutcome
from world.consent.factories import (
    SocialConsentCategoryFactory,
    SocialConsentCategoryRuleFactory,
    SocialConsentPreferenceFactory,
)
from world.consent.services import (
    add_social_consent_blacklist,
    add_social_consent_whitelist,
    consent_outcome,
)
from world.roster.factories import RosterTenureFactory
from world.scenes.friend_services import add_friend


class ConsentOutcomeOrdinaryCategoryTests(TestCase):
    """A category that does not ask keeps today's yes/no semantics exactly."""

    @classmethod
    def setUpTestData(cls):
        cls.owner = RosterTenureFactory(end_date=None)
        cls.actor = RosterTenureFactory(end_date=None)
        cls.category = SocialConsentCategoryFactory(
            key="hostile", default_mode=ConsentMode.EVERYONE
        )

    def outcome(self):
        return consent_outcome(
            owner_tenure=self.owner, category=self.category, actor_tenure=self.actor
        )

    @tag("regression")
    def test_a_blacklist_row_refuses_in_every_mode(self):
        """Regression for #5412. The row beats the mode, the whitelist and a friendship."""
        add_social_consent_blacklist(self.owner, self.actor, self.category)
        add_social_consent_whitelist(self.owner, self.actor, self.category)
        add_friend(friender_tenure=self.owner, friend_tenure=self.actor)
        pref = SocialConsentPreferenceFactory(tenure=self.owner)
        rule = SocialConsentCategoryRuleFactory(preference=pref, category=self.category)
        for mode in ConsentMode.values:
            with self.subTest(mode=mode):
                rule.mode = mode
                rule.save(update_fields=["mode"])
                self.assertEqual(self.outcome(), ConsentOutcome.REFUSE)

    @tag("regression")
    def test_with_no_rule_at_all_a_blacklist_row_still_refuses(self):
        """Regression for #5412. The category's own default is open, and the row still wins."""
        add_social_consent_blacklist(self.owner, self.actor, self.category)
        self.assertEqual(self.outcome(), ConsentOutcome.REFUSE)

    @tag("regression")
    def test_a_blacklist_row_on_a_parent_refuses_for_its_child(self):
        """Regression for #5412. The list is read anywhere up the chain."""
        root = SocialConsentCategoryFactory(key="antagonism", default_mode=ConsentMode.EVERYONE)
        child = SocialConsentCategoryFactory(
            key="blackmail", default_mode=ConsentMode.EVERYONE, parent=root
        )
        add_social_consent_blacklist(self.owner, self.actor, root)
        self.assertEqual(
            consent_outcome(owner_tenure=self.owner, category=child, actor_tenure=self.actor),
            ConsentOutcome.REFUSE,
        )
