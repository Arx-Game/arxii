"""What the consent journey cannot stage of category-aware consent enforcement (#1141).

Every mode a player can set (everyone, whitelist, all-but-blacklist, friends, rivals,
the category's default) and the master switch are typed and then tried, through
``consent ...`` and ``carry_body``, in ``integration_tests/test_membership_and_consent_journeys.py``
(``KeepingHandsOffHerBody``). What stays here: the branches for an actor with no tenure
(a general-visibility probe, which no player types), and the query budget of the decision the
persona menu asks for every social template at once, which no reply reads back.
"""

from __future__ import annotations

import django.test

from actions.constants import ActionCategory
from actions.factories import ActionTemplateFactory
from actions.player_interface import _tenure_blocks_actor
from world.character_sheets.factories import CharacterSheetFactory
from world.consent.constants import ConsentMode
from world.consent.factories import (
    SocialConsentCategoryFactory,
    SocialConsentCategoryRuleFactory,
    SocialConsentPreferenceFactory,
)
from world.roster.factories import RosterTenureFactory, grant_test_tenure
from world.scenes.action_services import social_actions_closed_to_sender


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


class ClosedSocialActionsQueryBudgetTest(django.test.TestCase):
    """Pin the query budget of the social-action decision the persona menu asks (#1248, #5412).

    The menu asks about every social template at once, so the settings must be read once per
    consent group and not once per template. The scaling assertion is the real guard: more
    templates in the same group must not add queries.
    """

    def _templates(self, count: int, category: object) -> list:
        return [
            ActionTemplateFactory(
                name=f"Budget Action {category.pk}-{count}-{index}",
                category=ActionCategory.SOCIAL,
                consent_category=category,
            )
            for index in range(count)
        ]

    def _query_count(self, sender, target, templates) -> int:
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        with CaptureQueriesContext(connection) as ctx:
            social_actions_closed_to_sender(
                initiator_persona=sender,
                target_persona=target,
                action_templates=templates,
            )
        return len(ctx.captured_queries)

    def test_query_count_is_constant_in_the_number_of_templates_in_a_group(self) -> None:
        """More templates in one consent group must not add queries (no per-template read)."""
        category = SocialConsentCategoryFactory()
        sender_sheet = CharacterSheetFactory()
        target_sheet = CharacterSheetFactory()
        grant_test_tenure(sender_sheet)
        target_tenure = grant_test_tenure(target_sheet)
        SocialConsentCategoryRuleFactory(
            preference=SocialConsentPreferenceFactory(tenure=target_tenure),
            category=category,
            mode=ConsentMode.ALLOWLIST,
        )
        sender, target = sender_sheet.primary_persona, target_sheet.primary_persona

        # Warm process-global caches so neither measured run pays a one-off cost.
        self._query_count(sender, target, self._templates(1, category))

        small_templates = self._templates(2, category)
        large_templates = self._templates(8, category)
        small = self._query_count(sender, target, small_templates)
        large = self._query_count(sender, target, large_templates)

        self.assertEqual(
            small,
            large,
            f"Decision query count must not scale with templates "
            f"(2 templates: {small}, 8 templates: {large}) -- a per-template read regressed.",
        )
