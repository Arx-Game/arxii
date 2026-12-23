"""Tests for periodic batch task functions."""

from datetime import timedelta

from django.test import TestCase, tag
from django.utils import timezone

from world.game_clock.tasks import (
    batch_ap_daily_regen,
    batch_ap_weekly_regen,
    batch_condition_expiration_cleanup,
    batch_form_expiration_cleanup,
    batch_journal_weekly_reset,
)


class BatchJournalWeeklyResetTests(TestCase):
    def test_resets_trackers_from_old_week(self) -> None:
        from world.character_sheets.factories import CharacterSheetFactory
        from world.game_clock.week_services import advance_game_week, get_current_game_week
        from world.journals.models import WeeklyJournalXP

        old_week = get_current_game_week()
        sheet = CharacterSheetFactory()
        tracker = WeeklyJournalXP.objects.create(
            character_sheet=sheet, posts_this_week=3, praised_this_week=True, game_week=old_week
        )

        advance_game_week()
        batch_journal_weekly_reset()

        WeeklyJournalXP.flush_instance_cache()
        tracker.refresh_from_db()
        self.assertEqual(tracker.posts_this_week, 0)
        self.assertFalse(tracker.praised_this_week)

    def test_skips_current_week_trackers(self) -> None:
        from world.character_sheets.factories import CharacterSheetFactory
        from world.game_clock.week_services import get_current_game_week
        from world.journals.models import WeeklyJournalXP

        current_week = get_current_game_week()
        sheet = CharacterSheetFactory()
        WeeklyJournalXP.objects.create(
            character_sheet=sheet, posts_this_week=2, game_week=current_week
        )

        batch_journal_weekly_reset()

        tracker = WeeklyJournalXP.objects.get(character_sheet=sheet)
        self.assertEqual(tracker.posts_this_week, 2)


class BatchApDailyRegenTests(TestCase):
    """Tests for batch AP daily regen with modifier annotations."""

    @classmethod
    def setUpTestData(cls) -> None:
        from world.action_points.factories import ActionPointConfigFactory
        from world.character_sheets.factories import CharacterSheetFactory
        from world.mechanics.factories import ModifierCategoryFactory, ModifierTargetFactory

        cls.config = ActionPointConfigFactory(daily_regen=5, is_active=True)
        cls.ap_category = ModifierCategoryFactory(name="action_points")
        cls.daily_target = ModifierTargetFactory(name="ap_daily_regen", category=cls.ap_category)
        cls.max_target = ModifierTargetFactory(name="ap_maximum", category=cls.ap_category)

        # Character with sheet (for modifiers)
        cls.character = CharacterSheetFactory().character

    def test_basic_regen_no_modifiers(self) -> None:
        """Pools regenerate at base rate without modifiers."""
        from world.action_points.factories import ActionPointPoolFactory

        pool = ActionPointPoolFactory(character=self.character.sheet_data, current=100, maximum=200)

        batch_ap_daily_regen()

        pool.refresh_from_db()
        self.assertEqual(pool.current, 105)

    def test_skips_pools_at_maximum(self) -> None:
        """Pools already at maximum are not updated."""
        from world.action_points.factories import ActionPointPoolFactory

        pool = ActionPointPoolFactory(character=self.character.sheet_data, current=200, maximum=200)

        batch_ap_daily_regen()

        pool.refresh_from_db()
        self.assertEqual(pool.current, 200)

    def test_daily_regen_stamps_timestamp(self) -> None:
        """Regenerated pools get last_daily_regen stamped (admin display)."""
        from world.action_points.factories import ActionPointPoolFactory

        pool = ActionPointPoolFactory(character=self.character.sheet_data, current=100, maximum=200)
        old_timestamp = pool.last_daily_regen

        batch_ap_daily_regen()

        pool.refresh_from_db()
        self.assertEqual(pool.current, 105)
        self.assertGreater(pool.last_daily_regen, old_timestamp)

    def test_regen_with_positive_modifier(self) -> None:
        """Positive modifier increases regen amount in batch."""
        from world.action_points.factories import ActionPointPoolFactory
        from world.character_sheets.factories import CharacterSheetFactory
        from world.distinctions.factories import (
            CharacterDistinctionFactory,
            DistinctionEffectFactory,
        )
        from world.mechanics.models import CharacterModifier, ModifierSource

        sheet = CharacterSheetFactory(character=self.character)
        effect = DistinctionEffectFactory(target=self.daily_target, value_per_rank=3)
        char_dist = CharacterDistinctionFactory(character=sheet)
        source = ModifierSource.objects.create(
            distinction_effect=effect, character_distinction=char_dist
        )
        CharacterModifier.objects.create(
            character=sheet, target=effect.target, value=3, source=source
        )

        pool = ActionPointPoolFactory(character=self.character.sheet_data, current=100, maximum=200)

        batch_ap_daily_regen()

        pool.refresh_from_db()
        self.assertEqual(pool.current, 108)  # 5 base + 3 modifier

    def test_regen_with_max_modifier(self) -> None:
        """Maximum modifier allows regen beyond base maximum."""
        from world.action_points.factories import ActionPointPoolFactory
        from world.character_sheets.factories import CharacterSheetFactory
        from world.distinctions.factories import (
            CharacterDistinctionFactory,
            DistinctionEffectFactory,
        )
        from world.mechanics.models import CharacterModifier, ModifierSource

        sheet = CharacterSheetFactory(character=self.character)
        effect = DistinctionEffectFactory(target=self.max_target, value_per_rank=100)
        char_dist = CharacterDistinctionFactory(character=sheet)
        source = ModifierSource.objects.create(
            distinction_effect=effect, character_distinction=char_dist
        )
        CharacterModifier.objects.create(
            character=sheet, target=effect.target, value=100, source=source
        )

        # At base max but below effective max (200 + 100 = 300)
        pool = ActionPointPoolFactory(character=self.character.sheet_data, current=200, maximum=200)

        batch_ap_daily_regen()

        pool.refresh_from_db()
        self.assertEqual(pool.current, 205)  # Still has room under effective max of 300


