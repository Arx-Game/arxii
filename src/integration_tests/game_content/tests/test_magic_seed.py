"""Tests for seed_magic_config() — Task 1.1, seed_canonical_rituals() — Task 1.2,
seed_thread_pull_catalog() — Task 1.3, and seed_starter_magic_story() — Task 13g.

Verifies:
1. All 5 singletons + IntensityTier rows + MishapPoolTier are created with
   expected values on the first call (Task 1.1).
2. A second call produces zero new DB writes (idempotent) (Task 1.1).
3. Staff edits to existing rows survive a re-run (get_or_create, not update_or_create) (Task 1.1).
4. Canonical rituals are created with correct names (Task 1.2).
5. Ritual seeding is idempotent and preserves edits (Task 1.2).
6. ThreadPullCost + ThreadPullEffect catalog rows are created correctly (Task 1.3).
7. Thread pull catalog seeding is idempotent (Task 1.3).
8. Staff edits to ThreadPullEffect survive a re-run (Task 1.3).
9. seed_starter_magic_story() composes all 8 phases in dependency order (Task 13g).
10. Re-running the orchestrator produces no changes (idempotent at slice level) (Task 13g).
11. Staff edits to seeded rows survive re-runs (Task 13g).

Note: the starter Gift/Technique/PathGiftGrant/Tradition catalog coverage that
used to live here (#2426 Task 7, ``seed_starter_gift_catalog()``) is retired
(#2474) — that catalog is now real lore-repo content, loaded via
``load_world_content()``, not something ``seed_magic_dev()`` authors.
"""

from django.test import TestCase, override_settings, tag

from world.checks.constants import ModifierSize
from world.combat.constants import COMBO_MIN_SLOTS
from world.combat.models import ComboDefinition
from world.seeds.game_content.combos import seed_combo_palette
from world.seeds.game_content.magic import (
    MagicConfigResult,
    RitualSeedResult,
    ThreadPullCatalogResult,
    _seed_affinity_interactions,
    _seed_resonance_environment_config,
    seed_canonical_affinities,
    seed_canonical_rituals,
    seed_magic_config,
    seed_magic_dev,
    seed_starter_magic_story,
    seed_thread_pull_catalog,
)


def _author_stand_in_resonances() -> list:
    """Author 4 Resonances the way the content repo would (#2967).

    No seeder mints a Resonance any more, so a suite that exercises seed steps
    keyed to one has to supply them itself — exactly as a real deploy does, by
    loading lore-repo content before the cluster loop runs.

    The names are given, not left to the factory: the seeds take "the first
    authored Resonance" by name (``authored_resonances`` orders by ``name``),
    and the factory's ``Resonance{n}`` names sort ``Resonance10`` before
    ``Resonance8`` once ten have been made in the process, which depends on
    what else the CI worker ran first (PR #4360). These sort as authored.
    """
    from world.magic.factories import AffinityFactory, ResonanceFactory

    affinities = {name: AffinityFactory(name=name) for name in ("Celestial", "Primal", "Abyssal")}
    authored = (
        ("Aurora Stand-In", "Celestial"),
        ("Beacon Stand-In", "Celestial"),
        ("Ember Stand-In", "Primal"),
        ("Gloam Stand-In", "Abyssal"),
    )
    return [ResonanceFactory(name=name, affinity=affinities[aff]) for name, aff in authored]


@override_settings(SEED_SAMPLE_CONTENT=True)
class TestSeedMagicConfigCreation(TestCase):
    """First-call assertions: correct rows exist with expected values."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.result: MagicConfigResult = seed_magic_config()

    def test_anima_config_created(self) -> None:
        from world.magic.models import AnimaConfig

        self.assertEqual(AnimaConfig.objects.count(), 1)
        cfg = AnimaConfig.objects.get(pk=1)
        self.assertEqual(cfg.daily_regen_percent, 1)
        self.assertEqual(cfg.daily_regen_blocking_property_key, "blocks_anima_regen")
        self.assertEqual(self.result.anima_config.pk, 1)

    def test_soulfray_config_created(self) -> None:
        from world.magic.models import SoulfrayConfig

        self.assertEqual(SoulfrayConfig.objects.count(), 1)
        cfg = SoulfrayConfig.objects.get(pk=1)
        self.assertIsNotNone(cfg.resilience_check_type)
        self.assertEqual(cfg.resilience_check_type.name, "Magical Endurance")
        self.assertEqual(self.result.soulfray_config.pk, 1)

    def test_resonance_gain_config_created(self) -> None:
        from world.magic.models.gain_config import ResonanceGainConfig

        self.assertEqual(ResonanceGainConfig.objects.count(), 1)
        self.assertEqual(self.result.resonance_gain_config.pk, 1)

    def test_corruption_config_created(self) -> None:
        from world.magic.models.corruption_config import CorruptionConfig

        self.assertEqual(CorruptionConfig.objects.count(), 1)
        self.assertEqual(self.result.corruption_config.pk, 1)

    def test_audere_threshold_created(self) -> None:
        from world.magic.audere import AudereThreshold

        self.assertEqual(AudereThreshold.objects.count(), 1)
        threshold = AudereThreshold.objects.get(pk=1)
        self.assertEqual(threshold.intensity_bonus, 20)
        self.assertEqual(threshold.anima_pool_bonus, 30)
        self.assertEqual(threshold.warp_multiplier, 2)
        # minimum_intensity_tier should be "Major"
        self.assertEqual(threshold.minimum_intensity_tier.name, "Major")
        # minimum_warp_stage should be "Ripping" (stage_order=3)
        self.assertEqual(threshold.minimum_warp_stage.name, "Ripping")
        self.assertEqual(self.result.audere_threshold.pk, 1)

    def test_intensity_tiers_created(self) -> None:
        from world.magic.models import IntensityTier

        self.assertEqual(IntensityTier.objects.count(), 3)
        minor = IntensityTier.objects.get(name="Minor")
        moderate = IntensityTier.objects.get(name="Moderate")
        major = IntensityTier.objects.get(name="Major")
        self.assertEqual(minor.threshold, 5)
        self.assertEqual(moderate.threshold, 10)
        self.assertEqual(major.threshold, 15)
        self.assertIn("Minor", self.result.intensity_tiers)
        self.assertIn("Moderate", self.result.intensity_tiers)
        self.assertIn("Major", self.result.intensity_tiers)

    def test_mishap_pool_tier_created(self) -> None:
        from world.magic.models import MishapPoolTier

        self.assertEqual(MishapPoolTier.objects.count(), 1)
        tier = MishapPoolTier.objects.get(min_deficit=1, max_deficit__isnull=True)
        self.assertIsNotNone(tier.consequence_pool)
        self.assertEqual(tier.consequence_pool.name, "Magic Mishap Pool (default)")
        self.assertEqual(self.result.mishap_pool_tier.pk, tier.pk)


@override_settings(SEED_SAMPLE_CONTENT=True)
class TestSeedMagicConfigIdempotency(TestCase):
    """Second-call assertions: row counts unchanged, same PKs returned."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.first: MagicConfigResult = seed_magic_config()
        cls.second: MagicConfigResult = seed_magic_config()

    def _counts(self) -> dict[str, int]:
        from world.checks.models import CheckCategory, CheckType
        from world.conditions.models import ConditionStage, ConditionTemplate
        from world.magic.audere import AudereThreshold
        from world.magic.models import AnimaConfig, IntensityTier, MishapPoolTier, SoulfrayConfig
        from world.magic.models.corruption_config import CorruptionConfig
        from world.magic.models.gain_config import ResonanceGainConfig

        return {
            "anima_config": AnimaConfig.objects.count(),
            "soulfray_config": SoulfrayConfig.objects.count(),
            "resonance_gain_config": ResonanceGainConfig.objects.count(),
            "corruption_config": CorruptionConfig.objects.count(),
            "audere_threshold": AudereThreshold.objects.count(),
            "intensity_tiers": IntensityTier.objects.count(),
            "mishap_pool_tiers": MishapPoolTier.objects.count(),
            "check_types": CheckType.objects.count(),
            "check_categories": CheckCategory.objects.count(),
            "condition_templates": ConditionTemplate.objects.count(),
            "condition_stages": ConditionStage.objects.count(),
        }

    def test_row_counts_unchanged(self) -> None:
        counts = self._counts()
        self.assertEqual(counts["anima_config"], 1)
        self.assertEqual(counts["soulfray_config"], 1)
        self.assertEqual(counts["resonance_gain_config"], 1)
        self.assertEqual(counts["corruption_config"], 1)
        self.assertEqual(counts["audere_threshold"], 1)
        self.assertEqual(counts["intensity_tiers"], 3)
        self.assertEqual(counts["mishap_pool_tiers"], 1)
        # Guard against orphan CheckType/CheckCategory rows leaking on re-run.
        # seed_magic_config() now delegates to ensure_magic_check_types() which
        # seeds the six Magic CheckTypes (#709, #2747); count updated from 1 → 6.
        self.assertEqual(
            counts["check_types"],
            6,
            "seed_magic_config() must not create extra CheckType rows on second call",
        )
        self.assertEqual(
            counts["check_categories"],
            1,
            "seed_magic_config() must not create extra CheckCategory rows on second call",
        )
        # Guard against ConditionTemplate/ConditionStage leaking on re-run
        self.assertEqual(
            counts["condition_templates"],
            1,
            "seed_magic_config() must not create extra ConditionTemplate rows on second call",
        )
        self.assertEqual(
            counts["condition_stages"],
            5,
            "seed_magic_config() must not create extra ConditionStage rows on second call",
        )

    def test_same_pks_returned(self) -> None:
        self.assertEqual(self.first.anima_config.pk, self.second.anima_config.pk)
        self.assertEqual(self.first.soulfray_config.pk, self.second.soulfray_config.pk)
        self.assertEqual(self.first.resonance_gain_config.pk, self.second.resonance_gain_config.pk)
        self.assertEqual(self.first.corruption_config.pk, self.second.corruption_config.pk)
        self.assertEqual(self.first.audere_threshold.pk, self.second.audere_threshold.pk)
        self.assertEqual(self.first.mishap_pool_tier.pk, self.second.mishap_pool_tier.pk)

    def test_intensity_tier_pks_unchanged(self) -> None:
        for name in ("Minor", "Moderate", "Major"):
            self.assertEqual(
                self.first.intensity_tiers[name].pk,
                self.second.intensity_tiers[name].pk,
                f"IntensityTier '{name}' pk changed on second call",
            )


@override_settings(SEED_SAMPLE_CONTENT=True)
class TestSeedMagicConfigPreservesEdits(TestCase):
    """Staff edits to existing rows survive a re-run (get_or_create semantics)."""

    def test_edit_preserved_on_rerun(self) -> None:
        from world.magic.models import AnimaConfig

        seed_magic_config()

        # Simulate a staff edit via bulk update (bypasses identity map)
        AnimaConfig.objects.filter(pk=1).update_with_reason(
            reason="test fixture: simulate stale row",
            daily_regen_percent=15,
        )

        # Re-run the seed — must not overwrite the staff edit
        seed_magic_config()

        # Use .values() to bypass SharedMemoryModel identity-map cache and
        # read directly from the DB.
        db_value = AnimaConfig.objects.filter(pk=1).values("daily_regen_percent").get()
        self.assertEqual(
            db_value["daily_regen_percent"],
            15,
            "seed_magic_config() must not overwrite existing rows (get_or_create semantics)",
        )


