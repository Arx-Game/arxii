"""Tests for goal percentage services."""

from django.test import TestCase, tag

from evennia_extensions.factories import AccountFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.distinctions.models import (
    CharacterDistinction,
    Distinction,
    DistinctionCategory,
    DistinctionEffect,
)
from world.goals.factories import CharacterGoalFactory, GoalDomainFactory
from world.goals.models import GoalJournal
from world.goals.services import (
    get_goal_bonus,
    get_goal_bonuses_breakdown,
    get_total_goal_points,
    log_goal_progress,
)
from world.mechanics.models import ModifierCategory, ModifierTarget
from world.mechanics.services import create_distinction_modifiers
from world.progression.models.rewards import ExperiencePointsData
from world.stories.tests.played_by import play_as


class GetGoalBonusTest(TestCase):
    """Tests for get_goal_bonus service function."""

    @classmethod
    def setUpTestData(cls):
        """Set up test data."""
        # Create character with sheet
        cls.character_sheet = CharacterSheetFactory()
        cls.character = cls.character_sheet.character

        # Create goal percent modifier categories
        cls.goal_percent, _ = ModifierCategory.objects.get_or_create(
            name="goal_percent",
            defaults={"description": "Goal percentage modifiers", "display_order": 10},
        )
        cls.goal_points, _ = ModifierCategory.objects.get_or_create(
            name="goal_points",
            defaults={"description": "Goal points modifiers", "display_order": 11},
        )

        # Create percent modifier types
        cls.all_type, _ = ModifierTarget.objects.get_or_create(
            category=cls.goal_percent,
            name="all",
            defaults={"description": "All goals percent modifier"},
        )
        cls.needs_type, _ = ModifierTarget.objects.get_or_create(
            category=cls.goal_percent,
            name="needs",
            defaults={"description": "Needs goal percent modifier"},
        )
        cls.total_points_type, _ = ModifierTarget.objects.get_or_create(
            category=cls.goal_points,
            name="total_points",
            defaults={"description": "Total goal points modifier"},
        )

        # Create goal domains
        cls.needs_domain = GoalDomainFactory(name="Needs")
        cls.standing_domain = GoalDomainFactory(name="Standing")

        # Create personality category
        cls.personality_category, _ = DistinctionCategory.objects.get_or_create(
            slug="personality",
            defaults={"name": "Personality", "display_order": 3},
        )

        # Create Rapacious distinction
        cls.rapacious, _ = Distinction.objects.get_or_create(
            slug="rapacious",
            defaults={
                "name": "Rapacious",
                "category": cls.personality_category,
                "cost_per_rank": 5,
                "max_rank": 3,
            },
        )
        DistinctionEffect.objects.get_or_create(
            distinction=cls.rapacious,
            target=cls.all_type,
            defaults={
                "value_per_rank": 50,
                "description": "+50% all goal modifiers",
            },
        )

        # Create Voracious distinction
        cls.voracious, _ = Distinction.objects.get_or_create(
            slug="voracious",
            defaults={
                "name": "Voracious",
                "category": cls.personality_category,
                "cost_per_rank": 5,
                "max_rank": 3,
            },
        )
        DistinctionEffect.objects.get_or_create(
            distinction=cls.voracious,
            target=cls.needs_type,
            defaults={
                "scaling_values": [100, 200, 300],
                "description": "+100/200/300% Needs goal modifiers",
            },
        )

        # Create Ambitious distinction
        cls.ambitious, _ = Distinction.objects.get_or_create(
            slug="ambitious",
            defaults={
                "name": "Ambitious",
                "category": cls.personality_category,
                "cost_per_rank": 5,
                "max_rank": 1,
            },
        )
        DistinctionEffect.objects.get_or_create(
            distinction=cls.ambitious,
            target=cls.total_points_type,
            defaults={
                "value_per_rank": 30,
                "description": "+30 goal points at character creation",
            },
        )

    def test_base_bonus_no_modifiers(self):
        """Base goal points returned without percentage modifiers."""
        CharacterGoalFactory(
            character=self.character_sheet,
            domain=self.needs_domain,
            points=10,
        )

        bonus = get_goal_bonus(self.character_sheet, self.needs_domain)
        assert bonus == 10

    def test_zero_points_returns_zero(self):
        """Zero base points returns zero regardless of multipliers."""
        CharacterGoalFactory(
            character=self.character_sheet,
            domain=self.needs_domain,
            points=0,
        )

        bonus = get_goal_bonus(self.character_sheet, self.needs_domain)
        assert bonus == 0

    def test_missing_goal_returns_zero(self):
        """Missing CharacterGoal returns zero."""
        bonus = get_goal_bonus(self.character_sheet, self.needs_domain)
        assert bonus == 0

    def test_rapacious_applies_all_percent(self):
        """Rapacious +50% applies to all goal bonuses."""
        CharacterGoalFactory(
            character=self.character_sheet,
            domain=self.needs_domain,
            points=10,
        )
        CharacterGoalFactory(
            character=self.character_sheet,
            domain=self.standing_domain,
            points=8,
        )

        # Grant Rapacious distinction
        char_distinction = CharacterDistinction.objects.create(
            character=self.character.sheet_data,
            distinction=self.rapacious,
            rank=1,
        )
        create_distinction_modifiers(char_distinction)

        # 10 * 1.5 = 15
        needs_bonus = get_goal_bonus(self.character_sheet, self.needs_domain)
        assert needs_bonus == 15

        # 8 * 1.5 = 12
        standing_bonus = get_goal_bonus(self.character_sheet, self.standing_domain)
        assert standing_bonus == 12

    def test_voracious_applies_needs_only(self):
        """Voracious applies only to Needs goals."""
        CharacterGoalFactory(
            character=self.character_sheet,
            domain=self.needs_domain,
            points=10,
        )
        CharacterGoalFactory(
            character=self.character_sheet,
            domain=self.standing_domain,
            points=8,
        )

        # Grant Voracious at rank 1 (+100%)
        char_distinction = CharacterDistinction.objects.create(
            character=self.character.sheet_data,
            distinction=self.voracious,
            rank=1,
        )
        create_distinction_modifiers(char_distinction)

        # Needs: 10 * 2.0 = 20
        needs_bonus = get_goal_bonus(self.character_sheet, self.needs_domain)
        assert needs_bonus == 20

        # Standing: no modifier, stays 8
        standing_bonus = get_goal_bonus(self.character_sheet, self.standing_domain)
        assert standing_bonus == 8

    def test_voracious_rank_scaling(self):
        """Voracious scales with rank: +100/200/300%."""
        CharacterGoalFactory(
            character=self.character_sheet,
            domain=self.needs_domain,
            points=10,
        )

        # Grant Voracious at rank 3 (+300%)
        char_distinction = CharacterDistinction.objects.create(
            character=self.character.sheet_data,
            distinction=self.voracious,
            rank=3,
        )
        create_distinction_modifiers(char_distinction)

        # 10 * 4.0 = 40
        bonus = get_goal_bonus(self.character_sheet, self.needs_domain)
        assert bonus == 40

    def test_combined_all_and_domain_modifiers(self):
        """All percent and domain percent stack additively."""
        CharacterGoalFactory(
            character=self.character_sheet,
            domain=self.needs_domain,
            points=10,
        )

        # Grant both distinctions
        rapacious_cd = CharacterDistinction.objects.create(
            character=self.character.sheet_data,
            distinction=self.rapacious,
            rank=1,
        )
        create_distinction_modifiers(rapacious_cd)

        voracious_cd = CharacterDistinction.objects.create(
            character=self.character.sheet_data,
            distinction=self.voracious,
            rank=1,
        )
        create_distinction_modifiers(voracious_cd)

        # Rapacious: +50%, Voracious: +100% = +150% total
        # 10 * 2.5 = 25
        bonus = get_goal_bonus(self.character_sheet, self.needs_domain)
        assert bonus == 25


