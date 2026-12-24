"""Journeys: the sheet's Goals section and the training page, as the web uses them.

The telnet side of both is in ``test_earning_your_keep_journeys``. Here Ysmay's player
saves her list of goals, writes what she did about one, and plans her week's training
over the REST pages; and she earns the week's paid entries and its reverie again.
"""

from __future__ import annotations

from rest_framework.response import Response

from integration_tests.harness import JourneyCase
from integration_tests.test_earning_your_keep_journeys import xp_of
from world.action_points.models import ActionPointConfig
from world.game_clock.week_services import advance_game_week, get_current_game_week
from world.goals.constants import GoalStatus
from world.goals.factories import CharacterGoalFactory
from world.goals.models import CharacterGoal, GoalJournal
from world.mechanics.constants import (
    GOAL_POINTS_CATEGORY_NAME,
    GOAL_POINTS_PER_GOAL_LIMIT_TARGET_NAME,
    GOAL_POINTS_TOTAL_TARGET_NAME,
)
from world.mechanics.test_helpers import grant_lever
from world.quirks.models import ReveriePool
from world.quirks.services import reveries_held, spend_reverie
from world.skills.factories import SkillFactory, SpecializationFactory
from world.skills.models import TrainingAllocation


class TheGoalsSection(JourneyCase):
    """``/api/goals/`` as the sheet's Goals section uses it (#5381)."""

    def setUp(self) -> None:
        super().setUp()
        self.ysmay = self.make_player("Ysmay", room=self.make_room("The Lantern"))
        self.page = self.api(self.account_of(self.ysmay))
        about = f"?character_sheet={self.ysmay.sheet_data.pk}"
        self.update_url = f"/api/goals/my-goals/update/{about}"
        self.list_url = f"/api/goals/my-goals/{about}"
        self.journals_url = f"/api/goals/journals/{about}"

    def _save(self, *goals: dict) -> Response:
        return self.page.post(self.update_url, {"goals": list(goals)}, format="json")

    def _goals(self) -> list[tuple[str, int, int, str]]:
        return [
            (goal.title, goal.points, goal.ordinal, goal.status)
            for goal in CharacterGoal.objects.filter(character=self.ysmay.sheet_data).order_by(
                "ordinal"
            )
        ]

    def test_the_list_is_saved_and_changed_again_at_once(self) -> None:
        saved = self._save(
            {"title": "Become Count", "description": "By honest means.", "points": 15},
            {"title": "Protect my family", "points": 10},
        )
        self.assertEqual(saved.status_code, 200, saved.data)
        self.assertEqual((saved.data["points_used"], saved.data["points_remaining"]), (25, 5))
        count = CharacterGoal.objects.get(character=self.ysmay.sheet_data, title="Become Count")
        self.assertEqual(count.description, "By honest means.")

        # A second save a moment later changes one goal in place and drops the other. A
        # horizon an old page still sends is ignored (owner ruling 2026-12-06: one list).
        saved = self._save(
            {"id": count.pk, "title": "Become Duke", "points": 5, "horizon": "long_term"},
            {"title": "Pay the debt", "points": 25},
        )
        self.assertEqual(saved.status_code, 200, saved.data)
        self.assertEqual(
            self._goals(),
            [
                ("Become Duke", 5, 1, GoalStatus.ACTIVE),
                ("Pay the debt", 25, 2, GoalStatus.ACTIVE),
            ],
        )

    def test_a_list_that_breaks_a_rule_is_refused_whole(self) -> None:
        """One point too many, no points and no title are each refused and change nothing."""
        self._save({"title": "Pay the debt", "points": 5})
        refused = self._save({"title": "One", "points": 25}, {"title": "Two", "points": 6})
        self.assertEqual(refused.status_code, 400)
        self.assertEqual(refused.data["detail"], "Total goal points exceed the maximum of 30.")
        for row in ({"title": "Idle", "points": 0}, {"points": 5}, {"title": "", "points": 5}):
            refused = self._save(row)
            self.assertEqual(refused.status_code, 400, row)
            if not row.get("title"):
                self.assertIn("title", refused.data["goals"][0])
        self.assertEqual(self._goals(), [("Pay the debt", 5, 1, GoalStatus.ACTIVE)])

    def test_progress_is_written_on_her_own_goal_or_on_none(self) -> None:
        self._save({"title": "Become Duke", "points": 5})
        duke = CharacterGoal.objects.get(character=self.ysmay.sheet_data)
        entry = self.page.post(
            self.journals_url,
            {"goal": duke.pk, "title": "A step", "content": "Curried favor."},
            format="json",
        )
        self.assertEqual(entry.status_code, 201, entry.data)
        self.assertEqual((entry.data["goal_title"], entry.data["xp_awarded"]), ("Become Duke", 1))
        self.assertEqual(GoalJournal.objects.get(title="A step").game_week, get_current_game_week())
        entry = self.page.post(
            self.journals_url, {"title": "Idle", "content": "Nothing."}, format="json"
        )
        self.assertEqual(entry.status_code, 201, entry.data)
        self.assertIsNone(entry.data["goal"])

        refused = self.page.post(
            self.journals_url,
            {"goal": CharacterGoalFactory().pk, "title": "Not mine", "content": "..."},
            format="json",
        )
        self.assertEqual(refused.status_code, 400)
        self.assertFalse(GoalJournal.objects.filter(title="Not mine").exists())
        self.assertEqual(
            sorted(row["title"] for row in self.page.get(self.journals_url).data),
            ["A step", "Idle"],
        )

    def test_the_page_counts_against_her_own_numbers(self) -> None:
        """Her cards move the total and the limit; a completed goal is listed and counts
        toward nothing."""
        self._save({"title": "Become Duke", "points": 5}, {"title": "Pay the debt", "points": 25})
        self.telnet(self.ysmay, "goal complete 1")
        for target, points in (
            (GOAL_POINTS_TOTAL_TARGET_NAME, 30),
            (GOAL_POINTS_PER_GOAL_LIMIT_TARGET_NAME, -5),
        ):
            grant_lever(self.ysmay.sheet_data, GOAL_POINTS_CATEGORY_NAME, target, points)
        listed = self.page.get(self.list_url).data
        self.assertEqual(
            [(goal["title"], goal["status"]) for goal in listed["goals"]],
            [("Become Duke", GoalStatus.COMPLETED), ("Pay the debt", GoalStatus.ACTIVE)],
        )
        self.assertEqual(
            (listed["points_used"], listed["points_total"], listed["points_remaining"]),
            (25, 60, 35),
        )
        self.assertEqual(listed["point_limit"], 25)

    def _log(self, title: str) -> None:
        """Progress on her first goal, typed, and the line she reads back."""
        told = self.telnet(self.ysmay, f"goal log goal=1 title={title} content=A step.")
        self.assertIn(f"You log progress: {title}.", told)

    def test_three_entries_a_week_pay_and_the_first_earns_a_reverie(self) -> None:
        """Three entries a week pay (#3004), and the week's first progress on a goal earns a
        reverie (ruling 38)."""
        self.telnet(self.ysmay, "goal add title=Pay the debt points=5")
        for number in range(4):
            self._log(f"Entry {number}")
        self.assertEqual(xp_of(self, self.ysmay), 3)
        self.assertEqual(reveries_held(self.ysmay.sheet_data), 1)

    def test_the_weeks_paid_entries_and_the_reverie_come_back_with_the_week(self) -> None:
        """The reverie waits while she holds the most she can (ruling 41)."""
        self.telnet(self.ysmay, "goal add title=Pay the debt points=5")
        sheet = self.ysmay.sheet_data
        for number in range(4):
            self._log(f"Entry {number}")

        advance_game_week()
        ReveriePool.objects.update_or_create(character=sheet, defaults={"held": 7})
        self._log("New week")
        self.assertEqual(xp_of(self, self.ysmay), 4)
        self.assertEqual(reveries_held(sheet), 7)

        # She spends one, and the week's reverie is still there to be earned.
        self.assertTrue(spend_reverie(sheet))
        self._log("Another")
        self.assertEqual(reveries_held(sheet), 7)


