"""Tests for the required-content sentinel registry and collector (#3444)."""

from __future__ import annotations

from contextlib import contextmanager
from unittest import mock

from django.test import TestCase

from web.admin.tuning import required_content as rc
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.factories import CheckTypeFactory
from world.conditions.constants import BreakFreeMode
from world.conditions.factories import (
    ConditionCategoryFactory,
    ConditionCheckModifierFactory,
    ConditionStageFactory,
    ConditionTemplateFactory,
    SoulfrayTemplateFactory,
)
from world.game_clock.factories import GameClockFactory
from world.magic.constants import GiftKind
from world.magic.factories import ensure_soulfray_config
from world.magic.services.drift import get_drift_config
from world.seeds.modifier_values import seed_level_seam_tables, seed_pool_and_cap_lanes


def _dep(key: str, probe: rc.ContentProbe, tier: rc.DependencyTier) -> rc.ContentDependency:
    return rc.ContentDependency(
        key=key,
        label=f"label for {key}",
        tier=tier,
        consumer="world/example.py:1 example()",
        consequence="Example breaks.",
        probe=probe,
    )


def _probe_for(key: str) -> rc.ContentProbe:
    """The real declaration's own probe, by key - so a probe test always
    exercises the exact object shipped in `_declarations()`, not a
    hand-copied duplicate of its filter values."""
    return next(dep.probe for dep in rc._declarations() if dep.key == key)


class TestBuildRegistry(TestCase):
    def test_duplicate_key_rejected(self) -> None:
        probe = rc.AnyRowProbe(label="ConditionTemplate")
        deps = [
            _dep("dup", probe, rc.DependencyTier.REQUIRED),
            _dep("dup", probe, rc.DependencyTier.REQUIRED),
        ]
        with self.assertRaises(ValueError):
            rc.build_registry(deps)

    def test_distinct_keys_accepted(self) -> None:
        probe = rc.AnyRowProbe(label="ConditionTemplate")
        deps = [
            _dep("a", probe, rc.DependencyTier.REQUIRED),
            _dep("b", probe, rc.DependencyTier.TUNING),
        ]
        self.assertEqual(len(rc.build_registry(deps)), 2)


