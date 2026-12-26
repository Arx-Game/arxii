"""Properties of the consent decision (#5412).

The maintainer's rules for the decision, in words:

- A blacklist row always refuses, in every mode. "Everyone" and "Everyone except my
  blacklist" then behave the same.
- A group under a parent carries its own default. A player who set nothing on the group or
  on any group above it gets the group's own default mode, never the parent's.
- The nearest rule the player set on the chain governs: a rule on the group itself beats a
  rule on a group above it.

The oracle below restates those rules and the mode table of ``ConsentMode``. It does not call
the code under test to decide what is expected. Each example builds a fresh owner, root group
and leaf group and writes the rows the example draws, so no example sees another's rows. The
owner is made inside the example because a tenure caches its preference row, and the
identity map would hand a later example that stale cache. A rule is written as a row, not
through the service: a row stored before #5709 may hold "Ask me" on a group that never asks.
"""

from __future__ import annotations

from itertools import count

from django.test import tag
from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from world.consent.constants import ConsentMode, ConsentOutcome
from world.consent.factories import (
    SocialConsentCategoryFactory,
    SocialConsentCategoryRuleFactory,
)
from world.consent.services import (
    add_social_consent_blacklist,
    add_social_consent_whitelist,
    consent_blocks_targeting,
    consent_outcome,
    set_social_consent_preference,
)
from world.roster.factories import RosterTenureFactory
from world.scenes.friend_services import add_friend

modes = st.sampled_from(list(ConsentMode.values))
# Where a player's rule sits on the chain: nowhere, on the leaf, or on the root above it.
rule_places = st.sampled_from(["none", "leaf", "root"])

_keys = count()

# Modes that admit an actor who is on no list and is no friend.
OPEN_MODES = {ConsentMode.EVERYONE, ConsentMode.ALL_BUT_BLACKLIST, ConsentMode.ASK}


def _expected_open(mode: str, *, whitelisted: bool, friend: bool) -> bool:
    """Whether the mode admits an actor who is on no blacklist, from the ConsentMode table."""
    if mode in OPEN_MODES:
        return True
    if mode in (ConsentMode.ALLOWLIST, ConsentMode.RIVALS):
        # RIVALS admits a declared mutual rival or a whitelisted actor; no example declares one.
        return whitelisted
    return whitelisted or friend  # FRIENDS_WHITELIST


