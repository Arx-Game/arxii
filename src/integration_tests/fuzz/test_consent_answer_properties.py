"""Fuzz: the three answers a consent group can give, as properties (#5697, group D).

The rules, from ``ConsentMode`` and the docstrings of ``world.consent.services`` (#4187, #5412):

- The master switch, off, refuses everyone in every group.
- A blacklisted actor is refused, whatever the mode and the other lists say.
- In a group that asks before acting (a makeover) a whitelisted actor skips the ask, even
  under "Allowlist only". Otherwise ASK asks, EVERYONE allows and ALLOWLIST refuses, and an
  actor with no tenure (a staff puppet) is still asked about.
- In every other group there is no asking: ASK reads as EVERYONE.
- "Whitelist entries are consulted anywhere on the chain": an entry on the group above
  admits for the groups beneath it.

``world/consent/tests/test_consent_decision_properties.py`` holds the yes or no of an ordinary
group for every place a rule can sit; this module holds the third answer, the master switch and
the lists above a group.
"""

from __future__ import annotations

from itertools import count

from hypothesis import example, given, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from world.consent.constants import ConsentMode, ConsentOutcome
from world.consent.factories import SocialConsentCategoryFactory
from world.consent.services import (
    add_social_consent_blacklist,
    add_social_consent_whitelist,
    consent_blocks_targeting,
    consent_outcome,
    set_social_consent_category_rule,
    set_social_consent_preference,
)
from world.roster.factories import RosterTenureFactory

_keys = count()

#: Where a list row sits: nowhere, on the group itself, or on the group above it.
places = st.sampled_from([None, "group", "above"])


def _by_mode(mode: str, *, asks: bool) -> ConsentOutcome:
    """The mode's answer to an actor who is on no list, no friend and no rival."""
    if mode == ConsentMode.ASK and asks:
        return ConsentOutcome.ASK
    if mode in (ConsentMode.EVERYONE, ConsentMode.ALL_BUT_BLACKLIST, ConsentMode.ASK):
        return ConsentOutcome.ALLOW
    return ConsentOutcome.REFUSE


class ConsentAnswers(HypothesisTestCase):
    @given(
        asks=st.booleans(),
        mode=st.sampled_from(ConsentMode.values),
        by_rule=st.booleans(),
        switch_on=st.booleans(),
        white=places,
        black=places,
        known=st.booleans(),
    )
    @example(True, ConsentMode.ALLOWLIST, True, True, "group", None, True)
    @example(True, ConsentMode.ASK, False, True, None, None, False)
    @example(False, ConsentMode.ALLOWLIST, True, True, "above", None, True)
    @example(True, ConsentMode.EVERYONE, True, False, None, None, True)
    def test_the_answer_is_the_switch_then_the_lists_then_the_mode(  # noqa: PLR0913
        self, asks, mode, by_rule, switch_on, white, black, known
    ) -> None:
        owner = RosterTenureFactory(end_date=None)
        actor = RosterTenureFactory(end_date=None)
        number = next(_keys)
        above = SocialConsentCategoryFactory(key=f"above-{number}")
        group = SocialConsentCategoryFactory(
            key=f"group-{number}",
            parent=above,
            asks_before_acting=asks,
            default_mode=ConsentMode.EVERYONE if by_rule else mode,
        )
        preference = set_social_consent_preference(owner, switch_on)
        if by_rule:
            set_social_consent_category_rule(preference, group, mode)
        where = {"group": group, "above": above}
        if white:
            add_social_consent_whitelist(owner, actor, where[white])
        if black:
            add_social_consent_blacklist(owner, actor, where[black])

        # A list names a tenure, so an unknown actor is on neither.
        if not switch_on or (black and known):
            expected = ConsentOutcome.REFUSE
        elif white and known:
            expected = ConsentOutcome.ALLOW
        else:
            expected = _by_mode(mode, asks=asks)

        asked = {
            "owner_tenure": owner,
            "category": group,
            "actor_tenure": actor if known else None,
        }
        self.assertEqual(consent_outcome(**asked), expected)
        # Only a refusal blocks: being asked about is not a block.
        self.assertIs(consent_blocks_targeting(**asked), expected == ConsentOutcome.REFUSE)
