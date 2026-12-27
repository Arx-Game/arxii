"""Fuzz: the three answers a consent group can give (#5697, group D).

The rules, from ``ConsentMode`` and the docstrings of ``world.consent.services`` (#4187, #5412):

- The master switch, off, refuses everyone in every group.
- A blacklisted actor is refused, whatever the mode and the other lists say.
- In a group that asks before acting (a makeover) a whitelisted actor skips the ask, even
  under "Allowlist only". Otherwise ASK asks, EVERYONE allows and ALLOWLIST refuses, and an
  actor with no tenure (a staff puppet) is still asked about.
- In every other group there is no asking. ASK is refused as a setting there (#5709), and a
  row stored before that check still reads as EVERYONE.
- "Whitelist entries are consulted anywhere on the chain": an entry on the group above
  admits for the groups beneath it.
- RIVALS admits a declared *mutual* rival, and a rule on the group above governs beneath it.

``world/consent/tests/test_consent_decision_properties.py`` holds the yes or no of an ordinary
group for every place a rule can sit; this module holds the third answer, the master switch and
the lists above a group.
"""

from __future__ import annotations

from itertools import count

from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from world.consent.constants import ConsentMode, ConsentOutcome
from world.consent.factories import (
    SocialConsentCategoryFactory,
    SocialConsentCategoryRuleFactory,
)
from world.consent.services import (
    ModeNotOfferedError,
    add_social_consent_blacklist,
    add_social_consent_whitelist,
    consent_blocks_targeting,
    consent_outcome,
    set_social_consent_category_rule,
    set_social_consent_preference,
)
from world.relationships.constants import LabelAwareness, TypeValence
from world.relationships.factories import RelationshipTypeFactory
from world.relationships.services import declare_label, get_or_create_side
from world.roster.factories import RosterTenureFactory

_keys = count()

#: Where a list row sits: nowhere, on the group itself, or on the group above it.
places = st.sampled_from([None, "group", "above"])


#: What each mode answers an actor who is on no list, no friend and no rival.
IN_A_GROUP_THAT_ASKS = {
    ConsentMode.EVERYONE: ConsentOutcome.ALLOW,
    ConsentMode.ASK: ConsentOutcome.ASK,
    ConsentMode.ALL_BUT_BLACKLIST: ConsentOutcome.ALLOW,
    ConsentMode.FRIENDS_WHITELIST: ConsentOutcome.REFUSE,
    ConsentMode.RIVALS: ConsentOutcome.REFUSE,
    ConsentMode.ALLOWLIST: ConsentOutcome.REFUSE,
}
IN_AN_ORDINARY_GROUP = {**IN_A_GROUP_THAT_ASKS, ConsentMode.ASK: ConsentOutcome.ALLOW}


