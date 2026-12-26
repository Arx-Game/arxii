"""Journeys: a skill the character trained shows the same on the sheet and in her rolls (#4496).

A skill's rating is its trait's ``CharacterTraitValue``: the sheet shows it and a check
reads it (#5010). Ysmay raises a skill every way the game lets her
after creation (a weekly training tick, an XP breakthrough, a level-up from use), and
after each one the number on her sheet and the skill points a check on that skill is
worth are the same. Rust never changes a rating, and a tick leaves it alone.

Training and use develop one ledger (``DevelopmentPoints``, #5010): it counts from the
rating she was made with, and one weekly rust pass spares a skill she trained or used.

The expected numbers come from the rules the issue and the skills docs state: weekly
training pays ``5 x AP x path level`` development points, a skill step costs a tenth of
its level band on the shared curve (10 for steps 10 to 19, 22 for steps 30 to 39), a
medium-effort roll earns 10 and a high-effort roll 20, a skill is worth one check point
per rating point, and a week of rust is ``path level + 5``.
"""

from __future__ import annotations

from decimal import Decimal

from integration_tests.harness import JourneyCase
from world.action_points.models import ActionPointConfig, ActionPointPool
from world.character_creation.sheet_writers import set_skill_values
from world.checks.factories import CheckCategoryFactory, CheckTypeFactory, CheckTypeTraitFactory
from world.checks.models import CheckType
from world.checks.services import perform_check
from world.classes.factories import CharacterClassLevelFactory
from world.fatigue.constants import EffortLevel
from world.game_clock.week_services import advance_game_week
from world.progression.factories import ExperiencePointsDataFactory
from world.progression.models import TraitRatingUnlock, TraitXPCost, XPCostChart, XPCostEntry
from world.progression.models.rewards import DevelopmentTransaction, ExperiencePointsData
from world.progression.services.skill_development import weekly_skill_development_task
from world.progression.types import DevelopmentSource
from world.skills.factories import SkillFactory, SpecializationFactory
from world.skills.models import Skill
from world.skills.services import run_weekly_skill_cron
from world.traits.factories import CheckSystemSetupFactory
from world.traits.models import (
    CharacterTraitChange,
    CharacterTraitValue,
    PointConversionRange,
    ResultChart,
    Trait,
    TraitChangeSource,
    TraitType,
)


class _TrainedSkillCase(JourneyCase):
    """Ysmay, one skill the character sheet shows, and a check that rolls on it."""

    def setUp(self) -> None:
        super().setUp()
        Trait.flush_instance_cache()
        CharacterTraitValue.flush_instance_cache()
        ResultChart.clear_cache()
        CheckSystemSetupFactory.create()
        # One check point per rating point, so a skill's points are its rating.
        PointConversionRange.objects.get_or_create(
            trait_type=TraitType.SKILL,
            min_value=1,
            defaults={"max_value": 100, "points_per_level": 1},
        )
        ActionPointConfig.objects.update_or_create(
            name="Default", defaults={"is_active": True, "weekly_regen": 80}
        )
        self.lantern = self.make_room("The Lantern")
        self.ysmay = self.make_player("Ysmay", room=self.lantern)
        self.sheet = self.ysmay.sheet_data
        self.skill = SkillFactory()
        self._checks: dict[int, CheckType] = {}

    def made_with(self, skill: Skill, rating: int) -> None:
        """Ysmay leaves character creation with ``skill`` at ``rating`` in both stores."""
        set_skill_values(
            self.sheet,
            {skill: rating},
            {},
            source=TraitChangeSource.CHARACTER_CREATION,
            enforce_caps=False,
        )

    def check_on(self, skill: Skill) -> CheckType:
        """The check type that rolls only ``skill``, built once per skill."""
        if skill.pk not in self._checks:
            check_type = CheckTypeFactory(
                name=f"Roll {skill.name}", category=CheckCategoryFactory(name=f"Rolls {skill.pk}")
            )
            CheckTypeTraitFactory(check_type=check_type, trait=skill, weight=Decimal("1.0"))
            self._checks[skill.pk] = check_type
        return self._checks[skill.pk]

    def roll_points(self, skill: Skill, effort: str | None = None) -> int:
        """The skill points a check on ``skill`` is worth to Ysmay right now."""
        result = perform_check(self.ysmay, self.check_on(skill), effort_level=effort)
        return result.trait_points

    def sheet_shows(self, skill: Skill) -> int:
        """The rating her character sheet shows for ``skill``, read through the REST API."""
        response = self.api(self.account_of(self.ysmay)).get(
            f"/api/character-sheets/{self.sheet.pk}/"
        )
        self.assertEqual(response.status_code, 200, response.content)
        shown = {row["skill"]["id"]: row["value"] for row in response.json()["skills"]}
        return shown[skill.pk]

    def assertSheetAndRollAgree(self, skill: Skill, rating: int) -> None:  # noqa: N802
        self.assertEqual(self.sheet_shows(skill), rating, "the sheet")
        self.assertEqual(self.roll_points(skill), rating, "a check's skill points")