@override_settings(SEED_SAMPLE_CONTENT=True)
class TestSeedCanonicalRituals(TestCase):
    """Task 1.2: seed_canonical_rituals() creates idempotent ritual rows."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.result: RitualSeedResult = seed_canonical_rituals()

    def test_creation(self) -> None:
        from world.magic.models import Ritual

        self.assertEqual(Ritual.objects.count(), 2)
        imbuing = Ritual.objects.get(name="Rite of Imbuing")
        durance = Ritual.objects.get(name="Ritual of the Durance")
        self.assertIsNotNone(imbuing)
        self.assertIsNotNone(durance)
        self.assertEqual(self.result.rite_of_imbuing.name, "Rite of Imbuing")

    def test_idempotency(self) -> None:
        from world.magic.models import Ritual

        first = seed_canonical_rituals()
        second = seed_canonical_rituals()

        self.assertEqual(Ritual.objects.count(), 2)
        self.assertEqual(first.rite_of_imbuing.pk, second.rite_of_imbuing.pk)

    def test_edit_preserved_on_rerun(self) -> None:
        from world.magic.models import Ritual

        seed_canonical_rituals()

        # Simulate a staff edit via bulk update (bypasses identity map)
        Ritual.objects.filter(name="Rite of Imbuing").update_with_reason(
            reason="test fixture: simulate stale row",
            description="custom description",
        )

        # Re-run the seed — must not overwrite the staff edit
        seed_canonical_rituals()

        # Use .values() to bypass SharedMemoryModel identity-map cache and
        # read directly from the DB.
        db_value = Ritual.objects.filter(name="Rite of Imbuing").values("description").get()
        self.assertEqual(
            db_value["description"],
            "custom description",
            "seed_canonical_rituals() must not overwrite existing rows (get_or_create semantics)",
        )


# ---------------------------------------------------------------------------
# Task 1.3 — seed_thread_pull_catalog()
# ---------------------------------------------------------------------------


@override_settings(SEED_SAMPLE_CONTENT=True)
class TestSeedThreadPullCatalogCreation(TestCase):
    """First-call assertions: correct rows exist with expected values."""

    @classmethod
    def setUpTestData(cls) -> None:
        # The reference TRAIT rows key to an authored resonance since #2967 —
        # the seeder no longer invents a "Tideborne" nobody can hold.
        cls.resonance = _author_stand_in_resonances()[0]
        cls.result: ThreadPullCatalogResult = seed_thread_pull_catalog()

    def test_pull_costs_created(self) -> None:
        from world.magic.constants import TargetKind
        from world.magic.models.threads import ThreadPullCost

        # 3 universal + 1 GIFT (imbue-only) = 4 rows.
        self.assertEqual(ThreadPullCost.objects.count(), 4)
        tier1 = ThreadPullCost.objects.get(tier=1, target_kind__isnull=True)
        tier2 = ThreadPullCost.objects.get(tier=2, target_kind__isnull=True)
        tier3 = ThreadPullCost.objects.get(tier=3, target_kind__isnull=True)

        self.assertEqual(tier1.resonance_cost, 1)
        self.assertEqual(tier1.anima_per_thread, 1)
        self.assertEqual(tier1.label, "soft")

        self.assertEqual(tier2.resonance_cost, 3)
        self.assertEqual(tier2.anima_per_thread, 2)
        self.assertEqual(tier2.label, "medium")

        self.assertEqual(tier3.resonance_cost, 6)
        self.assertEqual(tier3.anima_per_thread, 3)
        self.assertEqual(tier3.label, "hard")

        # GIFT tier-1 row: imbue-premium only (uniform pull cost; ADR-0051).
        gift_t1 = ThreadPullCost.objects.get(tier=1, target_kind=TargetKind.GIFT)
        self.assertEqual(gift_t1.resonance_cost, 1)
        self.assertEqual(gift_t1.anima_per_thread, 1)
        self.assertEqual(gift_t1.imbue_cost_multiplier, 2)

        self.assertIn(1, self.result.pull_costs)
        self.assertIn(2, self.result.pull_costs)
        self.assertIn(3, self.result.pull_costs)

    def test_pull_effects_created(self) -> None:
        from world.magic.constants import EffectKind
        from world.magic.models.threads import ThreadPullEffect

        # FLAT_BONUS tiers 1 and 3, INTENSITY_BUMP, VITAL_BONUS and CAPABILITY_GRANT.
        self.assertEqual(ThreadPullEffect.objects.count(), 5)

        self.assertIn(EffectKind.FLAT_BONUS, self.result.pull_effects)
        self.assertIn(EffectKind.INTENSITY_BUMP, self.result.pull_effects)
        self.assertIn(EffectKind.VITAL_BONUS, self.result.pull_effects)
        self.assertIn(EffectKind.CAPABILITY_GRANT, self.result.pull_effects)

        flat = self.result.pull_effects[EffectKind.FLAT_BONUS]
        self.assertEqual(flat.tier, 1)
        self.assertEqual(flat.flat_bonus_amount, 10)
        self.assertEqual(flat.size, ModifierSize.MODERATE)
        hard = ThreadPullEffect.objects.get(tier=3, effect_kind=EffectKind.FLAT_BONUS)
        self.assertEqual(hard.size, ModifierSize.FULL)

        bump = self.result.pull_effects[EffectKind.INTENSITY_BUMP]
        self.assertEqual(bump.tier, 2)
        self.assertEqual(bump.intensity_bump_amount, 10)
        self.assertEqual(bump.size, ModifierSize.LARGE)

        vital = self.result.pull_effects[EffectKind.VITAL_BONUS]
        self.assertEqual(vital.tier, 0)
        self.assertEqual(vital.vital_bonus_amount, 10)
        from world.magic.constants import VitalBonusTarget

        self.assertEqual(vital.vital_target, VitalBonusTarget.MAX_HEALTH)

        cap_grant = self.result.pull_effects[EffectKind.CAPABILITY_GRANT]
        self.assertEqual(cap_grant.tier, 3)
        self.assertEqual(cap_grant.min_thread_level, 50)
        self.assertIsNotNone(cap_grant.capability_grant)
        self.assertEqual(cap_grant.capability_grant.name, "endurance")

    def test_reference_resonance_is_authored_never_invented(self) -> None:
        """#2967: the catalog takes the first authored Resonance and mints none."""
        from world.magic.models import Resonance

        self.assertEqual(self.result.canonical_resonance, self.resonance)
        self.assertEqual(Resonance.objects.count(), 4)

    def test_skips_the_pull_effects_when_nothing_is_authored(self) -> None:
        from world.magic.models import Resonance
        from world.magic.models.threads import ThreadPullEffect

        ThreadPullEffect.objects.all().delete()
        Resonance.objects.all().delete()

        result = seed_thread_pull_catalog()

        self.assertIsNone(result.canonical_resonance)
        self.assertEqual(ThreadPullEffect.objects.count(), 0)
        self.assertEqual(Resonance.objects.count(), 0)


@override_settings(SEED_SAMPLE_CONTENT=True)
class TestSeedThreadPullCatalogIdempotency(TestCase):
    """Second-call assertions: row counts unchanged, same PKs returned."""

    @classmethod
    def setUpTestData(cls) -> None:
        _author_stand_in_resonances()
        cls.first: ThreadPullCatalogResult = seed_thread_pull_catalog()
        cls.second: ThreadPullCatalogResult = seed_thread_pull_catalog()

    def _counts(self) -> dict[str, int]:
        from world.conditions.models import CapabilityType
        from world.magic.models import Affinity, Resonance
        from world.magic.models.threads import ThreadPullCost, ThreadPullEffect

        return {
            "pull_costs": ThreadPullCost.objects.count(),
            "pull_effects": ThreadPullEffect.objects.count(),
            "resonances": Resonance.objects.count(),
            "affinities": Affinity.objects.count(),
            "capability_types": CapabilityType.objects.count(),
        }

    def test_row_counts_unchanged(self) -> None:
        counts = self._counts()
        self.assertEqual(counts["pull_costs"], 4)  # 3 universal + 1 GIFT (imbue-only)
        self.assertEqual(
            counts["pull_effects"],
            5,
            "seed_thread_pull_catalog() must not create extra ThreadPullEffect rows on second call",
        )
        self.assertEqual(
            counts["resonances"],
            4,
            "seed_thread_pull_catalog() must not create any Resonance row (#2967)",
        )
        self.assertEqual(
            counts["affinities"],
            3,
            "seed_thread_pull_catalog() must not create any Affinity row (#2967)",
        )
        self.assertEqual(
            counts["capability_types"],
            1,
            "seed_thread_pull_catalog() must not create extra CapabilityType rows on second call",
        )

    def test_same_pks_returned(self) -> None:
        from world.magic.constants import EffectKind

        self.assertEqual(
            self.first.canonical_resonance.pk,
            self.second.canonical_resonance.pk,
        )
        for tier in (1, 2, 3):
            self.assertEqual(
                self.first.pull_costs[tier].pk,
                self.second.pull_costs[tier].pk,
                f"ThreadPullCost tier {tier} pk changed on second call",
            )
        for effect_kind in (
            EffectKind.FLAT_BONUS,
            EffectKind.INTENSITY_BUMP,
            EffectKind.VITAL_BONUS,
            EffectKind.CAPABILITY_GRANT,
        ):
            self.assertEqual(
                self.first.pull_effects[effect_kind].pk,
                self.second.pull_effects[effect_kind].pk,
                f"ThreadPullEffect {effect_kind} pk changed on second call",
            )


@override_settings(SEED_SAMPLE_CONTENT=True)
class TestSeedThreadPullCatalogPreservesEdits(TestCase):
    """Staff edits to ThreadPullEffect survive a re-run (get_or_create semantics)."""

    def test_edit_preserved_on_rerun(self) -> None:
        from world.magic.constants import EffectKind
        from world.magic.models.threads import ThreadPullEffect

        _author_stand_in_resonances()
        first = seed_thread_pull_catalog()
        flat_pk = first.pull_effects[EffectKind.FLAT_BONUS].pk

        # Simulate a staff edit via bulk update (bypasses identity map)
        ThreadPullEffect.objects.filter(pk=flat_pk).update_with_reason(
            reason="test fixture: simulate stale row",
            flat_bonus_amount=99,
        )

        # Re-run the seed — must not overwrite the staff edit
        seed_thread_pull_catalog()

        # Use .values() to bypass SharedMemoryModel identity-map cache and
        # read directly from the DB.
        db_value = ThreadPullEffect.objects.filter(pk=flat_pk).values("flat_bonus_amount").get()
        self.assertEqual(
            db_value["flat_bonus_amount"],
            99,
            "seed_thread_pull_catalog() must not overwrite existing rows (get_or_create semantics)",
        )


