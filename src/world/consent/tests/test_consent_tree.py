"""Hierarchical consent-category tree + inherited defaults (#2170).

Covers ``SocialConsentCategory.ancestor_chain``, ``effective_consent_mode``, and the
inheritance/override behaviour of ``consent_blocks_targeting`` down a parent chain.
"""

from django.test import TestCase, tag

from world.consent.constants import ConsentMode
from world.consent.factories import (
    SocialConsentCategoryFactory,
    SocialConsentCategoryRuleFactory,
    SocialConsentPreferenceFactory,
    SocialConsentWhitelistFactory,
)
from world.consent.services import consent_blocks_targeting, effective_consent_mode
from world.relationships.constants import LabelAwareness, TypeValence
from world.relationships.factories import RelationshipTypeFactory
from world.relationships.services import declare_label, get_or_create_side
from world.roster.factories import RosterTenureFactory
from world.scenes.friend_services import add_friend


class ConsentTreeTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = RosterTenureFactory()
        cls.actor = RosterTenureFactory()
        # Root "All Antagonism" defaults opt-in. One leaf is open of its own accord and one
        # is opt-in of its own accord, so a test can tell the leaf's default from the root's.
        cls.root = SocialConsentCategoryFactory(
            key="antagonism", default_mode=ConsentMode.FRIENDS_WHITELIST
        )
        cls.leaf = SocialConsentCategoryFactory(
            key="hostile", default_mode=ConsentMode.EVERYONE, parent=cls.root
        )
        cls.closed_leaf = SocialConsentCategoryFactory(
            key="theft", default_mode=ConsentMode.FRIENDS_WHITELIST, parent=cls.root
        )

    def _blocks(self, owner=None, category=None, actor=None) -> bool:
        return consent_blocks_targeting(
            owner_tenure=owner or self.owner,
            category=category or self.leaf,
            actor_tenure=actor or self.actor,
        )

    def test_ancestor_chain_is_leaf_to_root(self):
        self.assertEqual(self.leaf.ancestor_chain(), [self.leaf, self.root])
        self.assertEqual(self.root.ancestor_chain(), [self.root])

    @tag("regression")
    def test_leaf_with_no_rule_uses_its_own_default_not_the_roots(self):
        """Regression for #5412. The leaf is open of its own accord beneath a closed root."""
        self.assertEqual(effective_consent_mode(None, self.leaf), ConsentMode.EVERYONE)
        self.assertFalse(self._blocks())

    @tag("regression")
    def test_leaf_with_a_closed_default_blocks_a_stranger_and_admits_a_friend(self):
        """Regression for #5412. A leaf whose own default is friends keeps friends-only."""
        self.assertTrue(self._blocks(category=self.closed_leaf))
        add_friend(friender_tenure=self.owner, friend_tenure=self.actor)
        self.assertFalse(self._blocks(category=self.closed_leaf))

    @tag("regression")
    def test_a_root_default_still_governs_the_root_itself(self):
        """Regression for #5412. The root has no parent, so its own default is the answer."""
        self.assertEqual(effective_consent_mode(None, self.root), ConsentMode.FRIENDS_WHITELIST)
        self.assertTrue(self._blocks(category=self.root))

    def test_root_rule_cascades_to_leaf(self):
        pref = SocialConsentPreferenceFactory(tenure=self.owner)
        SocialConsentCategoryRuleFactory(
            preference=pref, category=self.root, mode=ConsentMode.RIVALS
        )
        # Leaf now inherits RIVALS from the root; a non-rival stranger is blocked.
        self.assertEqual(effective_consent_mode(pref, self.leaf), ConsentMode.RIVALS)
        self.assertTrue(self._blocks())
        # A mutual hostile relationship label passes (#3957 — RIVALS now reads
        # world.relationships.services.mutual_hostile instead of scenes.Rivalry).
        owner_sheet = self.owner.roster_entry.character_sheet
        actor_sheet = self.actor.roster_entry.character_sheet
        rival_type = RelationshipTypeFactory(name="Rival", valence=TypeValence.HOSTILE)
        declare_label(
            side=get_or_create_side(source=owner_sheet, target=actor_sheet),
            type=rival_type,
            awareness=LabelAwareness.PUBLIC,
            tenure=self.owner,
        )
        declare_label(
            side=get_or_create_side(source=actor_sheet, target=owner_sheet),
            type=rival_type,
            awareness=LabelAwareness.PUBLIC,
            tenure=self.actor,
        )
        self.assertFalse(self._blocks())

    def test_leaf_rule_overrides_root_rule(self):
        pref = SocialConsentPreferenceFactory(tenure=self.owner)
        SocialConsentCategoryRuleFactory(
            preference=pref, category=self.root, mode=ConsentMode.ALLOWLIST
        )
        SocialConsentCategoryRuleFactory(
            preference=pref, category=self.leaf, mode=ConsentMode.EVERYONE
        )
        # Nearest rule up the chain (the leaf's) wins over the root's.
        self.assertEqual(effective_consent_mode(pref, self.leaf), ConsentMode.EVERYONE)
        self.assertFalse(self._blocks())

    def test_parent_whitelist_admits_actor_for_child(self):
        pref = SocialConsentPreferenceFactory(tenure=self.owner)
        SocialConsentCategoryRuleFactory(
            preference=pref, category=self.root, mode=ConsentMode.ALLOWLIST
        )
        # Whitelisting on the ROOT category admits the actor for the leaf too.
        SocialConsentWhitelistFactory(
            owner_tenure=self.owner, allowed_tenure=self.actor, category=self.root
        )
        self.assertFalse(self._blocks())

    @tag("regression")
    def test_no_pref_row_still_resolves_the_categorys_own_default(self):
        """Regression for #5412. A tenure that never touched consent settings is read too."""
        bare = RosterTenureFactory()  # never touched consent settings
        self.assertTrue(self._blocks(owner=bare, category=self.closed_leaf))
        add_friend(friender_tenure=bare, friend_tenure=self.actor)
        self.assertFalse(self._blocks(owner=bare, category=self.closed_leaf))  # friend admitted
        self.assertFalse(self._blocks(owner=bare, category=self.leaf))  # open of its own accord

    def test_cycle_guard_terminates(self):
        # A mis-seeded cycle (root -> leaf -> root) must not hang the resolver.
        self.root.parent = self.leaf
        self.root.save(update_fields=["parent"])
        chain = self.leaf.ancestor_chain()
        self.assertEqual({c.pk for c in chain}, {self.leaf.pk, self.root.pk})
