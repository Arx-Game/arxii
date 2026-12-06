"""What the consent journey cannot stage of category-aware consent enforcement (#1141).

Every mode a player can set (everyone, whitelist, all-but-blacklist, friends, rivals,
the category's default) and the master switch are typed and then tried, through
``consent ...`` and ``carry_body``, in ``integration_tests/test_membership_and_consent_journeys.py``
(``KeepingHandsOffHerBody``). What stays here: the branches for an actor with no tenure
(a general-visibility probe, which no player types). The query budget of the persona menu's
decision is held by a journey in
``integration_tests/test_consent_binds_social_actions_journeys.py``.
"""

from __future__ import annotations

import django.test

from actions.player_interface import _tenure_blocks_actor
from world.consent.constants import ConsentMode
from world.consent.factories import (
    SocialConsentCategoryFactory,
    SocialConsentCategoryRuleFactory,
    SocialConsentPreferenceFactory,
)
from world.roster.factories import RosterTenureFactory


class TenureBlocksUnknownActorTests(django.test.TestCase):
    """``_tenure_blocks_actor`` with ``actor_tenure=None``: a visibility probe with nobody
    behind it. Blocked under the master switch, the whitelist and the friends modes;
    allowed under everyone and all-but-blacklist."""

    def _rule(self, mode: str | None, *, master: bool = True):
        tenure = RosterTenureFactory()
        pref = SocialConsentPreferenceFactory(tenure=tenure, allow_social_actions=master)
        cat = SocialConsentCategoryFactory()
        if mode is not None:
            SocialConsentCategoryRuleFactory(preference=pref, category=cat, mode=mode)
        return tenure, cat

    def test_master_off_blocks_unknown_actor(self) -> None:
        tenure, cat = self._rule(None, master=False)
        self.assertTrue(_tenure_blocks_actor(tenure, None, cat))

    def test_everyone_rule_admits_unknown_actor(self) -> None:
        tenure, cat = self._rule(ConsentMode.EVERYONE)
        self.assertFalse(_tenure_blocks_actor(tenure, None, cat))

    def test_allowlist_blocks_unknown_actor(self) -> None:
        tenure, cat = self._rule(ConsentMode.ALLOWLIST)
        self.assertTrue(_tenure_blocks_actor(tenure, None, cat))

    def test_all_but_blacklist_admits_unknown_actor(self) -> None:
        tenure, cat = self._rule(ConsentMode.ALL_BUT_BLACKLIST)
        self.assertFalse(_tenure_blocks_actor(tenure, None, cat))

    def test_friends_blocks_unknown_actor(self) -> None:
        tenure, cat = self._rule(ConsentMode.FRIENDS_WHITELIST)
        self.assertTrue(_tenure_blocks_actor(tenure, None, cat))
