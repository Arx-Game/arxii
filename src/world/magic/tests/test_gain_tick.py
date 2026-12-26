"""Tests for Spec C resonance daily + weekly tick services."""

from django.test import TestCase

from world.seeds.modifier_values import seed_pool_and_cap_lanes


class ResidenceTrickleTickTests(TestCase):
    def test_no_residence_noop(self) -> None:
        from world.character_sheets.factories import CharacterSheetFactory
        from world.magic.services.gain import residence_trickle_tick

        CharacterSheetFactory()  # exists but no residence set
        summary = residence_trickle_tick()
        self.assertEqual(summary.residence_grants_issued, 0)

    def test_matching_resonance_accrues_trickle(self) -> None:
        """Sheet with residence + matching aura tags gets a waiting trickle, not a balance."""
        from evennia_extensions.factories import RoomProfileFactory
        from world.character_sheets.factories import CharacterSheetFactory
        from world.locations.constants import LocationRole
        from world.locations.services import grant_tenancy
        from world.magic.factories import (
            CharacterResonanceFactory,
            ResonanceFactory,
        )
        from world.magic.models import CharacterResonance, ResonanceGrant, TrickleAccrual
        from world.magic.services.gain import (
            get_resonance_gain_config,
            residence_trickle_tick,
            tag_room_resonance,
        )

        sheet = CharacterSheetFactory()
        rp = RoomProfileFactory()
        r_matched = ResonanceFactory()
        r_tagged_only = ResonanceFactory()

        CharacterResonanceFactory(character_sheet=sheet, resonance=r_matched)
        tag_room_resonance(rp, r_matched)
        tag_room_resonance(rp, r_tagged_only)
        grant_tenancy(
            kind=LocationRole.TENANT, room_profile=rp, tenant_persona=sheet.primary_persona
        )

        cfg = get_resonance_gain_config()
        summary = residence_trickle_tick()

        self.assertEqual(summary.residence_grants_issued, 1)
        accrual = TrickleAccrual.objects.get(character_sheet=sheet, resonance=r_matched)
        self.assertEqual(accrual.amount, cfg.residence_daily_trickle_per_resonance)
        self.assertEqual(accrual.room_profile, rp)
        self.assertIsNone(accrual.harvested_at)
        cr = CharacterResonance.objects.get(character_sheet=sheet, resonance=r_matched)
        self.assertEqual(cr.balance, 0)
        self.assertFalse(ResonanceGrant.objects.filter(character_sheet=sheet).exists())

    def test_non_matching_skipped(self) -> None:
        """Tagged resonance != claimed resonance → 0 grants."""
        from evennia_extensions.factories import RoomProfileFactory
        from world.character_sheets.factories import CharacterSheetFactory
        from world.locations.constants import LocationRole
        from world.locations.services import grant_tenancy
        from world.magic.factories import (
            CharacterResonanceFactory,
            ResonanceFactory,
        )
        from world.magic.services.gain import (
            residence_trickle_tick,
            tag_room_resonance,
        )

        sheet = CharacterSheetFactory()
        rp = RoomProfileFactory()
        r_tagged = ResonanceFactory()
        r_claimed = ResonanceFactory()

        CharacterResonanceFactory(character_sheet=sheet, resonance=r_claimed)
        tag_room_resonance(rp, r_tagged)
        grant_tenancy(
            kind=LocationRole.TENANT, room_profile=rp, tenant_persona=sheet.primary_persona
        )

        summary = residence_trickle_tick()
        self.assertEqual(summary.residence_grants_issued, 0)

    def test_multiple_matching_resonances(self) -> None:
        """Two matching resonances yield two grants."""
        from evennia_extensions.factories import RoomProfileFactory
        from world.character_sheets.factories import CharacterSheetFactory
        from world.locations.constants import LocationRole
        from world.locations.services import grant_tenancy
        from world.magic.factories import (
            CharacterResonanceFactory,
            ResonanceFactory,
        )
        from world.magic.services.gain import (
            residence_trickle_tick,
            tag_room_resonance,
        )

        sheet = CharacterSheetFactory()
        rp = RoomProfileFactory()
        r1 = ResonanceFactory()
        r2 = ResonanceFactory()

        CharacterResonanceFactory(character_sheet=sheet, resonance=r1)
        CharacterResonanceFactory(character_sheet=sheet, resonance=r2)
        tag_room_resonance(rp, r1)
        tag_room_resonance(rp, r2)
        grant_tenancy(
            kind=LocationRole.TENANT, room_profile=rp, tenant_persona=sheet.primary_persona
        )

        summary = residence_trickle_tick()
        self.assertEqual(summary.residence_grants_issued, 2)