class BatchApWeeklyRegenTests(TestCase):
    """Tests for batch AP weekly regen."""

    @classmethod
    def setUpTestData(cls) -> None:
        from world.mechanics.factories import ModifierCategoryFactory, ModifierTargetFactory

        ap_category = ModifierCategoryFactory(name="action_points")
        ModifierTargetFactory(name="ap_weekly_regen", category=ap_category)
        ModifierTargetFactory(name="ap_maximum", category=ap_category)

    def test_basic_weekly_regen(self) -> None:
        """Pools regenerate at weekly rate."""
        from world.action_points.factories import ActionPointConfigFactory, ActionPointPoolFactory
        from world.character_sheets.factories import CharacterSheetFactory

        ActionPointConfigFactory(weekly_regen=100, is_active=True)
        character = CharacterSheetFactory().character
        pool = ActionPointPoolFactory(character=character.sheet_data, current=50, maximum=200)

        batch_ap_weekly_regen()

        pool.refresh_from_db()
        self.assertEqual(pool.current, 150)


class RelationshipDepthTaskTests(TestCase):
    """The weekly relationship-depth processor delegates to the service layer (#3957)."""

    def test_calls_through_to_process_weekly_relationship_allocations(self) -> None:
        from unittest.mock import patch

        from world.game_clock.tasks import _run_relationship_depth

        with patch(
            "world.relationships.services.process_weekly_relationship_allocations",
            return_value=3,
        ) as processed:
            _run_relationship_depth()

        processed.assert_called_once()

    def test_registered_in_the_weekly_rollover_processor_list(self) -> None:
        """The orchestrator's processors list carries the new callable, not the old one."""
        import inspect

        from world.game_clock.tasks import weekly_rollover_task

        source = inspect.getsource(weekly_rollover_task)
        self.assertIn("_run_relationship_depth", source)
        self.assertNotIn("batch_relationship_weekly_reset", source)


class TaggedDevelopmentTaskTests(TestCase):
    """The weekly processor for a card's development from tagged checks (#5381)."""

    def test_calls_through_to_the_quirks_weekly_task(self) -> None:
        from unittest.mock import patch

        from world.game_clock.tasks import _run_tagged_development

        with patch("world.quirks.rewards.weekly_tagged_development_task") as processed:
            _run_tagged_development()

        processed.assert_called_once()

    def test_registered_in_the_weekly_rollover_after_the_nominations(self) -> None:
        """It counts the week's nominations, so it runs after they are settled."""
        import inspect

        from world.game_clock.tasks import weekly_rollover_task

        source = inspect.getsource(weekly_rollover_task)
        self.assertIn("_run_tagged_development", source)
        self.assertLess(
            source.index("_run_nomination_processing"), source.index("_run_tagged_development")
        )


