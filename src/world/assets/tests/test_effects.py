"""Effect handler tests for the promotion mechanic (#1872)."""

from __future__ import annotations

from decimal import Decimal

from evennia.utils.test_resources import EvenniaTestCase

from world.assets.constants import AssetRoleContext
from world.assets.models import NPCAsset
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.factories import CheckTypeCapabilityModifierFactory
from world.checks.models import CheckCategory, CheckType
from world.checks.test_helpers import force_check_outcome
from world.conditions.factories import CapabilityTypeFactory
from world.npc_services.constants import OfferKind
from world.npc_services.effects import dispatch_offer_effect
from world.npc_services.factories import FunctionaryFactory, NPCServiceOfferFactory
from world.npc_services.functionaries import functionaries_in_room
from world.scenes.services import persona_for_character
from world.traits.factories import CheckOutcomeFactory, ensure_check_rank
from world.traits.models import ResultChart, ResultChartOutcome


class PromoteFunctionaryEffectTests(EvenniaTestCase):
    def setUp(self) -> None:
        from evennia import create_object

        from world.areas.services import get_room_profile

        self.room = create_object("typeclasses.rooms.Room", key="Cultivation Room")
        self.sheet = CharacterSheetFactory()
        self.character = self.sheet.character
        self.character.location = self.room
        self.character.save()
        self.persona = persona_for_character(self.character)
        self.room_profile = get_room_profile(self.room)
        self.functionary = FunctionaryFactory(room=self.room_profile)
        category, _ = CheckCategory.objects.get_or_create(
            name="Test Category", defaults={"display_order": 0}
        )
        self.check_type, _ = CheckType.objects.get_or_create(
            name="Test Cultivation Check", category=category, defaults={"is_active": True}
        )
        self.offer = NPCServiceOfferFactory(
            role=self.functionary.role,
            kind=OfferKind.INFORMANT,
            check_type=self.check_type,
        )

    def test_success_creates_asset_and_spawns_persona(self) -> None:
        success = CheckOutcomeFactory(name="Forced Promotion Success", success_level=3)
        with force_check_outcome(success):
            result = dispatch_offer_effect(self.offer, self.persona)
        self.assertEqual(result.kind, OfferKind.INFORMANT.value)
        asset = NPCAsset.objects.get(promoter_persona=self.persona)
        self.assertEqual(asset.role_context, AssetRoleContext.INFORMANT)
        self.assertEqual(asset.source_functionary, self.functionary)
        # #2827 phase 3 — in-place recruitment: the identity is materialized on
        # the placement (no body placement; the functionary keeps rendering).
        self.functionary.refresh_from_db()
        self.assertEqual(self.functionary.persona, asset.asset_persona)

    def test_success_keeps_the_source_functionary_on_the_job(self) -> None:
        success = CheckOutcomeFactory(name="Forced Promotion Success 2", success_level=3)
        with force_check_outcome(success):
            dispatch_offer_effect(self.offer, self.persona)
        # #2827 phase 3 — in-place recruitment: the placement stays active;
        # pulling them off the job is extract_asset's separate choice.
        self.functionary.flush_from_cache()
        self.functionary.refresh_from_db()
        self.assertTrue(self.functionary.is_active)
        self.assertIn(self.functionary, functionaries_in_room(self.room_profile))

    def test_check_failure_creates_no_asset(self) -> None:
        failure = CheckOutcomeFactory(name="Forced Promotion Failure", success_level=0)
        with force_check_outcome(failure):
            result = dispatch_offer_effect(self.offer, self.persona)
        self.assertFalse(NPCAsset.objects.filter(promoter_persona=self.persona).exists())
        self.assertIn("not", result.message.lower())

    def test_dedup_guard_blocks_second_promotion_of_same_functionary(self) -> None:
        success = CheckOutcomeFactory(name="Forced Promotion Success 3", success_level=3)
        with force_check_outcome(success):
            dispatch_offer_effect(self.offer, self.persona)
        with force_check_outcome(success):
            result = dispatch_offer_effect(self.offer, self.persona)
        self.assertEqual(NPCAsset.objects.filter(promoter_persona=self.persona).count(), 1)
        self.assertIn("already", result.message.lower())

    def test_functionary_no_longer_here_is_handled(self) -> None:
        from world.npc_services.functionaries import remove_functionary

        remove_functionary(role=self.functionary.role, room=self.room_profile)
        success = CheckOutcomeFactory(name="Forced Promotion Success 4", success_level=3)
        with force_check_outcome(success):
            result = dispatch_offer_effect(self.offer, self.persona)
        self.assertFalse(NPCAsset.objects.filter(promoter_persona=self.persona).exists())
        self.assertIn("no longer", result.message.lower())

    def test_no_functionary_ever_placed_here_is_handled(self) -> None:
        from evennia import create_object

        from world.areas.services import get_room_profile

        # A distinct room with no Functionary of this role ever placed —
        # the very first .first() lookup in _promote_functionary returns
        # None, which is a different code path from "was here, then
        # removed" (test_functionary_no_longer_here_is_handled above).
        other_room = create_object("typeclasses.rooms.Room", key="Never Cultivated Room")
        self.character.location = other_room
        self.character.save()
        other_room_profile = get_room_profile(other_room)
        offer = NPCServiceOfferFactory(
            role=self.functionary.role,
            kind=OfferKind.INFORMANT,
            check_type=self.check_type,
        )
        success = CheckOutcomeFactory(name="Forced Promotion Success 5", success_level=3)
        with force_check_outcome(success):
            result = dispatch_offer_effect(offer, self.persona)
        self.assertFalse(NPCAsset.objects.filter(promoter_persona=self.persona).exists())
        self.assertIn("no longer", result.message.lower())
        self.assertFalse(
            functionaries_in_room(other_room_profile).filter(role=self.functionary.role).exists()
        )

    def test_promote_as_guard_sets_guard_role_context(self) -> None:
        success = CheckOutcomeFactory(name="Guard Promotion Success", success_level=3)
        offer = NPCServiceOfferFactory(
            role=self.functionary.role,
            kind=OfferKind.GUARD,
            check_type=self.check_type,
        )
        with force_check_outcome(success):
            dispatch_offer_effect(offer, self.persona)
        asset = NPCAsset.objects.get(promoter_persona=self.persona)
        self.assertEqual(asset.role_context, AssetRoleContext.GUARD)

    def test_promote_as_fan_sets_fan_role_context(self) -> None:
        success = CheckOutcomeFactory(name="Fan Promotion Success", success_level=3)
        offer = NPCServiceOfferFactory(
            role=self.functionary.role,
            kind=OfferKind.FAN,
            check_type=self.check_type,
        )
        with force_check_outcome(success):
            dispatch_offer_effect(offer, self.persona)
        asset = NPCAsset.objects.get(promoter_persona=self.persona)
        self.assertEqual(asset.role_context, AssetRoleContext.FAN)

    def test_promote_as_minor_ally_sets_minor_ally_role_context(self) -> None:
        success = CheckOutcomeFactory(name="Minor Ally Promotion Success", success_level=3)
        offer = NPCServiceOfferFactory(
            role=self.functionary.role,
            kind=OfferKind.MINOR_ALLY,
            check_type=self.check_type,
        )
        with force_check_outcome(success):
            dispatch_offer_effect(offer, self.persona)
        asset = NPCAsset.objects.get(promoter_persona=self.persona)
        self.assertEqual(asset.role_context, AssetRoleContext.MINOR_ALLY)