class OutfitTrickleTickNoItemsTests(TestCase):
    def test_outfit_tick_returns_zero_with_no_sheets(self) -> None:
        from world.magic.services.gain import outfit_trickle_tick

        self.assertEqual(outfit_trickle_tick(), 0)

    def test_outfit_tick_returns_zero_when_no_items_equipped(self) -> None:
        from world.character_sheets.factories import CharacterSheetFactory
        from world.magic.services.gain import outfit_trickle_tick

        CharacterSheetFactory()
        self.assertEqual(outfit_trickle_tick(), 0)

    def test_outfit_tick_cost_does_not_grow_with_thread_less_sheets(self) -> None:
        """The tick must scale with facet-thread owners, not with the playerbase.

        It used to iterate every CharacterSheet and pay per-sheet queries to
        discover that most characters own no FACET thread and can never earn a
        trickle. Adding characters who cannot possibly earn one must not make
        the tick more expensive — that is the whole point of the narrowing.
        """
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        from world.character_sheets.factories import CharacterSheetFactory
        from world.magic.services.gain import outfit_trickle_tick

        with CaptureQueriesContext(connection) as baseline:
            self.assertEqual(outfit_trickle_tick(), 0)

        for _ in range(25):
            CharacterSheetFactory()

        with CaptureQueriesContext(connection) as with_sheets:
            self.assertEqual(outfit_trickle_tick(), 0)

        self.assertEqual(len(with_sheets), len(baseline))


class ResonanceDailyTickTests(TestCase):
    def test_runs_with_no_sheets(self) -> None:
        from world.magic.services.gain import resonance_daily_tick

        summary = resonance_daily_tick()
        self.assertEqual(summary.residence_grants_issued, 0)
        self.assertEqual(summary.outfit_grants_issued, 0)
        self.assertEqual(summary.sheets_processed, 0)

    def test_delegates_to_residence_trickle(self) -> None:
        """Daily tick should aggregate residence trickle results."""
        from evennia_extensions.factories import RoomProfileFactory
        from world.character_sheets.factories import CharacterSheetFactory
        from world.locations.constants import LocationRole
        from world.locations.services import grant_tenancy
        from world.magic.factories import (
            CharacterResonanceFactory,
            ResonanceFactory,
        )
        from world.magic.services.gain import (
            resonance_daily_tick,
            tag_room_resonance,
        )

        sheet = CharacterSheetFactory()
        rp = RoomProfileFactory()
        resonance = ResonanceFactory()
        CharacterResonanceFactory(character_sheet=sheet, resonance=resonance)
        tag_room_resonance(rp, resonance)
        grant_tenancy(
            kind=LocationRole.TENANT, room_profile=rp, tenant_persona=sheet.primary_persona
        )

        summary = resonance_daily_tick()
        self.assertEqual(summary.residence_grants_issued, 1)
        self.assertEqual(summary.outfit_grants_issued, 0)
        self.assertEqual(summary.sheets_processed, 1)


