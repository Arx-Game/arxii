"""Being captured alive by a fight's victors (#1479).

Only an enemy can take a captive: the pools for a player's blow and for the world itself hold
no such row. A character taken alive is held, and what may happen to them off screen stays off
until it is allowed (#931).
"""

from django.test import TestCase

from evennia_extensions.factories import CharacterFactory
from world.captivity.constants import CaptivityStatus
from world.captivity.models import Captivity
from world.character_sheets.factories import CharacterSheetFactory
from world.character_sheets.types import LifecycleState
from world.checks.constants import EffectType
from world.checks.types import ResolutionContext
from world.mechanics.effect_handlers import apply_effect
from world.vitals.factories import create_abandonment_pools


class CapturedAlivePoolEntryTests(TestCase):
    """Only a fight's victors take captives."""

    def setUp(self) -> None:
        self.pools = create_abandonment_pools()

    def test_captured_alive_weight_override_is_2(self) -> None:
        """The captured_alive entry in abandonment_enemy uses weight_override=2."""
        enemy_pool = self.pools["abandonment_enemy"]
        entry = enemy_pool.entries.select_related("consequence").get(
            consequence__label="captured_alive"
        )
        self.assertEqual(entry.weight_override, 2)

    def test_captured_alive_is_not_character_loss(self) -> None:
        """captured_alive is a survival outcome — character_loss must be False."""
        enemy_pool = self.pools["abandonment_enemy"]
        entry = enemy_pool.entries.select_related("consequence").get(
            consequence__label="captured_alive"
        )
        self.assertFalse(entry.consequence.character_loss)

    def test_pvp_pool_does_not_contain_captured_alive(self) -> None:
        """abandonment_pvp has no captured_alive entry — no NPC captor."""
        pvp_pool = self.pools["abandonment_pvp"]
        labels = list(
            pvp_pool.entries.select_related("consequence").values_list(
                "consequence__label", flat=True
            )
        )
        self.assertNotIn("captured_alive", labels)

    def test_environmental_pool_does_not_contain_captured_alive(self) -> None:
        """abandonment_environmental has no captured_alive entry — no NPC captor."""
        env_pool = self.pools["abandonment_environmental"]
        labels = list(
            env_pool.entries.select_related("consequence").values_list(
                "consequence__label", flat=True
            )
        )
        self.assertNotIn("captured_alive", labels)


class CaptureEffectIntegrationTests(TestCase):
    """Applying the captured_alive CAPTURE effect creates a HELD Captivity row."""

    def setUp(self) -> None:
        self.pools = create_abandonment_pools()
        # ObjectDB-backed objects in setUp to avoid the DbHolder trap.
        character = CharacterFactory(db_key="peril_capture_victim")
        self.sheet = CharacterSheetFactory(character=character)
        self.character = character

    def _get_capture_effect(self):
        enemy_pool = self.pools["abandonment_enemy"]
        consequence = (
            enemy_pool.entries.select_related("consequence")
            .get(consequence__label="captured_alive")
            .consequence
        )
        return consequence.effects.get(effect_type=EffectType.CAPTURE)

    def test_applying_capture_effect_creates_held_captivity(self) -> None:
        """apply_effect(CAPTURE, context) creates a HELD Captivity for the victim's sheet."""
        effect = self._get_capture_effect()
        context = ResolutionContext(character=self.character)

        result = apply_effect(effect, context)

        self.assertTrue(result.applied, msg=f"Effect was skipped: {result.skip_reason}")
        captivity = Captivity.objects.get(captive=self.sheet)
        self.assertEqual(captivity.status, CaptivityStatus.HELD)

    def test_captivity_offscreen_loss_flag_matches_effect(self) -> None:
        """The Captivity row inherits offscreen_loss_allowed=False from the effect."""
        effect = self._get_capture_effect()
        context = ResolutionContext(character=self.character)

        apply_effect(effect, context)

        captivity = Captivity.objects.get(captive=self.sheet)
        self.assertFalse(captivity.offscreen_loss_allowed)

    def test_captivity_flips_sheet_lifecycle_to_captured(self) -> None:
        """The sheet's lifecycle_state becomes CAPTURED after capture."""
        effect = self._get_capture_effect()
        context = ResolutionContext(character=self.character)

        apply_effect(effect, context)

        self.sheet.refresh_from_db()
        self.assertEqual(self.sheet.lifecycle_state, LifecycleState.CAPTURED)
