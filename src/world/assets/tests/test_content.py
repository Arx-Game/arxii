"""Seed content tests for the promotion demo (#1872)."""

from __future__ import annotations

from django.test import TestCase, override_settings

from world.assets.content import ensure_asset_promotion_content
from world.npc_services.constants import OfferKind
from world.npc_services.models import NPCServiceOffer


@override_settings(SEED_SAMPLE_CONTENT=True)  # underlying check-content seeds gate on #2698
class EnsureAssetPromotionContentTests(TestCase):
    def test_idempotent(self) -> None:
        ensure_asset_promotion_content()
        role = ensure_asset_promotion_content()
        self.assertEqual(NPCServiceOffer.objects.filter(role=role).count(), 7)

    def test_offers_reuse_existing_check_types_not_new_ones(self) -> None:
        ensure_asset_promotion_content()
        role = NPCServiceOffer.objects.filter(kind=OfferKind.INFORMANT.value).first().role
        offers = NPCServiceOffer.objects.filter(role=role)
        check_type_by_kind = dict(offers.values_list("kind", "check_type__name"))
        # Asserting these three exact (kind, check_type name) pairs — rather than a
        # bare CheckType.objects.count() — is the robust check: the three seed
        # functions (seed_stealth_check_content/seed_governance_check_content/
        # seed_social_check_content) each seed their own broader content, so a
        # total-row-count assertion would be fragile against unrelated CheckType
        # rows those seeders also produce.
        self.assertEqual(
            check_type_by_kind,
            {
                OfferKind.INFORMANT.value: "Stealth",
                OfferKind.CONTACT.value: "Household Command",
                OfferKind.PERSONAL_FAVOR.value: "Seduction",
                OfferKind.GUARD.value: "Intimidation",
                OfferKind.FAN.value: "Gossip",
                OfferKind.MINOR_ALLY.value: "Domain Investment",
                OfferKind.ASSET_TASK_COLLECT.value: "Tax Collection",
            },
        )
        # Collecting ends the talk, and its own roll is the only one.
        collect = offers.get(kind=OfferKind.ASSET_TASK_COLLECT.value)
        self.assertEqual((collect.draw_mode, collect.is_final), ("menu", True))