class TestNamedRowsProbe(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        ConditionTemplateFactory(name="Mounted")

    def test_present_when_row_exists(self) -> None:
        probe = rc.NamedRowsProbe(label="ConditionTemplate", names=("Mounted",))
        result = probe.resolve(frozenset({"Mounted"}))
        self.assertTrue(result.present)
        self.assertEqual(result.missing, ())

    def test_missing_names_reported(self) -> None:
        probe = rc.NamedRowsProbe(label="ConditionTemplate", names=("Mounted", "Unhorsed"))
        result = probe.resolve(frozenset({"Mounted"}))
        self.assertFalse(result.present)
        self.assertEqual(result.missing, ("Unhorsed",))

    def test_default_matching_is_case_sensitive(self) -> None:
        """Every consumer except ConditionTemplate resolves case-sensitively
        (#3444 final review item 3) - a probe that matched case-insensitively
        by default would report present for a row those consumers still can't
        find."""
        probe = rc.NamedRowsProbe(label="CheckType", names=("Tax Collection",))
        self.assertFalse(probe.resolve(frozenset({"tax collection"})).present)
        self.assertTrue(probe.resolve(frozenset({"Tax Collection"})).present)

    def test_case_insensitive_opt_in_matches_regardless_of_case(self) -> None:
        probe = rc.NamedRowsProbe(
            label="ConditionTemplate", names=("MOUNTED",), case_insensitive=True
        )
        self.assertTrue(probe.resolve(frozenset({"Mounted"})).present)


class TestCustomProbe(TestCase):
    def test_delegates_to_callable(self) -> None:
        probe = rc.CustomProbe(fn=lambda: rc.ProbeResult(present=False, detail="nope"))
        result = probe.resolve(None)
        self.assertFalse(result.present)
        self.assertEqual(result.detail, "nope")


class TestModelLabel(TestCase):
    """`model_label()` and `participates_in_name_batch()` on each probe kind.

    `collect_required_content` routes its batching grouping through these two
    methods rather than through `isinstance` + direct attribute access, so a
    regression in either would silently break batching with no other test
    catching it.
    """

    def test_named_rows_probe_reports_its_label_and_batches(self) -> None:
        probe = rc.NamedRowsProbe(label="ConditionTemplate", names=("Mounted",))
        self.assertEqual(probe.model_label(), "ConditionTemplate")
        self.assertTrue(probe.participates_in_name_batch())

    def test_any_row_probe_reports_its_label_but_does_not_batch(self) -> None:
        probe = rc.AnyRowProbe(label="LevelPowerConfig")
        self.assertEqual(probe.model_label(), "LevelPowerConfig")
        self.assertFalse(probe.participates_in_name_batch())

    def test_custom_probe_reports_no_label_and_does_not_batch(self) -> None:
        probe = rc.CustomProbe(fn=lambda: rc.ProbeResult(present=True))
        self.assertIsNone(probe.model_label())
        self.assertFalse(probe.participates_in_name_batch())

    def test_filtered_row_probe_reports_its_label_but_does_not_batch(self) -> None:
        probe = rc.FilteredRowProbe(
            label="ModifierTarget", filters=(("name", "x"),), absent_detail="missing"
        )
        self.assertEqual(probe.model_label(), "ModifierTarget")
        self.assertFalse(probe.participates_in_name_batch())


class TestDependencyAdminUrl(TestCase):
    """Each panel row links to the admin page where its rows are authored (#3831)."""

    @staticmethod
    def _row(probe: rc.ContentProbe, admin_model: str | None = None) -> rc.DependencyRow:
        dependency = rc.ContentDependency(
            key="linked",
            label="linked dependency",
            tier=rc.DependencyTier.TUNING,
            consumer="world/example.py:1 example()",
            consequence="Example breaks.",
            probe=probe,
            admin_model=admin_model,
        )
        return rc.DependencyRow(dependency=dependency, result=rc.ProbeResult(present=False))

    def test_links_the_probed_models_changelist(self) -> None:
        row = self._row(rc.AnyRowProbe(label="LevelPowerConfig"))
        self.assertEqual(row.admin_url, "/admin/arxii/levelpowerconfig/")

    def test_admin_model_names_the_page_for_a_custom_probe(self) -> None:
        probe = rc.CustomProbe(fn=lambda: rc.ProbeResult(present=True))
        row = self._row(probe, admin_model="LevelPowerConfig")
        self.assertEqual(row.admin_url, "/admin/arxii/levelpowerconfig/")

    def test_no_link_when_the_probe_names_no_model(self) -> None:
        row = self._row(rc.CustomProbe(fn=lambda: rc.ProbeResult(present=True)))
        self.assertIsNone(row.admin_url)

    def test_no_link_for_an_unknown_model(self) -> None:
        row = self._row(rc.AnyRowProbe(label="NoSuchModel"))
        self.assertIsNone(row.admin_url)


class TestFilteredRowProbe(TestCase):
    def test_present_when_the_compound_filter_matches(self) -> None:
        from world.mechanics.factories import ModifierCategoryFactory, ModifierTargetFactory

        travel_category = ModifierCategoryFactory(name="travel")
        ModifierTargetFactory(name="travel_speed", category=travel_category)
        probe = rc.FilteredRowProbe(
            label="ModifierTarget",
            filters=(("name", "travel_speed"), ("category__name", "travel")),
            absent_detail="No ModifierTarget 'travel_speed' row under category 'travel'.",
        )
        result = probe.resolve(None)
        self.assertTrue(result.present)
        self.assertEqual(result.detail, "")

    def test_missing_reports_the_configured_absent_detail(self) -> None:
        probe = rc.FilteredRowProbe(
            label="ModifierTarget", filters=(("name", "nonexistent"),), absent_detail="gone"
        )
        result = probe.resolve(None)
        self.assertFalse(result.present)
        self.assertEqual(result.detail, "gone")


class DeclarationPatchMixin:
    @contextmanager
    def patch_declarations(self, deps: tuple[rc.ContentDependency, ...]):
        with mock.patch.object(rc, "_declarations", return_value=deps):
            yield


class TestCollector(DeclarationPatchMixin, TestCase):
    """The collector must batch per model, not per declaration."""

    @classmethod
    def setUpTestData(cls) -> None:
        ConditionTemplateFactory(name="Mounted")

    def test_snapshot_separates_tiers_and_presence(self) -> None:
        deps = (
            _dep(
                "present-required",
                rc.NamedRowsProbe(label="ConditionTemplate", names=("Mounted",)),
                rc.DependencyTier.REQUIRED,
            ),
            _dep(
                "missing-required",
                rc.NamedRowsProbe(label="ConditionTemplate", names=("Nonexistent",)),
                rc.DependencyTier.REQUIRED,
            ),
            _dep(
                "missing-tuning",
                rc.AnyRowProbe(label="LevelPowerConfig"),
                rc.DependencyTier.TUNING,
            ),
        )
        with self.patch_declarations(deps):
            snapshot = rc.collect_required_content()
        self.assertEqual(
            [r.dependency.key for r in snapshot.missing_required], ["missing-required"]
        )
        self.assertEqual(
            [r.dependency.key for r in snapshot.present_required], ["present-required"]
        )
        self.assertEqual([r.dependency.key for r in snapshot.missing_tuning], ["missing-tuning"])

    def test_named_probes_batch_to_one_query_per_model(self) -> None:
        deps = tuple(
            _dep(
                f"cond-{index}",
                rc.NamedRowsProbe(label="ConditionTemplate", names=(f"Name {index}",)),
                rc.DependencyTier.REQUIRED,
            )
            for index in range(6)
        )
        with self.patch_declarations(deps):
            # One SELECT for the single distinct model label, regardless of
            # how many declarations name it.
            with self.assertNumQueries(1):
                rc.collect_required_content()


class TestRealDeclarations(TestCase):
    """The shipped declaration table is well-formed and probes resolve."""

    def test_keys_are_unique(self) -> None:
        # build_registry raises on a duplicate key.
        registry = rc.build_registry(rc._declarations())
        self.assertEqual(len(registry), len(rc._declarations()))

    def test_every_declaration_is_populated(self) -> None:
        for dep in rc._declarations():
            with self.subTest(key=dep.key):
                self.assertTrue(dep.key)
                self.assertTrue(dep.label)
                self.assertTrue(dep.consumer)
                self.assertTrue(dep.consequence)
                self.assertIn(dep.tier, (rc.DependencyTier.REQUIRED, rc.DependencyTier.TUNING))

    def test_both_tiers_are_represented(self) -> None:
        tiers = {dep.tier for dep in rc._declarations()}
        self.assertEqual(tiers, {rc.DependencyTier.REQUIRED, rc.DependencyTier.TUNING})

    def test_label_names_the_dependency_not_its_model(self) -> None:
        """`label` is a human phrase, never equal to the probe's `model_label()`.

        The panel renders `dependency.label` as its only "Dependency" column
        (#3444 final review item 5) - a label that just repeats the model name
        is indistinguishable from every other declaration on the same model.
        """
        for dep in rc._declarations():
            with self.subTest(key=dep.key):
                self.assertNotEqual(dep.label, dep.probe.model_label())

    def test_base_model_account_rows_are_a_required_dependency(self) -> None:
        """An account whose typeclass path is the base AccountDB model 500s every persona-aware
        endpoint (Sentry ARX2-8). Django's ``create_superuser`` still makes them,
        so the ops panel has to say so rather than let the next one surface as a
        Sentry issue."""
        from evennia.accounts.models import AccountDB

        dep = next(d for d in rc._declarations() if d.key == "typeclassed-accounts")
        self.assertEqual(dep.tier, rc.DependencyTier.REQUIRED)
        self.assertTrue(dep.probe.resolve(None).present)
        AccountDB.objects.create_superuser("rc_base_root", "rcbase@example.com", "pw-123456")
        result = dep.probe.resolve(None)
        self.assertFalse(result.present)
        self.assertIn("rc_base_root", result.detail)

    def test_a_repointed_row_with_no_cmdset_is_still_reported(self) -> None:
        """The old hand repair (#3596) fixed the typeclass path and nothing else: the row
        passed this probe while having zero commands (#3812). Both symptoms are flagged,
        and the detail names the heal rather than the ``.update()`` that caused it."""
        from django.conf import settings
        from evennia.accounts.models import AccountDB

        dep = next(d for d in rc._declarations() if d.key == "typeclassed-accounts")
        AccountDB.objects.create_superuser("rc_repointed", "rcrep@example.com", "pw-123456")
        AccountDB.objects.filter(username="rc_repointed").update(
            db_typeclass_path=settings.BASE_ACCOUNT_TYPECLASS
        )
        AccountDB.flush_instance_cache()

        result = dep.probe.resolve(None)

        self.assertFalse(result.present)
        self.assertIn("rc_repointed", result.detail)
        self.assertIn("heal_account_setup", result.detail)
        self.assertNotIn(".update(", result.detail)

    def test_mfa_secrets_key_probe_reports_a_key_that_cannot_decrypt(self) -> None:
        """A rotated-without-re-encrypt key locks every 2FA user out (#3591, ADR-0267)."""
        from allauth.mfa.models import Authenticator
        from cryptography.fernet import Fernet
        from django.test import override_settings

        from evennia_extensions.factories import AccountFactory
        from evennia_extensions.mfa_adapter import ArxMFAAdapter

        dep = next(d for d in rc._declarations() if d.key == "mfa-secrets-key")
        self.assertEqual(dep.tier, rc.DependencyTier.REQUIRED)
        # No rows yet: a parseable key is enough.
        self.assertTrue(dep.probe.resolve(None).present)
        account = AccountFactory(username="rc_mfa_user")
        Authenticator.objects.create(
            user=account,
            type=Authenticator.Type.TOTP,
            data={"secret": ArxMFAAdapter().encrypt("JBSWY3DPEHPK3PXP")},
        )
        self.assertTrue(dep.probe.resolve(None).present)
        with override_settings(MFA_SECRETS_KEY=Fernet.generate_key().decode()):
            result = dep.probe.resolve(None)
        self.assertFalse(result.present)
        self.assertIn("MFA_SECRETS_KEY", result.detail)
        with override_settings(MFA_SECRETS_KEY="not-a-key"):
            self.assertFalse(dep.probe.resolve(None).present)

    def test_game_clock_singleton_is_a_required_dependency(self) -> None:
        """An unset clock 503s `GET /api/clock/` and blanks every IC-date reader.

        Seen on play.arx2.com 2026-09-02: the Hall's Time plate fell back to
        "frozen" and nothing on the ops dashboard said why.
        """
        dep = next(d for d in rc._declarations() if d.key == "game-clock")
        self.assertEqual(dep.tier, rc.DependencyTier.REQUIRED)
        self.assertIsInstance(dep.probe, rc.AnyRowProbe)
        self.assertEqual(dep.probe.model_label(), "GameClock")
        # Break the invariant and watch the probe say so, then seed and watch it clear.
        self.assertFalse(dep.probe.resolve(None).present)
        GameClockFactory()
        self.assertTrue(dep.probe.resolve(None).present)

    def test_legend_level_calibration_is_a_required_dependency(self) -> None:
        """An empty calibration table 500s the Rite of Honors (#3480, #3466)."""
        from world.societies.factories import LegendLevelCalibrationFactory

        dep = next(d for d in rc._declarations() if d.key == "legend-level-calibration")
        self.assertEqual(dep.tier, rc.DependencyTier.REQUIRED)
        self.assertIsInstance(dep.probe, rc.AnyRowProbe)
        self.assertEqual(dep.probe.model_label(), "LegendLevelCalibration")
        self.assertFalse(dep.probe.resolve(None).present)
        LegendLevelCalibrationFactory()
        self.assertTrue(dep.probe.resolve(None).present)

    def test_active_beginning_without_upbringing_is_reported(self) -> None:
        """A Beginning with no active Upbringing strands a player in Lineage (#3617)."""
        from world.character_creation.factories import BeginningsFactory, OriginTemplateFactory

        lonely = BeginningsFactory(name="Lonely")
        key = "character_creation.beginnings_have_upbringing"
        dep = next(d for d in rc._declarations() if d.key == key)
        result = dep.probe.resolve(None)
        self.assertFalse(result.present)
        self.assertIn("Lonely", result.missing)

        OriginTemplateFactory(beginning=lonely)
        result = dep.probe.resolve(None)
        self.assertNotIn("Lonely", result.missing)

    def test_collector_runs_against_the_real_table(self) -> None:
        snapshot = rc.collect_required_content()
        total = (
            len(snapshot.missing_required)
            + len(snapshot.present_required)
            + len(snapshot.missing_tuning)
            + len(snapshot.present_tuning)
        )
        self.assertEqual(total, len(rc._declarations()))


class TestSoulfrayStagePoolProbe(TestCase):
    """A stage counts as missing with no pool OR a pool that draws nothing (#4089)."""

    @classmethod
    def setUpTestData(cls) -> None:
        from world.conditions.factories import ConditionStageFactory

        cls.template = SoulfrayTemplateFactory()
        ensure_soulfray_config()
        cls.stage = ConditionStageFactory(
            condition=cls.template, stage_order=1, name="Fraying", severity_threshold=1
        )

    def test_missing_when_a_stage_has_no_pool(self) -> None:
        result = rc._probe_soulfray_stage_pools()
        self.assertFalse(result.present)
        self.assertEqual(result.missing, ("Fraying",))

    def test_missing_when_a_stages_pool_is_empty(self) -> None:
        from actions.factories import ConsequencePoolFactory

        self.stage.consequence_pool = ConsequencePoolFactory()
        self.stage.save(update_fields=["consequence_pool"])
        result = rc._probe_soulfray_stage_pools()
        self.assertFalse(result.present)
        self.assertIn("a pool with no consequences in it", result.detail)

    def test_missing_when_the_child_excludes_every_parent_row(self) -> None:
        from actions.factories import ConsequencePoolEntryFactory, ConsequencePoolFactory

        parent = ConsequencePoolFactory()
        entry = ConsequencePoolEntryFactory(pool=parent)
        child = ConsequencePoolFactory(parent=parent)
        ConsequencePoolEntryFactory(pool=child, consequence=entry.consequence, is_excluded=True)
        self.stage.consequence_pool = child
        self.stage.save(update_fields=["consequence_pool"])
        self.assertFalse(rc._probe_soulfray_stage_pools().present)

    def test_present_when_every_stage_draws_something(self) -> None:
        from actions.factories import ConsequencePoolEntryFactory

        entry = ConsequencePoolEntryFactory()
        self.stage.consequence_pool = entry.pool
        self.stage.save(update_fields=["consequence_pool"])
        self.assertTrue(rc._probe_soulfray_stage_pools().present)

    def test_missing_when_soulfray_has_no_stages(self) -> None:
        from world.conditions.models import ConditionStage

        ConditionStage.objects.filter(pk=self.stage.pk).delete()
        self.assertFalse(rc._probe_soulfray_stage_pools().present)


class TestSoulfrayDeathRiskProbe(TestCase):
    """Some Soulfray stage's effective pool holds a character_loss row (#4089)."""

    @classmethod
    def setUpTestData(cls) -> None:
        from actions.factories import ConsequencePoolEntryFactory, ConsequencePoolFactory
        from world.conditions.factories import ConditionStageFactory

        template = SoulfrayTemplateFactory()
        ensure_soulfray_config()
        cls.parent = ConsequencePoolFactory(name="Soulfray - common")
        cls.pool = ConsequencePoolFactory(name="Soulfray - Unravelling", parent=cls.parent)
        ConsequencePoolEntryFactory(pool=cls.pool)
        ConditionStageFactory(
            condition=template,
            stage_order=5,
            name="Unravelling",
            severity_threshold=66,
            consequence_pool=cls.pool,
        )

    def test_missing_when_no_row_can_kill(self) -> None:
        result = rc._probe_soulfray_death_risk()
        self.assertFalse(result.present)
        self.assertIn("Can kill", result.detail)

    def test_present_when_a_stage_pool_holds_a_lethal_row(self) -> None:
        from actions.factories import ConsequencePoolEntryFactory
        from world.checks.factories import ConsequenceFactory

        ConsequencePoolEntryFactory(
            pool=self.pool, consequence=ConsequenceFactory(character_loss=True)
        )
        self.assertTrue(rc._probe_soulfray_death_risk().present)

    def test_present_when_the_lethal_row_comes_from_the_parent_pool(self) -> None:
        from actions.factories import ConsequencePoolEntryFactory
        from world.checks.factories import ConsequenceFactory

        ConsequencePoolEntryFactory(
            pool=self.parent, consequence=ConsequenceFactory(character_loss=True)
        )
        self.assertTrue(rc._probe_soulfray_death_risk().present)

    def test_declared_as_required(self) -> None:
        dependency = next(d for d in rc._declarations() if d.key == "soulfray-death-risk")
        self.assertEqual(dependency.tier, rc.DependencyTier.REQUIRED)
        self.assertEqual(dependency.label, "Some Soulfray stage can kill")


class TestSoulfrayRowsLinkToTheBuilder(TestCase):
    """Both Soulfray rows link into the Soulfray Stage Builder (#4089)."""

    @classmethod
    def setUpTestData(cls) -> None:
        from web.admin.tests.soulfray_ladder import build_ladder

        cls.ladder = build_ladder()

    @staticmethod
    def _row(key: str) -> rc.DependencyRow:
        dependency = next(d for d in rc._declarations() if d.key == key)
        return rc.DependencyRow(dependency=dependency, result=dependency.probe.resolve(None))

    def test_pools_row_opens_the_first_stage_missing_a_pool(self) -> None:
        from django.urls import reverse

        self.assertEqual(
            self._row("soulfray-stage-pools").admin_url,
            reverse("admin_soulfray_builder", args=[self.ladder.stages[0].pk]),
        )

    def test_death_risk_row_opens_the_builder(self) -> None:
        from django.urls import reverse

        self.assertEqual(
            self._row("soulfray-death-risk").admin_url, reverse("admin_soulfray_builder_index")
        )


def _designate_surrounded(template) -> None:
    """Set the Surrounded designation on the vitals config (#4739)."""
    from world.vitals.models import VitalsConsequenceConfig

    config, _ = VitalsConsequenceConfig.objects.get_or_create(pk=1)
    config.surrounded_condition = template
    config.save()


class TestSurroundedConditionBundleProbe(TestCase):
    """All three rows are required - a check on the template alone is the exact
    false green #3444 final review item 2 flagged. The template is the one the
    vitals config designates (#4739), never one found by name."""

    def test_missing_when_only_the_template_exists(self) -> None:
        _designate_surrounded(ConditionTemplateFactory())
        result = rc._probe_surrounded_condition_bundle()
        self.assertFalse(result.present)
        self.assertTrue(any("ConsequencePool" in m for m in result.missing))
        self.assertTrue(any("ConditionStage" in m for m in result.missing))

    def test_missing_when_the_designation_is_unset(self) -> None:
        """A template named Surrounded does not count until staff designate it."""
        from actions.factories import ConsequencePoolFactory
        from world.conditions.constants import SURROUNDED_SEED_TEMPLATE_NAME
        from world.vitals.constants import POOL_SURROUNDED_ENTRY

        template = ConditionTemplateFactory(name=SURROUNDED_SEED_TEMPLATE_NAME)
        ConditionStageFactory(condition=template, stage_order=1)
        ConsequencePoolFactory(name=POOL_SURROUNDED_ENTRY)
        result = rc._probe_surrounded_condition_bundle()
        self.assertFalse(result.present)
        self.assertTrue(any("surrounded condition (unset)" in m for m in result.missing))

    def test_missing_when_the_pool_is_absent(self) -> None:
        template = ConditionTemplateFactory()
        ConditionStageFactory(condition=template, stage_order=1)
        _designate_surrounded(template)
        result = rc._probe_surrounded_condition_bundle()
        self.assertFalse(result.present)
        self.assertTrue(any("ConsequencePool" in m for m in result.missing))

    def test_missing_when_the_entry_stage_is_absent(self) -> None:
        from actions.factories import ConsequencePoolFactory
        from world.vitals.constants import POOL_SURROUNDED_ENTRY

        _designate_surrounded(ConditionTemplateFactory())
        ConsequencePoolFactory(name=POOL_SURROUNDED_ENTRY)
        result = rc._probe_surrounded_condition_bundle()
        self.assertFalse(result.present)
        self.assertTrue(any("ConditionStage" in m for m in result.missing))

    def test_missing_when_the_pool_name_is_wrong_case(self) -> None:
        """The call site compares `p.name == POOL_SURROUNDED_ENTRY` case-
        sensitively - a differently-cased pool name is a real miss, not a
        false red."""
        from actions.factories import ConsequencePoolFactory
        from world.vitals.constants import POOL_SURROUNDED_ENTRY

        template = ConditionTemplateFactory()
        ConditionStageFactory(condition=template, stage_order=1)
        _designate_surrounded(template)
        ConsequencePoolFactory(name=POOL_SURROUNDED_ENTRY.title())
        result = rc._probe_surrounded_condition_bundle()
        self.assertFalse(result.present)

    def test_present_when_all_three_rows_exist(self) -> None:
        from actions.factories import ConsequencePoolFactory
        from world.vitals.constants import POOL_SURROUNDED_ENTRY

        template = ConditionTemplateFactory(name="Hemmed In")
        ConditionStageFactory(condition=template, stage_order=1)
        _designate_surrounded(template)
        ConsequencePoolFactory(name=POOL_SURROUNDED_ENTRY)
        result = rc._probe_surrounded_condition_bundle()
        self.assertTrue(result.present)
        self.assertEqual(result.missing, ())


class TestEscalationCurveProbe(TestCase):
    def test_missing_with_no_rows(self) -> None:
        self.assertFalse(rc._probe_escalation_curves().present)

    def test_missing_when_only_one_of_five_levels_is_covered(self) -> None:
        """The partial-coverage case: this is the direction #3444 final review
        item 1 flagged as a false green - one covered stakes level must not
        report present for the other four."""
        from world.combat.constants import StakesLevel
        from world.combat.factories import EscalationCurveFactory
        from world.combat.models import StakesEscalationModifier

        curve = EscalationCurveFactory()
        StakesEscalationModifier.objects.create(stakes_level=StakesLevel.LOCAL, default_curve=curve)
        result = rc._probe_escalation_curves()
        self.assertFalse(result.present)
        self.assertIn(StakesLevel.WORLD, result.missing)
        self.assertNotIn(StakesLevel.LOCAL, result.missing)

    def test_present_when_every_level_has_a_default_curve(self) -> None:
        from world.combat.constants import StakesLevel
        from world.combat.factories import EscalationCurveFactory
        from world.combat.models import StakesEscalationModifier

        for level in StakesLevel.values:
            StakesEscalationModifier.objects.create(
                stakes_level=level, default_curve=EscalationCurveFactory()
            )
        result = rc._probe_escalation_curves()
        self.assertTrue(result.present)
        self.assertEqual(result.missing, ())


class TestAudereMajoraThresholdsProbe(TestCase):
    """Both directions: any boundary level missing must flip the probe."""

    def test_missing_when_a_boundary_level_is_absent(self) -> None:
        from world.magic.factories import ensure_audere_majora_threshold

        ensure_audere_majora_threshold(boundary_level=5)
        ensure_audere_majora_threshold(boundary_level=10)
        ensure_audere_majora_threshold(boundary_level=15)
        # boundary_level=20 deliberately left absent.
        result = rc._probe_audere_majora_thresholds()
        self.assertFalse(result.present)
        self.assertIn("20", result.missing)

    def test_present_when_all_four_boundary_levels_exist(self) -> None:
        from world.magic.factories import ensure_audere_majora_threshold

        for level in (5, 10, 15, 20):
            ensure_audere_majora_threshold(boundary_level=level)
        result = rc._probe_audere_majora_thresholds()
        self.assertTrue(result.present)
        self.assertEqual(result.missing, ())


class TestSpectacleReactionLinesProbe(TestCase):
    """Every reaction needs a non-blank generic line (#4147)."""

    def test_missing_when_no_lines_exist(self) -> None:
        result = rc._probe_spectacle_reaction_lines()
        self.assertFalse(result.present)
        self.assertEqual(set(result.missing), {"Shaken", "Faltering", "Broken", "Heartened"})

    def test_missing_names_only_uncovered_reactions_and_ignores_specific_rows(self) -> None:
        from world.combat.constants import SpectacleKind, SpectacleReaction
        from world.combat.factories import SpectacleReactionLineFactory

        for reaction in (SpectacleReaction.SHAKEN, SpectacleReaction.FALTERING):
            SpectacleReactionLineFactory(reaction=reaction)
        # A kind-specific row and a blank-text row do not cover their reactions.
        SpectacleReactionLineFactory(reaction=SpectacleReaction.BROKEN, kind=SpectacleKind.ULTIMATE)
        SpectacleReactionLineFactory(reaction=SpectacleReaction.HEARTENED, text="  ")
        result = rc._probe_spectacle_reaction_lines()
        self.assertFalse(result.present)
        self.assertEqual(set(result.missing), {"Broken", "Heartened"})

    def test_present_when_every_reaction_has_a_generic_line(self) -> None:
        from world.combat.constants import SpectacleReaction
        from world.combat.factories import SpectacleReactionLineFactory

        for reaction in SpectacleReaction.values:
            SpectacleReactionLineFactory(reaction=reaction)
        result = rc._probe_spectacle_reaction_lines()
        self.assertTrue(result.present)
        self.assertEqual(result.missing, ())


class TestEncounterOutcomeMappingsProbe(TestCase):
    """Every EncounterOutcome x RiskLevel pair must have a mapping row (#3559, #3565).

    VICTORY/DEFEAT grade a story beat; FLED/ABANDONED grade a scenario
    ENCOUNTER option's route instead (#3565) - the probe covers all four
    values either way.
    """

    def test_missing_when_one_pair_is_absent(self) -> None:
        from world.combat.constants import EncounterOutcome, RiskLevel
        from world.combat.models import EncounterOutcomeMapping
        from world.traits.models import CheckOutcome

        tier = CheckOutcome.objects.create(name="Missing Pair Tier", success_level=1)
        for outcome in EncounterOutcome.values:
            for risk in RiskLevel.values:
                if outcome == EncounterOutcome.DEFEAT and risk == RiskLevel.LETHAL:
                    continue  # deliberately left absent
                EncounterOutcomeMapping.objects.create(
                    outcome=outcome, risk_level=risk, check_outcome=tier
                )
        result = rc._probe_encounter_outcome_mappings()
        self.assertFalse(result.present)
        self.assertIn("defeat/lethal", result.missing)

    def test_present_when_every_pair_is_covered(self) -> None:
        from world.combat.constants import EncounterOutcome, RiskLevel
        from world.combat.models import EncounterOutcomeMapping
        from world.traits.models import CheckOutcome

        tier = CheckOutcome.objects.create(name="Complete Pair Tier", success_level=1)
        for outcome in EncounterOutcome.values:
            for risk in RiskLevel.values:
                EncounterOutcomeMapping.objects.create(
                    outcome=outcome, risk_level=risk, check_outcome=tier
                )
        result = rc._probe_encounter_outcome_mappings()
        self.assertTrue(result.present)
        self.assertEqual(result.missing, ())


class TestBattleOutcomeMappingsProbe(TestCase):
    """Every BattleOutcome except UNRESOLVED must have a mapping row (#3559)."""

    def test_missing_when_one_outcome_is_absent(self) -> None:
        from world.battles.constants import BattleOutcome
        from world.battles.models import BattleOutcomeMapping
        from world.traits.models import CheckOutcome

        tier = CheckOutcome.objects.create(name="Missing Outcome Tier", success_level=1)
        for outcome in BattleOutcome.values:
            if outcome in (BattleOutcome.UNRESOLVED, BattleOutcome.DEFENDER_DECISIVE):
                continue  # UNRESOLVED is never graded; DEFENDER_DECISIVE deliberately absent
            BattleOutcomeMapping.objects.create(outcome=outcome, check_outcome=tier)
        result = rc._probe_battle_outcome_mappings()
        self.assertFalse(result.present)
        self.assertIn(BattleOutcome.DEFENDER_DECISIVE, result.missing)

    def test_present_when_every_resolved_outcome_is_covered(self) -> None:
        from world.battles.constants import BattleOutcome
        from world.battles.models import BattleOutcomeMapping
        from world.traits.models import CheckOutcome

        tier = CheckOutcome.objects.create(name="Complete Outcome Tier", success_level=1)
        for outcome in BattleOutcome.values:
            if outcome == BattleOutcome.UNRESOLVED:
                continue
            BattleOutcomeMapping.objects.create(outcome=outcome, check_outcome=tier)
        result = rc._probe_battle_outcome_mappings()
        self.assertTrue(result.present)
        self.assertEqual(result.missing, ())


class TestCapabilityBridgesProbe(TestCase):
    """Patches build_capability_power_panel per the brief - no real corpus needed."""

    def test_missing_when_the_zero_bucket_is_non_empty(self) -> None:
        panel = mock.Mock(zero_bucket=["Some Capability"])
        with mock.patch(
            "web.admin.tuning.capability_power_analytics.build_capability_power_panel",
            return_value=panel,
        ):
            result = rc._probe_capability_bridges()
        self.assertFalse(result.present)

    def test_present_when_the_zero_bucket_is_empty(self) -> None:
        panel = mock.Mock(zero_bucket=[])
        with mock.patch(
            "web.admin.tuning.capability_power_analytics.build_capability_power_panel",
            return_value=panel,
        ):
            result = rc._probe_capability_bridges()
        self.assertTrue(result.present)


class TestTravelSpeedModifierTargetProbe(TestCase):
    """A row named right but filed under the wrong category must report missing."""

    def test_missing_when_the_category_is_wrong(self) -> None:
        from world.mechanics.factories import ModifierCategoryFactory, ModifierTargetFactory

        wrong_category = ModifierCategoryFactory(name="combat")
        ModifierTargetFactory(name="travel_speed", category=wrong_category)
        result = _probe_for("travel-speed-modifier-target").resolve(None)
        self.assertFalse(result.present)

    def test_present_when_the_category_matches(self) -> None:
        from world.mechanics.factories import ModifierCategoryFactory, ModifierTargetFactory

        travel_category = ModifierCategoryFactory(name="travel")
        ModifierTargetFactory(name="travel_speed", category=travel_category)
        result = _probe_for("travel-speed-modifier-target").resolve(None)
        self.assertTrue(result.present)


class TestGossipCheckTypeProbe(TestCase):
    """A Gossip CheckType filed under the wrong category must report missing."""

    def test_missing_when_the_category_is_wrong(self) -> None:
        from world.checks.factories import CheckCategoryFactory, CheckTypeFactory
        from world.secrets.constants import GOSSIP_CHECK_TYPE_NAME

        wrong_category = CheckCategoryFactory(name="Combat")
        CheckTypeFactory(name=GOSSIP_CHECK_TYPE_NAME, category=wrong_category)
        result = _probe_for("gossip-check-type").resolve(None)
        self.assertFalse(result.present)

    def test_present_when_the_category_matches(self) -> None:
        from world.checks.factories import CheckCategoryFactory, CheckTypeFactory
        from world.secrets.constants import GOSSIP_CHECK_TYPE_NAME

        social_category = CheckCategoryFactory(name="Social")
        CheckTypeFactory(name=GOSSIP_CHECK_TYPE_NAME, category=social_category)
        result = _probe_for("gossip-check-type").resolve(None)
        self.assertTrue(result.present)


class TestGossipSpecializationProbe(TestCase):
    """A Gossip Specialization filed under the wrong parent skill must report missing."""

    def test_missing_when_the_parent_skill_trait_is_wrong(self) -> None:
        from world.skills.factories import SkillFactory, SpecializationFactory

        wrong_skill = SkillFactory(name="Deception")
        SpecializationFactory(name="Gossip", parent_skill=wrong_skill)
        result = _probe_for("gossip-specialization").resolve(None)
        self.assertFalse(result.present)

    def test_present_when_the_parent_skill_trait_matches(self) -> None:
        from world.skills.factories import SkillFactory, SpecializationFactory

        persuasion_skill = SkillFactory(name="Persuasion")
        SpecializationFactory(name="Gossip", parent_skill=persuasion_skill)
        result = _probe_for("gossip-specialization").resolve(None)
        self.assertTrue(result.present)


class TestWillpowerStatTraitProbe(TestCase):
    """A willpower Trait of the wrong trait_type must report missing."""

    def test_missing_when_the_trait_type_is_wrong(self) -> None:
        from world.traits.factories import TraitFactory
        from world.traits.models import TraitType

        TraitFactory(name="willpower", trait_type=TraitType.SKILL)
        result = _probe_for("willpower-stat-trait").resolve(None)
        self.assertFalse(result.present)

    def test_present_when_the_trait_type_matches(self) -> None:
        from world.traits.factories import TraitFactory
        from world.traits.models import TraitType

        TraitFactory(name="willpower", trait_type=TraitType.STAT)
        result = _probe_for("willpower-stat-trait").resolve(None)
        self.assertTrue(result.present)


class TestAntagonismSocialConsentCategoryProbe(TestCase):
    """A row named 'All Antagonism' under the wrong key must report missing (key, not name)."""

    def test_missing_when_the_key_is_wrong(self) -> None:
        from world.consent.factories import SocialConsentCategoryFactory

        SocialConsentCategoryFactory(key="hostile", name="All Antagonism")
        result = _probe_for("antagonism-social-consent-category").resolve(None)
        self.assertFalse(result.present)

    def test_present_when_the_key_matches(self) -> None:
        from world.consent.factories import SocialConsentCategoryFactory

        SocialConsentCategoryFactory(key="antagonism", name="All Antagonism")
        result = _probe_for("antagonism-social-consent-category").resolve(None)
        self.assertTrue(result.present)

    def test_present_when_the_key_differs_only_by_case(self) -> None:
        """`get_by_natural_key` casefolds text natural-key components
        (`core/natural_keys.py`) - an exact `key="hostile"` filter would be a
        false RED for a row the game's own lookup resolves fine (#3444 final
        review item 3)."""
        from world.consent.factories import SocialConsentCategoryFactory

        SocialConsentCategoryFactory(key="Antagonism", name="All Antagonism")
        result = _probe_for("antagonism-social-consent-category").resolve(None)
        self.assertTrue(result.present)


class TestRequiredContentFragmentView(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        from evennia.accounts.models import AccountDB

        cls.super = AccountDB.objects.create_superuser("rcroot", "rcroot@example.com", "pw-123456")
        cls.staff = AccountDB.objects.create_user("rcstaff", "rcs@example.com", "pw-123456")
        cls.staff.is_staff = True
        cls.staff.save()

    def test_anonymous_redirected(self) -> None:
        from django.urls import reverse

        resp = self.client.get(reverse("admin_ops_required_content"))
        self.assertEqual(resp.status_code, 302)

    def test_staff_non_superuser_forbidden(self) -> None:
        from django.urls import reverse

        self.client.force_login(self.staff)
        resp = self.client.get(reverse("admin_ops_required_content"))
        self.assertEqual(resp.status_code, 403)

    def test_superuser_gets_panel(self) -> None:
        from django.urls import reverse

        self.client.force_login(self.super)
        resp = self.client.get(reverse("admin_ops_required_content"))
        self.assertEqual(resp.status_code, 200)

    def test_the_claimable_titles_row_says_define_a_house(self) -> None:
        """#4982: staff read 'defining a house', never 'house founding'."""
        from django.urls import reverse

        self.client.force_login(self.super)
        page = self.client.get(reverse("admin_ops_required_content")).content.decode()
        self.assertIn("Claimable titles for defining a house", page)
        self.assertNotIn("house founding", page)

    def test_ops_dashboard_includes_the_panel_section(self) -> None:
        from django.urls import reverse

        self.client.force_login(self.super)
        resp = self.client.get(reverse("admin_ops"))
        self.assertIn('id="panel-ops-required-content"', resp.content.decode())


class TestRequiredContentPanelRendersDependencyDetail(DeclarationPatchMixin, TestCase):
    """The panel must render consequence/consumer/missing text, not just a label.

    A test that only checks the label would pass against a template that
    dropped every other column - see the delete-the-column experiment noted
    in the Task 3 fix report for #3444.
    """

    LABEL = "Distinctive Sentinel Label Zyzzyva"
    CONSUMER = "world/example_detail.py:99 distinctive_consumer_fn()"
    CONSEQUENCE = "Distinctive consequence text: the sentinel test breaks quietly."

    @classmethod
    def setUpTestData(cls) -> None:
        from evennia.accounts.models import AccountDB

        cls.super = AccountDB.objects.create_superuser(
            "rcdetailroot", "rcdetail@example.com", "pw-123456"
        )

    def _dependency(self, probe: rc.ContentProbe, key: str) -> rc.ContentDependency:
        return rc.ContentDependency(
            key=key,
            label=self.LABEL,
            tier=rc.DependencyTier.REQUIRED,
            consumer=self.CONSUMER,
            consequence=self.CONSEQUENCE,
            probe=probe,
        )

    def test_missing_dependency_detail_renders_in_the_panel(self) -> None:
        from django.urls import reverse

        probe = rc.CustomProbe(
            fn=lambda: rc.ProbeResult(
                present=False,
                missing=("Widget-Alpha",),
                detail="Widget-Alpha row is absent from this database.",
            )
        )
        dep = self._dependency(probe, "detail-render-missing")

        self.client.force_login(self.super)
        with self.patch_declarations((dep,)):
            resp = self.client.get(reverse("admin_ops_required_content"))

        self.assertEqual(resp.status_code, 200)
        body = resp.content.decode()
        self.assertIn(self.LABEL, body)
        self.assertIn(self.CONSUMER, body)
        self.assertIn(self.CONSEQUENCE, body)
        self.assertIn("Widget-Alpha", body)
        self.assertIn("Widget-Alpha row is absent from this database.", body)

    def test_flagged_rows_render_as_links_to_their_own_pages(self) -> None:
        """A probe that names rows with urls (#4906) links each one; a row with no
        url shows as plain text."""
        from django.urls import reverse

        probe = rc.CustomProbe(
            fn=lambda: rc.ProbeResult(
                present=False,
                missing=("Gadget-One", "Gadget-Two"),
                flagged=(
                    rc.FlaggedRow(text="Gadget-One", url="/admin/gadget/1/"),
                    rc.FlaggedRow(text="Gadget-Two", url=None),
                ),
            )
        )
        dep = self._dependency(probe, "detail-render-flagged")

        self.client.force_login(self.super)
        with self.patch_declarations((dep,)):
            resp = self.client.get(reverse("admin_ops_required_content"))

        body = resp.content.decode()
        self.assertIn('<a href="/admin/gadget/1/">Gadget-One</a>', body)
        self.assertIn("Gadget-Two", body)
        self.assertNotIn(">Gadget-Two</a>", body)

    def test_all_present_renders_the_nothing_missing_state(self) -> None:
        from django.urls import reverse

        probe = rc.CustomProbe(fn=lambda: rc.ProbeResult(present=True))
        dep = self._dependency(probe, "detail-render-present")

        self.client.force_login(self.super)
        with self.patch_declarations((dep,)):
            resp = self.client.get(reverse("admin_ops_required_content"))

        self.assertEqual(resp.status_code, 200)
        body = resp.content.decode()
        self.assertIn(
            "Nothing missing. Every required content dependency resolved against this database.",
            body,
        )

    def test_the_present_summary_counts_both_tiers(self) -> None:
        """The summary once read "0 dependencies present" whatever was present: a
        filter chain cannot add two lengths in one expression."""
        from django.urls import reverse

        present = rc.CustomProbe(fn=lambda: rc.ProbeResult(present=True))
        required = self._dependency(present, "count-required")
        tuning = rc.ContentDependency(
            key="count-tuning",
            label="Tuning sentinel",
            tier=rc.DependencyTier.TUNING,
            consumer=self.CONSUMER,
            consequence=self.CONSEQUENCE,
            probe=present,
        )

        self.client.force_login(self.super)
        with self.patch_declarations((required, tuning)):
            resp = self.client.get(reverse("admin_ops_required_content"))

        body = " ".join(resp.content.decode().split())
        self.assertIn("2 dependencies present", body)


class TestTraditionStandardLinesProbes(TestCase):
    """Both standard-line tables (#3675): missing rows AND blank text both report.

    The tradition slate page's own GET no longer ``get_or_create``s these rows
    (#3675 demo-fidelity ruling - that write was a guard by another name), so
    this sentinel is the only thing that notices an entirely-empty database or
    a row an author left blank.
    """

    def test_missing_when_no_rows_exist(self) -> None:
        state_result = rc._probe_tradition_state_lines()
        self.assertFalse(state_result.present)
        self.assertEqual(
            set(state_result.missing), {"self_taught", "teachers_gone", "living_masters"}
        )

        schooling_result = rc._probe_schooling_lines()
        self.assertFalse(schooling_result.present)
        self.assertEqual(set(schooling_result.missing), {"0", "1", "2"})

    def test_blank_entry_line_or_name_reports_missing_too(self) -> None:
        from world.character_creation.constants import TraditionState
        from world.character_creation.factories import (
            SchoolingLineFactory,
            TraditionStateLineFactory,
        )

        for state in TraditionState.values:
            TraditionStateLineFactory(state=state, entry_line="")
        for rank in range(3):
            SchoolingLineFactory(rank=rank, name="")

        state_result = rc._probe_tradition_state_lines()
        self.assertFalse(state_result.present)
        self.assertEqual(
            set(state_result.missing), {"self_taught", "teachers_gone", "living_masters"}
        )

        schooling_result = rc._probe_schooling_lines()
        self.assertFalse(schooling_result.present)
        self.assertEqual(set(schooling_result.missing), {"0", "1", "2"})

    def test_present_when_every_row_exists_with_text(self) -> None:
        from world.character_creation.constants import TraditionState
        from world.character_creation.factories import (
            SchoolingLineFactory,
            TraditionStateLineFactory,
        )

        for state in TraditionState.values:
            TraditionStateLineFactory(state=state, entry_line=f"{state} line")
        for rank in range(3):
            SchoolingLineFactory(rank=rank, name=f"Schooling {rank}")

        self.assertTrue(rc._probe_tradition_state_lines().present)
        self.assertTrue(rc._probe_schooling_lines().present)

    def test_declared_as_required_dependencies(self) -> None:
        for key in (
            "character_creation.tradition_state_lines",
            "character_creation.tradition_schooling_lines",
        ):
            dep = next(d for d in rc._declarations() if d.key == key)
            self.assertEqual(dep.tier, rc.DependencyTier.REQUIRED)
            self.assertIsInstance(dep.probe, rc.CustomProbe)


class TestSavagedConditionDeclaration(TestCase):
    """`savaged-condition` (#3652): `_apply_savaged()` resolves via `get_by_name`,
    case-insensitively, so the probe matches that."""

    def test_missing_on_an_empty_database(self) -> None:
        probe = _probe_for("savaged-condition")
        result = probe.resolve(frozenset())
        self.assertFalse(result.present)

    def test_present_once_the_condition_exists(self) -> None:
        from world.companions.defeat_content import SAVAGED_CONDITION_NAME

        probe = _probe_for("savaged-condition")
        ConditionTemplateFactory(name=SAVAGED_CONDITION_NAME)
        result = probe.resolve(frozenset({SAVAGED_CONDITION_NAME}))
        self.assertTrue(result.present)


class TestCompanionDefeatPoolProbe(TestCase):
    """`companion-defeat-pool` (#3652): a `CustomProbe`, not a name-only probe,
    because `resolve_companion_defeat` treats an entry-less pool as absent
    (`if not consequences: return False`) - the exact false-green shape the
    `Surrounded` composite probe above exists to avoid."""

    def test_missing_on_an_empty_database(self) -> None:
        result = rc._probe_companion_defeat_pool()
        self.assertFalse(result.present)
        self.assertTrue(any("ConsequencePool" in m for m in result.missing))

    def test_missing_when_the_pool_exists_but_has_no_entries(self) -> None:
        """A bare pool row with no ConsequencePoolEntry is a silent no-op, not a
        working pool - a name-only probe would report this present."""
        from actions.factories import ConsequencePoolFactory
        from world.companions.factories_combat import COMPANION_DEFEAT_POOL_NAME

        ConsequencePoolFactory(name=COMPANION_DEFEAT_POOL_NAME)
        result = rc._probe_companion_defeat_pool()
        self.assertFalse(result.present)
        self.assertTrue(any("ConsequencePoolEntry" in m for m in result.missing))

    def test_missing_when_every_entry_is_excluded(self) -> None:
        from actions.factories import ConsequencePoolEntryFactory, ConsequencePoolFactory
        from world.companions.factories_combat import COMPANION_DEFEAT_POOL_NAME

        pool = ConsequencePoolFactory(name=COMPANION_DEFEAT_POOL_NAME)
        ConsequencePoolEntryFactory(pool=pool, is_excluded=True)
        result = rc._probe_companion_defeat_pool()
        self.assertFalse(result.present)

    def test_present_once_the_seeded_pool_exists(self) -> None:
        from world.companions.factories_combat import create_companion_defeat_pool

        create_companion_defeat_pool()
        result = rc._probe_companion_defeat_pool()
        self.assertTrue(result.present)
        self.assertEqual(result.missing, ())


class TestRiskCalibrationsProbe(TestCase):
    """`risk-calibrations` (#3831): `risk` is unique on `RiskCalibration`, so
    partial coverage must report exactly the uncovered levels, not "present" for
    having at least one row - the same partial-coverage shape
    `TestEscalationCurveProbe` above guards against."""

    def test_missing_every_level_with_no_rows(self) -> None:
        from world.societies.constants import RenownRisk

        result = rc._probe_risk_calibrations()
        self.assertFalse(result.present)
        self.assertEqual(
            set(result.missing),
            {RenownRisk.LOW, RenownRisk.MODERATE, RenownRisk.HIGH, RenownRisk.EXTREME},
        )

    def test_present_when_all_four_levels_are_covered(self) -> None:
        from world.societies.constants import RenownRisk
        from world.stories.factories import RiskCalibrationFactory

        for risk in (RenownRisk.LOW, RenownRisk.MODERATE, RenownRisk.HIGH, RenownRisk.EXTREME):
            RiskCalibrationFactory(risk=risk)
        result = rc._probe_risk_calibrations()
        self.assertTrue(result.present)
        self.assertEqual(result.missing, ())

    def test_missing_reports_only_the_uncovered_level(self) -> None:
        from world.societies.constants import RenownRisk
        from world.stories.factories import RiskCalibrationFactory

        RiskCalibrationFactory(risk=RenownRisk.LOW)
        RiskCalibrationFactory(risk=RenownRisk.MODERATE)
        RiskCalibrationFactory(risk=RenownRisk.HIGH)
        # RenownRisk.EXTREME deliberately left uncovered.
        result = rc._probe_risk_calibrations()
        self.assertFalse(result.present)
        self.assertEqual(result.missing, (RenownRisk.EXTREME,))


class TestSurgeTuningProbe(TestCase):
    """`surge-tuning` (#4737): a row with bands per rolled surge kind, and band sets that obey
    the better-roll-never-pays-less rule."""

    @staticmethod
    def _author(kind: str, *, with_band: bool = True):
        from world.combat.constants import SurgeTriggerKind
        from world.combat.factories import SurgeDegreeBandFactory, SurgeTuningFactory
        from world.traits.factories import CheckOutcomeFactory

        potency = 5 if kind == SurgeTriggerKind.DUG_DEEP else 0
        tuning = SurgeTuningFactory(trigger_kind=kind, potency_base=potency)
        if with_band:
            outcome = CheckOutcomeFactory(name=f"Probe Outcome {kind}", success_level=0)
            SurgeDegreeBandFactory(tuning=tuning, outcome=outcome, intensity=3)
        return tuning

    def test_missing_every_rolled_kind_with_no_rows(self) -> None:
        result = rc._probe_surge_tuning()
        self.assertFalse(result.present)
        from world.combat.constants import ROLLED_SURGE_TRIGGER_KINDS

        self.assertEqual(len(result.missing), len(ROLLED_SURGE_TRIGGER_KINDS))
        self.assertTrue(all(line.startswith("SurgeTuning for ") for line in result.missing))

    def test_a_dug_deep_tuning_with_no_difficulty_is_reported(self) -> None:
        from world.combat.constants import ROLLED_SURGE_TRIGGER_KINDS, SurgeTriggerKind

        for kind in ROLLED_SURGE_TRIGGER_KINDS:
            self._author(kind)
        from world.combat.models import SurgeTuning

        SurgeTuning.objects.filter(trigger_kind=SurgeTriggerKind.DUG_DEEP).update_with_reason(
            reason="test setup: strip the difficulty", potency_base=0
        )
        result = rc._probe_surge_tuning()
        self.assertFalse(result.present)
        self.assertEqual(result.missing, ("SurgeTuning for Dug deep has no difficulty",))

    def test_present_when_every_rolled_kind_has_a_sane_tuning_with_bands(self) -> None:
        from world.combat.constants import ROLLED_SURGE_TRIGGER_KINDS

        for kind in ROLLED_SURGE_TRIGGER_KINDS:
            self._author(kind)
        result = rc._probe_surge_tuning()
        self.assertTrue(result.present, result.detail)
        self.assertEqual(result.missing, ())

    def test_reports_only_the_kind_without_a_row(self) -> None:
        from world.combat.constants import ROLLED_SURGE_TRIGGER_KINDS, SurgeTriggerKind

        for kind in ROLLED_SURGE_TRIGGER_KINDS:
            if kind != SurgeTriggerKind.RALLIED:
                self._author(kind)
        result = rc._probe_surge_tuning()
        self.assertFalse(result.present)
        self.assertEqual(result.missing, ("SurgeTuning for Rallied",))

    def test_reports_a_tuning_with_no_bands_naming_its_kind(self) -> None:
        from world.combat.constants import ROLLED_SURGE_TRIGGER_KINDS, SurgeTriggerKind

        for kind in ROLLED_SURGE_TRIGGER_KINDS:
            self._author(kind, with_band=kind != SurgeTriggerKind.ALLY_HURT)
        result = rc._probe_surge_tuning()
        self.assertFalse(result.present)
        self.assertEqual(result.missing, ("SurgeTuning for Ally Hurt has no bands",))

    def test_reports_a_band_set_where_a_better_roll_pays_less(self) -> None:
        from world.combat.constants import ROLLED_SURGE_TRIGGER_KINDS, SurgeTriggerKind
        from world.combat.factories import SurgeDegreeBandFactory
        from world.traits.factories import CheckOutcomeFactory

        tunings = {kind: self._author(kind, with_band=False) for kind in ROLLED_SURGE_TRIGGER_KINDS}
        for kind in ROLLED_SURGE_TRIGGER_KINDS:
            if kind != SurgeTriggerKind.TAUNT_RECEIVED:
                outcome = CheckOutcomeFactory(name=f"Probe Plain {kind}", success_level=0)
                SurgeDegreeBandFactory(tuning=tunings[kind], outcome=outcome, intensity=3)
        worse = CheckOutcomeFactory(name="Probe Worse", success_level=-1)
        better = CheckOutcomeFactory(name="Probe Better", success_level=2)
        tuning = tunings[SurgeTriggerKind.TAUNT_RECEIVED]
        SurgeDegreeBandFactory(tuning=tuning, outcome=worse, intensity=5)
        SurgeDegreeBandFactory(tuning=tuning, outcome=better, intensity=1)
        result = rc._probe_surge_tuning()
        self.assertFalse(result.present)
        self.assertEqual(len(result.missing), 1)
        self.assertIn("Probe Better", result.missing[0])


class TestPathMajorGiftUltimatesProbe(TestCase):
    def test_major_gift_grant_without_ultimate_is_missing(self) -> None:
        from web.admin.tuning.required_content import _probe_path_major_gift_ultimates
        from world.magic.factories import GiftFactory, PathGiftGrantFactory

        grant = PathGiftGrantFactory(gift=GiftFactory(kind=GiftKind.MAJOR))
        result = _probe_path_major_gift_ultimates()
        self.assertFalse(result.present)
        self.assertIn(f"{grant.path.name} / {grant.gift.name}", result.missing)

    def test_minor_gift_grant_never_flagged(self) -> None:
        from web.admin.tuning.required_content import _probe_path_major_gift_ultimates
        from world.magic.factories import GiftFactory, PathGiftGrantFactory

        PathGiftGrantFactory(gift=GiftFactory(kind=GiftKind.MINOR))
        self.assertTrue(_probe_path_major_gift_ultimates().present)

    def test_stocked_grant_present(self) -> None:
        from web.admin.tuning.required_content import _probe_path_major_gift_ultimates
        from world.magic.factories import PathGiftGrantFactory, UltimateTechniqueFactory

        grant = PathGiftGrantFactory()
        grant.ultimate_techniques.add(UltimateTechniqueFactory(gift=grant.gift))
        self.assertTrue(_probe_path_major_gift_ultimates().present)


class TestPathStatCountsProbe(TestCase):
    """#5394: an active Path whose stat count is not its stage number is a dashboard row."""

    def _resolve(self) -> rc.ProbeResult:
        return _probe_for("path-stat-counts").resolve(None)

    def test_the_row_is_a_tuning_row_with_a_path_admin_link(self) -> None:
        dep = next(d for d in rc._declarations() if d.key == "path-stat-counts")
        self.assertEqual(dep.tier, rc.DependencyTier.TUNING)
        row = rc.DependencyRow(dep, dep.probe.resolve(None))
        self.assertIsNotNone(row.admin_url)

    def test_lists_each_active_path_whose_count_differs_from_its_stage(self) -> None:
        from django.urls import reverse

        from world.classes.factories import PathFactory
        from world.classes.models import PathStage
        from world.traits.factories import StatTraitFactory

        stamina = StatTraitFactory(name="stamina")
        charm = StatTraitFactory(name="charm")
        composure = StatTraitFactory(name="composure")
        unset = PathFactory(name="Path of Ash")
        short = PathFactory(name="Path of Brass", stage=PathStage.PUISSANT, stats=[stamina])
        over = PathFactory(name="Path of Coal", stage=PathStage.PROSPECT, stats=[stamina, charm])
        over_by_two = PathFactory(
            name="Path of Dusk", stage=PathStage.PROSPECT, stats=[stamina, charm, composure]
        )
        PathFactory(name="Path of Steel", stats=[stamina])
        PathFactory(name="Path of Two", stage=PathStage.POTENTIAL, stats=[stamina, charm])
        PathFactory(name="Path Retired", is_active=False)

        result = self._resolve()

        self.assertFalse(result.present)
        self.assertEqual(
            result.missing,
            (
                "Path of Ash has no stat: choose 1",
                "Path of Brass has 1 stat: choose 2 more",
                "Path of Coal has 2 stats: remove 1",
                "Path of Dusk has 3 stats: remove 2",
            ),
        )
        self.assertEqual(
            [row.url for row in result.flagged],
            [
                reverse("admin:arxii_path_change", args=[path.pk])
                for path in (unset, short, over, over_by_two)
            ],
        )
        self.assertEqual([row.text for row in result.flagged], list(result.missing))
        self.assertIn("4 active Path(s)", result.detail)
        self.assertIn("rolls its magic check without one", result.detail)

    def test_present_once_every_active_path_holds_its_stage_number(self) -> None:
        from world.classes.factories import PathFactory
        from world.traits.factories import StatTraitFactory

        path = PathFactory(name="Path of Steel")
        self.assertFalse(self._resolve().present)

        path.stats.set([StatTraitFactory(name="stamina")])

        result = self._resolve()
        self.assertTrue(result.present)
        self.assertEqual(result.missing, ())


class TestResonanceColourProbe(TestCase):
    """#5231: a resonance still on the default grey is a dashboard row."""

    def test_a_default_grey_resonance_is_missing_then_fixed(self) -> None:
        from world.magic.factories import ResonanceFactory

        self.assertTrue(rc._probe_resonances_have_a_colour().present)
        grey = ResonanceFactory(name="Dusk")
        ResonanceFactory(name="Ember", color_hex="#C0392B")
        result = rc._probe_resonances_have_a_colour()
        self.assertFalse(result.present)
        self.assertEqual(result.missing, ("Dusk",))
        grey.color_hex = "#4455AA"
        grey.save()
        self.assertTrue(rc._probe_resonances_have_a_colour().present)


class TestGlimpseMemoryCardsProbe(TestCase):
    """#5292: a blackout and no memory of the Glimpse are each marked by a card."""

    def test_each_memory_state_with_no_card_is_named_until_it_has_a_line(self) -> None:
        from world.character_creation.constants import OfferChapter
        from world.character_creation.factories import DistinctionOfferFactory
        from world.magic.constants import GlimpseMemory

        result = rc._probe_glimpse_memory_cards()
        self.assertFalse(result.present)
        self.assertEqual(result.missing, ("Blacked out", "No memory"))

        line = DistinctionOfferFactory(
            chapter=OfferChapter.GLIMPSE, glimpse_memory=GlimpseMemory.BLACKED_OUT
        )
        self.assertEqual(rc._probe_glimpse_memory_cards().missing, ("No memory",))
        DistinctionOfferFactory(
            distinction=line.distinction,
            chapter=OfferChapter.GLIMPSE,
            glimpse_memory=GlimpseMemory.NO_MEMORY,
        )
        self.assertTrue(rc._probe_glimpse_memory_cards().present)
        # A line switched off marks nothing.
        line.is_active = False
        line.save()
        self.assertEqual(rc._probe_glimpse_memory_cards().missing, ("Blacked out",))


class TestManifestOptionProbes(TestCase):
    """#4118: a manifest option that cannot arrive or act is a dashboard row."""

    def test_being_without_avatar_sheet_is_missing_then_fixed(self) -> None:
        from web.admin.tuning.required_content import _probe_manifest_beings_have_avatars
        from world.magic.factories import TechniqueManifestOptionFactory

        self.assertTrue(_probe_manifest_beings_have_avatars().present)
        option = TechniqueManifestOptionFactory()
        result = _probe_manifest_beings_have_avatars()
        self.assertFalse(result.present)
        self.assertEqual(result.missing, (f"{option.technique.name} / {option.being.name}",))
        option.being.avatar_sheet = CharacterSheetFactory()
        option.being.save()
        self.assertTrue(_probe_manifest_beings_have_avatars().present)

    def test_archetype_without_abilities_is_missing_then_fixed(self) -> None:
        from web.admin.tuning.required_content import _probe_manifest_archetypes_have_abilities
        from world.companions.factories import (
            CompanionAbilityFactory,
            CompanionArchetypeFactory,
        )
        from world.magic.factories import TechniqueManifestOptionFactory

        self.assertTrue(_probe_manifest_archetypes_have_abilities().present)
        archetype = CompanionArchetypeFactory()
        option = TechniqueManifestOptionFactory(being=None, archetype=archetype)
        result = _probe_manifest_archetypes_have_abilities()
        self.assertFalse(result.present)
        self.assertEqual(result.missing, (f"{option.technique.name} / {archetype.name}",))
        CompanionAbilityFactory(archetype=archetype)
        self.assertTrue(_probe_manifest_archetypes_have_abilities().present)

    def test_being_without_threat_pool_is_missing_then_fixed(self) -> None:
        from web.admin.tuning.required_content import _probe_manifest_beings_have_threat_pools
        from world.combat.factories import ThreatPoolFactory
        from world.companions.factories import CompanionArchetypeFactory
        from world.magic.factories import TechniqueManifestOptionFactory

        self.assertTrue(_probe_manifest_beings_have_threat_pools().present)
        TechniqueManifestOptionFactory(being=None, archetype=CompanionArchetypeFactory())
        self.assertTrue(_probe_manifest_beings_have_threat_pools().present)  # not a being
        option = TechniqueManifestOptionFactory()
        result = _probe_manifest_beings_have_threat_pools()
        self.assertFalse(result.present)
        self.assertEqual(result.missing, (f"{option.technique.name} / {option.being.name}",))
        option.threat_pool = ThreatPoolFactory()
        option.save()
        self.assertTrue(_probe_manifest_beings_have_threat_pools().present)

    def test_being_tier_without_template_is_missing_then_fixed(self) -> None:
        from web.admin.tuning.required_content import _probe_manifest_tiers_have_templates
        from world.combat.constants import OpponentTier
        from world.combat.factories import OpponentTierTemplateFactory
        from world.magic.factories import TechniqueManifestOptionFactory

        self.assertTrue(_probe_manifest_tiers_have_templates().present)
        option = TechniqueManifestOptionFactory(tier=OpponentTier.BOSS)
        result = _probe_manifest_tiers_have_templates()
        self.assertFalse(result.present)
        self.assertEqual(result.missing, (OpponentTier.BOSS,))
        self.assertIn(option.technique.name, result.detail)
        OpponentTierTemplateFactory(tier=OpponentTier.BOSS)
        self.assertTrue(_probe_manifest_tiers_have_templates().present)

    def test_archetype_option_tier_is_never_flagged(self) -> None:
        from web.admin.tuning.required_content import _probe_manifest_tiers_have_templates
        from world.companions.factories import CompanionArchetypeFactory
        from world.magic.factories import TechniqueManifestOptionFactory

        TechniqueManifestOptionFactory(being=None, archetype=CompanionArchetypeFactory())
        self.assertTrue(_probe_manifest_tiers_have_templates().present)

    def test_good_option_is_not_flagged(self) -> None:
        from web.admin.tuning.required_content import (
            _probe_manifest_archetypes_have_abilities,
            _probe_manifest_beings_have_avatars,
            _probe_manifest_tiers_have_templates,
        )
        from world.combat.factories import OpponentTierTemplateFactory
        from world.companions.factories import (
            CompanionAbilityFactory,
            CompanionArchetypeFactory,
        )
        from world.magic.factories import TechniqueManifestOptionFactory
        from world.worship.factories import WorshippedBeingFactory

        being = WorshippedBeingFactory(avatar_sheet=CharacterSheetFactory())
        option = TechniqueManifestOptionFactory(being=being)
        OpponentTierTemplateFactory(tier=option.tier)
        archetype = CompanionArchetypeFactory()
        CompanionAbilityFactory(archetype=archetype)
        TechniqueManifestOptionFactory(being=None, archetype=archetype)
        self.assertTrue(_probe_manifest_beings_have_avatars().present)
        self.assertTrue(_probe_manifest_archetypes_have_abilities().present)
        self.assertTrue(_probe_manifest_tiers_have_templates().present)


class TestAudereConditionShapeProbe(TestCase):
    """#4098 final review item 2: duration-shape + death_deferred, not just presence.

    Checked on the templates `AudereThreshold` designates (#4739), whatever their names.
    """

    def _designate(self, audere, majora) -> None:
        from world.magic.factories import AudereThresholdFactory

        AudereThresholdFactory(audere_condition=audere, audere_majora_condition=majora)

    def _template(self, *, duration: str, death_deferred: bool):
        from world.mechanics.factories import DeathDeferredPropertyFactory

        template = ConditionTemplateFactory(default_duration_type=duration)
        if death_deferred:
            template.properties.add(DeathDeferredPropertyFactory())
        return template

    def test_unset_designations_are_left_to_the_designation_rows(self) -> None:
        self.assertTrue(rc._probe_audere_condition_shape().present)

    def test_round_limited_duration_is_reported(self) -> None:
        from world.conditions.constants import DurationType

        self._designate(
            self._template(duration=DurationType.ROUNDS, death_deferred=True),
            self._template(duration=DurationType.ROUNDS, death_deferred=True),
        )
        result = rc._probe_audere_condition_shape()
        self.assertFalse(result.present)
        self.assertEqual(sum("round-limited" in m for m in result.missing), 2)

    def test_missing_death_deferred_property_is_reported(self) -> None:
        from world.conditions.constants import DurationType

        self._designate(
            self._template(duration=DurationType.PERMANENT, death_deferred=False),
            self._template(duration=DurationType.UNTIL_END_OF_COMBAT, death_deferred=True),
        )
        result = rc._probe_audere_condition_shape()
        self.assertFalse(result.present)
        self.assertEqual(len(result.missing), 1)
        self.assertIn("Audere (", result.missing[0])
        self.assertIn("death_deferred", result.missing[0])

    def test_well_formed_templates_are_present(self) -> None:
        from world.conditions.constants import DurationType

        self._designate(
            self._template(duration=DurationType.UNTIL_END_OF_COMBAT, death_deferred=True),
            self._template(duration=DurationType.UNTIL_END_OF_COMBAT, death_deferred=True),
        )
        result = rc._probe_audere_condition_shape()
        self.assertTrue(result.present)
        self.assertEqual(result.missing, ())


class TestUltimatesHaveActionTemplateProbe(TestCase):
    """#4098 final review item 4: an ultimate with no action_template is pickable
    through Audere and never castable - a sentinel, not a runtime guard."""

    def test_ultimate_with_no_action_template_is_missing(self) -> None:
        from web.admin.tuning.required_content import _probe_ultimates_have_action_template
        from world.magic.factories import UltimateTechniqueFactory

        ultimate = UltimateTechniqueFactory(name="Test Castless Ultimate")
        result = _probe_ultimates_have_action_template()
        self.assertFalse(result.present)
        self.assertIn(ultimate.name, result.missing)

    def test_ordinary_technique_with_no_action_template_never_flagged(self) -> None:
        from web.admin.tuning.required_content import _probe_ultimates_have_action_template
        from world.magic.factories import TechniqueFactory

        TechniqueFactory(name="Test Ordinary No Template")
        result = _probe_ultimates_have_action_template()
        self.assertTrue(result.present)

    def test_ultimate_with_an_action_template_is_present(self) -> None:
        from actions.factories import ActionTemplateFactory
        from web.admin.tuning.required_content import _probe_ultimates_have_action_template
        from world.magic.factories import UltimateTechniqueFactory

        UltimateTechniqueFactory(
            name="Test Castable Ultimate", action_template=ActionTemplateFactory()
        )
        result = _probe_ultimates_have_action_template()
        self.assertTrue(result.present)
        self.assertEqual(result.missing, ())


class TestAudereUltimateCopyProbe(TestCase):
    def test_placeholder_copy_reported(self) -> None:
        from web.admin.tuning.required_content import _probe_audere_ultimate_copy
        from world.magic.factories import AudereThresholdFactory

        AudereThresholdFactory()
        result = _probe_audere_ultimate_copy()
        self.assertFalse(result.present)
        self.assertIn("sword_reveal_label", result.missing)

    def test_fully_authored_copy_is_present(self) -> None:
        from web.admin.tuning.required_content import _probe_audere_ultimate_copy
        from world.magic.factories import AudereThresholdFactory

        AudereThresholdFactory(
            reveal_framing_text="The threads of fate pull taut.",
            deferred_death_text="Death waits at the edge of the circle.",
            sword_reveal_label="The Sword",
            shield_reveal_label="The Shield",
            crown_reveal_label="The Crown",
        )
        result = _probe_audere_ultimate_copy()
        self.assertTrue(result.present)
        self.assertEqual(result.missing, ())

    def test_missing_singleton_is_present_not_crashed(self) -> None:
        """A missing `AudereThreshold` is the REQUIRED `audere-threshold` row's failure
        state (fix round 1) - this probe must not double-report it, and must not crash
        reading fields off a `None` singleton."""
        from web.admin.tuning.required_content import _probe_audere_ultimate_copy

        result = _probe_audere_ultimate_copy()
        self.assertTrue(result.present)


class TestPersonalizationRows(TestCase):
    """The three TUNING rows gating the Gift stage's personalization catalogs (#4099)."""

    def test_no_price_offered_in_creation_is_reported(self) -> None:
        from world.magic.factories import RestrictionFactory

        RestrictionFactory()  # a DESIGN restriction never counts
        self.assertFalse(_probe_for("creation-prices").resolve(None).present)

    def test_an_offered_price_is_present(self) -> None:
        from world.magic.factories import PriceFactory

        PriceFactory(creation_point_cost=1)
        self.assertTrue(_probe_for("creation-prices").resolve(None).present)

    def test_offered_flourish_and_form_are_present(self) -> None:
        from world.magic.factories import TechniqueVariantFactory, ThreadPerkFactory

        ThreadPerkFactory(creation_point_cost=2)
        TechniqueVariantFactory(unlock_thread_level=10, creation_point_cost=3)
        self.assertTrue(_probe_for("creation-flourishes").resolve(None).present)
        self.assertTrue(_probe_for("creation-forms").resolve(None).present)


class TestPriceComponentsActiveProbe(TestCase):
    """The TUNING row for prices whose consumed item can no longer be made (#4099)."""

    def test_no_component_is_present(self) -> None:
        self.assertTrue(_probe_for("price-components-active").resolve(None).present)

    def test_a_component_from_an_inactive_template_is_reported(self) -> None:
        from world.items.factories import ItemTemplateFactory
        from world.magic.factories import PriceFactory
        from world.magic.models import PriceComponentRequirement

        price = PriceFactory(name="Ash and bone")
        PriceComponentRequirement.objects.create(
            restriction=price, item_template=ItemTemplateFactory(name="Old bone", is_active=False)
        )
        PriceComponentRequirement.objects.create(
            restriction=price, item_template=ItemTemplateFactory(name="Fresh ash")
        )
        result = _probe_for("price-components-active").resolve(None)
        self.assertFalse(result.present)
        self.assertEqual(result.missing, ("Ash and bone: Old bone",))


class TestPersonalizationCopyProbe(TestCase):
    """The TUNING row for the Gift stage's make-it-yours panel copy (#4099)."""

    def test_seeded_placeholder_copy_is_reported(self) -> None:
        from web.admin.tuning.required_content import _probe_personalization_copy

        result = _probe_personalization_copy()
        self.assertFalse(result.present)
        self.assertIn("personalize_heading", result.missing)

    def test_authored_copy_is_present(self) -> None:
        from web.admin.tuning.required_content import _probe_personalization_copy
        from world.character_creation.constants import PERSONALIZATION_COPY_KEYS
        from world.character_creation.models import CGExplanation

        for key in PERSONALIZATION_COPY_KEYS:
            CGExplanation.objects.update_or_create(key=key, defaults={"text": f"Authored {key}"})
        self.assertTrue(_probe_personalization_copy().present)


class TestCharacterCreationGapProbes(TestCase):
    """The six probes the first roster PC stock-take asked for (#4104): each names the
    rows a realm still lacks so a staff member filling it never has to walk a draft
    into the gap to find it."""

    def test_beginnings_without_species_and_traditions_are_named(self) -> None:
        from world.character_creation.factories import (
            BeginningsFactory,
            BeginningTraditionFactory,
        )
        from world.species.factories import SpeciesFactory

        bare = BeginningsFactory(name="Nobility")
        full = BeginningsFactory(name="Caretaker")
        full.allowed_species.add(SpeciesFactory(name="Human"))
        BeginningTraditionFactory(beginning=full)
        BeginningsFactory(name="Retired", is_active=False)

        species = rc._beginnings_without_species()
        self.assertFalse(species.present)
        self.assertEqual(species.missing, ("Nobility",))
        traditions = rc._beginnings_without_traditions()
        self.assertFalse(traditions.present)
        self.assertEqual(traditions.missing, ("Nobility",))

        bare.allowed_species.add(SpeciesFactory(name="Elf"))
        BeginningTraditionFactory(beginning=bare)
        self.assertTrue(rc._beginnings_without_species().present)
        self.assertTrue(rc._beginnings_without_traditions().present)

    def test_realm_with_nobility_but_no_particles_is_named(self) -> None:
        from world.character_creation.factories import RealmFactory
        from world.roster.constants import NOBLE_KIND_NAME
        from world.roster.factories import FamilyKindFactory
        from world.societies.houses.models import NobiliaryParticle

        umbros = RealmFactory(name="Umbros", theme="umbros")
        # Arx has no nobility by ruling and is not in the canon table, so it never lists.
        RealmFactory(name="Arx", theme="arx")

        result = rc._realms_without_nobiliary_particles()
        self.assertFalse(result.present)
        self.assertEqual(result.missing, ("Umbros",))

        noble = FamilyKindFactory(name=NOBLE_KIND_NAME)
        NobiliaryParticle.objects.create(realm=umbros, kind=noble, particle="arn")
        self.assertTrue(rc._realms_without_nobiliary_particles().present)

    def test_each_striking_quality_needs_its_modifier_target(self) -> None:
        """#5283: a quality is offered only while its target exists and is active."""
        from world.mechanics.factories import ModifierCategoryFactory, ModifierTargetFactory

        self.assertEqual(
            rc._probe_striking_quality_targets().missing, ("allure", "menace", "majesty")
        )
        category = ModifierCategoryFactory(name="roll_modifier")
        ModifierTargetFactory(name="allure", category=category)
        # Staff capitalise as they see fit; the game finds the target either way.
        ModifierTargetFactory(name="Majesty", category=category)
        menace = ModifierTargetFactory(name="menace", category=category, is_active=False)
        result = rc._probe_striking_quality_targets()
        self.assertFalse(result.present)
        self.assertEqual(result.missing, ("menace",))
        self.assertIn("menace", result.detail)
        menace.is_active = True
        menace.save(update_fields=["is_active"])
        self.assertTrue(rc._probe_striking_quality_targets().present)

    def test_enemy_reasons_are_wanted_only_once_a_card_asks_for_an_enemy(self) -> None:
        """#5255: the enemy section shows only for a card that starts with an enemy."""
        from world.character_creation.factories import EnemyReasonFactory
        from world.distinctions.factories import DistinctionFactory

        self.assertTrue(rc._probe_enemy_reasons().present)
        card = DistinctionFactory(name="Old Grudge", final_touches_prompt="enemy")
        result = rc._probe_enemy_reasons()
        self.assertFalse(result.present)
        self.assertEqual(result.missing, ("EnemyReason",))
        self.assertIn("Old Grudge", result.detail)
        EnemyReasonFactory(name="You know what they did")
        self.assertTrue(rc._probe_enemy_reasons().present)
        card.is_active = False
        card.save(update_fields=["is_active"])
        self.assertTrue(rc._probe_enemy_reasons().present)

    def test_the_six_are_registered_with_admin_links(self) -> None:
        keys = {dep.key: dep for dep in rc.build_registry(rc._declarations())}
        for key in (
            "character_creation.beginnings_allow_species",
            "character_creation.beginnings_have_traditions",
            "societies.realm_nobiliary_particles",
            "character_creation.appearance_sections",
            "forms.striking_quality_targets",
            "character_sheets.enemy_reasons",
        ):
            self.assertIn(key, keys)
            self.assertEqual(keys[key].tier, rc.DependencyTier.REQUIRED)
            self.assertTrue(keys[key].admin_model)


class TestAllegianceCharmConditionProbe(TestCase):
    """`allegiance-charm-condition` reads `sets_allegiance`, never a name (#4091)."""

    def test_missing_when_no_template_sets_allegiance_ally(self) -> None:
        ConditionTemplateFactory(name="Charmed")  # sets_allegiance blank by default
        result = _probe_for("allegiance-charm-condition").resolve(None)
        self.assertFalse(result.present)

    def test_present_when_a_template_sets_allegiance_ally(self) -> None:
        from world.checks.factories import CheckTypeFactory
        from world.conditions.constants import Allegiance

        ConditionTemplateFactory(
            name="Beguiled",
            sets_allegiance=Allegiance.ALLY_OF_CASTER,
            allegiance_break_check_type=CheckTypeFactory(name="RC Insight"),
        )
        result = _probe_for("allegiance-charm-condition").resolve(None)
        self.assertTrue(result.present)


class TestAllegianceCalmConditionProbe(TestCase):
    """`allegiance-calm-condition` reads `sets_allegiance`, never a name (#4091)."""

    def test_missing_when_no_template_sets_allegiance_neutral(self) -> None:
        ConditionTemplateFactory(name="Calm")  # sets_allegiance blank by default
        result = _probe_for("allegiance-calm-condition").resolve(None)
        self.assertFalse(result.present)

    def test_present_when_a_template_sets_allegiance_neutral(self) -> None:
        from world.checks.factories import CheckTypeFactory
        from world.conditions.constants import Allegiance

        ConditionTemplateFactory(
            name="Becalmed",
            sets_allegiance=Allegiance.NEUTRAL,
            allegiance_break_check_type=CheckTypeFactory(name="RC Calm Insight"),
        )
        result = _probe_for("allegiance-calm-condition").resolve(None)
        self.assertTrue(result.present)


class TestAllegianceBreakCheckProbe(TestCase):
    """`allegiance-break-check` names any allegiance condition missing its break check (#4091)."""

    def test_missing_names_the_template(self) -> None:
        from world.conditions.constants import Allegiance

        ConditionTemplateFactory(
            name="No Break Check",
            sets_allegiance=Allegiance.NEUTRAL,
            allegiance_break_check_type=None,
        )
        result = rc._probe_allegiance_break_checks()
        self.assertFalse(result.present)
        self.assertIn("No Break Check", result.missing)

    def test_present_when_every_allegiance_condition_has_a_check(self) -> None:
        from world.checks.factories import CheckTypeFactory
        from world.conditions.constants import Allegiance

        ConditionTemplateFactory(
            name="Has Break Check",
            sets_allegiance=Allegiance.TURNED,
            allegiance_break_check_type=CheckTypeFactory(name="RC Break"),
        )
        result = rc._probe_allegiance_break_checks()
        self.assertTrue(result.present)


class TestSettleActionTemplateProbe(TestCase):
    """`settle-action-template` is missing until one ActionTemplate settles allegiance (#4091)."""

    def test_missing_when_no_template_settles_allegiance(self) -> None:
        result = _probe_for("settle-action-template").resolve(None)
        self.assertFalse(result.present)

    def test_present_when_a_template_settles_allegiance(self) -> None:
        from actions.factories import ActionTemplateFactory

        ActionTemplateFactory(name="Settle RC", category="social", settles_allegiance=True)
        result = _probe_for("settle-action-template").resolve(None)
        self.assertTrue(result.present)


class TestDriftConfigProbes(TestCase):
    """The drift configuration's check type, condition and that condition's shape (#4732).

    U-keep: the dashboard probe has no player path.
    """

    _KEYS = (
        "drift-focus-check-type",
        "drift-conflict-condition",
        "drift-conflict-condition-self-shakeable",
        "drift-conflict-condition-check-modifier",
    )

    def _present(self) -> dict[str, bool]:
        return {key: _probe_for(key).resolve(None).present for key in self._KEYS}

    def test_missing_or_unset_config_is_reported_once(self) -> None:
        # With no row, and again with a row whose fields are empty, only the two
        # field probes report; the condition-shape probes leave that gap to them.
        expected = {
            "drift-focus-check-type": False,
            "drift-conflict-condition": False,
            "drift-conflict-condition-self-shakeable": True,
            "drift-conflict-condition-check-modifier": True,
        }
        self.assertEqual(self._present(), expected)
        get_drift_config()
        self.assertEqual(self._present(), expected)

    def test_conflict_condition_shape_is_checked(self) -> None:
        category = ConditionCategoryFactory(self_shakeable=False)
        condition = ConditionTemplateFactory(category=category, break_free_mode=BreakFreeMode.NONE)
        config = get_drift_config()
        config.focus_check_type = CheckTypeFactory()
        config.conflict_condition = condition
        config.save()
        present = self._present()
        self.assertTrue(present["drift-focus-check-type"])
        self.assertTrue(present["drift-conflict-condition"])
        self.assertFalse(present["drift-conflict-condition-self-shakeable"])
        self.assertFalse(present["drift-conflict-condition-check-modifier"])

        # The flag alone is not enough: a NONE break-free mode still blocks breakfree.
        category.self_shakeable = True
        category.save()
        result = _probe_for("drift-conflict-condition-self-shakeable").resolve(None)
        self.assertFalse(result.present)
        self.assertIn("Break free mode", result.detail)

        condition.break_free_mode = BreakFreeMode.SELF_INITIATED
        condition.save()
        self.assertTrue(self._present()["drift-conflict-condition-self-shakeable"])

        # A modifier on one of its stages counts as well as one on the condition.
        ConditionCheckModifierFactory(
            condition=None, stage=ConditionStageFactory(condition=condition)
        )
        self.assertTrue(self._present()["drift-conflict-condition-check-modifier"])


class TestCompulsionConditionProbes(TestCase):
    """The corruption configuration's Compulsion condition and its shape (#5177).

    U-keep: the dashboard probe has no player path.
    """

    _KEYS = (
        "compulsion-condition",
        "compulsion-condition-scene-duration",
        "compulsion-condition-check-modifier",
    )

    def _present(self) -> dict[str, bool]:
        return {key: _probe_for(key).resolve(None).present for key in self._KEYS}

    def test_an_unset_condition_is_reported_once_and_its_shape_is_checked_when_set(self) -> None:
        from world.conditions.constants import DurationType
        from world.magic.services.corruption import get_corruption_config

        # Unset: only the field probe reports; the shape probes leave that gap to it.
        config = get_corruption_config()
        self.assertEqual(
            self._present(),
            {
                "compulsion-condition": False,
                "compulsion-condition-scene-duration": True,
                "compulsion-condition-check-modifier": True,
            },
        )

        condition = ConditionTemplateFactory(default_duration_type=DurationType.ROUNDS)
        config.compulsion_condition = condition
        config.save()
        present = self._present()
        self.assertTrue(present["compulsion-condition"])
        self.assertFalse(present["compulsion-condition-scene-duration"])
        self.assertFalse(present["compulsion-condition-check-modifier"])

        condition.default_duration_type = DurationType.SCENE
        condition.save()
        ConditionCheckModifierFactory(condition=condition)
        self.assertEqual(self._present(), dict.fromkeys(self._KEYS, True))


class TestDriftCorrectionConfigProbe(TestCase):
    """`drift-correction-config` needs the rite, the check type and a share per tier (#4733)."""

    def test_missing_when_no_config_row_exists(self) -> None:
        result = _probe_for("drift-correction-config").resolve(None)
        self.assertFalse(result.present)
        self.assertEqual(result.missing, ("the rite", "the check type"))

    def test_missing_when_the_config_has_no_rite_or_check_type(self) -> None:
        from world.magic.factories import DriftCorrectionConfigFactory

        DriftCorrectionConfigFactory()
        result = _probe_for("drift-correction-config").resolve(None)
        self.assertFalse(result.present)
        self.assertEqual(result.missing, ("the rite", "the check type"))
        self.assertEqual(
            result.detail,
            "The drift correction configuration has no rite and no check type.",
        )

    def test_detail_names_only_the_missing_rite(self) -> None:
        from world.checks.factories import CheckTypeFactory
        from world.magic.factories import DriftCorrectionConfigFactory

        config = DriftCorrectionConfigFactory()
        config.check_type = CheckTypeFactory(name="RC Drift Check Rite Gap")
        config.save()
        result = _probe_for("drift-correction-config").resolve(None)
        self.assertEqual(result.missing, ("the rite",))
        self.assertEqual(result.detail, "The drift correction configuration has no rite.")

    def test_detail_names_only_the_missing_check_type(self) -> None:
        from world.magic.factories import (
            DriftCorrectionConfigFactory,
            DriftCorrectionRiteFactory,
        )

        config = DriftCorrectionConfigFactory()
        config.rite = DriftCorrectionRiteFactory()
        config.save()
        result = _probe_for("drift-correction-config").resolve(None)
        self.assertEqual(result.missing, ("the check type",))
        self.assertEqual(result.detail, "The drift correction configuration has no check type.")

    def test_names_the_tier_with_no_share(self) -> None:
        from world.checks.factories import CheckTypeFactory
        from world.magic.factories import (
            DriftCorrectionConfigFactory,
            DriftCorrectionOutcomeShareFactory,
            DriftCorrectionRiteFactory,
        )
        from world.traits.models import CheckOutcome

        config = DriftCorrectionConfigFactory()
        config.rite = DriftCorrectionRiteFactory()
        config.check_type = CheckTypeFactory(name="RC Drift Check")
        config.save()
        covered = CheckOutcome.objects.create(name="RC Covered", success_level=1)
        CheckOutcome.objects.create(name="RC Uncovered", success_level=2)
        DriftCorrectionOutcomeShareFactory(outcome_tier=covered)
        result = _probe_for("drift-correction-config").resolve(None)
        self.assertFalse(result.present)
        self.assertIn("RC Uncovered", result.missing)
        self.assertNotIn("RC Covered", result.missing)
        self.assertIn("No drift correction share for outcome(s): ", result.detail)
        self.assertIn("RC Uncovered", result.detail)

    def test_present_when_authored_and_every_tier_has_a_share(self) -> None:
        from world.checks.factories import CheckTypeFactory
        from world.magic.factories import (
            DriftCorrectionConfigFactory,
            DriftCorrectionOutcomeShareFactory,
            DriftCorrectionRiteFactory,
        )
        from world.traits.models import CheckOutcome

        config = DriftCorrectionConfigFactory()
        config.rite = DriftCorrectionRiteFactory()
        config.check_type = CheckTypeFactory(name="RC Drift Check Full")
        config.save()
        CheckOutcome.objects.create(name="RC Only Tier", success_level=1)
        for outcome in CheckOutcome.objects.all():
            DriftCorrectionOutcomeShareFactory(outcome_tier=outcome)
        result = _probe_for("drift-correction-config").resolve(None)
        self.assertTrue(result.present)
        self.assertEqual(result.missing, ())


class TestSineatingConfigProbe(TestCase):
    """Sineating refuses until a check type is set and every outcome tier has an award (#5177)."""

    def test_names_what_is_missing_then_clears_when_authored(self) -> None:
        from world.checks.factories import CheckTypeFactory
        from world.magic.factories import SineatingOutcomeAwardFactory
        from world.magic.models import SineatingOutcomeAward
        from world.magic.services.soul_tether import get_soul_tether_config
        from world.traits.models import CheckOutcome

        result = _probe_for("sineating-config").resolve(None)
        self.assertFalse(result.present)
        self.assertEqual(result.missing, ("the check type",))

        config = get_soul_tether_config()
        config.sineating_check_type = CheckTypeFactory(name="RC Sineating Check")
        config.save()
        covered = CheckOutcome.objects.create(name="RC Sineat Covered", success_level=1)
        CheckOutcome.objects.create(name="RC Sineat Uncovered", success_level=2)
        SineatingOutcomeAwardFactory(outcome_tier=covered)
        result = _probe_for("sineating-config").resolve(None)
        self.assertFalse(result.present)
        self.assertIn("RC Sineat Uncovered", result.missing)
        self.assertNotIn("RC Sineat Covered", result.missing)

        for outcome in CheckOutcome.objects.all():
            SineatingOutcomeAward.objects.get_or_create(
                outcome_tier=outcome, defaults={"earned_share": 1}
            )
        self.assertTrue(_probe_for("sineating-config").resolve(None).present)


class TestFuryTradeProbes(TestCase):
    """Fury's trade reads a share per outcome tier and a rate on StrainConfig (#4738).

    U-keep: the dashboard probe has no player path.
    """

    def test_lists_the_outcome_tiers_with_no_share(self) -> None:
        from world.magic.factories import FuryDegreeShareFactory
        from world.traits.constants import CANONICAL_OUTCOME_LEVELS
        from world.traits.services import ensure_canonical_check_outcome

        covered, *uncovered = CANONICAL_OUTCOME_LEVELS
        for name in CANONICAL_OUTCOME_LEVELS:
            ensure_canonical_check_outcome(name)
        FuryDegreeShareFactory(outcome_tier=ensure_canonical_check_outcome(covered))
        result = _probe_for("fury-degree-shares").resolve(None)
        self.assertFalse(result.present)
        self.assertEqual(result.missing, tuple(uncovered))
        self.assertIn("No FuryDegreeShare row for outcome tier(s): ", result.detail)

    def test_present_when_every_outcome_tier_has_a_share(self) -> None:
        from world.magic.factories import FuryDegreeShareFactory
        from world.traits.constants import CANONICAL_OUTCOME_LEVELS
        from world.traits.services import ensure_canonical_check_outcome

        for name in CANONICAL_OUTCOME_LEVELS:
            FuryDegreeShareFactory(outcome_tier=ensure_canonical_check_outcome(name))
        self.assertTrue(_probe_for("fury-degree-shares").resolve(None).present)

    def test_a_tier_above_critical_success_needs_no_share(self) -> None:
        """#5381: a tier with no row reads the nearest lower success tier that has one."""
        from world.magic.factories import FuryDegreeShareFactory
        from world.traits.constants import CANONICAL_OUTCOME_LEVELS, LIFTED_OUTCOME_LEVELS
        from world.traits.services import ensure_canonical_check_outcome

        for name in CANONICAL_OUTCOME_LEVELS:
            FuryDegreeShareFactory(outcome_tier=ensure_canonical_check_outcome(name))
        for name in LIFTED_OUTCOME_LEVELS:
            ensure_canonical_check_outcome(name)
        self.assertTrue(_probe_for("fury-degree-shares").resolve(None).present)


class TestConditionPercentTargetsLinkedProbe(TestCase):
    """A condition percent target with no condition is an authored row no rule reads (#5381).

    U-keep: the dashboard probe has no player path.
    """

    def test_present_with_no_such_target(self) -> None:
        self.assertTrue(_probe_for("condition-percent-targets-linked").resolve(None).present)

    def test_reports_each_target_that_names_no_condition(self) -> None:
        from world.conditions.factories import ConditionTemplateFactory
        from world.mechanics.constants import (
            CONDITION_INTENSITY_PERCENT_CATEGORY_NAME,
            CONDITION_PENALTY_PERCENT_CATEGORY_NAME,
        )
        from world.mechanics.factories import ModifierCategoryFactory, ModifierTargetFactory

        build = ModifierCategoryFactory(name=CONDITION_INTENSITY_PERCENT_CATEGORY_NAME)
        penalty = ModifierCategoryFactory(name=CONDITION_PENALTY_PERCENT_CATEGORY_NAME)
        ModifierTargetFactory(
            category=build,
            name="linked build rate",
            target_condition=ConditionTemplateFactory(name="Probe Test Embarrassed"),
        )
        unlinked = ModifierTargetFactory(category=penalty, name="humiliated")
        ModifierTargetFactory(category=ModifierCategoryFactory(name="stat"), name="humiliated")

        result = _probe_for("condition-percent-targets-linked").resolve(None)

        self.assertFalse(result.present)
        self.assertEqual(result.missing, ("humiliated (condition_penalty_percent)",))
        self.assertEqual(
            [row.url for row in result.flagged],
            [f"/admin/arxii/modifiertarget/{unlinked.pk}/change/"],
        )


class TestDismayConditionProbe(TestCase):
    """The condition a crashout adds its Dismay to (#5381).

    U-keep: the dashboard probe has no player path.
    """

    def test_reported_until_staff_link_a_condition_on_the_quirk_configuration(self) -> None:
        from world.conditions.factories import ConditionTemplateFactory
        from world.quirks.models import SINGLETON_PK, QuirkConfig

        probe = _probe_for("dismay-condition")
        self.assertFalse(probe.resolve(None).present)

        config = QuirkConfig.objects.create(pk=SINGLETON_PK)
        self.assertFalse(probe.resolve(None).present)

        config.dismay_condition = ConditionTemplateFactory(name="Dismay")
        config.save()
        self.assertTrue(probe.resolve(None).present)


class TestDismaySlowsMentalRegainProbe(TestCase):
    """Dismay's rows on the mental pool's regain target (#5381 ruling 66).

    U-keep: the dashboard probe has no player path.
    """

    def test_reported_until_dismay_or_a_level_of_it_has_a_row_on_the_target(self) -> None:
        from world.conditions.factories import (
            ConditionModifierEffectFactory,
            ConditionStageFactory,
            ConditionTemplateFactory,
        )
        from world.mechanics.constants import FATIGUE_REGAIN_CATEGORY_NAME
        from world.mechanics.test_helpers import lever_target
        from world.quirks.models import SINGLETON_PK, QuirkConfig

        probe = _probe_for("dismay-slows-mental-regain")
        self.assertFalse(probe.resolve(None).present)

        dismay = ConditionTemplateFactory(name="Dismay")
        QuirkConfig.objects.create(pk=SINGLETON_PK, dismay_condition=dismay)
        self.assertFalse(probe.resolve(None).present)

        mental_regain = lever_target(FATIGUE_REGAIN_CATEGORY_NAME, "mental")
        self.assertFalse(probe.resolve(None).present)

        # A row on another condition, or on another pool's target, is not Dismay's.
        ConditionModifierEffectFactory(modifier_target=mental_regain, value=-25)
        ConditionModifierEffectFactory(
            condition=dismay,
            modifier_target=lever_target(FATIGUE_REGAIN_CATEGORY_NAME, "physical"),
            value=-25,
        )
        self.assertFalse(probe.resolve(None).present)

        alas = ConditionStageFactory(condition=dismay, stage_order=1, severity_threshold=10)
        ConditionModifierEffectFactory(
            condition=None, stage=alas, modifier_target=mental_regain, value=-25
        )
        self.assertTrue(probe.resolve(None).present)


class TestOpensDreamsidePropertyProbe(TestCase):
    """The property that marks a condition as opening the dream side (#5381).

    U-keep: the dashboard probe has no player path.
    """

    def test_reported_until_staff_author_the_name_the_code_reads(self) -> None:
        from world.vitals.constants import OPENS_DREAMSIDE_PROPERTY_NAME

        probe = _probe_for("opens-dreamside-property")
        self.assertEqual(probe.model_label(), "Property")
        self.assertEqual(probe.resolve(frozenset()).missing, (OPENS_DREAMSIDE_PROPERTY_NAME,))
        self.assertTrue(probe.resolve(frozenset({OPENS_DREAMSIDE_PROPERTY_NAME})).present)


class TestLiftedOutcomeTiersProbe(TestCase):
    """The two tiers a reverie lifts a Critical Success to (#5381).

    U-keep: the dashboard probe has no player path.
    """

    def test_reports_both_tiers_until_staff_add_them(self) -> None:
        result = _probe_for("lifted-outcome-tiers").resolve(None)
        self.assertFalse(result.present)
        self.assertEqual(
            result.missing,
            ("Spectacular Success (success level 3)", "Inhumanly Successful (success level 4)"),
        )

    def test_a_row_at_the_wrong_level_is_reported(self) -> None:
        from world.traits.factories import CheckOutcomeFactory

        CheckOutcomeFactory(name="Spectacular Success", success_level=4)
        CheckOutcomeFactory(name="Inhumanly Successful", success_level=4)
        result = _probe_for("lifted-outcome-tiers").resolve(None)
        self.assertEqual(result.missing, ("Spectacular Success (success level 3)",))

    def test_present_when_both_are_at_their_levels_whatever_the_case(self) -> None:
        from world.traits.factories import CheckOutcomeFactory

        CheckOutcomeFactory(name="Spectacular success", success_level=3)
        CheckOutcomeFactory(name="Inhumanly Successful", success_level=4)
        self.assertTrue(_probe_for("lifted-outcome-tiers").resolve(None).present)

    def test_rate_reported_until_staff_set_it_above_zero(self) -> None:
        from decimal import Decimal

        from world.combat.services.encounter.config import get_strain_config

        config = get_strain_config()
        self.assertFalse(_probe_for("fury-intensity-per-control").resolve(None).present)
        config.intensity_per_control_surrendered = Decimal("1.50")
        config.save()
        self.assertTrue(_probe_for("fury-intensity-per-control").resolve(None).present)


class TestDesignationProbes(TestCase):
    """Each designation row is reported until staff set its field, then clears (#4739).

    U-keep: the dashboard probe has no player path.
    """

    def _present(self, key: str) -> bool:
        return _probe_for(key).resolve(None).present

    def test_social_maneuver_designations(self) -> None:
        from world.combat.factories import SocialManeuverConfigFactory

        keys = (
            "social-maneuver-taunt-check",
            "social-maneuver-demoralize-check",
            "social-maneuver-parley-check",
            "social-maneuver-rally-success-condition",
            "social-maneuver-taunt-success-condition",
        )
        for key in keys:
            self.assertFalse(self._present(key), key)
        SocialManeuverConfigFactory()
        for key in keys:
            self.assertFalse(self._present(key), key)
        SocialManeuverConfigFactory(
            taunt_check_type=CheckTypeFactory(),
            demoralize_check_type=CheckTypeFactory(),
            parley_check_type=CheckTypeFactory(),
            rally_success_condition=ConditionTemplateFactory(),
            taunt_success_condition=ConditionTemplateFactory(),
        )
        for key in keys:
            self.assertTrue(self._present(key), key)

    def test_an_inactive_social_check_type_is_reported(self) -> None:
        from world.combat.factories import SocialManeuverConfigFactory

        keys = (
            "social-maneuver-taunt-check",
            "social-maneuver-demoralize-check",
            "social-maneuver-parley-check",
        )
        SocialManeuverConfigFactory(
            taunt_check_type=CheckTypeFactory(is_active=False),
            demoralize_check_type=CheckTypeFactory(is_active=False),
            parley_check_type=CheckTypeFactory(is_active=False),
        )
        for key in keys:
            self.assertFalse(self._present(key), key)

    def test_an_inactive_rallied_check_type_is_reported(self) -> None:
        from world.combat.constants import SurgeTriggerKind
        from world.combat.factories import SurgeTuningFactory

        SurgeTuningFactory(
            trigger_kind=SurgeTriggerKind.RALLIED, check_type=CheckTypeFactory(is_active=False)
        )
        self.assertFalse(self._present("rallied-tuning-check"))

    def test_rallied_tuning_check(self) -> None:
        from world.combat.constants import SurgeTriggerKind
        from world.combat.factories import SurgeTuningFactory

        self.assertFalse(self._present("rallied-tuning-check"))
        SurgeTuningFactory(trigger_kind=SurgeTriggerKind.TAUNT_RECEIVED)
        self.assertFalse(self._present("rallied-tuning-check"))
        SurgeTuningFactory(trigger_kind=SurgeTriggerKind.RALLIED)
        self.assertTrue(self._present("rallied-tuning-check"))

    def test_audere_designations(self) -> None:
        from world.magic.factories import AudereThresholdFactory

        keys = ("audere-condition", "audere-majora-condition")
        for key in keys:
            self.assertFalse(self._present(key), key)
        threshold = AudereThresholdFactory()
        for key in keys:
            self.assertFalse(self._present(key), key)
        threshold.audere_condition = ConditionTemplateFactory()
        threshold.audere_majora_condition = ConditionTemplateFactory()
        threshold.save()
        for key in keys:
            self.assertTrue(self._present(key), key)

    def test_berserk_designation(self) -> None:
        from world.magic.factories import FuryConfigFactory

        self.assertFalse(self._present("berserk-condition"))
        config = FuryConfigFactory()
        self.assertFalse(self._present("berserk-condition"))
        config.berserk_condition = ConditionTemplateFactory()
        config.save()
        self.assertTrue(self._present("berserk-condition"))

    def test_berserk_compulsion(self) -> None:
        from world.conditions.factories import CompulsionFactory
        from world.magic.factories import FuryConfigFactory

        berserk = ConditionTemplateFactory()
        FuryConfigFactory(berserk_condition=berserk)
        self.assertFalse(self._present("berserk-compulsion"))
        CompulsionFactory(condition=berserk)
        self.assertTrue(self._present("berserk-compulsion"))

    def test_moon_control_loss_trigger(self) -> None:
        from world.conditions.constants import ControlLossFiresOn
        from world.conditions.factories import ControlLossTriggerFactory

        self.assertFalse(self._present("moon-control-loss-trigger"))
        ControlLossTriggerFactory(fires_on=ControlLossFiresOn.MOON_PULL)
        self.assertTrue(self._present("moon-control-loss-trigger"))

    def test_moon_trigger_lists_a_lycan_without_its_condition(self) -> None:
        """Ruling 23: a holder of the grant's drawback distinction with no instance of the
        condition the moon trigger hangs on is listed; giving her the condition clears it."""
        from evennia_extensions.factories import CharacterFactory
        from world.conditions.constants import ControlLossFiresOn
        from world.conditions.factories import ControlLossTriggerFactory
        from world.conditions.services import apply_condition
        from world.distinctions.factories import (
            CharacterDistinctionFactory,
            DistinctionFactory,
        )
        from world.species.factories import SpeciesGiftGrantFactory

        blood = ConditionTemplateFactory(name="Lycan blood")
        ControlLossTriggerFactory(vulnerability=blood, fires_on=ControlLossFiresOn.MOON_PULL)
        moon_bound = DistinctionFactory(name="Moon-Bound")
        SpeciesGiftGrantFactory(drawback_condition=blood, drawback_distinction=moon_bound)
        ysolde = CharacterFactory(db_key="Ysolde")
        sheet = CharacterSheetFactory(character=ysolde)
        CharacterDistinctionFactory(character=sheet, distinction=moon_bound)

        result = _probe_for("moon-control-loss-trigger").resolve(None)
        self.assertFalse(result.present)
        self.assertEqual(result.missing, ("Ysolde",))

        instance = apply_condition(ysolde, blood).instance
        self.assertTrue(self._present("moon-control-loss-trigger"))

        # N5: only a live carrier counts. A resolved or suppressed instance lists her again.
        from django.utils import timezone

        instance.resolved_at = timezone.now()
        instance.save(update_fields=["resolved_at"])
        self.assertFalse(self._present("moon-control-loss-trigger"))
        instance.resolved_at = None
        instance.is_suppressed = True
        instance.save(update_fields=["resolved_at", "is_suppressed"])
        self.assertFalse(self._present("moon-control-loss-trigger"))

    def test_berserk_disengage_penalty(self) -> None:
        from world.combat.factories import SocialManeuverConfigFactory
        from world.combat.models import FleeConfig
        from world.conditions.factories import ConditionCheckModifierFactory
        from world.magic.factories import FuryConfigFactory

        flee_check, parley_check = CheckTypeFactory(), CheckTypeFactory()
        FleeConfig.objects.filter(pk=1).delete()
        FleeConfig.objects.create(pk=1, check_type=flee_check)
        SocialManeuverConfigFactory(parley_check_type=parley_check)
        berserk = ConditionTemplateFactory()
        FuryConfigFactory(berserk_condition=berserk)

        self.assertFalse(self._present("berserk-disengage-penalty"))
        ConditionCheckModifierFactory(condition=berserk, check_type=flee_check, modifier_value=-3)
        # A bonus is not a penalty.
        ConditionCheckModifierFactory(condition=berserk, check_type=parley_check, modifier_value=5)
        result = _probe_for("berserk-disengage-penalty").resolve(None)
        self.assertFalse(result.present)
        self.assertIn("parley check", result.detail)
        self.assertNotIn("flee", result.detail)
        # A penalty authored on the parley check's category reaches the parley roll too.
        ConditionCheckModifierFactory(
            condition=berserk,
            check_type=None,
            check_category=parley_check.category,
            modifier_value=-2,
        )
        self.assertTrue(self._present("berserk-disengage-penalty"))

    def test_vitals_peril_designations(self) -> None:
        from world.vitals.models import VitalsConsequenceConfig

        keys = ("bleed-out-condition", "plummeting-condition")
        for key in keys:
            self.assertFalse(self._present(key), key)
        config, _ = VitalsConsequenceConfig.objects.get_or_create(pk=1)
        for key in keys:
            self.assertFalse(self._present(key), key)
        config.bleed_out_condition = ConditionTemplateFactory()
        config.plummeting_condition = ConditionTemplateFactory()
        config.save()
        for key in keys:
            self.assertTrue(self._present(key), key)

    def test_a_control_loss_band_where_calm_costs_power_is_listed(self) -> None:
        """Only a stored band breaking the #4887 trade rules is reported."""
        from world.conditions.factories import ControlLossBandFactory, ControlLossTriggerFactory
        from world.traits.factories import CheckOutcomeFactory

        key = "control-loss-band-trade"
        trigger = ControlLossTriggerFactory(
            wound=True, vulnerability=ConditionTemplateFactory(name="Probe Rage")
        )
        slip = CheckOutcomeFactory(name="Probe Slip", success_level=-1)
        win = CheckOutcomeFactory(name="Probe Win", success_level=1)
        # factory create() skips clean(), as a fixture load or shell edit would.
        fair = ControlLossBandFactory(trigger=trigger, outcome=slip, intensity=4, control_change=-4)
        good = ControlLossBandFactory(trigger=trigger, outcome=win)
        self.assertTrue(self._present(key))

        fair.intensity = 5
        fair.save()
        good.control_change = -1
        good.save()
        result = _probe_for(key).resolve(None)
        self.assertFalse(result.present)
        self.assertEqual(
            result.missing,
            (
                "Probe Rage (Wounded below a health threshold) / Probe Slip: "
                "Intensity +5, Control -4",
                "Probe Rage (Wounded below a health threshold) / Probe Win: "
                "Intensity +0, Control -1",
            ),
        )

    def test_emotional_condition_on_a_failure_band_is_listed(self) -> None:
        """Only a stored failed-roll band carrying a feeding condition is reported."""
        from world.combat.constants import SurgeTriggerKind
        from world.combat.factories import SurgeDegreeBandFactory, SurgeTuningFactory
        from world.traits.factories import CheckOutcomeFactory

        key = "emotional-condition-on-failure-band"
        tuning = SurgeTuningFactory(trigger_kind=SurgeTriggerKind.RALLIED)
        failure = CheckOutcomeFactory(name="Probe Failure", success_level=-1)
        success = CheckOutcomeFactory(name="Probe Success", success_level=2)
        angry = ConditionTemplateFactory(name="Probe Fury")
        stage = ConditionStageFactory(condition=angry, stage_order=1)
        # A feeding condition on a success band is fine.
        SurgeDegreeBandFactory(tuning=tuning, outcome=success, condition=angry)
        # A failure band carrying it before it fed is fine too.
        SurgeDegreeBandFactory(tuning=tuning, outcome=failure, condition=angry)
        self.assertTrue(self._present(key))

        # Stored past ConditionStage.clean() (save() skips it, like a shell or fixture edit).
        stage.intensity_per_round = 2
        stage.save()
        result = _probe_for(key).resolve(None)
        self.assertFalse(result.present)
        self.assertEqual(result.missing, ("Rallied / Probe Failure: Probe Fury",))


class TestNaturalWeaponTemplatesProbe(TestCase):
    """#4898: a gift's natural weapon template must be Unarmed, skin-layer and untracked."""

    KEY = "natural-weapon-templates"

    def _claws(self, **template_kwargs: object) -> object:
        from world.items.constants import BodyRegion, EquipmentLayer, GearArchetype
        from world.items.factories import ItemTemplateFactory, TemplateSlotFactory
        from world.magic.factories import GiftFactory

        defaults = {
            "name": "Probe Claws",
            "gear_archetype": GearArchetype.UNARMED,
            "base_weapon_damage": 4,
        }
        template = ItemTemplateFactory(**{**defaults, **template_kwargs})
        for region in (BodyRegion.LEFT_HAND, BodyRegion.RIGHT_HAND):
            TemplateSlotFactory(
                template=template, body_region=region, equipment_layer=EquipmentLayer.SKIN
            )
        GiftFactory(name="Probe Clawed", kind=GiftKind.MINOR, natural_weapon_template=template)
        return template

    def test_present_when_no_gift_names_one(self) -> None:
        self.assertTrue(_probe_for(self.KEY).resolve(None).present)

    def test_present_for_a_well_authored_template(self) -> None:
        self._claws()
        self.assertTrue(_probe_for(self.KEY).resolve(None).present)

    def test_lists_each_fault(self) -> None:
        from world.items.constants import BodyRegion, EquipmentLayer, GearArchetype
        from world.items.factories import TemplateSlotFactory

        template = self._claws(gear_archetype=GearArchetype.MELEE_ONE_HAND, max_durability=30)
        TemplateSlotFactory(
            template=template, body_region=BodyRegion.HEAD, equipment_layer=EquipmentLayer.BASE
        )
        result = _probe_for(self.KEY).resolve(None)
        self.assertFalse(result.present)
        self.assertEqual(
            result.missing,
            (
                "Probe Claws: gear kind is One-Handed Melee, not Unarmed; a slot is off the "
                "skin layer, so it collides with worn gear; durability is tracked, so it can "
                "break",
            ),
        )

    def test_lists_a_template_named_by_two_gifts(self) -> None:
        from world.magic.factories import GiftFactory

        template = self._claws()
        GiftFactory(name="Probe Vulpi", kind=GiftKind.MINOR, natural_weapon_template=template)

        result = _probe_for(self.KEY).resolve(None)

        self.assertEqual(
            result.missing,
            (
                "Probe Claws: named by more than one gift (Probe Clawed, Probe Vulpi), so a "
                "holder of both gets a second pair that cannot be worn",
            ),
        )

    def test_lists_a_template_with_no_slots(self) -> None:
        from world.items.constants import GearArchetype
        from world.items.factories import ItemTemplateFactory
        from world.magic.factories import GiftFactory

        template = ItemTemplateFactory(name="Probe Bite", gear_archetype=GearArchetype.UNARMED)
        GiftFactory(name="Probe Fanged", kind=GiftKind.MINOR, natural_weapon_template=template)
        result = _probe_for(self.KEY).resolve(None)
        self.assertEqual(result.missing, ("Probe Bite: it has no slots, so it is never equipped",))


class TestPoolLaneBaselinesProbe(TestCase):
    """The pool and cap lanes need a baseline row per level or their readers raise (#5093)."""

    def _seed_every_lane(self) -> None:
        """The eleven pool, cap and rung lanes plus the seven level-shape lanes (#5424)."""
        seed_pool_and_cap_lanes()
        seed_level_seam_tables()

    def test_a_database_with_no_rows_reports_every_lane(self) -> None:
        result = rc._probe_pool_lane_baselines()
        self.assertFalse(result.present)
        self.assertEqual(len(result.missing), 18)

    def test_the_seeded_rows_are_complete(self) -> None:
        self._seed_every_lane()
        self.assertTrue(rc._probe_pool_lane_baselines().present)

    def test_a_deleted_level_is_reported(self) -> None:
        from world.checks.constants import ModifierLane
        from world.checks.modifier_models import ModifierLevelBaseline

        self._seed_every_lane()
        ModifierLevelBaseline.objects.get(lane=ModifierLane.HOLLOW_MAX, level=7).delete()
        result = rc._probe_pool_lane_baselines()
        self.assertFalse(result.present)
        self.assertEqual(result.missing, ("Hollow maximum: level 7",))

    def test_a_rung_lane_with_no_rows_is_reported(self) -> None:
        from world.checks.constants import ModifierLane
        from world.checks.modifier_models import ModifierLevelBaseline

        self._seed_every_lane()
        ModifierLevelBaseline.objects.filter(lane=ModifierLane.VOW_EFFECT_DAMAGE).delete()
        result = rc._probe_pool_lane_baselines()
        self.assertFalse(result.present)
        self.assertEqual(result.missing, ("Vow effect damage: no rows",))


class TestScaleConfigProbes(TestCase):
    """The development cost, check scale and level tier rows are tuning a database may lack."""

    def _dependency(self, key: str):
        return next(d for d in rc._declarations() if d.key == key)

    def test_each_is_a_tuning_dependency_reporting_a_missing_row(self) -> None:
        for key, label in (
            ("development-cost-config", "DevelopmentCostConfig"),
            ("check-scale-config", "CheckScaleConfig"),
            ("level-tier", "LevelTier"),
        ):
            dependency = self._dependency(key)
            self.assertEqual(dependency.tier, rc.DependencyTier.TUNING, key)
            result = dependency.probe.resolve(None)
            self.assertFalse(result.present, key)
            self.assertEqual(result.detail, f"No {label} rows exist.", key)

    def test_a_seeded_database_reports_them_present(self) -> None:
        from world.checks.scale_config import CheckScaleConfig
        from world.progression.models import DevelopmentCostConfig
        from world.seeds.modifier_values import seed_level_tiers

        DevelopmentCostConfig.get_singleton()
        CheckScaleConfig.get_singleton()
        seed_level_tiers()
        for key in ("development-cost-config", "check-scale-config", "level-tier"):
            self.assertTrue(self._dependency(key).probe.resolve(None).present, key)


class FavorAwardProbeTests(TestCase):
    """Every kind of favor outcome award has a probe naming what a missing row means (#4349)."""

    def test_every_favor_award_kind_has_a_probe(self) -> None:
        from world.worship.constants import FavorAwardKind

        keys = {dep.key for dep in rc._declarations()}
        for kind in FavorAwardKind:
            self.assertIn(f"favor-{kind.value.replace('_', '-')}-awards", keys)

    def test_the_invocation_check_type_probe_says_intervention_stops_too(self) -> None:
        dep = next(d for d in rc._declarations() if d.key == "favor-invocation-check-type")
        self.assertIn("divine intervention", dep.consequence)


class ThreadPerkProbeTests(TestCase):
    """The two thread perk rows count what a player's screen would use, on both sides (#4458)."""

    @staticmethod
    def _flagged_names(result: rc.ProbeResult) -> list[str]:
        return [row.text for row in result.flagged]

    def _nothing(self) -> rc.ProbeResult:
        return _probe_for("thread-perks-that-do-nothing").resolve(None)

    def _flagged(self, name: str) -> bool:
        return name in self._flagged_names(self._nothing())

    def test_the_declarations_say_what_a_player_cannot_do(self) -> None:
        by_key = {dep.key: dep for dep in rc._declarations()}
        points = by_key["thread-perk-points"]
        self.assertEqual(points.tier, rc.DependencyTier.REQUIRED)
        self.assertEqual(
            points.consequence,
            "No thread earns perk points, so a player cannot buy any thread perk.",
        )
        nothing = by_key["thread-perks-that-do-nothing"]
        self.assertEqual(nothing.tier, rc.DependencyTier.TUNING)
        self.assertEqual(
            nothing.consequence,
            "A player can buy this perk and gains nothing from it: no condition with an "
            "effect, vow row or cast payload reaches her.",
        )

    def test_the_points_lane_with_no_row_is_missing_and_links_to_the_lane(self) -> None:
        result = _probe_for("thread-perk-points").resolve(None)
        self.assertFalse(result.present)
        self.assertIn("lane__exact=thread_perk_points", result.admin_url or "")
        self.assertEqual(
            result.detail, "No row of the thread perk points lane gives a thread any points."
        )

    def test_the_points_lane_with_only_zero_rows_is_missing(self) -> None:
        from world.checks.constants import ModifierLane
        from world.checks.modifier_models import ModifierLevelBaseline

        ModifierLevelBaseline.objects.create(
            lane=ModifierLane.THREAD_PERK_POINTS, level=1, baseline=0
        )
        ModifierLevelBaseline.objects.create(lane=ModifierLane.ANIMA_POOL, level=1, baseline=50)
        self.assertFalse(_probe_for("thread-perk-points").resolve(None).present)

    def test_the_points_lane_with_a_row_giving_points_is_present(self) -> None:
        from world.checks.constants import ModifierLane
        from world.checks.modifier_models import ModifierLevelBaseline

        ModifierLevelBaseline.objects.create(
            lane=ModifierLane.THREAD_PERK_POINTS, level=1, baseline=4
        )
        self.assertTrue(_probe_for("thread-perk-points").resolve(None).present)

    def test_a_perk_nothing_reads_is_flagged_with_its_edit_page(self) -> None:
        from django.urls import reverse

        from world.magic.factories import ThreadPerkFactory

        perk = ThreadPerkFactory(name="Idle perk")
        result = self._nothing()
        self.assertFalse(result.present)
        self.assertEqual(
            result.flagged[0].url, reverse("admin:arxii_threadperk_change", args=[perk.pk])
        )

    def test_a_condition_with_no_mechanic_does_not_save_a_perk(self) -> None:
        from world.magic.factories import ThreadPerkFactory

        ThreadPerkFactory(name="Empty condition", condition_template=ConditionTemplateFactory())
        self.assertTrue(self._flagged("Empty condition"))

    def test_a_condition_with_a_mechanic_means_the_perk_does_something(self) -> None:
        from world.magic.factories import ThreadPerkFactory

        template = ConditionTemplateFactory()
        ConditionCheckModifierFactory(condition=template)
        ThreadPerkFactory(name="Wired condition", condition_template=template)
        self.assertFalse(self._flagged("Wired condition"))

    def test_each_vow_row_naming_the_perk_means_it_does_something(self) -> None:
        from world.covenants.factories import (
            VowAddedEffectFactory,
            VowFocusPickFactory,
            VowSituationalPerkFactory,
            VowStatScalingFactory,
        )

        role_less = VowFocusPickFactory(name="Situational only")
        VowSituationalPerkFactory(covenant_role=None, focus_pick=role_less, name="Bonus")
        effect = VowFocusPickFactory(name="Effect only")
        VowAddedEffectFactory(covenant_role=effect.target_covenant_role, focus_pick=effect)
        scaling = VowFocusPickFactory(name="Scaling only")
        VowStatScalingFactory(covenant_role=scaling.target_covenant_role, focus_pick=scaling)
        VowFocusPickFactory(name="Bare vow perk")
        self.assertEqual(self._flagged_names(self._nothing()), ["Bare vow perk"])

    def test_a_cast_payload_counts_on_a_perk_that_can_sit_on_a_technique_thread(self) -> None:
        from world.magic.constants import TargetKind
        from world.magic.factories import (
            ThreadPerkAppliedConditionFactory,
            ThreadPerkDamageProfileFactory,
            ThreadPerkFactory,
        )

        ThreadPerkFactory(name="Any thread intensity", flat_intensity_delta=2)
        ThreadPerkFactory(
            name="Technique line", target_kind=TargetKind.TECHNIQUE, sight_text="Sparks."
        )
        ThreadPerkDamageProfileFactory(perk=ThreadPerkFactory(name="Any thread damage"))
        ThreadPerkAppliedConditionFactory(
            perk=ThreadPerkFactory(name="Technique condition", target_kind=TargetKind.TECHNIQUE)
        )
        self.assertTrue(self._nothing().present)

    def test_a_cast_payload_on_a_perk_that_never_sits_on_a_technique_thread_does_not_count(
        self,
    ) -> None:
        from world.covenants.factories import VowFocusPickFactory
        from world.magic.constants import TargetKind
        from world.magic.factories import (
            ThreadPerkAppliedConditionFactory,
            ThreadPerkDamageProfileFactory,
            ThreadPerkFactory,
        )

        VowFocusPickFactory(name="Vow intensity", flat_intensity_delta=3)
        ThreadPerkFactory(name="Trait line", target_kind=TargetKind.TRAIT, sight_text="Hm.")
        ThreadPerkDamageProfileFactory(
            perk=ThreadPerkFactory(name="Facet damage", target_kind=TargetKind.FACET)
        )
        ThreadPerkAppliedConditionFactory(
            perk=ThreadPerkFactory(name="Gift condition", target_kind=TargetKind.GIFT)
        )
        self.assertEqual(
            sorted(self._flagged_names(self._nothing())),
            ["Facet damage", "Gift condition", "Trait line", "Vow intensity"],
        )

    def test_the_reads_do_not_grow_with_the_number_of_perks(self) -> None:
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        from world.magic.factories import ThreadPerkFactory

        def reads() -> int:
            with CaptureQueriesContext(connection) as queries:
                self._nothing()
            return len(queries)

        template = ConditionTemplateFactory()
        ThreadPerkFactory(condition_template=template)
        one = reads()
        for _ in range(4):
            ThreadPerkFactory(condition_template=ConditionTemplateFactory())
        self.assertEqual(reads(), one)


class TestPrimalMomentRowsProbe(TestCase):
    """The clear moments with no active row are named to staff (#5618)."""

    #: The labels of #5618's table.
    LABELS = (
        "An enemy's weakness was found",
        "An Insight came in a fight",
        "A foe was sized up by a vow",
        "A group was read in a standoff",
        "A hidden condition was found",
        "A masked face was given a name",
        "A clue was found",
        "A secret or a codex entry was learned",
        "A great display",
        "An extreme botch",
        "A critical success against the odds",
        "Magic got away from its caster",
        "Someone was sent flying",
        "A vision came",
        "A roll about a goal",
        "A goal was completed",
        "Success at something liked",
        "Another try after a failure",
        "Digging deep",
    )

    def _result(self) -> rc.ProbeResult:
        return _probe_for("primal-moment-rows").resolve(None)

    def test_with_no_rows_every_new_moment_is_named(self) -> None:
        result = self._result()

        self.assertFalse(result.present)
        self.assertEqual(result.missing, self.LABELS)

    def test_a_switched_off_row_is_still_named_and_active_rows_are_not(self) -> None:
        from world.covenants.perks.constants import MOMENT_SITUATIONS, Situation
        from world.magic.factories import KindlingSituationFactory

        moments = MOMENT_SITUATIONS - {Situation.ROLL_AT_LONG_ODDS}
        rows = {
            situation: KindlingSituationFactory(situation=situation, strength=1)
            for situation in moments
        }
        self.assertTrue(self._result().present)

        row = rows[Situation.CLUE_FOUND]
        row.is_active = False
        row.save()

        result = self._result()
        self.assertEqual(result.missing, ("A clue was found",))
        self.assertEqual(result.detail, "No active kindling situation for: A clue was found.")

    def test_the_line_says_what_a_player_loses_and_links_to_the_resonances(self) -> None:
        dependency = next(d for d in rc._declarations() if d.key == "primal-moment-rows")

        self.assertEqual(dependency.tier, rc.DependencyTier.TUNING)
        self.assertEqual(
            dependency.consequence,
            "The moments listed kindle nothing: a player whose character lives for that "
            "feeling gets no kindling from them.",
        )
        row = rc.DependencyRow(dependency=dependency, result=self._result())
        self.assertIn("/arxii/resonance/", row.admin_url or "")