# ---------------------------------------------------------------------------
# Task 1.9 — seed_magic_dev() orchestrator
# ---------------------------------------------------------------------------


@override_settings(SEED_SAMPLE_CONTENT=True)
class TestSeedMagicDevCheckTypeConvergence(TestCase):
    """TDD: guard for _make_magical_endurance_check_type() orphan bug.

    This test is written BEFORE the fix so it fails first, confirming the bug,
    then passes after the fix is applied.
    """

    def test_check_type_convergence(self) -> None:
        """Exactly 1 CheckType named 'Magical Endurance' after orchestrator runs.

        Before the fix, author_reference_corruption_content() calls
        _make_magical_endurance_check_type() which uses CheckTypeFactory with a
        fresh CheckCategory SubFactory — creating an orphan row on each call.
        seed_magic_config() independently creates the canonical row via direct ORM.
        Running both produces 2 CheckType rows.  After the fix, both helpers
        converge on the same (name='Magical Endurance', category__name='Magic') row.
        """
        from world.checks.models import CheckCategory, CheckType
        from world.seeds.game_content.magic import seed_magic_dev

        seed_magic_dev()

        self.assertEqual(
            CheckType.objects.filter(name="Magical Endurance").count(),
            1,
            "seed_magic_dev() must produce exactly 1 CheckType named 'Magical Endurance'",
        )
        self.assertEqual(
            CheckCategory.objects.filter(name="Magic").count(),
            1,
            "seed_magic_dev() must produce exactly 1 CheckCategory named 'Magic'",
        )


class TestSeedMagicDevTechniqueIdempotency(TestCase):
    """TDD: guard for MagicContent.create_all() duplicate Technique bug.

    This test is written BEFORE the fix so it fails first, confirming the bug,
    then passes after MagicContent.create_all() switches to get_or_create.

    #2973: seed_magic_dev() no longer calls MagicContent.create_all() at all
    (the Social Arts Gift/Techniques/ActionEnhancements are content-repo rows
    now) — this suite calls the factory directly, same as the two pipeline
    suites (test_social_magic_pipeline.py, test_challenge_pipeline.py) that
    keep it as a test fixture. No SEED_SAMPLE_CONTENT override needed:
    create_all() was never gated on it.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        from world.seeds.game_content.magic import MagicContent

        # Two calls — if create_all() is not idempotent, techniques double
        MagicContent.create_all()
        MagicContent.create_all()

    def test_social_techniques_exist_exactly_once(self) -> None:
        """Each of the 6 social action techniques must appear exactly once."""
        from world.magic.models import Technique
        from world.seeds.game_content.magic import ACTION_TECHNIQUE_MAP

        for action_key, technique_name in ACTION_TECHNIQUE_MAP.items():
            with self.subTest(technique=technique_name):
                self.assertEqual(
                    Technique.objects.filter(name=technique_name).count(),
                    1,
                    f"Technique '{technique_name}' must exist exactly once after two "
                    f"MagicContent.create_all() calls (action_key={action_key!r})",
                )

    def test_action_enhancements_exist_exactly_once(self) -> None:
        """Each of the 6 ActionEnhancement rows must appear exactly once."""
        from actions.models import ActionEnhancement
        from world.seeds.game_content.magic import ACTION_TECHNIQUE_MAP

        for action_key in ACTION_TECHNIQUE_MAP:
            with self.subTest(action_key=action_key):
                self.assertEqual(
                    ActionEnhancement.objects.filter(base_action_key=action_key).count(),
                    1,
                    f"ActionEnhancement for '{action_key}' must exist exactly once after two "
                    f"MagicContent.create_all() calls",
                )


@override_settings(SEED_SAMPLE_CONTENT=True)
class TestSeedMagicDev(TestCase):
    """Verify the master orchestrator composes all Phase 1 seed helpers."""

    @classmethod
    def setUpTestData(cls) -> None:
        from world.seeds.game_content.magic import seed_magic_dev

        # Stand in for the content repo. No seeder mints a Resonance any more
        # (#2967), and several steps below hang their config off whichever ones
        # are authored, so a real deploy loads content before the cluster loop
        # (`load_world_content()` in `seed_dev_database()`). Four resonances,
        # one per affinity plus a spare Celestial, keeps the pull-effect count
        # at the 16 this suite has always asserted.
        cls.resonances = _author_stand_in_resonances()
        cls.first = seed_magic_dev()
        cls.second = seed_magic_dev()

    def test_first_call_creates_all_components(self) -> None:
        """Spot-check: at least one of every authored row family exists."""
        from world.checks.models import CheckType
        from world.magic.audere import AudereThreshold
        from world.magic.models import (
            AnimaConfig,
            IntensityTier,
            MishapPoolTier,
            Ritual,
            SoulfrayConfig,
        )
        from world.magic.models.corruption_config import CorruptionConfig
        from world.magic.models.gain_config import ResonanceGainConfig
        from world.magic.models.threads import ThreadPullCost, ThreadPullEffect

        # --- Task 1.1: config singletons ---
        self.assertEqual(AnimaConfig.objects.count(), 1)
        self.assertEqual(SoulfrayConfig.objects.count(), 1)
        self.assertEqual(ResonanceGainConfig.objects.count(), 1)
        self.assertEqual(CorruptionConfig.objects.count(), 1)
        self.assertEqual(AudereThreshold.objects.count(), 1)
        self.assertGreaterEqual(IntensityTier.objects.count(), 3)
        self.assertEqual(MishapPoolTier.objects.count(), 1)

        # --- Task 1.2: canonical rituals ---
        self.assertTrue(Ritual.objects.filter(name="Rite of Imbuing").exists())

        # --- Task 1.3: thread pull catalog ---
        # 3 universal + 1 GIFT (imbue-only; ADR-0051) = 4.
        self.assertEqual(ThreadPullCost.objects.count(), 4)
        # 5 reference TRAIT rows, on exactly one resonance. Derived rather than
        # hardcoded: the suites below this one build techniques through factories
        # that mint their own resonances, so the catalog is not just the four
        # stand-ins by the time seed_magic_dev() finishes.
        from world.magic.constants import TargetKind
        from world.magic.models import Resonance

        trait_rows = ThreadPullEffect.objects.filter(target_kind=TargetKind.TRAIT)
        self.assertEqual(trait_rows.count(), 5)
        self.assertEqual(len(set(trait_rows.values_list("resonance_id", flat=True))), 1)
        # Every authored resonance gets a 4-tier RELATIONSHIP_TRACK chain (#2967).
        self.assertEqual(
            ThreadPullEffect.objects.filter(target_kind=TargetKind.RELATIONSHIP_TRACK).count(),
            4 * Resonance.objects.count(),
        )

        # Note: the starter Gift/Technique/PathGiftGrant/Tradition catalog
        # (#2426 Task 7) is no longer authored here — it's retired (#2474) in
        # favor of real lore-repo content, loaded via load_world_content()
        # ahead of seed_dev_database()'s cluster loop, not by seed_magic_dev()
        # itself. Nothing to assert on this orchestrator's own output.

        # Note: author_reference_corruption_content()'s reference Corruption
        # ConditionTemplates (one per Primal/Abyssal) are no longer authored
        # here either (#2973) — content-repo rows now; the factory survives as
        # a test-fixture builder test_reference_corruption_content.py calls
        # directly. Nothing to assert on this orchestrator's own output for
        # that family.

        # Note: MagicContent.create_all()'s "Social Arts" Gift + 6 Techniques +
        # 6 ActionEnhancements are no longer authored here either (#2973) —
        # content-repo rows now; MagicContent survives as a test-fixture
        # builder the two pipeline suites call directly. Nothing to assert on
        # this orchestrator's own output for that family.

        # --- CheckType canonical row (convergence guard) ---
        self.assertEqual(CheckType.objects.filter(name="Magical Endurance").count(), 1)

    def test_idempotent_full_run(self) -> None:
        """Row counts must not change on a third call."""
        from actions.models import ActionEnhancement
        from world.checks.models import CheckCategory, CheckType
        from world.conditions.models import ConditionTemplate
        from world.magic.audere import AudereThreshold
        from world.magic.models import (
            AnimaConfig,
            IntensityTier,
            MishapPoolTier,
            Ritual,
            SoulfrayConfig,
            Technique,
        )
        from world.magic.models.corruption_config import CorruptionConfig
        from world.magic.models.gain_config import ResonanceGainConfig
        from world.magic.models.threads import ThreadPullCost, ThreadPullEffect

        def _snapshot() -> dict[str, int]:
            return {
                "anima_config": AnimaConfig.objects.count(),
                "soulfray_config": SoulfrayConfig.objects.count(),
                "resonance_gain_config": ResonanceGainConfig.objects.count(),
                "corruption_config": CorruptionConfig.objects.count(),
                "audere_threshold": AudereThreshold.objects.count(),
                "intensity_tiers": IntensityTier.objects.count(),
                "mishap_pool_tiers": MishapPoolTier.objects.count(),
                "rituals": Ritual.objects.count(),
                "thread_pull_costs": ThreadPullCost.objects.count(),
                "thread_pull_effects": ThreadPullEffect.objects.count(),
                "condition_templates": ConditionTemplate.objects.count(),
                "techniques": Technique.objects.count(),
                "action_enhancements": ActionEnhancement.objects.count(),
                "check_types": CheckType.objects.count(),
                "check_categories": CheckCategory.objects.count(),
            }

        from world.seeds.game_content.magic import seed_magic_dev

        before = _snapshot()
        seed_magic_dev()
        after = _snapshot()

        for model_name, count_before in before.items():
            with self.subTest(model=model_name):
                self.assertEqual(
                    after[model_name],
                    count_before,
                    f"{model_name}: row count changed from {count_before} to "
                    f"{after[model_name]} on third seed_magic_dev() call",
                )

    def test_check_type_convergence(self) -> None:
        """Exactly 1 CheckType named 'Magical Endurance' after two orchestrator calls."""
        from world.checks.models import CheckCategory, CheckType

        self.assertEqual(
            CheckType.objects.filter(name="Magical Endurance").count(),
            1,
        )
        self.assertEqual(
            CheckCategory.objects.filter(name="Magic").count(),
            1,
        )


# ---------------------------------------------------------------------------
# #2027 — Soul Tether content is reachable from seed_magic_dev() alone
# ---------------------------------------------------------------------------


@override_settings(SEED_SAMPLE_CONTENT=True)
class TestSeedMagicDevSoulTetherContent(TestCase):
    """Soul Tether formation prerequisites exist after seed_magic_dev() alone.

    Regression guard for #2027: wire_soul_tether_content() (Rituals,
    ConditionTemplates, TriggerDefinitions) and the RELATIONSHIP_TRACK
    ThreadWeavingUnlock were previously only created by tests/factories —
    unreachable in a live (non-test) game. This test deliberately does NOT
    call wire_soul_tether_content() or seed_relationship_track_thread_unlock()
    directly; it only runs the public seed_magic_dev() orchestrator, mirroring
    what a real deploy/dev-seed run does.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        from world.seeds.game_content.magic import seed_magic_dev

        cls.result = seed_magic_dev()

    def test_accept_soul_tether_ritual_seeded(self) -> None:
        from world.magic.models import Ritual

        self.assertTrue(Ritual.objects.filter(name="accept_soul_tether").exists())

    def test_soul_tether_rescue_ritual_seeded(self) -> None:
        from world.magic.models import Ritual

        self.assertTrue(Ritual.objects.filter(name="soul_tether_rescue").exists())

    def test_tether_strain_condition_template_seeded(self) -> None:
        from world.conditions.models import ConditionTemplate

        self.assertTrue(ConditionTemplate.objects.filter(name="Tether Strain").exists())
        self.assertEqual(
            ConditionTemplate.objects.get(name="Tether Strain").stages.count(),
            5,
            "Tether Strain must have all 5 authored stages",
        )

    def test_soul_tether_active_condition_template_seeded(self) -> None:
        from world.conditions.models import ConditionTemplate

        self.assertTrue(ConditionTemplate.objects.filter(name="Soul Tether Active").exists())

    def test_soul_tether_trigger_definitions_seeded(self) -> None:
        from flows.models import TriggerDefinition

        self.assertTrue(
            TriggerDefinition.objects.filter(name="soul_tether_redirect").exists(),
        )
        self.assertTrue(
            TriggerDefinition.objects.filter(name="soul_tether_stage_advance_prompt").exists(),
        )

    def test_relationship_track_thread_weaving_unlock_seeded(self) -> None:
        from world.magic.constants import TargetKind
        from world.magic.models.weaving import ThreadWeavingUnlock

        unlock = ThreadWeavingUnlock.objects.filter(
            target_kind=TargetKind.RELATIONSHIP_TRACK,
        ).first()
        self.assertIsNotNone(
            unlock,
            "seed_magic_dev() must seed a RELATIONSHIP_TRACK ThreadWeavingUnlock",
        )
        self.assertIsNotNone(unlock.unlock_type)
        self.assertEqual(
            self.result.relationship_track_thread_unlock.unlock.pk,
            unlock.pk,
        )

    def test_idempotent_on_rerun(self) -> None:
        """Re-running the orchestrator does not duplicate any of the above."""
        from flows.models import TriggerDefinition
        from world.magic.constants import TargetKind
        from world.magic.models import Ritual
        from world.magic.models.weaving import ThreadWeavingUnlock
        from world.seeds.game_content.magic import seed_magic_dev

        seed_magic_dev()

        self.assertEqual(Ritual.objects.filter(name="accept_soul_tether").count(), 1)
        self.assertEqual(Ritual.objects.filter(name="soul_tether_rescue").count(), 1)
        self.assertEqual(
            TriggerDefinition.objects.filter(name="soul_tether_redirect").count(),
            1,
        )
        self.assertEqual(
            TriggerDefinition.objects.filter(
                name="soul_tether_stage_advance_prompt",
            ).count(),
            1,
        )
        self.assertEqual(
            ThreadWeavingUnlock.objects.filter(
                target_kind=TargetKind.RELATIONSHIP_TRACK,
            ).count(),
            1,
        )