class TrainingASkillByTheWeek(_TrainedSkillCase):
    """She plans a week of training, the weekly tick runs, and the new rating rolls."""

    def test_a_training_tick_raises_the_sheet_and_the_roll_together(self) -> None:
        self.made_with(self.skill, 11)
        self.assertSheetAndRollAgree(self.skill, 11)

        self.assertIn(
            f"Training allocation set for {self.skill.name}.",
            self.telnet(self.ysmay, f"train skill add {self.skill.pk} ap=2"),
        )
        pool = ActionPointPool.get_or_create_for_character(self.ysmay)
        pool.current = 100
        pool.save()
        # 5 x 2 AP x path level 1 = 10 development points; 11 -> 12 costs 10.
        run_weekly_skill_cron()

        pool.refresh_from_db()
        self.assertEqual(pool.current, 98)

        self.assertSheetAndRollAgree(self.skill, 12)
        change = CharacterTraitChange.objects.filter(
            character_sheet=self.sheet, trait=self.skill
        ).latest("pk")
        self.assertEqual(
            (change.old_value, change.new_value, change.source),
            (11, 12, TraitChangeSource.DEVELOPMENT_LEVEL_UP),
        )
        paid = DevelopmentTransaction.objects.get(character_sheet=self.sheet, trait=self.skill)
        self.assertIn("Weekly training", paid.description)

    def test_a_higher_level_is_paid_more_for_the_same_week(self) -> None:
        """5 x AP x path level: at level 5, 3 AP pay 75 points and 2 AP pay 50."""
        CharacterClassLevelFactory(character=self.sheet, level=5)
        self.sheet.invalidate_class_level_cache()
        self.made_with(self.skill, 11)
        parent = SkillFactory()
        self.made_with(parent, 11)
        SpecializationFactory(name="Swords", parent_skill=parent)
        self.telnet(self.ysmay, f"train skill add {self.skill.pk} ap=3")
        self.telnet(self.ysmay, "train skill add Swords ap=2")

        run_weekly_skill_cron()

        self.assertSheetAndRollAgree(self.skill, 18)  # seven steps of 10, and 5 banked
        # The specialization's points are written on its parent skill, as training, which
        # is what spares the parent from rust.
        paid = DevelopmentTransaction.objects.get(character_sheet=self.sheet, trait=parent)
        self.assertEqual((paid.source, paid.amount), (DevelopmentSource.TRAINING, 50))
        self.assertIsNotNone(paid.game_week)

    def test_a_tick_that_buys_part_of_a_level_changes_neither(self) -> None:
        self.made_with(self.skill, 11)
        self.telnet(self.ysmay, f"train skill add {self.skill.pk} ap=1")
        run_weekly_skill_cron()  # 5 of the 10 points a level costs
        self.assertSheetAndRollAgree(self.skill, 11)


class BuyingABreakthrough(_TrainedSkillCase):
    """A skill parked at an XP boundary is bought past it, and the roll follows."""

    def test_a_breakthrough_raises_the_sheet_and_the_roll_together(self) -> None:
        self.made_with(self.skill, 19)
        chart = XPCostChart.objects.create(name="Breakthroughs")
        XPCostEntry.objects.create(chart=chart, level=20, xp_cost=100)
        TraitXPCost.objects.create(trait=self.skill, cost_chart=chart)
        TraitRatingUnlock.objects.create(trait=self.skill, target_rating=20)
        ExperiencePointsDataFactory(
            account=self.account_of(self.ysmay), total_earned=150, total_spent=0
        )
        self.assertSheetAndRollAgree(self.skill, 19)
        self.assertIn(
            f"[skill] {self.skill.name} breakthrough to 20: 100 XP",
            self.telnet(self.ysmay, "progression unlocks"),
        )

        told = self.telnet(self.ysmay, f"progression unlock skill {self.skill.pk}")

        self.assertIn(f"Breakthrough! {self.skill.name} rises to", told)
        self.assertSheetAndRollAgree(self.skill, 20)
        points = ExperiencePointsData.objects.get(account=self.account_of(self.ysmay))
        self.assertEqual(points.total_spent, 100)
        # Bought once, there is no boundary to buy past, and training goes on from nothing.
        self.assertIn(
            f"{self.skill.name} is not at a breakthrough boundary.",
            self.telnet(self.ysmay, f"progression unlock skill {self.skill.pk}"),
        )
        self.telnet(self.ysmay, f"train skill add {self.skill.pk} ap=3")
        run_weekly_skill_cron()  # 15 points: 20 -> 21 costs 15
        self.assertSheetAndRollAgree(self.skill, 21)
        bought = CharacterTraitChange.objects.get(
            character_sheet=self.sheet,
            trait=self.skill,
            source=TraitChangeSource.XP_BREAKTHROUGH,
        )
        self.assertEqual((bought.old_value, bought.new_value), (19, 20))

    def test_a_skill_short_of_a_boundary_or_with_nothing_authored_cannot_be_bought(self) -> None:
        self.made_with(self.skill, 15)
        self.assertIn(
            "No skill breakthroughs available.", self.telnet(self.ysmay, "progression unlocks")
        )
        self.assertIn(
            f"{self.skill.name} is not at a breakthrough boundary.",
            self.telnet(self.ysmay, f"progression unlock skill {self.skill.pk}"),
        )

        parked = SkillFactory()
        self.made_with(parked, 19)
        self.assertIn(
            f"[skill] {parked.name} at threshold 20: no breakthrough exists yet",
            self.telnet(self.ysmay, "progression unlocks"),
        )
        self.assertIn(
            f"There is no breakthrough for {parked.name} at this level",
            self.telnet(self.ysmay, f"progression unlock skill {parked.pk}"),
        )
        self.assertSheetAndRollAgree(parked, 19)

    def test_a_breakthrough_she_cannot_afford_changes_neither(self) -> None:
        self.made_with(self.skill, 19)
        chart = XPCostChart.objects.create(name="Breakthroughs")
        XPCostEntry.objects.create(chart=chart, level=20, xp_cost=100)
        TraitXPCost.objects.create(trait=self.skill, cost_chart=chart)
        TraitRatingUnlock.objects.create(trait=self.skill, target_rating=20)
        ExperiencePointsDataFactory(
            account=self.account_of(self.ysmay), total_earned=40, total_spent=0
        )
        told = self.telnet(self.ysmay, f"progression unlock skill {self.skill.pk}")
        self.assertIn("Insufficient XP (need 100, have 40)", told)
        self.assertSheetAndRollAgree(self.skill, 19)