class BatchFormExpirationTests(TestCase):
    def test_deletes_expired_real_time_changes(self) -> None:
        from world.forms.factories import TemporaryFormChangeFactory
        from world.forms.models import DurationType, TemporaryFormChange

        expired = TemporaryFormChangeFactory(
            duration_type=DurationType.REAL_TIME,
            expires_at=timezone.now() - timedelta(hours=1),
        )
        active = TemporaryFormChangeFactory(
            duration_type=DurationType.REAL_TIME,
            expires_at=timezone.now() + timedelta(hours=1),
        )
        permanent = TemporaryFormChangeFactory(
            duration_type=DurationType.UNTIL_REMOVED,
        )

        batch_form_expiration_cleanup()

        remaining_pks = set(TemporaryFormChange.objects.values_list("pk", flat=True))
        self.assertNotIn(expired.pk, remaining_pks)
        self.assertIn(active.pk, remaining_pks)
        self.assertIn(permanent.pk, remaining_pks)


class BatchConditionExpirationTests(TestCase):
    def test_deletes_expired_conditions(self) -> None:
        from world.conditions.constants import DurationType
        from world.conditions.factories import ConditionInstanceFactory, ConditionTemplateFactory
        from world.conditions.models import ConditionInstance

        template = ConditionTemplateFactory(default_duration_type=DurationType.INGAME_TIME)
        expired = ConditionInstanceFactory(
            condition=template,
            expires_at=timezone.now() - timedelta(hours=1),
        )
        active = ConditionInstanceFactory(
            expires_at=timezone.now() + timedelta(hours=1),
        )
        no_expiry = ConditionInstanceFactory(expires_at=None)

        batch_condition_expiration_cleanup()

        remaining_pks = set(ConditionInstance.objects.values_list("pk", flat=True))
        self.assertNotIn(expired.pk, remaining_pks)
        self.assertIn(active.pk, remaining_pks)
        self.assertIn(no_expiry.pk, remaining_pks)

    def test_converted_rounds_row_survives_but_ingame_time_row_is_deleted(self) -> None:
        from world.conditions.constants import DurationType
        from world.conditions.factories import ConditionInstanceFactory, ConditionTemplateFactory
        from world.conditions.models import ConditionInstance

        past = timezone.now() - timedelta(hours=1)
        converted = ConditionInstanceFactory(
            condition=ConditionTemplateFactory(default_duration_type=DurationType.ROUNDS),
            rounds_remaining=None,
            expires_at=past,
            last_settled_tick_at=past,
        )
        timed = ConditionInstanceFactory(
            condition=ConditionTemplateFactory(default_duration_type=DurationType.INGAME_TIME),
            expires_at=past,
        )

        batch_condition_expiration_cleanup()

        remaining_pks = set(ConditionInstance.objects.values_list("pk", flat=True))
        self.assertIn(converted.pk, remaining_pks)
        self.assertNotIn(timed.pk, remaining_pks)


class ProtagonismLockApRegenTests(TestCase):
    """Gate 10.3 — protagonism-locked characters do not receive AP regen."""

    @classmethod
    def setUpTestData(cls) -> None:
        from world.action_points.factories import ActionPointConfigFactory
        from world.mechanics.factories import ModifierCategoryFactory, ModifierTargetFactory

        ActionPointConfigFactory(daily_regen=5, weekly_regen=100, is_active=True)
        ap_category = ModifierCategoryFactory(name="action_points")
        ModifierTargetFactory(name="ap_daily_regen", category=ap_category)
        ModifierTargetFactory(name="ap_weekly_regen", category=ap_category)
        ModifierTargetFactory(name="ap_maximum", category=ap_category)

    def _make_subsumed_pool(self):
        """Create an ActionPointPool for a protagonism-locked character."""
        from world.action_points.factories import ActionPointPoolFactory
        from world.character_sheets.factories import CharacterSheetFactory
        from world.magic.factories import ResonanceFactory, with_corruption_at_stage

        sheet = CharacterSheetFactory()
        resonance = ResonanceFactory()
        with_corruption_at_stage(sheet, resonance, stage=5)
        return ActionPointPoolFactory(character=sheet, current=50, maximum=200)

    def test_locked_sheet_skipped_by_daily_regen(self) -> None:
        pool = self._make_subsumed_pool()
        original_current = pool.current

        from world.game_clock.tasks import batch_ap_daily_regen

        batch_ap_daily_regen()

        pool.refresh_from_db()
        self.assertEqual(pool.current, original_current)

    def test_locked_sheet_skipped_by_weekly_regen(self) -> None:
        pool = self._make_subsumed_pool()
        original_current = pool.current

        from world.game_clock.tasks import batch_ap_weekly_regen

        batch_ap_weekly_regen()

        pool.refresh_from_db()
        self.assertEqual(pool.current, original_current)