# ---------------------------------------------------------------------------
# Task 1.11 — seed_canonical_affinities()
# ---------------------------------------------------------------------------


@override_settings(SEED_SAMPLE_CONTENT=True)
class SeedCanonicalAffinitiesTests(TestCase):
    """Task 1.11: seed_canonical_affinities() creates idempotent Affinity rows."""

    def test_seeds_three_canonical_affinities(self) -> None:
        seed_canonical_affinities()
        from world.magic.models.affinity import Affinity

        names = set(Affinity.objects.values_list("name", flat=True))
        # Three canonical names must all exist after seeding.
        self.assertGreaterEqual(names, {"Celestial", "Primal", "Abyssal"})

    def test_idempotent(self) -> None:
        seed_canonical_affinities()
        from world.magic.models.affinity import Affinity

        snapshot_a = sorted(Affinity.objects.values_list("name", flat=True))
        seed_canonical_affinities()
        snapshot_b = sorted(Affinity.objects.values_list("name", flat=True))
        self.assertEqual(snapshot_a, snapshot_b)

    def test_preserves_edits(self) -> None:
        seed_canonical_affinities()
        from world.magic.models.affinity import Affinity

        celestial = Affinity.objects.get(name="Celestial")
        # Affinity may or may not have a 'description' field — pick whatever
        # editable text field exists. If only `name` is editable, skip this test.
        editable_field = None
        for candidate in ("description", "display_name", "flavor_text"):
            if hasattr(celestial, candidate):
                editable_field = candidate
                break
        if editable_field is None:
            self.skipTest("Affinity has no editable text field to mutate")
        setattr(celestial, editable_field, "edited by t11 test")
        celestial.save()

        seed_canonical_affinities()
        celestial.refresh_from_db()
        self.assertEqual(getattr(celestial, editable_field), "edited by t11 test")


# ---------------------------------------------------------------------------
# Task 1.12 — seed_canonical_resonances()
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Task 13a — _seed_endure_hallowed_ground_check()
# ---------------------------------------------------------------------------


class SeedEndureHallowedGroundCheckTests(TestCase):
    @override_settings(SEED_SAMPLE_CONTENT=True)
    def test_seeds_check_type(self):
        """checks.CheckCategory/CheckType are content-repo-owned (#2698);
        _seed_endure_hallowed_ground_check()'s Magic CheckCategory dependency
        only invents under SEED_SAMPLE_CONTENT — this test asserts on the real
        CheckType, so it opts in."""
        from world.checks.models import CheckType
        from world.seeds.game_content.magic import _seed_endure_hallowed_ground_check

        _seed_endure_hallowed_ground_check()
        self.assertTrue(CheckType.objects.filter(name="endure_hallowed_ground").exists())

    def test_ensures_canonical_resolution_spine(self):
        from world.seeds.game_content.magic import _seed_endure_hallowed_ground_check
        from world.traits.models import CheckOutcome, ResultChart, ResultChartOutcome

        _seed_endure_hallowed_ground_check()
        # The checks spine (world.seeds.checks) is the single authority for the
        # global resolution charts. The diff=0 chart carries the spine's even
        # bands (Failure / Partial Success / Success / Critical Success), NOT
        # the old placeholder.
        chart = ResultChart.objects.get(rank_difference=0)
        outcomes_for_chart = ResultChartOutcome.objects.filter(chart=chart)
        outcome_names = {ro.outcome.name for ro in outcomes_for_chart.select_related("outcome")}
        self.assertEqual(
            outcome_names, {"Failure", "Partial Success", "Success", "Critical Success"}
        )
        # The full outcome catalog the magic backfire pools fetch must exist.
        catalog = set(CheckOutcome.objects.values_list("name", flat=True))
        self.assertGreaterEqual(
            catalog,
            {"Critical Success", "Success", "Failure", "Critical Failure"},
        )

    def test_idempotent(self):
        from world.checks.models import CheckType
        from world.seeds.game_content.magic import _seed_endure_hallowed_ground_check
        from world.traits.models import ResultChart, ResultChartOutcome

        _seed_endure_hallowed_ground_check()
        ct_count_a = CheckType.objects.count()
        rc_count_a = ResultChart.objects.count()
        rco_count_a = ResultChartOutcome.objects.count()

        _seed_endure_hallowed_ground_check()
        self.assertEqual(CheckType.objects.count(), ct_count_a)
        self.assertEqual(ResultChart.objects.count(), rc_count_a)
        self.assertEqual(ResultChartOutcome.objects.count(), rco_count_a)