class GetTotalGoalPointsTest(TestCase):
    """Tests for get_total_goal_points service function."""

    @classmethod
    def setUpTestData(cls):
        """Set up test data."""
        cls.character_sheet = CharacterSheetFactory()
        cls.character = cls.character_sheet.character

        # Create goal points modifier category and type
        cls.goal_points, _ = ModifierCategory.objects.get_or_create(
            name="goal_points",
            defaults={"description": "Goal points modifiers", "display_order": 11},
        )
        cls.total_points_type, _ = ModifierTarget.objects.get_or_create(
            category=cls.goal_points,
            name="total_points",
            defaults={"description": "Total goal points modifier"},
        )

        # Create personality category and Ambitious distinction
        cls.personality_category, _ = DistinctionCategory.objects.get_or_create(
            slug="personality",
            defaults={"name": "Personality", "display_order": 3},
        )
        cls.ambitious, _ = Distinction.objects.get_or_create(
            slug="ambitious",
            defaults={
                "name": "Ambitious",
                "category": cls.personality_category,
                "cost_per_rank": 5,
                "max_rank": 1,
            },
        )
        DistinctionEffect.objects.get_or_create(
            distinction=cls.ambitious,
            target=cls.total_points_type,
            defaults={
                "value_per_rank": 30,
                "description": "+30 goal points at character creation",
            },
        )

    def test_base_points_no_modifiers(self):
        """Base 30 points without modifiers."""
        total = get_total_goal_points(self.character_sheet)
        assert total == 30

    def test_ambitious_adds_points(self):
        """Ambitious adds 30 goal points."""
        char_distinction = CharacterDistinction.objects.create(
            character=self.character.sheet_data,
            distinction=self.ambitious,
            rank=1,
        )
        create_distinction_modifiers(char_distinction)

        total = get_total_goal_points(self.character_sheet)
        assert total == 60  # 30 base + 30 from Ambitious