@tag("regression")
class ConsentDecisionProperties(HypothesisTestCase):
    """A blacklisted actor is always refused, and a group's own default applies."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.actor = RosterTenureFactory(end_date=None)

    def _groups(self, *, root_default: str, leaf_default: str):
        """A fresh owner, and a root and leaf group the owner has set nothing on."""
        number = next(_keys)
        self.owner = RosterTenureFactory(end_date=None)
        root = SocialConsentCategoryFactory(key=f"root-{number}", default_mode=root_default)
        leaf = SocialConsentCategoryFactory(
            key=f"leaf-{number}", default_mode=leaf_default, parent=root
        )
        return root, leaf

    @staticmethod
    def _store_rule(preference, category, mode: str) -> None:
        SocialConsentCategoryRuleFactory(preference=preference, category=category, mode=mode)

    @given(
        root_default=modes,
        leaf_default=modes,
        rule_place=rule_places,
        rule_mode=modes,
        blacklist_place=st.sampled_from(["leaf", "root"]),
        whitelisted=st.booleans(),
        friend=st.booleans(),
    )
    @settings(max_examples=60, deadline=None)
    def test_a_blacklisted_known_actor_is_refused_in_every_mode(  # noqa: PLR0913
        self,
        root_default: str,
        leaf_default: str,
        rule_place: str,
        rule_mode: str,
        blacklist_place: str,
        whitelisted: bool,
        friend: bool,
    ) -> None:
        """Regression for #5412. A blacklist row refuses whatever the mode and the other lists."""
        root, leaf = self._groups(root_default=root_default, leaf_default=leaf_default)
        pref = set_social_consent_preference(self.owner, True)
        if rule_place != "none":
            SocialConsentCategoryRuleFactory(
                preference=pref, category=leaf if rule_place == "leaf" else root, mode=rule_mode
            )
        add_social_consent_blacklist(
            self.owner, self.actor, leaf if blacklist_place == "leaf" else root
        )
        if whitelisted:
            add_social_consent_whitelist(self.owner, self.actor, leaf)
        if friend:
            add_friend(friender_tenure=self.owner, friend_tenure=self.actor)

        outcome = consent_outcome(owner_tenure=self.owner, category=leaf, actor_tenure=self.actor)

        assert outcome == ConsentOutcome.REFUSE
        assert consent_blocks_targeting(
            owner_tenure=self.owner, category=leaf, actor_tenure=self.actor
        )

    @given(
        root_default=modes,
        leaf_default=modes,
        rule_place=rule_places,
        rule_mode=modes,
        whitelisted=st.booleans(),
        friend=st.booleans(),
        has_preference=st.booleans(),
    )
    # Under RIVALS a whitelisted actor passes and a mere friend does not.
    @example("everyone", "everyone", "leaf", "rivals", True, False, True)
    @example("everyone", "everyone", "leaf", "rivals", False, True, True)
    # With no rule, the group's own default decides, with or without a preference row.
    @example("allowlist", "everyone", "none", "everyone", False, False, True)
    @example("everyone", "allowlist", "none", "everyone", False, False, True)
    @example("everyone", "allowlist", "none", "everyone", False, False, False)
    # A rule beats the group's default, and a rule on the group above reaches down.
    @example("everyone", "allowlist", "leaf", "everyone", False, False, True)
    @example("friends_whitelist", "everyone", "root", "rivals", False, False, True)
    @settings(max_examples=60, deadline=None)
    def test_the_nearest_rule_else_the_groups_own_default_decides(  # noqa: PLR0913
        self,
        root_default: str,
        leaf_default: str,
        rule_place: str,
        rule_mode: str,
        whitelisted: bool,
        friend: bool,
        has_preference: bool,
    ) -> None:
        """Regression for #5412. The nearest player rule, else the group's own default."""
        root, leaf = self._groups(root_default=root_default, leaf_default=leaf_default)
        if has_preference or rule_place != "none":
            pref = set_social_consent_preference(self.owner, True)
            if rule_place != "none":
                SocialConsentCategoryRuleFactory(
                    preference=pref, category=leaf if rule_place == "leaf" else root, mode=rule_mode
                )
        if whitelisted:
            add_social_consent_whitelist(self.owner, self.actor, leaf)
        if friend:
            add_friend(friender_tenure=self.owner, friend_tenure=self.actor)
        # The nearest rule wins; with none on the chain the leaf's own default applies, never
        # the root's.
        expected_mode = leaf_default if rule_place == "none" else rule_mode

        blocked = consent_blocks_targeting(
            owner_tenure=self.owner, category=leaf, actor_tenure=self.actor
        )

        assert blocked is not _expected_open(expected_mode, whitelisted=whitelisted, friend=friend)
        # The root has no group above it, so its own default governs it unless the player set
        # a rule on it. A rule on the leaf never reaches up to the root.
        expected_root_mode = rule_mode if rule_place == "root" else root_default
        root_blocked = consent_blocks_targeting(
            owner_tenure=self.owner, category=root, actor_tenure=self.actor
        )
        assert root_blocked is not _expected_open(
            expected_root_mode, whitelisted=False, friend=friend
        )

    @given(
        root_default=modes,
        leaf_default=modes,
        root_rule=modes,
        leaf_rule=modes,
        whitelisted=st.booleans(),
        friend=st.booleans(),
    )
    @example("friends_whitelist", "everyone", "allowlist", "everyone", False, False)
    @example("friends_whitelist", "everyone", "everyone", "allowlist", False, False)
    @settings(max_examples=60, deadline=None)
    def test_a_rule_on_the_group_beats_a_rule_on_the_group_above_it(  # noqa: PLR0913
        self,
        root_default: str,
        leaf_default: str,
        root_rule: str,
        leaf_rule: str,
        whitelisted: bool,
        friend: bool,
    ) -> None:
        """Regression for #5412. With a rule on both groups, the nearer one decides."""
        root, leaf = self._groups(root_default=root_default, leaf_default=leaf_default)
        pref = set_social_consent_preference(self.owner, True)
        self._store_rule(pref, root, root_rule)
        self._store_rule(pref, leaf, leaf_rule)
        if whitelisted:
            add_social_consent_whitelist(self.owner, self.actor, leaf)
        if friend:
            add_friend(friender_tenure=self.owner, friend_tenure=self.actor)

        blocked = consent_blocks_targeting(
            owner_tenure=self.owner, category=leaf, actor_tenure=self.actor
        )

        assert blocked is not _expected_open(leaf_rule, whitelisted=whitelisted, friend=friend)

    @given(
        root_default=modes,
        leaf_default=modes,
        rule_place=rule_places,
        rule_mode=modes,
        blacklist_place=st.sampled_from(["leaf", "root"]),
    )
    @settings(max_examples=40, deadline=None)
    def test_an_unknown_actor_is_never_on_a_list_so_only_the_mode_decides(
        self,
        root_default: str,
        leaf_default: str,
        rule_place: str,
        rule_mode: str,
        blacklist_place: str,
    ) -> None:
        """Regression for #5412. A list names a tenure, so a check with no actor never meets it."""
        root, leaf = self._groups(root_default=root_default, leaf_default=leaf_default)
        if rule_place != "none":
            pref = set_social_consent_preference(self.owner, True)
            SocialConsentCategoryRuleFactory(
                preference=pref, category=leaf if rule_place == "leaf" else root, mode=rule_mode
            )
        add_social_consent_blacklist(
            self.owner, self.actor, leaf if blacklist_place == "leaf" else root
        )
        expected_mode = leaf_default if rule_place == "none" else rule_mode

        blocked = consent_blocks_targeting(
            owner_tenure=self.owner, category=leaf, actor_tenure=None
        )

        assert blocked is not _expected_open(expected_mode, whitelisted=False, friend=False)
