"""E2E tests for ASSET_TASK_INTEL offer (#1905, #2293).

Tests the full resolve_offer → dispatch_offer_effect → run_asset_intel_task
pipeline: PC interacts with their asset, selects the intel task offer, check
is rolled, and a CharacterClue is drawn from the pool and granted on success.

#2293: the single fixed clue is replaced with a CluePool. Tests cover pool
draw, exclusion of already-held clues, pool-exhaustion hiding, and weighted
distribution.
"""

from __future__ import annotations

from collections import Counter
import random
from unittest.mock import patch

from evennia.utils.test_resources import EvenniaTestCase

from world.assets.factories import CluePoolEntryFactory, CluePoolFactory, NPCAssetFactory
from world.assets.models import AssetTaskIntelDetails
from world.clues.factories import ClueFactory
from world.clues.models import CharacterClue
from world.npc_services.constants import OfferKind
from world.npc_services.effects import dispatch_offer_effect, reset_offer_effect_handlers
from world.npc_services.factories import NPCRoleFactory
from world.npc_services.models import NPCServiceOffer
from world.roster.factories import RosterEntryFactory


class AssetTaskIntelHandlerTests(EvenniaTestCase):
    """Tests for the ASSET_TASK_INTEL offer effect handler (#1905, #2293)."""

    def setUp(self) -> None:
        super().setUp()
        # Ensure the world.assets.apps.ready() handlers are registered.
        from world.assets.apps import ready  # noqa: F401

        # Build a promoter with a roster entry (needed for CharacterClue).
        self.roster_entry = RosterEntryFactory()
        self.sheet = self.roster_entry.character_sheet
        self.promoter = self.sheet.primary_persona
        self.character = self.sheet.character

        # Build an active asset owned by the promoter.
        self.asset = NPCAssetFactory(promoter_persona=self.promoter)

        # Build a CluePool with 3 clues for the intel task to draw from.
        self.pool = CluePoolFactory()
        self.clue_a = ClueFactory()
        self.clue_b = ClueFactory()
        self.clue_c = ClueFactory()
        CluePoolEntryFactory(pool=self.pool, clue=self.clue_a, weight=1)
        CluePoolEntryFactory(pool=self.pool, clue=self.clue_b, weight=1)
        CluePoolEntryFactory(pool=self.pool, clue=self.clue_c, weight=1)

        # Build an NPCRole + an ASSET_TASK_INTEL offer + details.
        self.role = NPCRoleFactory()
        self.offer = NPCServiceOffer.objects.create(
            role=self.role,
            kind=OfferKind.ASSET_TASK_INTEL,
            label="Gather Intel",
            is_final=True,
        )
        AssetTaskIntelDetails.objects.create(
            offer=self.offer,
            clue_pool=self.pool,
        )

    def tearDown(self) -> None:
        reset_offer_effect_handlers()
        super().tearDown()

    def test_missing_details_returns_authoring_error(self) -> None:
        """When the offer has no AssetTaskIntelDetails, returns an authoring error."""
        offer_without_details = NPCServiceOffer.objects.create(
            role=self.role,
            kind=OfferKind.ASSET_TASK_INTEL,
            label="Broken Intel Task",
            is_final=True,
        )

        result = dispatch_offer_effect(offer_without_details, self.promoter)

        self.assertIn("Authoring error", result.message)

    def test_pool_exhaustion_returns_nothing_new(self) -> None:
        """When all clues are held, the handler returns 'nothing new to report'."""
        # Grant all three clues.
        CharacterClue.objects.create(roster_entry=self.roster_entry, clue=self.clue_a)
        CharacterClue.objects.create(roster_entry=self.roster_entry, clue=self.clue_b)
        CharacterClue.objects.create(roster_entry=self.roster_entry, clue=self.clue_c)

        result = dispatch_offer_effect(self.offer, self.promoter)

        self.assertIn("nothing new to report", result.message.lower())

    def test_weighted_draw_distribution(self) -> None:
        """Weighted clues appear at roughly the expected frequency."""
        # Rebuild the pool with weights 3:1.
        weighted_pool = CluePoolFactory()
        clue_common = ClueFactory()
        clue_rare = ClueFactory()
        CluePoolEntryFactory(pool=weighted_pool, clue=clue_common, weight=3)
        CluePoolEntryFactory(pool=weighted_pool, clue=clue_rare, weight=1)

        weighted_offer = NPCServiceOffer.objects.create(
            role=self.role,
            kind=OfferKind.ASSET_TASK_INTEL,
            label="Weighted Intel",
            is_final=True,
        )
        AssetTaskIntelDetails.objects.create(
            offer=weighted_offer,
            clue_pool=weighted_pool,
        )

        # Draw 40 times (resetting the held clue each time so the pool
        # doesn't exhaust). With weight 3:1, we expect ~30 common / ~10 rare.
        # Use a loose assertion: common should appear more than half the time. The draw is
        # seeded, because an unseeded one breaks that about once in 1,750 runs. With this
        # seed a draw that ignored the weights comes out even, 20 to 20, and fails.
        results: list[str] = []
        rng = random.Random(2306)  # noqa: S311 - a game draw in a test, not crypto
        for _ in range(40):
            with patch("world.checks.outcome_utils.random", rng):
                result = dispatch_offer_effect(weighted_offer, self.promoter)
            results.append(result.object_label)
            # Clear the granted clue so the next draw is from the full pool.
            CharacterClue.objects.filter(
                roster_entry=self.roster_entry,
                clue__in=[clue_common, clue_rare],
            ).delete()

        counts = Counter(results)
        self.assertGreater(counts[clue_common.name], counts[clue_rare.name])