class GetGoalBonusesBreakdownTest(TestCase):
    """Tests for get_goal_bonuses_breakdown service function."""

    @classmethod
    def setUpTestData(cls):
        """Set up test data."""
        cls.character_sheet = CharacterSheetFactory()
        cls.character = cls.character_sheet.character

        # Create goal percent modifier category
        cls.goal_percent, _ = ModifierCategory.objects.get_or_create(
            name="goal_percent",
            defaults={"description": "Goal percentage modifiers", "display_order": 10},
        )
        cls.all_type, _ = ModifierTarget.objects.get_or_create(
            category=cls.goal_percent,
            name="all",
            defaults={"description": "All goals percent modifier"},
        )

        # Create goal domain
        cls.needs_domain = GoalDomainFactory(name="Needs")

        # Create Rapacious distinction
        cls.personality_category, _ = DistinctionCategory.objects.get_or_create(
            slug="personality",
            defaults={"name": "Personality", "display_order": 3},
        )
        cls.rapacious, _ = Distinction.objects.get_or_create(
            slug="rapacious",
            defaults={
                "name": "Rapacious",
                "category": cls.personality_category,
                "cost_per_rank": 5,
                "max_rank": 3,
            },
        )
        DistinctionEffect.objects.get_or_create(
            distinction=cls.rapacious,
            target=cls.all_type,
            defaults={
                "value_per_rank": 50,
                "description": "+50% all goal modifiers",
            },
        )

    def test_breakdown_includes_all_domains(self):
        """Breakdown includes all goal domains."""
        CharacterGoalFactory(
            character=self.character_sheet,
            domain=self.needs_domain,
            points=10,
        )

        breakdown = get_goal_bonuses_breakdown(self.character_sheet)

        assert "Needs" in breakdown
        assert breakdown["Needs"].base_points == 10
        assert breakdown["Needs"].percent_modifier == 0
        assert breakdown["Needs"].final_bonus == 10

    def test_breakdown_shows_percent_modifiers(self):
        """Breakdown shows percentage modifiers."""
        CharacterGoalFactory(
            character=self.character_sheet,
            domain=self.needs_domain,
            points=10,
        )

        char_distinction = CharacterDistinction.objects.create(
            character=self.character.sheet_data,
            distinction=self.rapacious,
            rank=1,
        )
        create_distinction_modifiers(char_distinction)

        breakdown = get_goal_bonuses_breakdown(self.character_sheet)

        assert breakdown["Needs"].base_points == 10
        assert breakdown["Needs"].percent_modifier == 50
        assert breakdown["Needs"].final_bonus == 15


