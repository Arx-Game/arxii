"""Consent seed: the antagonism category tree and each group's own default (#1680/#2170/#5412).

The seed builds an **All Antagonism** root (FRIENDS_WHITELIST) and parents the antagonism
groups under it. A player's rule on a group, or on any group above it, applies first; with no
rule on the chain a group's own default applies (#5412), so the social groups open to everyone
except the player's blacklist while theft, estates, secrets and tasking stay friends-only.
Romantic and General stay independent default-allow roots.
"""

from django.test import TestCase, tag

from world.consent.constants import ConsentMode
from world.consent.models import SocialConsentCategory
from world.consent.services import effective_consent_mode
from world.seeds.consent import _TEMPLATE_CATEGORY_MAP, seed_social_consent_categories

# The default each group is seeded with, which is what a player who set nothing gets.
SEEDED_DEFAULTS = {
    "antagonism": ConsentMode.FRIENDS_WHITELIST,
    "romantic": ConsentMode.EVERYONE,
    "general": ConsentMode.EVERYONE,
    "hostile": ConsentMode.ALL_BUT_BLACKLIST,
    "taunt": ConsentMode.ALL_BUT_BLACKLIST,
    "manipulative": ConsentMode.ALL_BUT_BLACKLIST,
    "blackmail": ConsentMode.ALL_BUT_BLACKLIST,
    "drain": ConsentMode.ALL_BUT_BLACKLIST,
    "boon": ConsentMode.ALL_BUT_BLACKLIST,
    "theft": ConsentMode.FRIENDS_WHITELIST,
    "receiving-stolen-goods": ConsentMode.FRIENDS_WHITELIST,
    "espionage": ConsentMode.FRIENDS_WHITELIST,
    "embezzlement": ConsentMode.FRIENDS_WHITELIST,
    "secret-investigation": ConsentMode.FRIENDS_WHITELIST,
}


class BlackmailConsentCategoryTests(TestCase):
    def test_seeds_blackmail_category_with_its_own_open_default(self) -> None:
        seed_social_consent_categories()
        cat = SocialConsentCategory.objects.get(key="blackmail")
        self.assertEqual(cat.name, "Blackmail")
        self.assertEqual(cat.default_mode, ConsentMode.ALL_BUT_BLACKLIST)

    @tag("regression")
    def test_every_group_is_seeded_with_the_default_a_player_who_set_nothing_gets(self) -> None:
        """Regression for #5412. Eight rows changed; the others keep the value they had."""
        seed_social_consent_categories()
        for key, mode in SEEDED_DEFAULTS.items():
            with self.subTest(key=key):
                cat = SocialConsentCategory.objects.get(key=key)
                self.assertEqual(cat.default_mode, mode)
                self.assertEqual(effective_consent_mode(None, cat), mode)

    def test_antagonism_root_and_tree_wired(self) -> None:
        seed_social_consent_categories()
        root = SocialConsentCategory.objects.get(key="antagonism")
        self.assertEqual(root.default_mode, ConsentMode.FRIENDS_WHITELIST)
        self.assertIsNone(root.parent_id)
        # Every detriment-capable category hangs under All Antagonism (#2170), so a player's
        # one setting on the root closes every group beneath it.
        for key in ("hostile", "taunt", "blackmail", "manipulative", "theft", "boon", "drain"):
            leaf = SocialConsentCategory.objects.get(key=key)
            self.assertEqual(leaf.parent_id, root.pk, msg=f"{key} should hang under All Antagonism")

    def test_romantic_and_general_stay_independent_roots(self) -> None:
        seed_social_consent_categories()
        for key in ("romantic", "general"):
            cat = SocialConsentCategory.objects.get(key=key)
            self.assertIsNone(cat.parent_id, msg=f"{key} stays an independent EVERYONE root")
            self.assertEqual(effective_consent_mode(None, cat), ConsentMode.EVERYONE)

    def test_a_rerun_does_not_touch_a_row_staff_edited(self) -> None:
        seed_social_consent_categories()
        hostile = SocialConsentCategory.objects.get(key="hostile")
        hostile.default_mode = ConsentMode.ALLOWLIST
        hostile.save(update_fields=["default_mode"])
        seed_social_consent_categories()
        self.assertEqual(
            SocialConsentCategory.objects.get(key="hostile").default_mode, ConsentMode.ALLOWLIST
        )

    def test_idempotent(self) -> None:
        seed_social_consent_categories()
        seed_social_consent_categories()
        self.assertEqual(SocialConsentCategory.objects.filter(key="blackmail").count(), 1)
        # Re-running does not duplicate or unset the parent link.
        self.assertEqual(SocialConsentCategory.objects.get(key="hostile").parent.key, "antagonism")

    def test_blackmail_template_mapped_to_blackmail_category(self) -> None:
        self.assertEqual(_TEMPLATE_CATEGORY_MAP["blackmail"], "blackmail")

    def test_boon_ask_flavors_mapped_to_the_shared_boon_category(self) -> None:
        # #2540 slice 3: one group covers every ask flavor of the same structured ask.
        # The map is keyed by the coded action's registry key (#5381).
        for key in ("boon", "boon_con", "boon_charm", "boon_menace"):
            self.assertEqual(_TEMPLATE_CATEGORY_MAP[key], "boon", key)

    def test_a_renamed_template_is_still_tagged(self) -> None:
        """The tag follows the template's key, so a row staff renamed keeps its category."""
        from actions.factories import ActionTemplateFactory

        calm = ActionTemplateFactory(name="Soothe", key="restore_sense", category="social")
        seed_social_consent_categories()
        calm.refresh_from_db()
        self.assertEqual(calm.consent_category.key, "general")


class MakeoverConsentCategoryTests(TestCase):
    """Makeovers & Styling is an independent root that asks before acting (#4187)."""

    def test_seeds_makeover_as_an_asking_root(self) -> None:
        seed_social_consent_categories()
        cat = SocialConsentCategory.objects.get(key="makeover")
        self.assertEqual(cat.name, "Makeovers & Styling")
        self.assertEqual(cat.default_mode, ConsentMode.ASK)
        self.assertTrue(cat.asks_before_acting)
        self.assertIsNone(cat.parent)

    def test_rerun_adopts_a_hand_made_row(self) -> None:
        # A staff member who created the row in admin before the seed ran gets the flag
        # on the next press; name and description are theirs and stay.
        SocialConsentCategory.objects.create(
            key="makeover", name="Styling", default_mode=ConsentMode.ASK
        )
        seed_social_consent_categories()
        cat = SocialConsentCategory.objects.get(key="makeover")
        self.assertEqual(cat.name, "Styling")
        self.assertTrue(cat.asks_before_acting)

    def test_required_content_sentinel_names_the_row(self) -> None:
        from web.admin.tuning.required_content import collect_required_content

        def row_for(key):
            snapshot = collect_required_content()
            for rows, present in (
                (snapshot.missing_required, False),
                (snapshot.present_required, True),
            ):
                for row in rows:
                    if row.dependency.key == key:
                        return present
            return None

        self.assertIs(row_for("makeover-social-consent-category"), False)
        seed_social_consent_categories()
        self.assertIs(row_for("makeover-social-consent-category"), True)