class TheTrainingPage(JourneyCase):
    """``/api/skills/training-allocations/`` as the training page uses it."""

    url = "/api/skills/training-allocations/"

    def setUp(self) -> None:
        super().setUp()
        lantern = self.make_room("The Lantern")
        self.ysmay = self.make_player("Ysmay", room=lantern)
        self.hobb = self.make_player("Hobb", room=lantern)
        ActionPointConfig.objects.update_or_create(
            name="Default", defaults={"is_active": True, "weekly_regen": 80}
        )
        self.skill = SkillFactory()
        self.specialization = SpecializationFactory(name="Swords")
        self.page = self.api(self.account_of(self.ysmay))

    def _plan(self, **body: int) -> Response:
        return self.page.post(self.url, body, format="json")

    def _plan_with_hobb(self) -> str:
        """Twenty points on the skill, with Hobb as her mentor; returns the row's address."""
        planned = self._plan(
            skill_id=self.skill.pk,
            ap_amount=20,
            mentor_persona_id=self.hobb.sheet_data.primary_persona.pk,
        )
        self.assertEqual(planned.status_code, 201, planned.content)
        self.assertEqual(
            (planned.json()["skill"]["id"], planned.json()["mentor"]["name"]),
            (self.skill.pk, "Hobb"),
        )
        return f"{self.url}{planned.json()['id']}/"

    def test_the_week_is_planned_and_listed(self) -> None:
        empty = self.page.get(self.url)
        self.assertEqual(empty.status_code, 200, empty.content)
        self.assertEqual(empty.json(), {"allocations": [], "remaining_weekly_budget": 80})
        self._plan_with_hobb()
        swords = self._plan(specialization_id=self.specialization.pk, ap_amount=15)
        self.assertEqual(swords.status_code, 201, swords.content)
        self.assertEqual(swords.json()["specialization"]["id"], self.specialization.pk)
        listed = self.page.get(self.url).json()
        self.assertEqual(sorted(row["ap_amount"] for row in listed["allocations"]), [15, 20])
        self.assertEqual(listed["remaining_weekly_budget"], 45)

    def test_a_plan_that_breaks_a_rule_is_not_saved(self) -> None:
        """Past the week's points, no points, no skill, two at once, and a skill that is
        not there are each refused."""
        self._plan_with_hobb()
        listed = self.page.get(self.url).json()
        other = SkillFactory()
        for body in (
            {"skill_id": other.pk, "ap_amount": 61},
            {"skill_id": other.pk, "ap_amount": 0},
            {"ap_amount": 5},
            {"skill_id": other.pk, "specialization_id": self.specialization.pk, "ap_amount": 5},
            {"skill_id": 99999, "ap_amount": 5},
        ):
            refused = self._plan(**body)
            self.assertEqual(refused.status_code, 400, body)
            if ("skill_id" in body) == ("specialization_id" in body):
                self.assertIn(
                    "Provide exactly one of skill_id or specialization_id.", str(refused.data)
                )
        self.assertEqual(self.page.get(self.url).json(), listed)

    def test_a_plan_is_changed_and_dropped(self) -> None:
        row = self._plan_with_hobb()
        changed = self.page.patch(row, {"ap_amount": 65, "mentor_persona_id": None}, format="json")
        self.assertEqual(changed.status_code, 200, changed.content)
        self.assertEqual((changed.json()["ap_amount"], changed.json()["mentor"]), (65, None))
        self.assertEqual(self.page.patch(row, {"ap_amount": 0}, format="json").status_code, 400)
        self.assertEqual(TrainingAllocation.objects.get(skill=self.skill).ap_amount, 65)
        self.assertEqual(self.page.delete(row).status_code, 204)
        self.assertFalse(TrainingAllocation.objects.filter(skill=self.skill).exists())

    def test_another_players_plan_is_out_of_reach(self) -> None:
        row = self._plan_with_hobb()
        his_page = self.api(self.account_of(self.hobb))
        self.assertEqual(his_page.patch(row, {"ap_amount": 1}, format="json").status_code, 400)
        self.assertEqual(his_page.delete(row).status_code, 400)
        self.assertEqual(TrainingAllocation.objects.get(skill=self.skill).ap_amount, 20)