class Scope6TaskRegistrationTests(TestCase):
    """Phase 10: anima regen and condition decay scheduler tasks registered."""

    def setUp(self) -> None:
        from world.game_clock.task_registry import clear_registry

        clear_registry()

    def test_scope6_tasks_registered(self) -> None:
        from world.game_clock.task_registry import get_registered_tasks
        from world.game_clock.tasks import register_all_tasks

        register_all_tasks()

        keys = {t.task_key for t in get_registered_tasks()}
        self.assertIn("magic.anima_regen_daily", keys)
        self.assertIn("conditions.decay_daily", keys)
        self.assertIn("conditions.chronic_daily", keys)

    def test_scope6_tasks_callables_runnable(self) -> None:
        """Smoke test: both new tasks' callables can be invoked without error."""
        from world.conditions.services import decay_all_conditions_tick
        from world.magic.models.anima import AnimaConfig
        from world.magic.services.anima import anima_regen_tick
        from world.mechanics.factories import PropertyFactory

        # Create the blocking property before calling anima_regen_tick
        config = AnimaConfig.get_singleton()
        PropertyFactory(name=config.daily_regen_blocking_property_key)

        # Empty DB is a fine smoke test — both functions bulk-query and return
        # summary dataclasses; no fixtures are required for a crash check.
        anima_summary = anima_regen_tick()
        self.assertEqual(anima_summary.examined, 0)

        decay_summary = decay_all_conditions_tick()
        # Just assert it returned something truthy-typed without raising.
        self.assertIsNotNone(decay_summary)


class AnimaRegenWithoutBlockingPropertyTests(TestCase):
    """The daily regen task must not crash where the blocking property row is missing."""

    @tag("regression")
    def test_regen_treats_a_missing_blocking_property_as_nothing_blocked(self) -> None:
        """Regression for #5363. The tick raised Property.DoesNotExist and the task failed."""
        from world.magic.factories import CharacterAnimaFactory
        from world.magic.models.anima import AnimaConfig
        from world.magic.services.anima import anima_regen_tick

        config = AnimaConfig.get_singleton()
        config.daily_regen_percent = 30
        config.save(update_fields=["daily_regen_percent"])
        anima = CharacterAnimaFactory(current=0, maximum=10)

        summary = anima_regen_tick()

        anima.refresh_from_db()
        self.assertEqual(summary.regenerated, 1)
        self.assertEqual(summary.condition_blocked, 0)
        self.assertEqual(anima.current, 3)


class SpecCResonanceGainTaskRegistrationTests(TestCase):
    """Task 22: resonance daily + weekly settlement ticks registered in game_clock."""

    def setUp(self) -> None:
        from world.game_clock.task_registry import clear_registry

        clear_registry()

    def test_daily_tick_registered(self) -> None:
        from world.game_clock.task_registry import get_registered_tasks
        from world.game_clock.tasks import register_all_tasks

        register_all_tasks()

        keys = {t.task_key for t in get_registered_tasks()}
        self.assertIn("magic.resonance_daily", keys)

    def test_weekly_settlement_registered(self) -> None:
        from world.game_clock.task_registry import get_registered_tasks
        from world.game_clock.tasks import register_all_tasks

        register_all_tasks()

        keys = {t.task_key for t in get_registered_tasks()}
        self.assertIn("magic.resonance_weekly_settlement", keys)

    def test_resonance_tasks_callables_runnable(self) -> None:
        """Smoke test: both resonance task callables run without error on an empty DB."""
        from world.magic.services.gain import resonance_daily_tick, resonance_weekly_settlement_tick

        daily_summary = resonance_daily_tick()
        self.assertIsNotNone(daily_summary)

        weekly_summary = resonance_weekly_settlement_tick()
        self.assertIsNotNone(weekly_summary)