@override_settings(SEED_SAMPLE_CONTENT=True)
class SeedMintsNoResonanceTests(TestCase):
    """No seeder may create a Resonance, even with sample content enabled (#2967).

    ``seed_canonical_resonances()`` used to invent "Light", "Sanctity",
    "Radiance" and "Dissolution" here and call them canonical; the canonical set
    is the 24 Latin-ish resonances the content repo authors, and the invented
    ones shipped back out of the next export looking authored. The function is
    gone; this test is the guard that keeps it gone.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        seed_canonical_affinities()

    def test_seed_starter_magic_story_creates_no_resonance(self) -> None:
        from world.magic.models.affinity import Resonance
        from world.seeds.game_content.magic import seed_starter_magic_story

        before = Resonance.objects.count()
        seed_starter_magic_story()
        self.assertEqual(Resonance.objects.count(), before)


class SeedStarterMagicStoryStripsStandInsTests(TestCase):
    """#2973: rooms, reaction conditions, and the achievement bridge left the
    production seeder — they're lore-repo content now (or, for the rooms and
    achievement bridge, test-fixture builders a suite must call directly).

    No ``@override_settings(SEED_SAMPLE_CONTENT=True)`` here deliberately: this
    exercises the real default (off) production behavior, where
    ``seed_starter_magic_story()`` must author none of the three stripped
    clusters even implicitly via its remaining phases.
    """

    def test_no_reaction_or_flavor_conditions_authored(self) -> None:
        from world.conditions.models import ConditionTemplate

        seed_starter_magic_story()
        stripped_names = {
            "Tempered Against Light",
            "Singed",
            "Burning",
            "Hallowed Burn",
            "Cast Disrupted",
            "Hallowed Rejection",
        }
        self.assertFalse(
            ConditionTemplate.objects.filter(name__in=stripped_names).exists(),
            "seed_starter_magic_story() must not author reaction/flavor conditions "
            "without SEED_SAMPLE_CONTENT — they're lore-owned content now (#2973)",
        )

    def test_no_achievement_bridge_authored(self) -> None:
        from world.achievements.models import Achievement

        seed_starter_magic_story()
        self.assertFalse(
            Achievement.objects.filter(
                slug__in=["hallowed-hardened", "touched-by-light", "cast-out-by-the-light"],
            ).exists(),
            "seed_starter_magic_story() must not author the achievement bridge "
            "without SEED_SAMPLE_CONTENT — it's lore-owned content now (#2973)",
        )

    def test_no_cascade_rooms_authored(self) -> None:
        from evennia.objects.models import ObjectDB

        seed_starter_magic_story()
        self.assertFalse(
            ObjectDB.objects.filter(
                db_key__in=[
                    "The Hallowed Threshold (Low)",
                    "The Hallowed Threshold (High)",
                    "The Resonant Sanctum (Aligned)",
                ],
            ).exists(),
            "seed_starter_magic_story() must not author the cascade rooms "
            "without SEED_SAMPLE_CONTENT — they ride the #2451 grid bundle now (#2973)",
        )

    def test_no_hallowed_threshold_story_authored(self) -> None:
        from world.stories.models import Story

        seed_starter_magic_story()
        self.assertFalse(
            Story.objects.filter(title="The Hallowed Threshold").exists(),
            "seed_starter_magic_story() must not author the Hallowed Threshold "
            "story — _seed_hallowed_threshold_story() is a test-fixture builder "
            "with no production destination now (#2973)",
        )


class SeedMagicDevStripsStandInsTests(TestCase):
    """#2973 items 3 + 4 + 6 + 7 + 8: MagicContent.create_all(), the reference
    Corruption content, the touchstone/reagent content, the Fall/Redemption
    example rows, and the Sworn RelationshipType + unlock left
    ``seed_magic_dev()`` — they're content-repo rows now (or, for
    ``MagicContent``/``ensure_touchstone_content()``/
    ``author_reference_corruption_content()``, test-fixture builders a suite
    must call directly).

    No ``@override_settings(SEED_SAMPLE_CONTENT=True)`` here deliberately:
    this exercises the real default (off) production behavior, mirroring
    ``TestSeedMagicDevCheckTypeConvergence`` and
    ``SeedStarterMagicStoryStripsStandInsTests`` above — a bare
    ``seed_magic_dev()`` call against an empty database must not author any
    of the stripped clusters, even implicitly via a remaining phase.
    """

    def test_no_social_arts_gift_authored(self) -> None:
        from world.magic.models import Gift

        seed_magic_dev()
        self.assertFalse(
            Gift.objects.filter(name="Social Arts").exists(),
            "seed_magic_dev() must not author the 'Social Arts' Gift without "
            "SEED_SAMPLE_CONTENT — MagicContent.create_all() is a test-fixture "
            "builder only now (#2973)",
        )

    def test_no_touchstone_or_reagent_templates_authored(self) -> None:
        from world.items.models import ItemTemplate
        from world.magic.seeds_touchstone_content import (
            CANDLE_TEMPLATE_NAME,
            INCENSE_TEMPLATE_NAME,
            SALT_TEMPLATE_NAME,
            TOUCHSTONE_TEMPLATE_NAME,
        )

        seed_magic_dev()
        self.assertFalse(
            ItemTemplate.objects.filter(
                name__in=[
                    TOUCHSTONE_TEMPLATE_NAME,
                    CANDLE_TEMPLATE_NAME,
                    SALT_TEMPLATE_NAME,
                    INCENSE_TEMPLATE_NAME,
                ],
            ).exists(),
            "seed_magic_dev() must not author the example touchstone or generic "
            "reagent ItemTemplates without SEED_SAMPLE_CONTENT — "
            "ensure_sanctification_requirements() resolves them via "
            "authored_or_sample now (#2973)",
        )

    def test_no_corruption_templates_authored(self) -> None:
        from world.conditions.models import ConditionTemplate

        seed_magic_dev()
        self.assertFalse(
            ConditionTemplate.objects.filter(corruption_resonance__isnull=False).exists(),
            "seed_magic_dev() must not author reference Corruption "
            "ConditionTemplates without SEED_SAMPLE_CONTENT — "
            "author_reference_corruption_content() is a test-fixture builder "
            "only now (#2973)",
        )
        self.assertFalse(
            ConditionTemplate.objects.filter(name="Corruption Twist").exists(),
            "seed_magic_dev() must not author the Corruption Twist category "
            "without SEED_SAMPLE_CONTENT (#2973)",
        )

    def test_no_fall_redemption_example_rows_authored(self) -> None:
        from world.magic.models import CompromiseActType, ResonanceConversion

        seed_magic_dev()
        self.assertFalse(
            CompromiseActType.objects.exists(),
            "seed_magic_dev() must not author example CompromiseActType rows "
            "without SEED_SAMPLE_CONTENT — wire_fall_redemption_content() "
            "resolves them via authored_or_sample (#2973)",
        )
        self.assertFalse(
            ResonanceConversion.objects.exists(),
            "seed_magic_dev() must not author example ResonanceConversion rows "
            "without SEED_SAMPLE_CONTENT — wire_fall_redemption_content() "
            "resolves them via authored_or_sample (#2973)",
        )

    def test_no_sworn_type_authored(self) -> None:
        from world.magic.constants import TargetKind
        from world.magic.models.weaving import ThreadWeavingUnlock
        from world.relationships.models import RelationshipType

        seed_magic_dev()
        self.assertFalse(
            RelationshipType.objects.filter(name="Sworn").exists(),
            "seed_magic_dev() must not author the 'Sworn' RelationshipType "
            "without SEED_SAMPLE_CONTENT — seed_relationship_track_thread_unlock() "
            "resolves it via authored_or_sample (#2973)",
        )
        self.assertFalse(
            ThreadWeavingUnlock.objects.filter(
                target_kind=TargetKind.RELATIONSHIP_TRACK,
            ).exists(),
            "seed_magic_dev() must not author a RELATIONSHIP_TRACK "
            "ThreadWeavingUnlock without SEED_SAMPLE_CONTENT — it has no "
            "'Sworn' type to hang off of (#2973)",
        )


# ---------------------------------------------------------------------------
# Task 13b — _seed_hallowed_reaction_conditions()
# ---------------------------------------------------------------------------


@override_settings(SEED_SAMPLE_CONTENT=True)  # ConditionTemplate gates on #2698
class SeedHallowedReactionConditionsTests(TestCase):
    def test_seeds_five_reaction_conditions(self):
        from world.conditions.models import ConditionTemplate
        from world.seeds.game_content.magic import _seed_hallowed_reaction_conditions

        _seed_hallowed_reaction_conditions()
        names = set(ConditionTemplate.objects.values_list("name", flat=True))
        expected = {
            "Tempered Against Light",
            "Singed",
            "Burning",
            "Hallowed Burn",
            "Cast Disrupted",
        }
        self.assertGreaterEqual(names, expected)

    def test_idempotent(self):
        from world.conditions.models import ConditionTemplate
        from world.seeds.game_content.magic import _seed_hallowed_reaction_conditions

        _seed_hallowed_reaction_conditions()
        count_a = ConditionTemplate.objects.count()
        _seed_hallowed_reaction_conditions()
        count_b = ConditionTemplate.objects.count()
        self.assertEqual(count_a, count_b)

    def test_burning_reuses_existing_factory_template(self):
        """If a Burning template already exists (factory-created), get_or_create reuses it."""
        from world.conditions.factories import ConditionTemplateFactory
        from world.conditions.models import ConditionTemplate
        from world.seeds.game_content.magic import _seed_hallowed_reaction_conditions

        # Pre-create a Burning template (mimics factory test setup).
        pre_existing = ConditionTemplateFactory(name="Burning")

        _seed_hallowed_reaction_conditions()

        # Same row, not a duplicate.
        self.assertEqual(
            ConditionTemplate.objects.filter(name="Burning").count(),
            1,
        )
        self.assertEqual(
            ConditionTemplate.objects.get(name="Burning").pk,
            pre_existing.pk,
        )


# ---------------------------------------------------------------------------
# Task 13c — _seed_hallowed_achievement_bridge()
# ---------------------------------------------------------------------------


@override_settings(SEED_SAMPLE_CONTENT=True)  # ConditionTemplate gates on #2698
class SeedHallowedAchievementBridgeTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        from world.seeds.game_content.magic import _seed_hallowed_reaction_conditions

        _seed_hallowed_reaction_conditions()

    def test_seeds_three_stat_definitions(self):
        from world.achievements.models import StatDefinition
        from world.seeds.game_content.magic import _seed_hallowed_achievement_bridge

        _seed_hallowed_achievement_bridge()
        keys = set(StatDefinition.objects.values_list("key", flat=True))
        expected = {
            "conditions.tempered_against_light.gained",
            "conditions.singed.gained",
            "conditions.hallowed_burn.gained",
        }
        self.assertGreaterEqual(keys, expected)

    def test_seeds_three_condition_stat_rules(self):
        from world.achievements.constants import ConditionEventType
        from world.achievements.models import ConditionStatRule
        from world.seeds.game_content.magic import _seed_hallowed_achievement_bridge

        _seed_hallowed_achievement_bridge()
        # Each rule links one of the 3 reaction conditions to its corresponding stat.
        rules = ConditionStatRule.objects.filter(event_type=ConditionEventType.GAINED)
        rule_pairs = {
            (r.condition.name, r.stat.key) for r in rules.select_related("condition", "stat")
        }
        expected = {
            ("Tempered Against Light", "conditions.tempered_against_light.gained"),
            ("Singed", "conditions.singed.gained"),
            ("Hallowed Burn", "conditions.hallowed_burn.gained"),
        }
        self.assertGreaterEqual(rule_pairs, expected)

    def test_seeds_three_achievements(self):
        from world.achievements.models import Achievement
        from world.seeds.game_content.magic import _seed_hallowed_achievement_bridge

        _seed_hallowed_achievement_bridge()
        names = set(Achievement.objects.values_list("name", flat=True))
        expected = {"Hallowed-Hardened", "Touched by Light", "Cast Out by the Light"}
        self.assertGreaterEqual(names, expected)

    def test_seeds_three_achievement_requirements(self):
        from world.achievements.models import Achievement, AchievementStatRequirement
        from world.seeds.game_content.magic import _seed_hallowed_achievement_bridge

        _seed_hallowed_achievement_bridge()
        for ach_name, stat_key in (
            ("Hallowed-Hardened", "conditions.tempered_against_light.gained"),
            ("Touched by Light", "conditions.singed.gained"),
            ("Cast Out by the Light", "conditions.hallowed_burn.gained"),
        ):
            ach = Achievement.objects.get(name=ach_name)
            reqs = AchievementStatRequirement.objects.filter(
                achievement=ach,
                stat__key=stat_key,
            )
            self.assertEqual(reqs.count(), 1)
            self.assertEqual(reqs.first().threshold, 1)

    def test_burning_has_no_stat_or_achievement(self):
        from world.achievements.models import StatDefinition
        from world.seeds.game_content.magic import _seed_hallowed_achievement_bridge

        _seed_hallowed_achievement_bridge()
        self.assertFalse(
            StatDefinition.objects.filter(key="conditions.burning.gained").exists(),
        )

    def test_idempotent(self):
        from world.achievements.models import (
            Achievement,
            AchievementStatRequirement,
            ConditionStatRule,
            StatDefinition,
        )
        from world.seeds.game_content.magic import _seed_hallowed_achievement_bridge

        _seed_hallowed_achievement_bridge()
        snapshot = (
            StatDefinition.objects.count(),
            ConditionStatRule.objects.count(),
            Achievement.objects.count(),
            AchievementStatRequirement.objects.count(),
        )
        _seed_hallowed_achievement_bridge()
        self.assertEqual(
            (
                StatDefinition.objects.count(),
                ConditionStatRule.objects.count(),
                Achievement.objects.count(),
                AchievementStatRequirement.objects.count(),
            ),
            snapshot,
        )


# ---------------------------------------------------------------------------
# RC4 — _seed_resonance_environment_rooms()
# ---------------------------------------------------------------------------


@override_settings(SEED_SAMPLE_CONTENT=True)
class SeedResonanceEnvironmentRoomsTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        from world.magic.factories import ResonanceFactory
        from world.magic.models.affinity import Affinity
        from world.seeds.game_content.magic import (
            _seed_endure_hallowed_ground_check,
            _seed_hallowed_reaction_conditions,
            seed_canonical_affinities,
        )

        seed_canonical_affinities()
        # The cascade rooms take whichever Celestial/Abyssal resonance the
        # content repo authored (#2967); stand in for that here.
        ResonanceFactory(affinity=Affinity.objects.get(name="Celestial"))
        ResonanceFactory(affinity=Affinity.objects.get(name="Abyssal"))
        _seed_hallowed_reaction_conditions()
        _seed_endure_hallowed_ground_check()

    def test_seeds_hallowed_rejection_flavor_condition(self):
        from world.conditions.models import ConditionTemplate
        from world.seeds.game_content.magic import _seed_resonance_environment_rooms

        _seed_resonance_environment_rooms()
        self.assertTrue(
            ConditionTemplate.objects.filter(name="Hallowed Rejection").exists(),
        )

    def test_seeds_three_rooms(self):
        from evennia.objects.models import ObjectDB

        from world.seeds.game_content.magic import _seed_resonance_environment_rooms

        _seed_resonance_environment_rooms()
        self.assertTrue(
            ObjectDB.objects.filter(db_key="The Hallowed Threshold (Low)").exists(),
        )
        self.assertTrue(
            ObjectDB.objects.filter(db_key="The Hallowed Threshold (High)").exists(),
        )
        self.assertTrue(
            ObjectDB.objects.filter(db_key="The Resonant Sanctum (Aligned)").exists(),
        )

    def test_low_room_cascade_magnitude(self):
        """The Low celestial room resolves to magnitude 10 via effective_value."""
        from evennia.objects.models import ObjectDB

        from world.locations.services import effective_value
        from world.magic.models.affinity import Affinity
        from world.magic.seeds_resonance import first_authored_resonance
        from world.seeds.game_content.magic import _seed_resonance_environment_rooms

        _seed_resonance_environment_rooms()
        low = ObjectDB.objects.get(db_key="The Hallowed Threshold (Low)")
        celestial = first_authored_resonance(Affinity.objects.get_celestial_affinity())
        self.assertEqual(effective_value(low, resonance=celestial), 10)

    def test_high_room_cascade_magnitude(self):
        """The High celestial room resolves to magnitude 80 via effective_value."""
        from evennia.objects.models import ObjectDB

        from world.locations.services import effective_value
        from world.magic.models.affinity import Affinity
        from world.magic.seeds_resonance import first_authored_resonance
        from world.seeds.game_content.magic import _seed_resonance_environment_rooms

        _seed_resonance_environment_rooms()
        high = ObjectDB.objects.get(db_key="The Hallowed Threshold (High)")
        celestial = first_authored_resonance(Affinity.objects.get_celestial_affinity())
        self.assertEqual(effective_value(high, resonance=celestial), 80)

    def test_aligned_sanctum_cascade_magnitude(self):
        """The Abyssal aligned room resolves to magnitude 60 via effective_value."""
        from evennia.objects.models import ObjectDB

        from world.locations.services import effective_value
        from world.magic.models.affinity import Affinity
        from world.magic.seeds_resonance import first_authored_resonance
        from world.seeds.game_content.magic import _seed_resonance_environment_rooms

        _seed_resonance_environment_rooms()
        sanctum = ObjectDB.objects.get(db_key="The Resonant Sanctum (Aligned)")
        abyssal = first_authored_resonance(Affinity.objects.get_abyssal_affinity())
        self.assertEqual(effective_value(sanctum, resonance=abyssal), 60)

    def test_idempotent(self):
        """Re-running _seed_resonance_environment_rooms() produces stable counts/values."""
        from evennia.objects.models import ObjectDB

        from world.conditions.models import ConditionTemplate
        from world.locations.models import LocationValueModifier
        from world.locations.services import effective_value
        from world.magic.models.affinity import Affinity
        from world.magic.seeds_resonance import first_authored_resonance
        from world.seeds.game_content.magic import _seed_resonance_environment_rooms

        _seed_resonance_environment_rooms()
        light = first_authored_resonance(Affinity.objects.get_celestial_affinity())
        dissolution = first_authored_resonance(Affinity.objects.get_abyssal_affinity())
        low = ObjectDB.objects.get(db_key="The Hallowed Threshold (Low)")
        high = ObjectDB.objects.get(db_key="The Hallowed Threshold (High)")
        sanctum = ObjectDB.objects.get(db_key="The Resonant Sanctum (Aligned)")
        snapshot = {
            "rooms": ObjectDB.objects.filter(
                db_key__in=[
                    "The Hallowed Threshold (Low)",
                    "The Hallowed Threshold (High)",
                    "The Resonant Sanctum (Aligned)",
                ]
            ).count(),
            "modifiers": LocationValueModifier.objects.count(),
            "hallowed_rejection": ConditionTemplate.objects.filter(
                name="Hallowed Rejection"
            ).count(),
            "low_magnitude": effective_value(low, resonance=light),
            "high_magnitude": effective_value(high, resonance=light),
            "sanctum_magnitude": effective_value(sanctum, resonance=dissolution),
        }

        _seed_resonance_environment_rooms()
        post = {
            "rooms": ObjectDB.objects.filter(
                db_key__in=[
                    "The Hallowed Threshold (Low)",
                    "The Hallowed Threshold (High)",
                    "The Resonant Sanctum (Aligned)",
                ]
            ).count(),
            "modifiers": LocationValueModifier.objects.count(),
            "hallowed_rejection": ConditionTemplate.objects.filter(
                name="Hallowed Rejection"
            ).count(),
            "low_magnitude": effective_value(low, resonance=light),
            "high_magnitude": effective_value(high, resonance=light),
            "sanctum_magnitude": effective_value(sanctum, resonance=dissolution),
        }
        self.assertEqual(snapshot, post)


# ---------------------------------------------------------------------------
# Task 13f — _seed_hallowed_threshold_story()
# ---------------------------------------------------------------------------


@override_settings(SEED_SAMPLE_CONTENT=True)  # ConditionTemplate gates on #2698
class SeedHallowedThresholdStoryTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        from world.seeds.game_content.magic import _seed_hallowed_reaction_conditions

        _seed_hallowed_reaction_conditions()

    def test_seeds_story(self):
        from world.seeds.game_content.magic import _seed_hallowed_threshold_story
        from world.stories.constants import StoryOwner
        from world.stories.models import Story

        _seed_hallowed_threshold_story()
        story = Story.objects.get(title="The Hallowed Threshold")
        self.assertEqual(story.owner, StoryOwner.CHARACTER)
        self.assertIsNone(story.character_sheet)  # template, not per-playthrough

    def test_seeds_chapter_and_four_episodes(self):
        from world.seeds.game_content.magic import _seed_hallowed_threshold_story
        from world.stories.models import Chapter, Episode

        _seed_hallowed_threshold_story()
        chapter = Chapter.objects.get(title="First Trial")
        episode_titles = set(
            Episode.objects.filter(chapter=chapter).values_list("title", flat=True),
        )
        self.assertEqual(
            episode_titles,
            {"Stepping Into Light", "Tempered Walk", "Marked Path", "Cast Out"},
        )

    def test_seeds_four_beats_on_source_episode(self):
        from world.seeds.game_content.magic import _seed_hallowed_threshold_story
        from world.stories.constants import BeatPredicateType
        from world.stories.models import Beat, Episode

        _seed_hallowed_threshold_story()
        source = Episode.objects.get(title="Stepping Into Light")
        beats = Beat.objects.filter(
            episode=source,
            predicate_type=BeatPredicateType.CONDITION_HELD,
        )
        beat_condition_names = set(
            beats.values_list("required_condition_template__name", flat=True),
        )
        self.assertEqual(
            beat_condition_names,
            {"Tempered Against Light", "Singed", "Burning", "Hallowed Burn"},
        )

    def test_seeds_four_transitions(self):
        from world.seeds.game_content.magic import _seed_hallowed_threshold_story
        from world.stories.models import Episode, Transition

        _seed_hallowed_threshold_story()
        source = Episode.objects.get(title="Stepping Into Light")
        transitions = Transition.objects.filter(source_episode=source)
        self.assertEqual(transitions.count(), 4)
        target_titles = {t.target_episode.title for t in transitions if t.target_episode}
        self.assertEqual(target_titles, {"Tempered Walk", "Marked Path", "Cast Out"})
        # Two transitions both target Marked Path (Singed + Burning routes).
        marked_path_transitions = transitions.filter(target_episode__title="Marked Path")
        self.assertEqual(marked_path_transitions.count(), 2)

    def test_seeds_four_transition_required_outcomes(self):
        from world.seeds.game_content.magic import _seed_hallowed_threshold_story
        from world.stories.models import (
            Episode,
            Transition,
            TransitionRequiredOutcome,
        )

        _seed_hallowed_threshold_story()
        source = Episode.objects.get(title="Stepping Into Light")
        for transition in Transition.objects.filter(source_episode=source):
            tros = TransitionRequiredOutcome.objects.filter(transition=transition)
            self.assertEqual(
                tros.count(),
                1,
                f"Transition {transition.target_episode} expects exactly 1 TRO",
            )

    def test_zero_episode_progression_requirements_on_source(self):
        from world.seeds.game_content.magic import _seed_hallowed_threshold_story
        from world.stories.models import Episode, EpisodeProgressionRequirement

        _seed_hallowed_threshold_story()
        source = Episode.objects.get(title="Stepping Into Light")
        self.assertEqual(
            EpisodeProgressionRequirement.objects.filter(episode=source).count(),
            0,
        )

    def test_beats_have_authored_player_resolution_text(self):
        from world.seeds.game_content.magic import _seed_hallowed_threshold_story
        from world.stories.models import Beat, Episode

        _seed_hallowed_threshold_story()
        source = Episode.objects.get(title="Stepping Into Light")
        for beat in Beat.objects.filter(episode=source):
            self.assertTrue(
                beat.player_resolution_text,
                f"Beat for {beat.required_condition_template.name} missing player_resolution_text",
            )

    def test_idempotent(self):
        from world.seeds.game_content.magic import _seed_hallowed_threshold_story
        from world.stories.models import (
            Beat,
            Chapter,
            Episode,
            Story,
            Transition,
            TransitionRequiredOutcome,
        )

        _seed_hallowed_threshold_story()
        snapshot = (
            Story.objects.count(),
            Chapter.objects.count(),
            Episode.objects.count(),
            Beat.objects.count(),
            Transition.objects.count(),
            TransitionRequiredOutcome.objects.count(),
        )
        _seed_hallowed_threshold_story()
        post = (
            Story.objects.count(),
            Chapter.objects.count(),
            Episode.objects.count(),
            Beat.objects.count(),
            Transition.objects.count(),
            TransitionRequiredOutcome.objects.count(),
        )
        self.assertEqual(snapshot, post)


@override_settings(SEED_SAMPLE_CONTENT=True)
class SeedStarterMagicStoryOrchestratorTests(TestCase):
    """Tests for seed_starter_magic_story() — Task 13g."""

    def test_orchestrator_calls_all_phases(self) -> None:
        """Verify all representative content from each phase is present after one call."""
        from evennia.objects.models import ObjectDB

        from world.achievements.models import Achievement
        from world.checks.models import CheckType
        from world.conditions.models import ConditionTemplate
        from world.magic.models.resonance_environment import (
            AffinityInteraction,
            ResonanceAlignmentBoonTier,
            ResonanceEnvironmentConfig,
        )
        from world.seeds.game_content.magic import (
            _seed_hallowed_achievement_bridge,
            _seed_hallowed_threshold_story,
            _seed_resonance_environment_rooms,
        )
        from world.stories.models import Story

        # The cascade rooms only seed when a Celestial and an Abyssal resonance
        # are authored (#2967) — stand in for the content repo.
        _author_stand_in_resonances()
        seed_starter_magic_story()
        # #2973: the cascade rooms (+ "Hallowed Rejection"), the achievement
        # bridge, and the Hallowed Threshold story left the production seeder
        # — this suite provisions them directly in its own setup, the way
        # lore-fixture content (or, for the story, a dedicated test fixture)
        # would.
        _seed_resonance_environment_rooms()
        _seed_hallowed_achievement_bridge()
        _seed_hallowed_threshold_story()

        # Spot-check that representative content from each phase is present.
        # Phase RC1: 9 directed AffinityInteraction rows + config singleton
        self.assertEqual(AffinityInteraction.objects.count(), 9)
        self.assertIsNotNone(ResonanceEnvironmentConfig.objects.filter(pk=1).first())
        # Phase B (rooms fixture) / T12: reaction + flavor conditions
        self.assertTrue(ConditionTemplate.objects.filter(name="Hallowed Rejection").exists())
        self.assertTrue(ConditionTemplate.objects.filter(name="Tempered Against Light").exists())
        # Phase C (achievement-bridge fixture): stat/achievement bridge
        self.assertTrue(Achievement.objects.filter(name="Hallowed-Hardened").exists())
        # Phase A: endure_hallowed_ground check type
        self.assertTrue(CheckType.objects.filter(name="endure_hallowed_ground").exists())
        # T12: OPPOSED pairs #4 and #7 have consequence pools wired
        from world.magic.models.affinity import Affinity

        abyssal = Affinity.objects.get(name="Abyssal")
        celestial = Affinity.objects.get(name="Celestial")
        primal = Affinity.objects.get(name="Primal")
        pair4 = AffinityInteraction.objects.get(
            source_affinity=abyssal, environment_affinity=celestial
        )
        pair7 = AffinityInteraction.objects.get(
            source_affinity=primal, environment_affinity=celestial
        )
        self.assertIsNotNone(pair4.consequence_pool_id, "Pair #4 must have a consequence_pool")
        self.assertIsNotNone(pair7.consequence_pool_id, "Pair #7 must have a consequence_pool")
        # T13: ALIGNED pair #5 has ≥2 ResonanceAlignmentBoonTier rows
        pair5 = AffinityInteraction.objects.get(
            source_affinity=abyssal, environment_affinity=abyssal
        )
        self.assertGreaterEqual(
            ResonanceAlignmentBoonTier.objects.filter(affinity_interaction=pair5).count(),
            2,
            "Pair #5 (ALIGNED Abyssal) must have ≥2 boon tiers",
        )
        # Removal assertions: old artifact templates must NOT exist
        self.assertFalse(
            ConditionTemplate.objects.filter(name="Magically Attuned").exists(),
            "Magically Attuned must not exist — removed in resonance core-service rework",
        )
        self.assertFalse(
            ConditionTemplate.objects.filter(name="Empowered by Resonant Ground").exists(),
            "Empowered by Resonant Ground must not exist — removed in core-service rework",
        )
        # Phase RC4 (rooms fixture): 3 cascade rooms
        self.assertEqual(
            ObjectDB.objects.filter(
                db_key__in=[
                    "The Hallowed Threshold (Low)",
                    "The Hallowed Threshold (High)",
                    "The Resonant Sanctum (Aligned)",
                ],
            ).count(),
            3,
        )
        # Phase F: story
        self.assertTrue(Story.objects.filter(title="The Hallowed Threshold").exists())

    def test_no_universal_resonance_flow_or_trigger_seeded(self) -> None:
        """After the master seed, no universal resonance FlowDefinition or TriggerDefinition
        exists — those were removed by the core-service rework (T11)."""
        from flows.models.flows import FlowDefinition
        from flows.models.triggers import TriggerDefinition

        seed_starter_magic_story()

        self.assertFalse(
            FlowDefinition.objects.filter(name__icontains="resonance environment").exists(),
            "Universal resonance FlowDefinition must not exist after T11 removal",
        )
        self.assertFalse(
            TriggerDefinition.objects.filter(name__icontains="resonance environment").exists(),
            "Universal resonance TriggerDefinition must not exist after T11 removal",
        )

    def test_orchestrator_idempotent(self) -> None:
        """Re-running on populated DB is a no-op for all relevant tables."""
        from world.achievements.models import (
            Achievement,
            AchievementStatRequirement,
            ConditionStatRule,
            StatDefinition,
        )
        from world.checks.models import CheckType
        from world.conditions.models import ConditionTemplate
        from world.locations.models import LocationValueModifier
        from world.magic.models.affinity import Affinity, Resonance
        from world.magic.models.resonance_environment import (
            AffinityInteraction,
            ResonanceAlignmentBoonTier,
            ResonanceEnvironmentConfig,
        )
        from world.stories.models import (
            Beat,
            Chapter,
            Episode,
            Story,
            Transition,
            TransitionRequiredOutcome,
        )
        from world.traits.models import ResultChart

        seed_starter_magic_story()
        snapshot = {
            "Affinity": Affinity.objects.count(),
            "Resonance": Resonance.objects.count(),
            "AffinityInteraction": AffinityInteraction.objects.count(),
            "ResonanceEnvironmentConfig": ResonanceEnvironmentConfig.objects.count(),
            "CheckType": CheckType.objects.count(),
            "ResultChart": ResultChart.objects.count(),
            "ConditionTemplate": ConditionTemplate.objects.count(),
            "ConditionStatRule": ConditionStatRule.objects.count(),
            "StatDefinition": StatDefinition.objects.count(),
            "Achievement": Achievement.objects.count(),
            "AchievementStatRequirement": AchievementStatRequirement.objects.count(),
            "ResonanceAlignmentBoonTier": ResonanceAlignmentBoonTier.objects.count(),
            "LocationValueModifier": LocationValueModifier.objects.count(),
            "Story": Story.objects.count(),
            "Chapter": Chapter.objects.count(),
            "Episode": Episode.objects.count(),
            "Beat": Beat.objects.count(),
            "Transition": Transition.objects.count(),
            "TransitionRequiredOutcome": TransitionRequiredOutcome.objects.count(),
        }

        seed_starter_magic_story()
        # Recompute counts and compare
        recount = {
            "Affinity": Affinity.objects.count(),
            "Resonance": Resonance.objects.count(),
            "AffinityInteraction": AffinityInteraction.objects.count(),
            "ResonanceEnvironmentConfig": ResonanceEnvironmentConfig.objects.count(),
            "CheckType": CheckType.objects.count(),
            "ResultChart": ResultChart.objects.count(),
            "ConditionTemplate": ConditionTemplate.objects.count(),
            "ConditionStatRule": ConditionStatRule.objects.count(),
            "StatDefinition": StatDefinition.objects.count(),
            "Achievement": Achievement.objects.count(),
            "AchievementStatRequirement": AchievementStatRequirement.objects.count(),
            "ResonanceAlignmentBoonTier": ResonanceAlignmentBoonTier.objects.count(),
            "LocationValueModifier": LocationValueModifier.objects.count(),
            "Story": Story.objects.count(),
            "Chapter": Chapter.objects.count(),
            "Episode": Episode.objects.count(),
            "Beat": Beat.objects.count(),
            "Transition": Transition.objects.count(),
            "TransitionRequiredOutcome": TransitionRequiredOutcome.objects.count(),
        }
        self.assertEqual(snapshot, recount)

    def test_orchestrator_preserves_edits(self) -> None:
        """Editing a seeded row and re-running the orchestrator leaves the edit intact.

        #2973: "Hallowed Rejection" left the orchestrator along with the rooms
        fixture that used to seed it; "Tempered Against Light" is still
        genuinely seeded by seed_starter_magic_story() itself (via
        _seed_resonance_environment_consequence_pools()), so it's the right
        marker for this test now.
        """
        from world.conditions.models import ConditionTemplate
        from world.seeds.game_content.magic import seed_starter_magic_story

        seed_starter_magic_story()
        marker = ConditionTemplate.objects.get(name="Tempered Against Light")
        marker.description = "edited by orchestrator idempotency test"
        marker.save()

        seed_starter_magic_story()
        marker.refresh_from_db()
        self.assertEqual(marker.description, "edited by orchestrator idempotency test")


@override_settings(SEED_SAMPLE_CONTENT=True)
class TestSeedMagicDevIncludesStarterMagicStory(TestCase):
    """Verify that seed_magic_dev() includes the magic-story slice's own content.

    #2973: the Hallowed Threshold Story itself is no longer part of this
    contract — it left seed_starter_magic_story() (and therefore
    seed_magic_dev()) as a test fixture with no production destination. See
    SeedHallowedThresholdStoryTests for its own direct-call coverage and
    SeedMagicDevStripsStandInsTests for the absence guard on a bare
    seed_magic_dev() run.
    """

    def test_seed_magic_dev_includes_starter_magic_story_content(self) -> None:
        """seed_magic_dev() should seed the reaction/backfire chain.

        #2973: "Hallowed Rejection" (the flavor marker seeded alongside the demo
        rooms) left the production seeder along with the rooms themselves — it's
        lore-repo content now, no longer part of this contract. The 5 reaction
        conditions the backfire pools need are still resolved here (by name, via
        authored_or_sample), so "Tempered Against Light" is still a valid proof
        that the chain runs end to end.
        """
        from world.conditions.models import ConditionTemplate
        from world.magic.models.resonance_environment import (
            AffinityInteraction,
            ResonanceAlignmentBoonTier,
        )

        seed_magic_dev()

        # Spot-check that the magic-story slice content is now seeded too.
        self.assertTrue(
            ConditionTemplate.objects.filter(name="Tempered Against Light").exists(),
            "seed_magic_dev() must resolve the reaction conditions the backfire pools need",
        )
        # T12: OPPOSED consequence pools wired for pairs #4 and #7
        from world.magic.models.affinity import Affinity

        abyssal = Affinity.objects.get(name="Abyssal")
        celestial = Affinity.objects.get(name="Celestial")
        pair4 = AffinityInteraction.objects.get(
            source_affinity=abyssal, environment_affinity=celestial
        )
        self.assertIsNotNone(
            pair4.consequence_pool_id,
            "seed_magic_dev() must wire consequence_pool for OPPOSED pair #4",
        )
        # T13: ALIGNED boon tiers seeded for pair #5
        pair5 = AffinityInteraction.objects.get(
            source_affinity=abyssal, environment_affinity=abyssal
        )
        self.assertGreaterEqual(
            ResonanceAlignmentBoonTier.objects.filter(affinity_interaction=pair5).count(),
            2,
            "seed_magic_dev() must seed ≥2 boon tiers for ALIGNED Abyssal pair",
        )

    def test_seed_magic_dev_remains_idempotent_with_story_slice(self) -> None:
        """Re-running seed_magic_dev() produces stable counts after wiring slice."""
        from world.conditions.models import ConditionTemplate

        seed_magic_dev()
        first_condition_count = ConditionTemplate.objects.count()

        seed_magic_dev()
        second_condition_count = ConditionTemplate.objects.count()

        self.assertEqual(
            first_condition_count,
            second_condition_count,
            "Condition counts must be stable across seed_magic_dev() runs",
        )


# ---------------------------------------------------------------------------
# RC1 — _seed_affinity_interactions() + _seed_resonance_environment_config()
# ---------------------------------------------------------------------------

# The 9 directed pairs from the spec, keyed (source_name, env_name).
_EXPECTED_INTERACTIONS: list[tuple[str, str, str, str, str, str]] = [
    # (source_name, env_name, valence, kind, aggressor, severity_multiplier)
    ("Celestial", "Celestial", "aligned", "amplify", "environment", "1.00"),
    ("Celestial", "Abyssal", "opposed", "reject", "environment", "1.00"),
    ("Celestial", "Primal", "opposed", "repel", "environment", "0.30"),
    ("Abyssal", "Celestial", "opposed", "reject", "environment", "1.00"),
    ("Abyssal", "Abyssal", "aligned", "amplify", "environment", "1.00"),
    ("Abyssal", "Primal", "opposed", "corrupt", "caster", "1.00"),
    ("Primal", "Celestial", "opposed", "reject", "environment", "1.00"),
    ("Primal", "Abyssal", "opposed", "corrupt", "environment", "1.00"),
    ("Primal", "Primal", "aligned", "amplify", "environment", "1.00"),
]


@override_settings(SEED_SAMPLE_CONTENT=True)
class SeedAffinityInteractionsTests(TestCase):
    """RC1: _seed_affinity_interactions() creates the 9 directed AffinityInteraction rows."""

    @classmethod
    def setUpTestData(cls) -> None:
        seed_canonical_affinities()
        _seed_affinity_interactions()

    def test_exactly_nine_rows_exist(self) -> None:
        from world.magic.models.resonance_environment import AffinityInteraction

        self.assertEqual(AffinityInteraction.objects.count(), 9)

    def test_each_row_has_correct_valence_kind_aggressor_multiplier(self) -> None:
        from decimal import Decimal

        from world.magic.models.affinity import Affinity
        from world.magic.models.resonance_environment import AffinityInteraction

        for src_name, env_name, valence, kind, aggressor, mult_str in _EXPECTED_INTERACTIONS:
            with self.subTest(source=src_name, env=env_name):
                src = Affinity.objects.get(name=src_name)
                env = Affinity.objects.get(name=env_name)
                row = AffinityInteraction.objects.get(
                    source_affinity=src,
                    environment_affinity=env,
                )
                self.assertEqual(row.valence, valence, f"{src_name}->{env_name} valence")
                self.assertEqual(row.kind, kind, f"{src_name}->{env_name} kind")
                self.assertEqual(row.aggressor, aggressor, f"{src_name}->{env_name} aggressor")
                self.assertEqual(
                    row.severity_multiplier,
                    Decimal(mult_str),
                    f"{src_name}->{env_name} severity_multiplier",
                )

    def test_idempotent(self) -> None:
        from world.magic.models.resonance_environment import AffinityInteraction

        count_before = AffinityInteraction.objects.count()
        _seed_affinity_interactions()
        self.assertEqual(AffinityInteraction.objects.count(), count_before)

    def test_idempotent_preserves_values(self) -> None:
        """Second call must not overwrite existing rows (get_or_create semantics)."""
        from decimal import Decimal

        from world.magic.models.affinity import Affinity
        from world.magic.models.resonance_environment import AffinityInteraction

        # Simulate a staff edit via bulk update (bypasses identity map).
        celestial = Affinity.objects.get(name="Celestial")
        primal = Affinity.objects.get(name="Primal")
        AffinityInteraction.objects.filter(
            source_affinity=celestial,
            environment_affinity=primal,
        ).update_with_reason(
            reason="test fixture: simulate stale row",
            severity_multiplier=Decimal("0.99"),
        )

        _seed_affinity_interactions()

        db_val = (
            AffinityInteraction.objects.filter(
                source_affinity=celestial,
                environment_affinity=primal,
            )
            .values("severity_multiplier")
            .get()
        )
        self.assertEqual(
            db_val["severity_multiplier"],
            Decimal("0.99"),
            "_seed_affinity_interactions() must not overwrite existing rows",
        )


class SeedResonanceEnvironmentConfigTests(TestCase):
    """RC1: _seed_resonance_environment_config() creates the pk=1 singleton."""

    def test_creates_singleton(self) -> None:
        from world.magic.models.resonance_environment import ResonanceEnvironmentConfig

        _seed_resonance_environment_config()
        self.assertEqual(ResonanceEnvironmentConfig.objects.count(), 1)
        cfg = ResonanceEnvironmentConfig.objects.get(pk=1)
        self.assertIsNotNone(cfg)

    def test_idempotent(self) -> None:
        from world.magic.models.resonance_environment import ResonanceEnvironmentConfig

        _seed_resonance_environment_config()
        _seed_resonance_environment_config()
        self.assertEqual(ResonanceEnvironmentConfig.objects.count(), 1)

    def test_singleton_pk_is_one(self) -> None:
        _seed_resonance_environment_config()
        from world.magic.models.resonance_environment import ResonanceEnvironmentConfig

        cfg = ResonanceEnvironmentConfig.objects.get()
        self.assertEqual(cfg.pk, 1)


@override_settings(SEED_SAMPLE_CONTENT=True)
class SeedMagicDevMagicChecksTests(TestCase):
    """#709: seed_magic_dev includes the magical check content."""

    def test_seed_magic_dev_includes_magic_check_content(self):
        result = seed_magic_dev()
        self.assertEqual(len(result.magic_checks.check_types), 6)
        # No ritual working skill is mapped, and the seed names none (#4547), so the
        # sanctum ritual configs wait for staff to map one.
        self.assertEqual(result.magic_checks.configs, {})

    def test_the_full_magic_seed_creates_and_weights_no_magic_skill(self):
        """No seeder names, creates or weights a skill for magic (#4547, ADR-4450)."""
        from web.admin.tuning.required_content import (
            _probe_check_types_weight_no_magic_skill,
        )
        from world.traits.models import Trait, TraitCategory, TraitType

        seed_magic_dev()

        magic_skill_traits = Trait.objects.filter(
            trait_type=TraitType.SKILL, category=TraitCategory.MAGIC
        )
        self.assertEqual(list(magic_skill_traits.values_list("name", flat=True)), [])
        self.assertTrue(_probe_check_types_weight_no_magic_skill().present)

    def test_with_ritual_working_mapped_the_sanctum_configs_are_written(self):
        from world.magic.factories import map_ritual_working_skill

        map_ritual_working_skill()
        result = seed_magic_dev()
        self.assertEqual(len(result.magic_checks.configs), 5)