class ConsentAnswers(HypothesisTestCase):
    def make_group(self, *, asks: bool, default: str) -> tuple:
        """A group and the group above it, which nobody has set anything on."""
        number = next(_keys)
        above = SocialConsentCategoryFactory(key=f"above-{number}")
        group = SocialConsentCategoryFactory(
            key=f"group-{number}", parent=above, asks_before_acting=asks, default_mode=default
        )
        return group, above

    def set_rule(self, preference, group, mode: str) -> None:
        """The owner's rule for the group. Where ASK is refused, it is stored as an old row."""
        if mode == ConsentMode.ASK and not group.asks_before_acting:
            with self.assertRaises(ModeNotOfferedError):
                set_social_consent_category_rule(preference, group, mode)
            SocialConsentCategoryRuleFactory(preference=preference, category=group, mode=mode)
        else:
            set_social_consent_category_rule(preference, group, mode)

    def answers(self, *, asks: bool, mode: str) -> dict[str, tuple]:
        """The answer and the yes or no a mode gives an unlisted actor, known and unknown,
        when it is the group's default (its owner never saved any terms) and when it is a rule."""
        actor = RosterTenureFactory(end_date=None)
        given_answers = {}
        for source in ("default", "rule"):
            owner = RosterTenureFactory(end_date=None)
            if source == "default":
                group, _ = self.make_group(asks=asks, default=mode)
            else:
                other = {ConsentMode.EVERYONE: ConsentMode.ALLOWLIST}.get(
                    mode, ConsentMode.EVERYONE
                )
                group, _ = self.make_group(asks=asks, default=other)
                self.set_rule(set_social_consent_preference(owner, True), group, mode)
            for who, tenure in (("known", actor), ("unknown", None)):
                asked = {"owner_tenure": owner, "category": group, "actor_tenure": tenure}
                given_answers[f"{who} by {source}"] = (
                    consent_outcome(**asked),
                    consent_blocks_targeting(**asked),
                )
        return given_answers

    def test_in_a_group_that_asks_the_mode_answers_whoever_is_on_no_list(self) -> None:
        self.assertEqual(set(IN_A_GROUP_THAT_ASKS), set(ConsentMode))
        for mode, expected in IN_A_GROUP_THAT_ASKS.items():
            for case, (outcome, blocked) in self.answers(asks=True, mode=mode).items():
                with self.subTest(mode=mode, case=case):
                    self.assertEqual(outcome, expected)
                    # Only a refusal blocks: being asked about is not a block.
                    self.assertIs(blocked, expected == ConsentOutcome.REFUSE)

    def test_in_an_ordinary_group_nobody_is_ever_asked_about(self) -> None:
        for mode, expected in IN_AN_ORDINARY_GROUP.items():
            for case, (outcome, blocked) in self.answers(asks=False, mode=mode).items():
                with self.subTest(mode=mode, case=case):
                    self.assertEqual(outcome, expected)
                    self.assertIs(blocked, expected == ConsentOutcome.REFUSE)

    def test_a_rivals_rule_above_admits_a_rival_only_once_both_have_declared_it(self) -> None:
        owner, actor = (RosterTenureFactory(end_date=None) for _ in range(2))
        group, above = self.make_group(asks=False, default=ConsentMode.EVERYONE)
        set_social_consent_category_rule(
            set_social_consent_preference(owner, True), above, ConsentMode.RIVALS
        )
        asked = {"owner_tenure": owner, "category": group, "actor_tenure": actor}
        rival = RelationshipTypeFactory(name="Rival", valence=TypeValence.HOSTILE)
        self.assertEqual(consent_outcome(**asked), ConsentOutcome.REFUSE, "strangers")
        for one, other, then in (
            (owner, actor, ConsentOutcome.REFUSE),
            (actor, owner, ConsentOutcome.ALLOW),
        ):
            declare_label(
                side=get_or_create_side(
                    source=one.roster_entry.character_sheet.primary_persona,
                    target=other.roster_entry.character_sheet.primary_persona,
                ),
                type=rival,
                awareness=LabelAwareness.PUBLIC,
                tenure=one,
            )
            self.assertEqual(consent_outcome(**asked), then)

    @given(
        asks=st.booleans(),
        mode=st.sampled_from(ConsentMode.values),
        by_rule=st.booleans(),
        switch_on=st.booleans(),
        white=places,
        black=places,
        known=st.booleans(),
    )
    # A whitelisted actor skips the ask, by default and by rule, and passes even "Never".
    @example(True, ConsentMode.ASK, False, True, "group", None, True)
    @example(True, ConsentMode.ASK, True, True, "group", None, True)
    @example(True, ConsentMode.ALLOWLIST, True, True, "group", None, True)
    # One on no list is refused under "Never".
    @example(True, ConsentMode.ALLOWLIST, True, True, None, None, True)
    # A blacklisted actor is refused even under "Always allow" and on the whitelist too.
    @example(True, ConsentMode.EVERYONE, True, True, None, "group", True)
    @example(True, ConsentMode.EVERYONE, True, True, "group", "group", True)
    # The master switch, off, refuses under "Always allow" and whoever is on the whitelist.
    @example(True, ConsentMode.EVERYONE, True, False, None, None, True)
    @example(True, ConsentMode.EVERYONE, True, False, "group", None, True)
    # An actor with no tenure is on no list, so is still asked about.
    @example(True, ConsentMode.ASK, False, True, "group", "group", False)
    # An old "Ask me" on a group that does not ask reads as "Always allow".
    @example(False, ConsentMode.ASK, True, True, None, None, True)
    # The whitelist of the group above admits to the group beneath it.
    @example(False, ConsentMode.ALLOWLIST, True, True, "above", None, True)
    @settings(max_examples=25, deadline=None)
    def test_the_answer_is_the_switch_then_the_lists_then_the_mode(  # noqa: PLR0913
        self, asks, mode, by_rule, switch_on, white, black, known
    ) -> None:
        owner = RosterTenureFactory(end_date=None)
        actor = RosterTenureFactory(end_date=None)
        group, above = self.make_group(asks=asks, default=ConsentMode.EVERYONE if by_rule else mode)
        preference = set_social_consent_preference(owner, switch_on)
        if by_rule:
            self.set_rule(preference, group, mode)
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
            expected = (IN_A_GROUP_THAT_ASKS if asks else IN_AN_ORDINARY_GROUP)[mode]

        asked = {
            "owner_tenure": owner,
            "category": group,
            "actor_tenure": actor if known else None,
        }
        self.assertEqual(consent_outcome(**asked), expected)
        self.assertIs(consent_blocks_targeting(**asked), expected == ConsentOutcome.REFUSE)