class WeeklyMoneyOrderingWiringTests(TestCase):
    """The real registrations carry the anchor and bands ADR-0150 depends on (#2609)."""

    def setUp(self) -> None:
        from world.game_clock.task_registry import clear_registry

        clear_registry()

    def tearDown(self) -> None:
        from world.game_clock.task_registry import clear_registry

        clear_registry()

    def _registered(self) -> dict:
        from world.game_clock.task_registry import get_registered_tasks
        from world.game_clock.tasks import register_all_tasks

        register_all_tasks()
        return {t.task_key: t for t in get_registered_tasks()}

    def test_upkeep_shares_the_rollover_anchor(self) -> None:
        """Without a shared anchor the bands never come into play at all."""
        tasks = self._registered()
        upkeep = tasks["buildings.weekly_upkeep"]
        rollover = tasks["weekly_rollover"]

        self.assertEqual(upkeep.anchor_weekday, rollover.anchor_weekday)
        self.assertEqual(upkeep.anchor_hour_utc, rollover.anchor_hour_utc)
        self.assertIsNotNone(upkeep.anchor_weekday)

    def test_rollover_outranks_upkeep(self) -> None:
        """Income lands before upkeep drains (ADR-0150)."""
        from world.game_clock.task_registry import CronPhase

        tasks = self._registered()

        self.assertEqual(tasks["weekly_rollover"].phase, CronPhase.ECONOMY)
        self.assertEqual(tasks["buildings.weekly_upkeep"].phase, CronPhase.UPKEEP)
        self.assertLess(
            tasks["weekly_rollover"].phase,
            tasks["buildings.weekly_upkeep"].phase,
        )


class SettledEffectsTaskRegistrationTests(TestCase):
    """#4120: the settled-effects tick is registered every minute in the cleanup phase."""

    def test_registered_every_minute_in_cleanup_phase(self) -> None:
        from datetime import timedelta

        from world.game_clock.task_registry import CronPhase, clear_registry, get_registered_tasks
        from world.game_clock.tasks import register_all_tasks

        clear_registry()
        self.addCleanup(clear_registry)
        register_all_tasks()

        tasks = {t.task_key: t for t in get_registered_tasks()}
        self.assertIn("conditions.settled_effects", tasks)
        self.assertEqual(tasks["conditions.settled_effects"].interval, timedelta(minutes=1))
        self.assertEqual(tasks["conditions.settled_effects"].phase, CronPhase.CLEANUP)


class MemorySnapshotTaskTests(TestCase):
    """The periodic memory snapshot (#3200).

    The value of this task is that its line survives the restart that erases
    every other trace of an OOM kill, so the tests assert the line is actually
    emitted and carries the numbers an incident needs — not merely that the
    call returns.
    """

    def test_registered_in_cleanup_phase(self) -> None:
        from world.game_clock.task_registry import CronPhase, get_registered_tasks
        from world.game_clock.tasks import register_all_tasks

        register_all_tasks()

        tasks = {t.task_key: t for t in get_registered_tasks()}
        self.assertIn("ops.memory_snapshot", tasks)
        # Observes without mutating, so it reads state after the tasks that
        # change it.
        self.assertEqual(tasks["ops.memory_snapshot"].phase, CronPhase.CLEANUP)

    def test_logs_cache_totals_and_rss(self) -> None:
        from world.game_clock.tasks import memory_snapshot_task

        with self.assertLogs("world.game_clock.tasks", level="INFO") as captured:
            memory_snapshot_task()

        line = "\n".join(captured.output)
        self.assertIn("Memory snapshot", line)
        self.assertIn("idmapper_objects=", line)
        self.assertIn("rss=", line)

    def test_names_the_largest_cached_class(self) -> None:
        """The per-class breakdown answers 'which model is growing'."""
        from unittest.mock import patch

        from world.game_clock.tasks import memory_snapshot_task

        with patch(
            "evennia.utils.idmapper.models.cache_size",
            return_value=(1234, {"SmallThing": 4, "BigThing": 999}),
        ):
            with self.assertLogs("world.game_clock.tasks", level="INFO") as captured:
                memory_snapshot_task()

        line = "\n".join(captured.output)
        self.assertIn("idmapper_objects=1234", line)
        self.assertIn("BigThing=999", line)

    def test_rss_unavailable_does_not_raise(self) -> None:
        """A non-Linux dev box still logs the cache figures."""
        from unittest.mock import patch

        from world.game_clock.tasks import memory_snapshot_task

        with patch("world.game_clock.tasks._process_rss_mb", return_value=None):
            with self.assertLogs("world.game_clock.tasks", level="INFO") as captured:
                memory_snapshot_task()

        self.assertIn("rss=unavailable", "\n".join(captured.output))