class LevellingASkillByUse(_TrainedSkillCase):
    """She rolls the skill with effort until it levels, and the sheet follows the roll."""

    def test_a_level_up_from_use_raises_the_sheet_and_the_roll_together(self) -> None:
        self.made_with(self.skill, 10)
        check_type = self.check_on(self.skill)
        # A medium-effort roll earns 10 development points; 10 -> 11 costs 10.
        self.assertEqual(self.sheet_shows(self.skill), 10)
        perform_check(self.ysmay, check_type, effort_level=EffortLevel.MEDIUM)

        self.assertSheetAndRollAgree(self.skill, 11)

    def test_use_counts_from_the_rating_she_was_made_with(self) -> None:
        """Made at 30, 31 costs one 22 point step: two high-effort rolls of 20, not the
        272 points that every level from 10 would cost (#5010 scenario 1)."""
        self.made_with(self.skill, 30)
        check_type = self.check_on(self.skill)
        perform_check(self.ysmay, check_type, effort_level=EffortLevel.HIGH)
        self.assertSheetAndRollAgree(self.skill, 30)

        perform_check(self.ysmay, check_type, effort_level=EffortLevel.HIGH)

        self.assertSheetAndRollAgree(self.skill, 31)


class OneWeeklyRustPass(_TrainedSkillCase):
    """The week turns once, and only a skill she neither trained nor used rusts (#5010)."""

    def week_turns(self) -> None:
        """The rollover closes the week and runs its skill development pass."""
        advance_game_week()
        weekly_skill_development_task()

    def rust_entries(self, skill: Skill) -> int:
        return DevelopmentTransaction.objects.filter(
            character_sheet=self.sheet, trait=skill, source=DevelopmentSource.RUST
        ).count()

    def test_a_trained_skill_does_not_rust_and_an_idle_one_rusts_once(self) -> None:
        trained = SkillFactory()
        self.made_with(trained, 11)
        self.made_with(self.skill, 12)
        self.telnet(self.ysmay, f"train skill add {trained.pk} ap=1")
        run_weekly_skill_cron()

        self.week_turns()

        self.assertEqual(self.rust_entries(trained), 0)
        idle_rust = DevelopmentTransaction.objects.get(
            character_sheet=self.sheet, trait=self.skill, source=DevelopmentSource.RUST
        )
        self.assertEqual(idle_rust.amount, 6)  # path level 1 + 5
        self.assertSheetAndRollAgree(self.skill, 12)
        self.assertSheetAndRollAgree(trained, 11)

    def test_a_used_skill_she_never_trained_does_not_rust(self) -> None:
        """Scenario 3: rolling a skill with effort in a week spares it that week's rust."""
        used = SkillFactory()
        self.made_with(used, 12)
        self.made_with(self.skill, 12)
        perform_check(self.ysmay, self.check_on(used), effort_level=EffortLevel.HIGH)

        self.week_turns()

        self.assertEqual(self.rust_entries(used), 0)
        self.assertEqual(self.rust_entries(self.skill), 1)
        # The roll's 20 development points bought two 10 point steps.
        self.assertSheetAndRollAgree(used, 14)