class ResonanceWeeklySettlementTickTests(TestCase):
    def test_noop_when_no_unsettled(self) -> None:
        from world.magic.services.gain import resonance_weekly_settlement_tick

        summary = resonance_weekly_settlement_tick()
        self.assertEqual(summary.endorsers_settled, 0)
        self.assertEqual(summary.total_endorsements_settled, 0)
        self.assertEqual(summary.total_granted, 0)

    def test_settles_all_endorsers_with_unsettled(self) -> None:
        """Create 3 endorsers × 2 unsettled each → after tick, all 6 settled."""
        from world.character_sheets.factories import CharacterSheetFactory
        from world.magic.factories import (
            CharacterResonanceFactory,
            PoseEndorsementFactory,
            ResonanceFactory,
        )
        from world.magic.models import PoseEndorsement
        from world.magic.services.gain import resonance_weekly_settlement_tick
        from world.scenes.factories import InteractionFactory

        def _make_pair(endorser):
            resonance = ResonanceFactory()
            endorsee = CharacterSheetFactory()
            CharacterResonanceFactory(character_sheet=endorsee, resonance=resonance)
            PoseEndorsementFactory(
                endorser_sheet=endorser,
                endorsee_sheet=endorsee,
                interaction=InteractionFactory(),
                resonance=resonance,
            )

        endorsers = [CharacterSheetFactory() for _ in range(3)]
        for endorser in endorsers:
            _make_pair(endorser)
            _make_pair(endorser)

        self.assertEqual(PoseEndorsement.objects.filter(settled_at__isnull=True).count(), 6)

        summary = resonance_weekly_settlement_tick()
        self.assertEqual(summary.endorsers_settled, 3)
        self.assertEqual(summary.total_endorsements_settled, 6)
        self.assertEqual(PoseEndorsement.objects.filter(settled_at__isnull=True).count(), 0)