class PromotionCapabilityModifierEffectTests(EvenniaTestCase):
    """E2E: an authored CheckTypeCapabilityModifier row moves the real promotion roll (#2505).

    ``_promote_functionary`` calls the real ``perform_check`` (no forced-outcome rig —
    that would fake the outcome without the capability arithmetic ever running). To get
    a roll-independent flip, this builds a dedicated two-rank/two-chart pipeline where
    EVERY roll (1-100) on the "below target" chart (rank_difference=-1) resolves to
    failure and EVERY roll on the "at target" chart (rank_difference=0) resolves to
    success — so the outcome is decided entirely by which rank the capability points
    push the roller into, never by the dice.

    The character's capability value (a CharacterModifier of value=5 on a
    baseline-0 capability, contributing a deviation of 5 -- #2704 D3) is held
    constant across both test methods; only whether the check_type has an authored
    CheckTypeCapabilityModifier row linking it to that capability differs. That
    isolates both load-bearing claims: the authored row moves the promotion outcome,
    and the identical capability value moves nothing without it (curated gate, #2505).
    """

    def setUp(self) -> None:
        from evennia import create_object

        from world.areas.services import get_room_profile

        self.room = create_object("typeclasses.rooms.Room", key="Capability Cultivation Room")
        self.sheet = CharacterSheetFactory()
        self.character = self.sheet.character
        self.character.location = self.room
        self.character.save()
        self.persona = persona_for_character(self.character)
        self.room_profile = get_room_profile(self.room)

        # Rank 0 (0+ pts) vs rank 1 (10+ pts; the authored row contributes 20 below: +5 points
        # on a capability with no innate level is half a step, 10 + 0.5 * 20 - 10 = 10 points
        # from level 1, times weight 2.0). Target difficulty is pinned at rank 1's threshold,
        # so: capability_points=0 -> rank 0 -> rank_difference -1 -> guaranteed-failure chart;
        # capability_points=20 -> rank 1 -> rank_difference 0 -> guaranteed-success chart.
        ensure_check_rank(0, 0, "AssetPromoCapabilityNone")
        ensure_check_rank(1, 10, "AssetPromoCapabilityReady")
        # Level 2 (30 pts) gives level 1 a width, so the capability's gap walks a fraction of it.
        ensure_check_rank(2, 30, "AssetPromoCapabilityHigh")
        failure_outcome = CheckOutcomeFactory(name="Capability Promo Failure", success_level=-1)
        success_outcome = CheckOutcomeFactory(name="Capability Promo Success", success_level=1)
        below_chart, _ = ResultChart.objects.get_or_create(
            rank_difference=-1, defaults={"name": "AssetPromoBelowTarget"}
        )
        at_chart, _ = ResultChart.objects.get_or_create(
            rank_difference=0, defaults={"name": "AssetPromoAtTarget"}
        )
        ResultChartOutcome.objects.get_or_create(
            chart=below_chart,
            min_roll=1,
            defaults={"max_roll": 100, "outcome": failure_outcome},
        )
        ResultChartOutcome.objects.get_or_create(
            chart=at_chart,
            min_roll=1,
            defaults={"max_roll": 100, "outcome": success_outcome},
        )
        ResultChart.clear_cache()

        category, _ = CheckCategory.objects.get_or_create(
            name="Test Capability Category", defaults={"display_order": 0}
        )
        self.capability = CapabilityTypeFactory(name="test_promo_charm", innate_level_tenths=0)

        from world.mechanics.factories import CharacterModifierFactory, ModifierTargetFactory

        target = ModifierTargetFactory(target_capability=self.capability)
        CharacterModifierFactory(character=self.sheet, target=target, value=5)

        self.gated_check_type, _ = CheckType.objects.get_or_create(
            name="Capability Gated Cultivation Check",
            category=category,
            defaults={"is_active": True},
        )
        CheckTypeCapabilityModifierFactory(
            check_type=self.gated_check_type,
            capability=self.capability,
            weight=Decimal("2.0"),
        )

        # Same character, same capability value, but NO CheckTypeCapabilityModifier
        # row links self.capability to this check_type -- the curated-gate side
        # of the comparison.
        self.ungated_check_type, _ = CheckType.objects.get_or_create(
            name="Capability Ungated Cultivation Check",
            category=category,
            defaults={"is_active": True},
        )

    def test_authored_row_flips_promotion_to_success(self) -> None:
        functionary = FunctionaryFactory(room=self.room_profile)
        offer = NPCServiceOfferFactory(
            role=functionary.role,
            kind=OfferKind.INFORMANT,
            check_type=self.gated_check_type,
            check_difficulty_level=1,
        )
        result = dispatch_offer_effect(offer, self.persona)
        asset = NPCAsset.objects.get(promoter_persona=self.persona)
        self.assertEqual(asset.source_functionary, functionary)
        self.assertIn("agrees to work", result.message.lower())

    def test_same_capability_value_without_authored_row_still_fails(self) -> None:
        functionary = FunctionaryFactory(room=self.room_profile)
        offer = NPCServiceOfferFactory(
            role=functionary.role,
            kind=OfferKind.INFORMANT,
            check_type=self.ungated_check_type,
            check_difficulty_level=1,
        )
        dispatch_offer_effect(offer, self.persona)
        self.assertFalse(NPCAsset.objects.filter(promoter_persona=self.persona).exists())