class TestSeedMagicDevVariants(TestCase):
    """MagicContent.create_all() authors gift-technique variants (#1581).

    #2973: seed_magic_dev() no longer calls MagicContent.create_all() (the
    Social Arts Gift/Techniques/variants are content-repo rows now) — this
    suite calls the factory directly, same as the two pipeline suites that
    keep it as a test fixture.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        from world.seeds.game_content.magic import MagicContent

        cls.resonances = _author_stand_in_resonances()
        cls.magic_content = MagicContent.create_all()

    def test_seed_authors_gift_technique_variants(self):
        from world.magic.specialization.models import TechniqueVariant

        variants = TechniqueVariant.objects.all()
        self.assertTrue(variants.exists(), "dev seed authored no gift technique variants")
        authored = {resonance.pk for resonance in self.resonances}
        for v in variants:
            self.assertGreaterEqual(v.unlock_thread_level, 3)
            # The variant's resonance is an authored one. It is NOT checked
            # against the parent gift's supported set: since #2968 an empty set
            # means unrestricted, and the seeded "Social Arts" gift leaves it
            # empty rather than minting a resonance to put in it (#2967).
            self.assertIn(v.resonance_id, authored)


@override_settings(SEED_SAMPLE_CONTENT=True)
class SeedComboPaletteSlotTests(TestCase):
    """The seeded combo palette obeys the never-solo rule (#2051).

    The round scanner drops a combo with fewer than ``COMBO_MIN_SLOTS`` slots
    before it reads any declaration, so a seeded combo short of that is one no
    party is ever offered and nobody can discover.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        seed_combo_palette()

    @tag("regression")
    def test_twin_strike_seeds_a_slot_for_each_of_its_two_attackers(self) -> None:
        """Regression for #ISSUE_TBD. Twin Strike was seeded with one Attack slot.

        Its description says "Two attackers strike in perfect unison", so it
        needs two Ranged Attack slots, and no seeded combo may sit below the
        minimum the scanner and ``ComboDefinition.clean()`` both require.
        """
        twin_strike = ComboDefinition.objects.get(slug="twin-strike")
        self.assertEqual(
            list(
                twin_strike.slots.order_by("slot_number").values_list(
                    "slot_number", "required_action_type__name"
                )
            ),
            [(1, "Ranged Attack"), (2, "Ranged Attack")],
        )
        seeded = list(ComboDefinition.objects.order_by("slug"))
        self.assertEqual(len(seeded), 4)
        for combo in seeded:
            with self.subTest(combo=combo.slug):
                self.assertGreaterEqual(combo.slots.count(), COMBO_MIN_SLOTS)

    @tag("regression")
    def test_rerun_gives_an_earlier_one_slot_twin_strike_its_second_slot(self) -> None:
        """Regression for #ISSUE_TBD. A database seeded earlier holds the one-slot row.

        Running the seed again adds the missing second slot and leaves the
        first one as it was.
        """
        twin_strike = ComboDefinition.objects.get(slug="twin-strike")
        twin_strike.slots.exclude(slot_number=1).delete()
        first_slot_pk = twin_strike.slots.get().pk

        seed_combo_palette()

        self.assertEqual(
            list(twin_strike.slots.order_by("slot_number").values_list("slot_number", flat=True)),
            [1, 2],
        )
        self.assertEqual(twin_strike.slots.get(slot_number=1).pk, first_slot_pk)