class ApplyGoalTests(TestCase):
    """Owner-claimed goal application with a per-cron-day budget (#940)."""

    @classmethod
    def setUpTestData(cls):
        cls.character_sheet = CharacterSheetFactory()
        cls.character = cls.character_sheet.character
        cls.domain = GoalDomainFactory(name="vengeance")
        cls.goal = CharacterGoalFactory(character=cls.character_sheet, domain=cls.domain, points=10)

    def test_apply_returns_bonus_and_records(self):
        from world.goals.models import GoalApplication
        from world.goals.services import apply_goal

        bonus = apply_goal(self.goal, context="Facing the man who burned Duskshire")

        assert bonus == 10
        application = GoalApplication.objects.get()
        assert application.bonus_granted == 10
        assert application.goal == self.goal

    def test_second_application_same_day_rejected(self):
        from django.core.exceptions import ValidationError

        from world.goals.services import apply_goal

        apply_goal(self.goal)
        with self.assertRaises(ValidationError):
            apply_goal(self.goal)

    def test_budget_is_per_character_across_goals(self):
        from django.core.exceptions import ValidationError

        from world.goals.services import apply_goal

        other_domain = GoalDomainFactory(name="legacy")
        other_goal = CharacterGoalFactory(
            character=self.character_sheet, domain=other_domain, points=5
        )
        apply_goal(self.goal)
        with self.assertRaises(ValidationError):
            apply_goal(other_goal)  # one budget per character, not per goal

    def test_distinction_raises_budget(self):
        from world.goals.services import (
            APPLICATIONS_PER_DAY_TARGET,
            apply_goal,
            get_daily_application_budget,
        )
        from world.mechanics.constants import GOAL_POINTS_CATEGORY_NAME
        from world.mechanics.models import CharacterModifier, ModifierSource

        category, _ = ModifierCategory.objects.get_or_create(name=GOAL_POINTS_CATEGORY_NAME)
        target, _ = ModifierTarget.objects.get_or_create(
            name=APPLICATIONS_PER_DAY_TARGET, category=category
        )
        dist_category = DistinctionCategory.objects.create(name="Driven")
        distinction = Distinction.objects.create(name="Relentless", category=dist_category)
        effect = DistinctionEffect.objects.create(
            distinction=distinction, target=target, value_per_rank=1
        )
        char_dist = CharacterDistinction.objects.create(
            character=self.character.sheet_data, distinction=distinction
        )
        source = ModifierSource.objects.create(
            distinction_effect=effect, character_distinction=char_dist
        )
        CharacterModifier.objects.create(
            character=self.character_sheet, target=target, value=1, source=source
        )

        assert get_daily_application_budget(self.character_sheet) == 2
        apply_goal(self.goal)
        apply_goal(self.goal)  # second use allowed by the distinction


class LogGoalProgressXPTests(TestCase):
    """log_goal_progress grants real account XP, capped per game week (#3004)."""

    def setUp(self) -> None:
        self.account = AccountFactory()
        self.sheet = CharacterSheetFactory()
        play_as(self.account, self.sheet)

    def _log(self, title: str) -> GoalJournal:
        return log_goal_progress(
            character=self.sheet,
            domain=None,
            title=title,
            content="Progress notes.",
        )

    @tag("regression")
    def test_first_log_grants_xp_to_the_account(self) -> None:
        """Regression for #5288. The writer's account comes from the roster tenure, so a
        goal journal written by a character nobody is logged in as still earns XP."""
        assert self.sheet.character.db_account is None
        journal = self._log("First")
        assert journal.xp_awarded == 1
        tracker = ExperiencePointsData.objects.get(account=self.account)
        assert tracker.total_earned == 1

    def test_fourth_log_in_the_same_week_grants_nothing(self) -> None:
        for i in range(3):
            self._log(f"Entry {i}")
        fourth = self._log("Fourth")

        assert fourth.xp_awarded == 0
        tracker = ExperiencePointsData.objects.get(account=self.account)
        assert tracker.total_earned == 3

    def test_entry_records_the_game_week_it_counted_against(self) -> None:
        journal = self._log("First")
        assert journal.game_week is not None

    def test_cap_resets_on_a_new_game_week(self) -> None:
        """The ladder is per game week, so a rollover restores the grant."""
        from world.game_clock.week_services import advance_game_week

        for i in range(3):
            self._log(f"Entry {i}")
        advance_game_week()

        fresh = self._log("New week")

        assert fresh.xp_awarded == 1
        tracker = ExperiencePointsData.objects.get(account=self.account)
        assert tracker.total_earned == 4