class OutfitDailyTrickleTests(TestCase):
    """Tests for outfit_daily_trickle_for_character (Spec D §5.1)."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_pool_and_cap_lanes()

    def _build_sheet_with_equipped_facet_item(
        self,
        *,
        item_quality_multiplier: str = "2.00",
        attachment_quality_multiplier: str = "3.00",
        thread_level: int = 20,
    ):
        """Build a CharacterSheet with an equipped item bearing a facet and a matching Thread.

        Returns: (sheet, resonance, facet, item_facet, thread)
        """
        from decimal import Decimal

        from world.character_sheets.factories import CharacterSheetFactory
        from world.items.factories import (
            EquippedItemFactory,
            ItemFacetFactory,
            ItemInstanceFactory,
            QualityTierFactory,
        )
        from world.magic.constants import TargetKind
        from world.magic.factories import FacetFactory, ResonanceFactory
        from world.magic.models import Thread

        sheet = CharacterSheetFactory()
        resonance = ResonanceFactory()
        facet = FacetFactory()

        item_quality = QualityTierFactory(stat_multiplier=Decimal(item_quality_multiplier))
        attach_quality = QualityTierFactory(stat_multiplier=Decimal(attachment_quality_multiplier))
        instance = ItemInstanceFactory(quality_tier=item_quality)
        item_facet = ItemFacetFactory(
            item_instance=instance,
            facet=facet,
            attachment_quality_tier=attach_quality,
        )
        EquippedItemFactory(character=sheet, item_instance=instance)
        # Invalidate handler cache so it sees the newly equipped item.
        sheet.character.equipped_items.invalidate()

        thread = Thread.objects.create(
            owner=sheet,
            resonance=resonance,
            target_kind=TargetKind.FACET,
            target_facet=facet,
            level=thread_level,
            developed_points=0,
        )
        return sheet, resonance, facet, item_facet, thread

    def test_accrues_trickle_when_thread_matches(self) -> None:
        """Equipped item bearing a facet + Thread on that facet → a waiting trickle row.

        Config default base=1, item_quality=2.0, attach_quality=3.0, thread_level=20 (rung 2)
        → amount = 1 × 2 × 3 × 2 = 12.
        """
        from world.magic.constants import TrickleSource
        from world.magic.models import CharacterResonance, ResonanceGrant, TrickleAccrual
        from world.magic.services.gain import outfit_daily_trickle_for_character

        sheet, resonance, _facet, item_facet, _thread = self._build_sheet_with_equipped_facet_item()

        grants_issued = outfit_daily_trickle_for_character(sheet)

        self.assertEqual(grants_issued, 1)
        accrual = TrickleAccrual.objects.get(
            character_sheet=sheet, source=TrickleSource.OUTFIT_TRICKLE
        )
        self.assertEqual(accrual.outfit_item_facet, item_facet)
        self.assertEqual(accrual.amount, 12)  # 1 × 2.0 × 3.0 × 2 = 12
        self.assertFalse(ResonanceGrant.objects.filter(character_sheet=sheet).exists())
        self.assertFalse(
            CharacterResonance.objects.filter(character_sheet=sheet, resonance=resonance).exists()
        )

    def test_seeded_rung_factor_matches_the_old_rung_multiplier(self) -> None:
        """Pinned from the old rule (max(1, rung)): rungs 0, 1, 11 and 26 give 1, 1, 11, 26."""
        from world.magic.constants import TrickleSource
        from world.magic.models import TrickleAccrual
        from world.magic.services.gain import outfit_daily_trickle_for_character

        for thread_level, expected in ((5, 1), (10, 1), (115, 11), (265, 26)):
            sheet, *_rest = self._build_sheet_with_equipped_facet_item(
                item_quality_multiplier="1.00",
                attachment_quality_multiplier="1.00",
                thread_level=thread_level,
            )
            outfit_daily_trickle_for_character(sheet)
            accrual = TrickleAccrual.objects.get(
                character_sheet=sheet, source=TrickleSource.OUTFIT_TRICKLE
            )
            self.assertEqual(accrual.amount, expected, f"thread level {thread_level}")

    def test_a_retuned_lane_row_changes_the_trickle(self) -> None:
        """Staff retune a rung's factor in the OUTFIT_TRICKLE lane's row."""
        from world.checks.constants import ModifierLane
        from world.checks.modifier_models import ModifierLevelBaseline
        from world.magic.constants import TrickleSource
        from world.magic.models import TrickleAccrual
        from world.magic.services.gain import outfit_daily_trickle_for_character

        row = ModifierLevelBaseline.objects.get(lane=ModifierLane.OUTFIT_TRICKLE, level=2)
        row.baseline = 5
        row.save()
        sheet, *_rest = self._build_sheet_with_equipped_facet_item(
            item_quality_multiplier="1.00", attachment_quality_multiplier="1.00", thread_level=20
        )
        outfit_daily_trickle_for_character(sheet)
        accrual = TrickleAccrual.objects.get(
            character_sheet=sheet, source=TrickleSource.OUTFIT_TRICKLE
        )
        self.assertEqual(accrual.amount, 5)

    def test_no_thread_means_no_grant(self) -> None:
        """Equipped item with facet but no Thread on that facet → no grants."""
        from world.character_sheets.factories import CharacterSheetFactory
        from world.items.factories import (
            EquippedItemFactory,
            ItemFacetFactory,
            ItemInstanceFactory,
        )
        from world.magic.factories import FacetFactory
        from world.magic.models import TrickleAccrual
        from world.magic.services.gain import outfit_daily_trickle_for_character

        sheet = CharacterSheetFactory()
        facet = FacetFactory()
        instance = ItemInstanceFactory()
        ItemFacetFactory(item_instance=instance, facet=facet)
        EquippedItemFactory(character=sheet, item_instance=instance)
        sheet.character.equipped_items.invalidate()

        grants_issued = outfit_daily_trickle_for_character(sheet)

        self.assertEqual(grants_issued, 0)
        self.assertFalse(TrickleAccrual.objects.exists())

    def test_no_items_worn_means_no_grant(self) -> None:
        """Sheet has Thread on facet but no items equipped → no grants."""
        from world.character_sheets.factories import CharacterSheetFactory
        from world.magic.constants import TargetKind
        from world.magic.factories import FacetFactory, ResonanceFactory
        from world.magic.models import Thread, TrickleAccrual
        from world.magic.services.gain import outfit_daily_trickle_for_character

        sheet = CharacterSheetFactory()
        resonance = ResonanceFactory()
        facet = FacetFactory()
        Thread.objects.create(
            owner=sheet,
            resonance=resonance,
            target_kind=TargetKind.FACET,
            target_facet=facet,
            level=1,
            developed_points=0,
        )

        grants_issued = outfit_daily_trickle_for_character(sheet)

        self.assertEqual(grants_issued, 0)
        self.assertFalse(TrickleAccrual.objects.exists())

    def test_resonance_daily_tick_counts_outfit_grants(self) -> None:
        """resonance_daily_tick() surfaces outfit grants in summary.outfit_grants_issued."""
        from world.magic.services.gain import resonance_daily_tick

        self._build_sheet_with_equipped_facet_item()

        summary = resonance_daily_tick()

        self.assertEqual(summary.outfit_grants_issued, 1)
