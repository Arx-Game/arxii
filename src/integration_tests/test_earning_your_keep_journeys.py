"""Journeys through a character's progression (#3657, tranche 12): ``journal``,
``goal``, ``kudos``, ``nominate``, ``rscene``, ``durance intent``, ``rest``,
``train skill``, ``progression``, ``learn``, ``train technique``, ``tidings``, ``account`` and
``roster``.

Ysmay writes, plans, earns and spends; Hobb is the other player it involves. Each
journey types what a player types through the command handler and asserts what she
was told and what the rows hold.
"""

from __future__ import annotations

from datetime import datetime, timedelta
import re

from allauth.account.models import EmailAddress
from django.core import mail
from django.test import override_settings, tag
from django.utils import timezone
from evennia.utils.ansi import strip_ansi

from evennia_extensions.factories import CharacterFactory, RoomProfileFactory
from integration_tests.harness import JourneyCase
from integration_tests.tradition_teaching_helpers import (
    OWN_CHARACTER_LINE,
    TEACHER_LINE,
    author_the_three_skills,
    hold_rating,
    tradition_teaching,
)
from world.action_points.models import ActionPointConfig, ActionPointPool
from world.areas.constants import AreaLevel
from world.areas.factories import AreaFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.character_sheets.models import CharacterSheet
from world.character_sheets.types import ActivityState, LifecycleState, RetortConsent
from world.classes.factories import CharacterClassFactory, PathFactory
from world.covenants.factories import CombatStyleFactory
from world.fatigue.services import get_or_create_fatigue_pool
from world.game_clock.factories import GameClockFactory
from world.game_clock.services import get_ic_now
from world.game_clock.week_services import get_current_game_week
from world.goals.constants import GoalStatus
from world.goals.models import CharacterGoal, GoalJournal
from world.journals.models import JournalEntry, WeeklyJournalXP
from world.justice.constants import CaseStatus, SentenceKind, Verdict
from world.justice.models import JusticeCase
from world.magic.constants import GiftKind
from world.magic.factories import (
    CharacterTraditionFactory,
    GiftFactory,
    GiftUnlockFactory,
    ResonanceFactory,
    TechniqueFactory,
    TechniqueTeachingOfferFactory,
    ThreadWeavingTeachingOfferFactory,
)
from world.magic.models import CharacterGift, CharacterGiftUnlock, TechniqueProgress
from world.mechanics.constants import GOAL_POINTS_CATEGORY_NAME, GOAL_POINTS_TOTAL_TARGET_NAME
from world.mechanics.test_helpers import grant_lever
from world.narrative.models import NarrativeMessageDelivery
from world.progression.factories import (
    CharacterPathHistoryFactory,
    ExperiencePointsDataFactory,
    KudosClaimCategoryFactory,
    KudosPointsDataFactory,
    RandomSceneTargetFactory,
)
from world.progression.models import (
    CharacterUnlock,
    ClassLevelUnlock,
    ClassXPCost,
    ExperiencePointsData,
    KudosPointsData,
    Nomination,
    XPCostChart,
    XPCostEntry,
)
from world.progression.models.path_intent import PathIntent
from world.room_features.models import RoomFeatureInstance
from world.room_features.seeds import ensure_notice_board_kind, ensure_town_crier_kind
from world.roster.factories import (
    RosterApplicationFactory,
    RosterEntryFactory,
    RosterFactory,
    RosterTenureFactory,
)
from world.roster.models import RosterTenure
from world.roster.models.choices import ApplicationStatus, RosterType
from world.scenes.models import Interaction, Persona
from world.secrets.factories import SecretFactory
from world.skills.factories import MagicSkillFactory, SkillFactory, SpecializationFactory
from world.skills.models import TrainingAllocation
from world.societies.factories import (
    LegendEntryFactory,
    OrganizationFactory,
    OrganizationMembershipFactory,
    PhilosophicalArchetypeFactory,
    SocietyFactory,
    SocietyReputationFactory,
)
from world.societies.models import LegendEntry
from world.species.factories import LanguageFactory


def xp_of(case: JourneyCase, character) -> int:
    """The XP the account playing ``character`` can spend right now."""
    points = ExperiencePointsData.objects.filter(account=case.account_of(character)).first()
    return points.current_available if points else 0


def notices_to(character) -> list[str]:
    """Every narrative line the game has sent ``character``, oldest first."""
    return list(
        NarrativeMessageDelivery.objects.filter(recipient_character_sheet=character.sheet_data)
        .order_by("pk")
        .values_list("message__body", flat=True)
    )


def tenure_of(character) -> RosterTenure:
    return RosterTenure.objects.get(
        roster_entry__character_sheet=character.sheet_data, end_date__isnull=True
    )


class KeepingAJournal(JourneyCase):
    """Ysmay writes her journal; Hobb answers it, when she lets him."""

    def setUp(self) -> None:
        super().setUp()
        self.lantern = self.make_room("The Lantern")
        self.ysmay = self.make_player("Ysmay", room=self.lantern)
        self.hobb = self.make_player("Hobb", room=self.lantern)

    @tag("regression")
    def test_others_entries_are_found_and_read_at_the_command_line(self) -> None:
        """Regression for #6284. ``journal`` listed the reader's own titles and no others."""
        for line in (
            "journal/public write title=The Long Road body=Nine days of mud.",
            "journal write title=Nobody Must Know body=I took the ring.",
        ):
            self.telnet(self.ysmay, line)
        open_entry, private = JournalEntry.objects.filter(author=self.ysmay.sheet_data).order_by(
            "pk"
        )
        self.telnet(
            self.hobb, f"journal respond {open_entry.pk}=praise title=Well Said body=Quite so."
        )
        self.telnet(self.hobb, "journal/public write title=Small Beer body=Too thin.")

        listed = strip_ansi(self.telnet(self.hobb, "journal browse"))
        self.assertIn(f"[#{open_entry.pk}] The Long Road by Ysmay", listed)
        self.assertIn("Small Beer by Hobb", listed)
        self.assertNotIn("Nobody Must Know", listed)
        hers = strip_ansi(self.telnet(self.hobb, "journal browse by=Ysmay"))
        self.assertIn("The Long Road", hers)
        self.assertNotIn("Small Beer", hers)

        read = strip_ansi(self.telnet(self.hobb, f"journal read {open_entry.pk}"))
        self.assertIn("Nine days of mud.", read)
        self.assertIn("Well Said by Hobb", read)
        refused = self.telnet(self.hobb, f"journal read {private.pk}")
        self.assertIn("That journal entry was not found.", refused)
        self.assertIn("I took the ring.", self.telnet(self.ysmay, f"journal read {private.pk}"))

        self.telnet(self.hobb, "mute Ysmay")
        self.assertNotIn("The Long Road", self.telnet(self.hobb, "journal browse"))

    def test_an_entry_is_written_revised_and_answered(self) -> None:
        self.assertIn("You have written no journal entries.", self.telnet(self.ysmay, "journal"))

        told = self.telnet(
            self.ysmay,
            "journal/public write title=A Courtly Observation "
            "body=The Duke was severe today. tags=court,rumor",
        )
        self.assertIn("You write a new journal entry: A Courtly Observation.", told)
        entry = JournalEntry.objects.get(author=self.ysmay.sheet_data)
        self.assertEqual(entry.title, "A Courtly Observation")
        self.assertEqual(entry.body, "The Duke was severe today.")
        self.assertTrue(entry.is_public)
        self.assertEqual({tag.name for tag in entry.tags.all()}, {"court", "rumor"})
        tracker = WeeklyJournalXP.objects.get(character_sheet=self.ysmay.sheet_data)
        self.assertEqual(tracker.posts_this_week, 1)
        self.assertEqual(xp_of(self, self.ysmay), 5)

        listed = strip_ansi(self.telnet(self.ysmay, "journal list"))
        self.assertIn(f"[#{entry.pk}] A Courtly Observation", listed)
        self.assertIn("'journal edit <entry>' to revise it.", listed)

        self.assertIn(
            "You revise 'A Courtly Remark'.",
            self.telnet(self.ysmay, f"journal edit #{entry.pk} title=A Courtly Remark"),
        )
        entry.refresh_from_db()
        self.assertEqual(entry.title, "A Courtly Remark")
        self.assertIsNotNone(entry.edited_at)
        self.assertIn("journal[/noabout] edit <entry>", self.telnet(self.ysmay, "journal edit"))

        # Praise is open to anyone; a retort needs her leave or a rivalry.
        self.assertIn(
            "You respond to 'A Courtly Remark' with praise.",
            self.telnet(
                self.hobb,
                f"journal respond {entry.pk}=praise title=Well Said body=I quite agree.",
            ),
        )
        praise = JournalEntry.objects.get(parent=entry, response_type="praise")
        self.assertEqual(praise.author_id, self.hobb.sheet_data.pk)
        self.assertEqual(praise.body, "I quite agree.")
        self.assertIn(
            "This entry is not available to respond to right now.",
            self.telnet(
                self.hobb, f"journal respond {entry.pk}=retort title=Nonsense body=Not so."
            ),
        )
        self.assertIn(
            "Who may retort or condemn your journals: anyone.",
            self.telnet(self.ysmay, "journal consent anyone"),
        )
        self.ysmay.sheet_data.refresh_from_db()
        self.assertEqual(self.ysmay.sheet_data.retort_consent, RetortConsent.ANYONE)
        self.assertIn(
            "You respond to 'A Courtly Remark' with retort.",
            self.telnet(
                self.hobb, f"journal respond {entry.pk}=retort title=Nonsense body=Not so."
            ),
        )
        self.assertTrue(JournalEntry.objects.filter(parent=entry, response_type="retort").exists())

        self.assertIn(
            "Cannot respond to your own journal entry.",
            self.telnet(
                self.ysmay, f"journal respond {entry.pk}=praise title=Me body=I agree with me."
            ),
        )
        self.assertIn(
            "'99999' not found.",
            self.telnet(self.hobb, "journal respond 99999=praise title=x body=y"),
        )
        self.assertIn(
            "journal respond <parent>=<praise||retort||condemn>",
            self.telnet(self.hobb, "journal respond"),
        )
        self.assertIn(
            "journal[/public] write title=<title> body=<body>",
            self.telnet(self.ysmay, "journal write title=Only"),
        )
        self.assertIn(
            "journal consent <rivals||anyone>", self.telnet(self.ysmay, "journal frobnicate")
        )
        self.assertIn(
            "'consent' must be one of: rivals, anyone.",
            self.telnet(self.ysmay, "journal consent all"),
        )

    def test_a_private_entry_stays_hers(self) -> None:
        self.telnet(self.ysmay, "journal write title=Secret Thoughts body=Hidden musings.")
        entry = JournalEntry.objects.get(author=self.ysmay.sheet_data)
        self.assertFalse(entry.is_public)
        self.assertIn(
            "Cannot respond to a private journal entry.",
            self.telnet(self.hobb, f"journal respond {entry.pk}=praise title=Seen body=I saw it."),
        )
        self.assertFalse(JournalEntry.objects.filter(parent=entry).exists())

        self.assertIn(
            "By default, your private journals are sealed after your death.",
            self.telnet(self.ysmay, "journal disposition seal"),
        )
        self.ysmay.sheet_data.refresh_from_db()
        self.assertEqual(self.ysmay.sheet_data.posthumous_journal_disposition, "seal")
        self.assertIn(
            "You revise 'Secret Thoughts'.",
            self.telnet(self.ysmay, f"journal disposition #{entry.pk}=reveal"),
        )
        entry.refresh_from_db()
        self.assertEqual(entry.posthumous_override, "reveal")
        self.assertIn("'x' not found.", self.telnet(self.ysmay, "journal disposition x=seal"))
        self.assertIn(
            "journal disposition <reveal||seal>", self.telnet(self.ysmay, "journal disposition")
        )
        self.assertIn(
            "'disposition' must be one of: reveal, seal.",
            self.telnet(self.ysmay, "journal disposition burn"),
        )


class SettingGoals(JourneyCase):
    """Ysmay names her goals, places her goal points and logs what she did about them."""

    def setUp(self) -> None:
        super().setUp()
        self.lantern = self.make_room("The Lantern")
        self.ysmay = self.make_player("Ysmay", room=self.lantern)

    def _goals(self) -> list[tuple[str, int, int, str]]:
        return [
            (goal.title, goal.points, goal.ordinal, goal.status)
            for goal in CharacterGoal.objects.filter(character=self.ysmay.sheet_data).order_by(
                "ordinal"
            )
        ]

    def test_goals_are_set_changed_at_will_and_logged(self) -> None:
        told = strip_ansi(self.telnet(self.ysmay, "goal"))
        self.assertIn("Goals: 0/30 points allocated", told)
        self.assertIn("No goals set.", told)

        self.assertIn(
            "10 points across 1 goals.",
            self.telnet(
                self.ysmay,
                "goal add title=Win the summer tourney points=10 description=Unhorse the Duke.",
            ),
        )
        goal = CharacterGoal.objects.get(character=self.ysmay.sheet_data)
        self.assertEqual(
            (goal.title, goal.points, goal.description, goal.ordinal),
            ("Win the summer tourney", 10, "Unhorse the Duke.", 1),
        )
        told = strip_ansi(self.telnet(self.ysmay, "goal list"))
        self.assertIn("Goals: 10/30 points allocated", told)
        self.assertIn("[1] Win the summer tourney - 10 pts", told)
        self.assertIn("Unhorse the Duke.", told)

        # No weekly limit (#5381): the next change is taken at once, and so is the one after.
        self.assertIn(
            "15 points across 2 goals.",
            self.telnet(self.ysmay, "goal add title=Found a house points=5"),
        )
        self.assertIn(
            "25 points across 2 goals.",
            self.telnet(self.ysmay, "goal set 1 points=20"),
        )
        # One list (owner ruling 2026-12-06): each goal has its number, in the order added.
        self.assertEqual(
            self._goals(),
            [
                ("Win the summer tourney", 20, 1, GoalStatus.ACTIVE),
                ("Found a house", 5, 2, GoalStatus.ACTIVE),
            ],
        )

        # Written progress is recorded against one goal.
        self.assertIn(
            "You log progress: A step forward.",
            self.telnet(self.ysmay, "goal log goal=1 title=A step forward content=Curried favor."),
        )
        logged = GoalJournal.objects.get(character=self.ysmay.sheet_data)
        self.assertEqual((logged.goal_id, logged.content), (goal.pk, "Curried favor."))
        self.assertEqual(logged.xp_awarded, 1)
        self.assertEqual(xp_of(self, self.ysmay), 1)
        self.assertIn(
            "You log progress: Idle thoughts.",
            self.telnet(self.ysmay, "goal/public log title=Idle thoughts content=Nothing today."),
        )
        reflection = GoalJournal.objects.get(character=self.ysmay.sheet_data, title="Idle thoughts")
        self.assertIsNone(reflection.goal)
        self.assertTrue(reflection.is_public)

        # A dropped goal with a journal entry on it is kept, inactive; one with none is gone.
        self.assertIn("5 points across 1 goals.", self.telnet(self.ysmay, "goal drop 1"))
        self.assertIn("0 points across 0 goals.", self.telnet(self.ysmay, "goal drop 2"))
        self.assertEqual(
            self._goals(),
            [("Win the summer tourney", 20, 1, GoalStatus.INACTIVE)],
        )
        told = strip_ansi(self.telnet(self.ysmay, "goal"))
        self.assertIn("Goals: 0/30 points allocated", told)
        self.assertIn("[1] Win the summer tourney - 20 pts (Inactive)", told)

        add_usage = "goal add title=<title> [description=<description>] points=<number>"
        self.assertIn(add_usage, self.telnet(self.ysmay, "goal add points=5"))
        self.assertIn(
            "'points' must be a whole number of 0 or more.",
            self.telnet(self.ysmay, "goal add title=Rest points=many"),
        )
        self.assertIn(
            "goal[/public] log [goal=<goal>]", self.telnet(self.ysmay, "goal log title=Only")
        )
        self.assertIn(
            "goal set <goal> [title=<title>] [description=<description>] [points=<number>]",
            self.telnet(self.ysmay, "goal set"),
        )
        self.assertIn("'tourney' not found.", self.telnet(self.ysmay, "goal set tourney points=5"))
        self.assertIn("'9' not found.", self.telnet(self.ysmay, "goal complete 9"))
        self.assertIn(add_usage, self.telnet(self.ysmay, "goal frobnicate"))

    def test_the_total_and_the_limit_for_one_goal_hold(self) -> None:
        self.assertIn(
            "Points on one goal exceed the maximum of 30.",
            self.telnet(self.ysmay, "goal add title=Everything points=31"),
        )
        self.assertIn(
            "Points on an active goal must be at least 1.",
            self.telnet(self.ysmay, "goal add title=Idle points=0"),
        )
        self.assertFalse(CharacterGoal.objects.filter(character=self.ysmay.sheet_data).exists())

        self.assertIn(
            "20 points across 1 goals.",
            self.telnet(self.ysmay, "goal add title=Win the summer tourney points=20"),
        )
        self.assertIn(
            "Total goal points exceed the maximum of 30.",
            self.telnet(self.ysmay, "goal add title=Found a house points=11"),
        )
        self.assertEqual(CharacterGoal.objects.filter(character=self.ysmay.sheet_data).count(), 1)

        # A card that gives 30 more goal points moves the total, and the list says so.
        grant_lever(
            self.ysmay.sheet_data, GOAL_POINTS_CATEGORY_NAME, GOAL_POINTS_TOTAL_TARGET_NAME, 30
        )
        self.assertIn(
            "50 points across 2 goals.",
            self.telnet(self.ysmay, "goal add title=Found a house points=30"),
        )
        self.assertIn("Goals: 50/60 points allocated", strip_ansi(self.telnet(self.ysmay, "goal")))


class CompletingAGoal(JourneyCase):
    """Ysmay completes goals: the month's first pays 10 XP, and no GM signs off (#5381)."""

    def setUp(self) -> None:
        super().setUp()
        self.lantern = self.make_room("The Lantern")
        self.ysmay = self.make_player("Ysmay", room=self.lantern)
        self.telnet(self.ysmay, "goal add title=Win the summer tourney points=10")
        self.telnet(self.ysmay, "goal add title=Pay the debt points=5")
        self.telnet(self.ysmay, "goal add title=Found a house points=5")

    def _goal(self, title: str) -> CharacterGoal:
        return CharacterGoal.objects.get(character=self.ysmay.sheet_data, title=title)

    def test_the_months_first_completion_pays_and_later_ones_do_not(self) -> None:
        self.assertEqual(xp_of(self, self.ysmay), 0)

        told = self.telnet(self.ysmay, "goal complete 1")
        self.assertIn("You completed a goal for the month. Hurray! 10 xp awarded.", told)
        tourney = self._goal("Win the summer tourney")
        self.assertEqual(tourney.status, GoalStatus.COMPLETED)
        self.assertIsNotNone(tourney.completed_at)
        self.assertEqual(xp_of(self, self.ysmay), 10)

        # The completed goal is kept as the record and its points stop counting.
        told = strip_ansi(self.telnet(self.ysmay, "goal"))
        self.assertIn("Goals: 10/30 points allocated", told)
        self.assertIn("[1] Win the summer tourney - 10 pts (Completed)", told)
        self.assertIn("'1' not found.", self.telnet(self.ysmay, "goal complete 1"))

        # The second completion of the month, from the web: completed, and it pays nothing.
        debt = self._goal("Pay the debt")
        response = self.api(self.account_of(self.ysmay)).post(
            f"/api/goals/my-goals/{debt.pk}/complete/?character_sheet={self.ysmay.pk}",
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["xp_awarded"], 0)
        self.assertEqual(response.data["detail"], "You complete a goal: Pay the debt.")
        self.assertEqual(response.data["points_used"], 5)
        self.assertEqual(self._goal("Pay the debt").status, GoalStatus.COMPLETED)
        self.assertEqual(xp_of(self, self.ysmay), 10)

        # Editing her goals afterwards cannot remove the record of either completion.
        self.telnet(self.ysmay, "goal drop 3")
        self.assertEqual(
            CharacterGoal.objects.filter(
                character=self.ysmay.sheet_data, status=GoalStatus.COMPLETED
            ).count(),
            2,
        )

    def test_a_new_month_pays_again(self) -> None:
        self.telnet(self.ysmay, "goal complete 1")
        self.assertEqual(xp_of(self, self.ysmay), 10)

        # The month turns: this month's completion now lies in the month before.
        last_month = timezone.localtime().replace(day=1) - timedelta(days=1)
        tourney = self._goal("Win the summer tourney")
        tourney.completed_at = last_month
        tourney.save(update_fields=["completed_at"])

        told = self.telnet(self.ysmay, "goal complete 3")
        self.assertIn("You completed a goal for the month. Hurray! 10 xp awarded.", told)
        self.assertEqual(xp_of(self, self.ysmay), 20)


class ClaimingRewards(JourneyCase):
    """Ysmay cashes in kudos, nominates Hobb, claims a random scene, picks a path and rests."""

    def setUp(self) -> None:
        super().setUp()
        self.lantern = self.make_room("The Lantern")
        self.ysmay = self.make_player("Ysmay", room=self.lantern)
        self.hobb = self.make_player("Hobb", room=self.lantern)

    def test_kudos_turn_into_xp(self) -> None:
        KudosPointsDataFactory(
            account=self.account_of(self.ysmay), total_earned=100, total_claimed=0
        )
        category = KudosClaimCategoryFactory(name="good_rp", kudos_cost=10, reward_amount=1)
        told = self.telnet(self.ysmay, "kudos")
        self.assertIn("Kudos available: 100", told)
        self.assertIn(f"[{category.pk}] Good Rp", told)
        self.assertIn("10 kudos", told)

        self.assertIn(
            "Claimed 50 kudos for 5 XP.",
            self.telnet(self.ysmay, f"kudos claim {category.pk} amount=50"),
        )
        self.assertEqual(
            KudosPointsData.objects.get(account=self.account_of(self.ysmay)).total_claimed, 50
        )
        self.assertEqual(xp_of(self, self.ysmay), 5)
        # A claim too small to pay anything takes nothing, on the row or on the
        # balance she is shown next.
        self.assertIn(
            "Invalid amount for this conversion rate.",
            self.telnet(self.ysmay, f"kudos claim {category.pk} amount=5"),
        )
        self.assertIn("Kudos available: 50", self.telnet(self.ysmay, "kudos"))
        self.assertEqual(
            KudosPointsData.objects.get(account=self.account_of(self.ysmay)).total_claimed, 50
        )
        self.assertIn(
            "You do not have enough kudos for that.",
            self.telnet(self.ysmay, f"kudos claim {category.pk} amount=500"),
        )
        self.assertIn("'99999' not found.", self.telnet(self.ysmay, "kudos claim 99999 amount=10"))
        self.assertIn(
            "'amount' must be a whole number of 1 or more.",
            self.telnet(self.ysmay, f"kudos claim {category.pk} amount=ten"),
        )
        self.assertIn(
            "kudos claim <category> amount=<number>", self.telnet(self.ysmay, "kudos claim")
        )
        self.assertIn("Kudos available: 50", self.telnet(self.ysmay, "kudos balance"))

    def test_a_pose_is_nominated_and_taken_back(self) -> None:
        get_current_game_week()
        self.telnet(self.ysmay, "scene start")
        self.telnet(self.hobb, "pose grins at the fire.")
        pose = Interaction.objects.get(persona=self.hobb.sheet_data.primary_persona)

        told = self.telnet(self.ysmay, "nominate")
        self.assertIn("Your nominations this week (they cannot see these):", told)
        self.assertIn("(none)", told)
        self.assertIn(
            "You made the nomination. They will not learn who nominated them. "
            "It settles at the end of the week.",
            self.telnet(self.ysmay, f"nominate pose={pose.pk}"),
        )
        row = Nomination.objects.get(nominator=self.account_of(self.ysmay))
        self.assertEqual((row.nominee_id, row.target_id), (self.hobb.sheet_data.pk, pose.pk))
        self.assertNotTold(self.hobb, "Nominated")
        told = self.telnet(self.ysmay, "nominate list")
        self.assertIn("Hobb: ", told)
        self.assertIn(f"#{pose.pk}", told)
        self.assertIn(
            "You already nominated this piece this week.",
            self.telnet(self.ysmay, f"nominate pose={pose.pk}"),
        )
        self.assertIn(
            "You cannot nominate your own characters.",
            self.telnet(self.hobb, f"nominate pose={pose.pk}"),
        )

        # A journal entry counts only when it is public.
        self.telnet(self.ysmay, "journal write title=Private body=Mine alone.")
        private = JournalEntry.objects.get(author=self.ysmay.sheet_data)
        self.assertIn(
            "You can only nominate what you have seen.",
            self.telnet(self.hobb, f"nominate journal={private.pk}"),
        )
        self.assertIn(
            "The game could not tell who wrote this.",
            self.telnet(self.hobb, "nominate journal=99999"),
        )

        self.assertIn(
            "Nomination withdrawn.", self.telnet(self.ysmay, f"nominate remove pose={pose.pk}")
        )
        self.assertFalse(Nomination.objects.exists())
        self.assertIn(
            "No nomination of yours on this piece this week.",
            self.telnet(self.ysmay, f"nominate remove pose={pose.pk}"),
        )
        self.assertIn(
            "'piece' must be one of: pose, journal, interaction.",
            self.telnet(self.ysmay, "nominate banana=5"),
        )
        self.assertIn(
            "'entry' must be a whole number of 1 or more.",
            self.telnet(self.ysmay, "nominate pose=x"),
        )
        self.assertIn(
            "nominate <pose||journal||interaction>=<entry>",
            self.telnet(self.ysmay, "nominate pose"),
        )

    def test_a_random_scene_is_claimed_and_another_rerolled(self) -> None:
        bram = self.make_player("Bram", room=self.lantern)
        self.make_player("Marrow", room=self.lantern)
        get_current_game_week()
        account = self.account_of(self.ysmay)
        target = RandomSceneTargetFactory(
            account=account,
            target_persona=self.hobb.sheet_data.primary_persona,
            slot_number=1,
            first_time=True,
        )
        self.assertIn(
            "You have no random-scene targets this week.", self.telnet(self.hobb, "rscene")
        )
        self.assertIn(f"[{target.pk}] slot 1: Hobb (open)", self.telnet(self.ysmay, "rscene"))
        self.assertIn(
            "You have no recorded roleplay with that character.",
            self.telnet(self.ysmay, f"rscene claim {target.pk}"),
        )

        # A scene the two of them both pose in is the evidence.
        self.telnet(self.ysmay, "scene start")
        self.telnet(self.hobb, "pose nods.")
        self.telnet(self.ysmay, "pose nods back.")
        self.assertIn(
            "Claimed random scene with Hobb.", self.telnet(self.ysmay, f"rscene claim {target.pk}")
        )
        target.refresh_from_db()
        self.assertTrue(target.claimed)
        self.assertGreater(xp_of(self, self.ysmay), 0)
        self.assertGreater(xp_of(self, self.hobb), 0)
        self.assertIn(f"[{target.pk}] slot 1: Hobb (claimed)", self.telnet(self.ysmay, "rscene"))
        self.assertIn(
            "This random scene target is already claimed.",
            self.telnet(self.ysmay, f"rscene claim {target.pk}"),
        )
        self.assertIn(
            "Cannot reroll a claimed target.",
            self.telnet(self.ysmay, f"rscene reroll {target.pk}"),
        )

        second = RandomSceneTargetFactory(
            account=account, target_persona=bram.sheet_data.primary_persona, slot_number=2
        )
        self.assertIn("Rerolled to Marrow.", self.telnet(self.ysmay, f"rscene reroll {second.pk}"))
        second.refresh_from_db()
        self.assertEqual(second.target_persona.name, "Marrow")
        self.assertTrue(second.rerolled)
        self.assertIn(
            "Already used reroll this week.",
            self.telnet(self.ysmay, f"rscene reroll {second.pk}"),
        )
        self.assertIn(
            "'99999' not found.",
            self.telnet(self.ysmay, "rscene claim 99999"),
        )
        self.assertIn("'x' not found.", self.telnet(self.ysmay, "rscene claim x"))
        self.assertIn("rscene claim <target>", self.telnet(self.ysmay, "rscene frob 1"))

    def test_a_path_is_declared_and_she_rests(self) -> None:
        squire = PathFactory(name="Squire")
        champion = PathFactory(name="Champion")
        champion.parent_paths.add(squire)
        CharacterPathHistoryFactory(character=self.ysmay.sheet_data, path=squire)
        self.assertIn(
            "You intend to walk the path of Champion.",
            self.telnet(self.ysmay, f"durance intent {champion.pk}"),
        )
        self.assertEqual(
            PathIntent.objects.get(character_sheet=self.ysmay.sheet_data).intended_path_id,
            champion.pk,
        )
        self.assertIn("'99999' not found.", self.telnet(self.ysmay, "durance intent 99999"))
        self.assertIn(
            "durance intent <path>",
            self.telnet(self.ysmay, "durance intent"),
        )
        self.assertIn("Path intent cleared.", self.telnet(self.ysmay, "durance intent clear"))
        self.assertFalse(PathIntent.objects.filter(character_sheet=self.ysmay.sheet_data).exists())

    def test_sheet_update_requests_are_reached_through_the_sheet_command(self) -> None:
        """``sheet/request`` replaced the ``sheetrequest`` command (#5406)."""
        self.assertIn(
            "You have no sheet update requests.", self.telnet(self.ysmay, "sheet/request")
        )
        self.assertIn(
            "Usage: sheet/request <add|remove|cancel|approve|deny|list> ...",
            self.telnet(self.ysmay, "sheet/request frobnicate"),
        )
        self.assertIn(
            "Usage: sheet/request cancel <id>", self.telnet(self.ysmay, "sheet/request cancel x")
        )

        # Rest is for home, and it costs.
        self.assertIn("You can only rest at home.", self.telnet(self.ysmay, "rest"))
        self.ysmay.home = self.lantern
        self.ysmay.save()
        pool = ActionPointPool.get_or_create_for_character(self.ysmay)
        pool.current = 5
        pool.save()
        self.assertIn(
            "Not enough action points. Resting costs 25 AP.", self.telnet(self.ysmay, "rest")
        )
        pool.current = 60
        pool.save()
        fatigue = get_or_create_fatigue_pool(self.ysmay.sheet_data)
        fatigue.physical_current = 7
        fatigue.save()
        self.assertIn("You rest and feel refreshed.", self.telnet(self.ysmay, "rest"))
        pool.refresh_from_db()
        self.assertEqual(pool.current, 35)
        fatigue.refresh_from_db()
        self.assertEqual(fatigue.physical_current, 0)
        # Rest has no daily limit (#5381 ruling 60): a second Rest costs again.
        self.assertIn("You rest and feel refreshed.", self.telnet(self.ysmay, "rest"))
        pool.refresh_from_db()
        self.assertEqual(pool.current, 10)


class TrainingAndUnlocking(JourneyCase):
    """Ysmay plans her week's training and buys her next level with XP."""

    def setUp(self) -> None:
        super().setUp()
        self.lantern = self.make_room("The Lantern")
        self.ysmay = self.make_player("Ysmay", room=self.lantern)
        self.hobb = self.make_player("Hobb", room=self.lantern)
        ActionPointConfig.objects.update_or_create(
            name="Default", defaults={"is_active": True, "weekly_regen": 80}
        )
        self.skill = SkillFactory()
        self.specialization = SpecializationFactory(name="Swords")

    def test_training_is_planned_within_the_weekly_budget(self) -> None:
        told = self.telnet(self.ysmay, "train skill")
        self.assertIn("Weekly training budget: 0/80 AP used (80 left)", told)
        self.assertIn("No training allocations set.", told)

        mentor = self.hobb.sheet_data.primary_persona
        self.assertIn(
            f"You ask Hobb to teach you {self.skill.name}. Your training waits until Hobb agrees.",
            self.telnet(self.ysmay, f"train skill add {self.skill.name} ap=20 mentor=Hobb"),
        )
        self.assertIn(
            "Training allocation set for Swords.",
            self.telnet(self.ysmay, "train skill add Swords ap=15"),
        )
        skill_row = TrainingAllocation.objects.get(
            character=self.ysmay.sheet_data, skill=self.skill
        )
        spec_row = TrainingAllocation.objects.get(
            character=self.ysmay.sheet_data, specialization=self.specialization
        )
        self.assertEqual((skill_row.ap_amount, skill_row.mentor_id), (20, mentor.pk))
        told = self.telnet(self.ysmay, "train skill list")
        self.assertIn("35/80 AP used (45 left)", told)
        self.assertIn(
            f"[{skill_row.pk}] {self.skill.name}: 20 AP (mentor: Hobb, waiting for Hobb to agree)",
            told,
        )
        self.assertIn(f"[{spec_row.pk}] Swords: 15 AP", told)

        self.assertIn(
            f"You are already training {self.skill.name}. Change that training instead.",
            self.telnet(self.ysmay, f"train skill add {self.skill.name} ap=5"),
        )
        other = SkillFactory()
        self.assertIn(
            "Total allocated AP (85) would exceed weekly budget (80).",
            self.telnet(self.ysmay, f"train skill add {other.name} ap=50"),
        )
        self.assertIn(
            "Training allocation updated.",
            self.telnet(self.ysmay, f"train skill/nomentor update {skill_row.pk} ap=30"),
        )
        skill_row.refresh_from_db()
        self.assertEqual((skill_row.ap_amount, skill_row.mentor_id), (30, None))
        self.telnet(self.ysmay, f"train skill update {skill_row.pk} mentor=Hobb")
        skill_row.refresh_from_db()
        self.assertEqual(skill_row.mentor_id, mentor.pk)

        # Hobb's plan is his own.
        self.assertIn(
            f"'{skill_row.pk}' not found.",
            self.telnet(self.hobb, f"train skill update {skill_row.pk} ap=5"),
        )
        self.assertIn(
            f"'{skill_row.pk}' not found.",
            self.telnet(self.hobb, f"train skill remove {skill_row.pk}"),
        )
        self.assertIn(
            "Training allocation removed.",
            self.telnet(self.ysmay, f"train skill remove {spec_row.pk}"),
        )
        self.assertFalse(TrainingAllocation.objects.filter(pk=spec_row.pk).exists())
        self.assertIn("'99999' not found.", self.telnet(self.ysmay, "train skill remove 99999"))
        self.assertIn("'99999' not found.", self.telnet(self.ysmay, "train skill add 99999 ap=5"))
        self.assertIn(
            "'Nobody' not found.",
            self.telnet(self.ysmay, "train skill add Swords ap=5 mentor=Nobody"),
        )

        for line, reply in (
            ("train skill add ap=10", "train skill add <skill> [mentor=<mentor>] ap=<number>"),
            ("train skill add Swords ap=abc", "'ap' must be a whole number of 1 or more."),
            ("train skill add Swords ap=0", "'ap' must be a whole number of 1 or more."),
            ("train skill update ap=10", "train skill[/nomentor] update <allocation>"),
            ("train skill add Swords", "'ap' must be a whole number of 1 or more."),
            ("train skill frobnicate", "train skill requests"),
        ):
            self.assertIn(reply, self.telnet(self.ysmay, line), line)

    def test_a_class_level_is_unlocked_with_xp(self) -> None:
        warrior = CharacterClassFactory(name="Warrior")
        unlock = ClassLevelUnlock.objects.create(character_class=warrior, target_level=2)
        chart = XPCostChart.objects.create(name="Standard")
        XPCostEntry.objects.create(chart=chart, level=2, xp_cost=50)
        ClassXPCost.objects.create(character_class=warrior, cost_chart=chart)

        told = self.telnet(self.ysmay, "progression unlocks")
        self.assertIn("XP available: 0", told)
        self.assertIn("[class] Warrior level 2: 50 XP", told)
        self.assertNotIn("Recent XP transactions:", told)

        points = ExperiencePointsDataFactory(
            account=self.account_of(self.ysmay), total_earned=20, total_spent=0
        )
        self.assertIn(
            "Insufficient XP (need 50, have 20)",
            self.telnet(self.ysmay, f"progression unlock class {unlock.pk}"),
        )
        points.total_earned = 100
        points.save()
        self.assertIn(
            "Successfully unlocked Warrior Level 2",
            self.telnet(self.ysmay, f"progression unlock class {unlock.pk}"),
        )
        receipt = CharacterUnlock.objects.get(character=self.ysmay.sheet_data)
        self.assertEqual(
            (receipt.character_class_id, receipt.target_level, receipt.xp_spent),
            (warrior.pk, 2, 50),
        )
        self.assertEqual(xp_of(self, self.ysmay), 50)
        told = self.telnet(self.ysmay, "progression")
        self.assertIn("XP available: 50", told)
        self.assertIn("Recent XP transactions:", told)
        self.assertIn("-50 XP", told)
        self.assertIn("No class-level unlocks available.", told)
        self.assertIn(
            "Already unlocked", self.telnet(self.ysmay, f"progression unlock class {unlock.pk}")
        )

        self.assertIn(
            "'99999' not found.", self.telnet(self.ysmay, "progression unlock class 99999")
        )
        self.assertIn(
            f"{self.skill.name} has no recorded value for this character.",
            self.telnet(self.ysmay, f"progression unlock skill {self.skill.name}"),
        )
        LanguageFactory(name="Oldtongue")
        self.assertIn(
            "Your Oldtongue is not waiting at a breakthrough.",
            self.telnet(self.ysmay, "progression unlock language Oldtongue"),
        )
        self.assertIn(
            "'99999' not found.", self.telnet(self.ysmay, "progression unlock language 99999")
        )
        self.assertIn(
            "'99999' not found.",
            self.telnet(self.ysmay, "progression unlock thread 99999 level=10"),
        )
        for line, reply in (
            ("progression unlock", "progression unlock class <unlock>"),
            ("progression unlock class abc", "'abc' not found."),
            ("progression frobnicate", "progression unlocks"),
        ):
            self.assertIn(reply, self.telnet(self.ysmay, line), line)

        stray = CharacterFactory(db_key="Stray", location=self.lantern)
        CharacterSheetFactory(character=stray)
        self.assertIn(
            "XP available: 0 (no active character on the roster)",
            self.telnet(stray, "progression unlocks"),
        )


class TrainingAMagicSkill(JourneyCase):
    """Ysmay asks for weekly training in a magical skill and names a mentor (#5326).

    No Magic skill is learned by self-study. Naming a mentor only asks her, so nothing about the
    named character is checked and Ysmay learns nothing about her. The mentor must belong to a
    Tradition that teaches the skill and hold a rating in it: every Tradition teaches Reflection
    and the ordinary Magic skills, a Tradition teaches Heroism or Villainy only when staff ticked
    it, and a fighting style's skill is taught by the Traditions that style names. The mentor
    reads the fact that applies when she answers. Her own characters never count as her mentor.
    """

    def setUp(self) -> None:
        super().setUp()
        self.lantern = self.make_room("The Lantern")
        ActionPointConfig.objects.update_or_create(
            name="Default", defaults={"is_active": True, "weekly_regen": 80}
        )
        skills = author_the_three_skills()
        self.villainy, self.reflection = skills["Villainy"], skills["Reflection"]
        self.occult = MagicSkillFactory(name="Occult")
        self.sabotage = SpecializationFactory(parent_skill=self.villainy, name="Sabotage")
        self.footwork = MagicSkillFactory(name="Duelist's Footwork")
        self.dawn = tradition_teaching("Dawn Vigil", skills["Heroism"])
        self.ashen = tradition_teaching("Ashen Court", self.villainy)
        CombatStyleFactory(skill=self.footwork).taught_by.add(self.ashen)
        self.ysmay = self.player("Ysmay", self.dawn)
        # Hobb teaches in the Dawn Vigil, which does not tick Villainy.
        self.hobb = self.player("Hobb", self.dawn, (self.villainy, self.reflection, self.occult))
        # Mira belongs to the Ashen Court and holds no rating in Villainy.
        self.mira = self.player("Mira", self.ashen)
        # Corvin belongs to the Ashen Court and holds one.
        self.corvin = self.player("Corvin", self.ashen, (self.villainy,))
        # The Drifter belongs to no Tradition.
        self.drifter = self.player("Drifter", None, (self.villainy,))

    def player(self, name: str, tradition, rated: tuple = ()):
        character = self.make_player(name, room=self.lantern)
        if tradition is not None:
            CharacterTraditionFactory(character=character.sheet_data, tradition=tradition)
        for skill in rated:
            hold_rating(character.sheet_data, skill, 11)
        return character

    def persona_of(self, character) -> int:
        return character.sheet_data.primary_persona.pk

    def allocations(self) -> int:
        return TrainingAllocation.objects.filter(character=self.ysmay.sheet_data).count()

    def asked_line(self, mentor, skill: str = "Villainy") -> str:
        """What the student reads when she names a mentor: only that she asked."""
        return (
            f"You ask {mentor.db_key} to teach you {skill}. "
            f"Your training waits until {mentor.db_key} agrees."
        )

    def test_a_magic_skill_needs_a_mentor_whose_tradition_teaches_it(self) -> None:
        for skill in (self.villainy, self.occult, self.footwork):
            self.assertIn(
                TEACHER_LINE.format(skill=skill.name),
                self.telnet(self.ysmay, f"train skill add {skill.pk} ap=5"),
            )
        # A specialization is judged on its parent skill, so it is never trained alone either.
        self.assertIn(
            TEACHER_LINE.format(skill="Villainy"),
            self.telnet(self.ysmay, f"train skill add {self.sabotage.name} ap=5"),
        )
        self.assertEqual(self.allocations(), 0)

        # Naming a mentor only asks her. Nothing about Hobb of the Dawn Vigil (whose Tradition
        # does not teach Villainy), Mira (no rating) or the Drifter (no Tradition) is checked,
        # so Ysmay reads the same line for each and learns nothing about them.
        self.assertIn(
            self.asked_line(self.hobb),
            self.telnet(
                self.ysmay,
                f"train skill add {self.villainy.pk} ap=5 mentor={self.hobb.key}",
            ),
        )
        row = TrainingAllocation.objects.get(character=self.ysmay.sheet_data, skill=self.villainy)
        self.assertIsNone(row.mentor_accepted_at)
        # Each of them reads the one fact that applies when she answers, since it is hers.
        for mentor, refusal in (
            (self.hobb, "Your Tradition does not teach Villainy."),
            (self.mira, "You have no rating in Villainy."),
            (self.drifter, "You belong to no Tradition."),
        ):
            if mentor is not self.hobb:
                self.assertIn(
                    self.asked_line(mentor),
                    self.telnet(
                        self.ysmay,
                        f"train skill update {row.pk} mentor={mentor.key}",
                    ),
                )
            self.assertIn(refusal, self.telnet(mentor, "train skill accept 1"))
            # She is told nothing at all about whoever she asked.
            self.assertEqual(notices_to(self.ysmay), [])
            row.refresh_from_db()
            self.assertIsNone(row.mentor_accepted_at)
        # The same goes for a specialization, whose refusal names its parent skill.
        self.assertIn(
            self.asked_line(self.mira, "Sabotage"),
            self.telnet(
                self.ysmay,
                f"train skill add {self.sabotage.name} ap=5 mentor={self.mira.key}",
            ),
        )
        self.assertIn(
            "You have no rating in Villainy.", self.telnet(self.mira, "train skill accept 1")
        )

        # Corvin teaches Villainy, so he can agree; every Tradition teaches Reflection and
        # Occult, so Hobb of the Dawn Vigil may agree to both.
        self.telnet(self.ysmay, f"train skill update {row.pk} mentor={self.corvin.key}")
        self.assertIn(
            "You agree to teach Ysmay Villainy.", self.telnet(self.corvin, "train skill accept 1")
        )
        for skill in (self.reflection, self.occult):
            self.assertIn(
                self.asked_line(self.hobb, skill.name),
                self.telnet(
                    self.ysmay,
                    f"train skill add {skill.pk} ap=5 mentor={self.hobb.key}",
                ),
            )
            self.assertIn(
                f"You agree to teach Ysmay {skill.name}.",
                self.telnet(self.hobb, "train skill accept 1"),
            )
        row.refresh_from_db()
        self.assertIsNotNone(row.mentor_accepted_at)

        # Taking the mentor off an allocation is the same request as having none.
        self.assertIn(
            TEACHER_LINE.format(skill="Villainy"),
            self.telnet(self.ysmay, f"train skill/nomentor update {row.pk}"),
        )
        row.refresh_from_db()
        self.assertEqual(row.mentor_id, self.persona_of(self.corvin))
        self.assertIsNotNone(row.mentor_accepted_at)

    def test_the_web_asks_the_same_way(self) -> None:
        refused = self.web(
            self.ysmay, "manage_training", operation="add", skill_id=self.villainy.pk, ap_amount=5
        )
        self.assertFalse(refused.detail.success)
        self.assertEqual(refused.detail.message, TEACHER_LINE.format(skill="Villainy"))
        self.assertEqual(self.allocations(), 0)

        asked = self.web(
            self.ysmay,
            "manage_training",
            operation="add",
            skill_id=self.villainy.pk,
            ap_amount=5,
            mentor_persona_id=self.persona_of(self.corvin),
        )
        self.assertTrue(asked.detail.success, asked.detail.message)
        self.assertEqual(asked.detail.message, self.asked_line(self.corvin))
        self.assertEqual(self.allocations(), 1)
        self.assertIsNone(TrainingAllocation.objects.get().mentor_accepted_at)

    def an_alt_of_ysmay(self):
        """A second character on Ysmay's own account, who teaches Villainy and holds a rating."""
        alt = CharacterFactory(db_key="Ysmay's Shadow", location=self.lantern)
        CharacterSheetFactory(character=alt)
        entry = RosterEntryFactory(character_sheet__character=alt)
        RosterTenureFactory(
            roster_entry=entry, end_date=None, player_data=tenure_of(self.ysmay).player_data
        )
        CharacterTraditionFactory(character=alt.sheet_data, tradition=self.ashen)
        hold_rating(alt.sheet_data, self.villainy, 11)
        return alt

    def test_her_own_characters_are_never_her_mentor(self) -> None:
        alt = self.an_alt_of_ysmay()
        add = f"train skill add {self.villainy.pk} ap=5 mentor="

        # Another character one account plays is refused with its own line.
        self.assertIn(OWN_CHARACTER_LINE, self.telnet(self.ysmay, add + alt.key))
        # Naming herself counts as naming nobody.
        self.assertIn(
            TEACHER_LINE.format(skill="Villainy"),
            self.telnet(self.ysmay, add + self.ysmay.key),
        )
        self.assertEqual(self.allocations(), 0)
        # A character another player plays is asked.
        self.assertIn(
            self.asked_line(self.corvin),
            self.telnet(self.ysmay, add + self.corvin.key),
        )

    def test_only_changing_the_ap_keeps_the_agreement_and_a_new_mentor_asks_again(self) -> None:
        self.telnet(
            self.ysmay,
            f"train skill add {self.villainy.pk} ap=5 mentor={self.corvin.key}",
        )
        self.telnet(self.corvin, "train skill accept 1")
        row = TrainingAllocation.objects.get(character=self.ysmay.sheet_data)
        agreed_at = row.mentor_accepted_at
        self.assertIsNotNone(agreed_at)

        self.assertIn(
            "Training allocation updated.",
            self.telnet(self.ysmay, f"train skill update {row.pk} ap=3"),
        )
        row.refresh_from_db()
        self.assertEqual((row.ap_amount, row.mentor_accepted_at), (3, agreed_at))

        self.assertIn(
            self.asked_line(self.hobb),
            self.telnet(self.ysmay, f"train skill update {row.pk} mentor={self.hobb.key}"),
        )
        row.refresh_from_db()
        self.assertEqual(row.mentor_id, self.persona_of(self.hobb))
        self.assertIsNone(row.mentor_accepted_at)
        self.assertIn("Ysmay no longer trains Villainy with you.", notices_to(self.corvin))

    def test_the_rest_endpoint_refuses_a_create_and_an_update_with_the_line(self) -> None:
        client = self.api(self.account_of(self.ysmay))
        url = "/api/skills/training-allocations/"

        refused = client.post(url, {"skill_id": self.villainy.pk, "ap_amount": 5}, format="json")

        self.assertEqual(refused.status_code, 400, refused.content)
        # The refusal is raised as a bare ValidationError message, so the body is a list of
        # sentences and not a mapping with a "detail" key; the frontend reads it that way.
        self.assertEqual(refused.json(), [TEACHER_LINE.format(skill="Villainy")])
        self.assertEqual(self.allocations(), 0)

        created = client.post(
            url,
            {
                "skill_id": self.villainy.pk,
                "ap_amount": 5,
                "mentor_persona_id": self.persona_of(self.corvin),
                # No body can write the agreement: the mentor's answer is the only writer.
                "mentor_accepted_at": "2026-01-01T00:00:00Z",
            },
            format="json",
        )
        self.assertEqual(created.status_code, 201, created.content)
        self.assertIsNone(created.json()["mentor_accepted_at"])
        self.assertTrue(created.json()["mentor_waiting"])
        row = TrainingAllocation.objects.get(character=self.ysmay.sheet_data)
        self.assertIsNone(row.mentor_accepted_at)

        no_mentor = client.patch(f"{url}{row.pk}/", {"mentor_persona_id": None}, format="json")
        forged = client.patch(
            f"{url}{row.pk}/", {"mentor_accepted_at": "2026-01-01T00:00:00Z"}, format="json"
        )
        new_mentor = client.patch(
            f"{url}{row.pk}/", {"mentor_persona_id": self.persona_of(self.hobb)}, format="json"
        )

        self.assertEqual(no_mentor.status_code, 400, no_mentor.content)
        self.assertEqual(no_mentor.json(), [TEACHER_LINE.format(skill="Villainy")])
        self.assertEqual(forged.status_code, 200, forged.content)
        self.assertIsNone(forged.json()["mentor_accepted_at"])
        self.assertEqual(new_mentor.status_code, 200, new_mentor.content)
        self.assertEqual(new_mentor.json()["mentor"]["name"], "Hobb")
        self.assertTrue(new_mentor.json()["mentor_waiting"])
        row.refresh_from_db()
        self.assertEqual(row.mentor_id, self.persona_of(self.hobb))
        self.assertIsNone(row.mentor_accepted_at)


class LearningAGift(JourneyCase):
    """Ysmay buys a gift's unlock, takes up Hobb's teaching and looks at her meters."""

    def setUp(self) -> None:
        super().setUp()
        self.lantern = self.make_room("The Lantern")
        self.ysmay = self.make_player("Ysmay", room=self.lantern)
        self.hobb = self.make_player("Hobb", room=self.lantern)
        self.sight = GiftFactory(name="Sight", kind=GiftKind.MINOR)
        # The gift's supported resonance is what its thread is woven with on the
        # first technique; a character with no claimed resonance has nothing else.
        self.sight.resonances.add(ResonanceFactory(name="Clarity"))
        self.unlock = GiftUnlockFactory(gift=self.sight, xp_cost=25)
        self.soulsight = TechniqueFactory(gift=self.sight, name="Soulsight")
        self.offer = TechniqueTeachingOfferFactory(
            teacher=tenure_of(self.hobb),
            technique=self.soulsight,
            pitch="Learn to see souls",
            learn_ap_cost=5,
            banked_ap=0,
        )
        self.weaving = ThreadWeavingTeachingOfferFactory(
            teacher=tenure_of(self.hobb), pitch="Learn to weave"
        )

    def test_a_gift_is_unlocked_and_a_technique_taken_up(self) -> None:
        told = strip_ansi(self.telnet(self.ysmay, "learn"))
        self.assertIn("Learn actions: gift <id>, technique <id>, thread <id>", told)
        self.assertIn(f"[gift {self.unlock.pk}] Sight: 25 XP (not purchased)", told)
        self.assertIn(f"[technique {self.offer.pk}] Soulsight", told)
        self.assertIn(
            f"5 AP, taught by {tenure_of(self.hobb).display_name}: Learn to see souls", told
        )
        self.assertIn(f"[thread {self.weaving.pk}]", told)
        self.assertIn("Learn to weave", told)

        self.assertIn(
            "You must unlock this gift before learning its techniques.",
            self.telnet(self.ysmay, f"learn technique {self.offer.pk}"),
        )
        points = ExperiencePointsDataFactory(
            account=self.account_of(self.ysmay), total_earned=0, total_spent=0
        )
        self.assertIn(
            "You do not have enough XP for this.",
            self.telnet(self.ysmay, f"learn gift {self.unlock.pk}"),
        )
        points.total_earned = 30
        points.save()
        self.assertIn(
            "Unlocked Sight for 25 XP.", self.telnet(self.ysmay, f"learn gift {self.unlock.pk}")
        )
        self.assertTrue(
            CharacterGiftUnlock.objects.filter(
                character=self.ysmay.sheet_data, unlock=self.unlock
            ).exists()
        )
        self.assertEqual(xp_of(self, self.ysmay), 5)
        self.assertIn(
            f"[gift {self.unlock.pk}] Sight: 25 XP (purchased)",
            self.telnet(self.ysmay, "learn status"),
        )

        self.assertIn(
            "You begin training Soulsight:",
            self.telnet(self.ysmay, f"learn technique {self.offer.pk}"),
        )
        meter = TechniqueProgress.objects.get(
            character_sheet=self.ysmay.sheet_data, technique=self.soulsight
        )
        self.assertEqual(meter.points_accumulated, 0)
        self.assertEqual(meter.teacher_tenure_id, tenure_of(self.hobb).pk)
        self.assertTrue(
            CharacterGift.objects.filter(character=self.ysmay.sheet_data, gift=self.sight).exists()
        )
        self.assertIn(
            "You do not have enough XP for this.",
            self.telnet(self.ysmay, f"learn thread {self.weaving.pk}"),
        )

        # The meter is hers to look at and to train against.
        told = self.telnet(self.ysmay, "train technique")
        self.assertIn("Techniques you are training:", told)
        self.assertIn(
            f"Soulsight: 0/{meter.total_required} (teacher: {tenure_of(self.hobb).display_name})",
            told,
        )
        self.assertIn(
            "You aren't training any techniques.", self.telnet(self.hobb, "train technique")
        )
        self.assertIn(
            "'ap' must be a whole number of 1 or more.",
            self.telnet(self.ysmay, "train technique soulsight=0"),
        )
        self.assertIn(
            "Technique training is not configured on this server yet.",
            self.telnet(self.ysmay, "train technique Soulsight=2"),
        )
        ember = TechniqueFactory(name="Ember Lance")
        self.assertIn(
            "'ember lance' not found.",
            self.telnet(self.ysmay, f"train technique {ember.name.lower()}"),
        )
        self.assertIn(
            "'ap' must be a whole number of 1 or more.",
            self.telnet(self.ysmay, "train technique Soulsight=abc"),
        )
        self.assertIn(
            "'=20' not found.",
            self.telnet(self.ysmay, "train technique =20"),
        )
        self.assertIn(
            "'Nothing' not found.",
            self.telnet(self.ysmay, "train technique Nothing"),
        )

        self.assertIn("'99999' not found.", self.telnet(self.ysmay, "learn gift 99999"))
        self.assertIn("'99999' not found.", self.telnet(self.ysmay, "learn technique 99999"))
        self.assertIn("'99999' not found.", self.telnet(self.ysmay, "learn thread 99999"))
        self.assertIn("learn gift <gift>", self.telnet(self.ysmay, "learn gift"))
        self.assertIn("'abc' not found.", self.telnet(self.ysmay, "learn technique abc"))
        self.assertIn("learn technique <offer>", self.telnet(self.ysmay, "learn frobnicate 1"))


class CatchingUpOnTidings(JourneyCase):
    """Ysmay hears what her circles are saying, and what the square's board carries."""

    def setUp(self) -> None:
        super().setUp()
        self.lantern = self.make_room("The Lantern")
        self.ysmay = self.make_player("Ysmay", room=self.lantern)
        self.compact = SocietyFactory(name="The Compact")
        SocietyReputationFactory(
            persona=self.ysmay.sheet_data.primary_persona, society=self.compact, value=300
        )

    def test_her_circles_tell_her_the_news(self) -> None:
        self.assertIn(
            "There are no tidings circulating in your circles right now.",
            self.telnet(self.ysmay, "tidings"),
        )
        deed = LegendEntryFactory(title="slew the wyrm")
        deed.societies_aware.add(self.compact)
        scandal = SecretFactory(content="consorts with the abyss")
        scandal.societies_exposed.add(self.compact)
        told = strip_ansi(self.telnet(self.ysmay, "tidings"))
        self.assertIn("The tidings of your circles:", told)
        self.assertIn("slew the wyrm", told)
        self.assertIn(f"[SCANDAL] {scandal.subject_name}: consorts with the abyss", told)
        rows = self.api(self.account_of(self.ysmay)).get("/api/tidings/feed/").json()
        self.assertEqual({row["kind"] for row in rows}, {"deed", "scandal"})
        self.assertIn("tidings local", self.telnet(self.ysmay, "tidings gossip"))
        self.assertIn(
            "That cannot be done now. No notice board or town crier is here.",
            self.telnet(self.ysmay, "tidings local"),
        )

        # The feed follows the face she wears: a mask belongs to no society, and an
        # established face has circles of its own.
        self.telnet(self.ysmay, "persona mask The Veil")
        self.assertIn(
            "There are no tidings circulating in your circles right now.",
            self.telnet(self.ysmay, "tidings"),
        )
        self.telnet(self.ysmay, "persona create The Grey Lady")
        grey_lady = Persona.objects.get(character_sheet=self.ysmay.sheet_data, name="The Grey Lady")
        hollow = SocietyFactory(name="The Hollow")
        SocietyReputationFactory(persona=grey_lady, society=hollow, value=200)
        other_deed = LegendEntryFactory(title="deed of her other face")
        other_deed.societies_aware.add(hollow)
        self.telnet(self.ysmay, "persona The Grey Lady")
        told = self.telnet(self.ysmay, "tidings")
        self.assertIn("deed of her other face", told)
        self.assertNotIn("slew the wyrm", told)
        self.telnet(self.ysmay, "persona Ysmay")
        self.assertIn("slew the wyrm", self.telnet(self.ysmay, "tidings"))

        stray = CharacterFactory(db_key="Stray", location=self.lantern)
        CharacterSheetFactory(character=stray)
        self.assertIn(
            "There are no tidings circulating in your circles right now.",
            self.telnet(stray, "tidings"),
        )

    @override_settings(SEED_SAMPLE_CONTENT=True)
    def test_the_square_has_a_board_or_a_crier(self) -> None:
        crown = SocietyFactory(name="The Crown")
        kingdom = AreaFactory(level=AreaLevel.KINGDOM, dominant_society=crown)
        square = self.make_room("The Square")
        profile = RoomProfileFactory(objectdb=square, area=kingdom)
        self.ysmay.location = square
        self.ysmay.save()
        self.assertIn(
            "No notice board or town crier is here.", self.telnet(self.ysmay, "tidings local")
        )

        board = RoomFeatureInstance.objects.create(
            room_profile=profile, feature_kind=ensure_notice_board_kind()
        )
        self.assertIn(
            "There is no local news worth repeating today.",
            self.telnet(self.ysmay, "tidings local"),
        )
        deed = LegendEntryFactory(title="crowned the tourney")
        deed.societies_aware.add(crown)
        told = strip_ansi(self.telnet(self.ysmay, "tidings local"))
        self.assertIn("Pinned to the notice board:", told)
        self.assertIn("crowned the tourney", told)

        board.feature_kind = ensure_town_crier_kind()
        board.save()
        told = strip_ansi(self.telnet(self.ysmay, "tidings local"))
        self.assertIn("The crier calls out the news of the day:", told)
        self.assertIn("crowned the tourney", told)

        # Another society's news stays out of this square.
        foreign = LegendEntryFactory(title="foreign whisper")
        foreign.societies_aware.add(SocietyFactory(name="The Rival Court"))
        self.assertNotIn("foreign whisper", self.telnet(self.ysmay, "tidings local"))

        # Someone who walks in hears the two freshest things, and no more.
        for title in ("won the regatta", "mended the bridge"):
            LegendEntryFactory(title=title).societies_aware.add(crown)
        hobb = self.make_player("Hobb", room=self.lantern)
        self.watch(hobb)
        hobb.move_to(square, quiet=True)
        self.assertTold(hobb, "A crier's voice carries over the square:")
        self.assertTold(hobb, "won the regatta")
        self.assertTold(hobb, "mended the bridge")
        self.assertNotTold(hobb, "crowned the tourney")

    @override_settings(SEED_SAMPLE_CONTENT=True)
    def test_the_crier_calls_the_birthdays_of_the_next_three_weeks(self) -> None:
        """The digest names living, active characters whose birthday is within three
        in-game weeks (#2756), and nobody else."""
        GameClockFactory()
        profile = RoomProfileFactory(objectdb=self.lantern)
        RoomFeatureInstance.objects.create(
            room_profile=profile, feature_kind=ensure_town_crier_kind()
        )
        npc_shelf = RosterFactory(name="NPC Shelf", roster_type=RosterType.NPC)
        today = get_ic_now()
        self._born("Hobb", today + timedelta(days=3))
        self._born("Wren", today + timedelta(days=20))
        self._born("Late", today + timedelta(days=22))
        self._born("Buried", today + timedelta(days=3), lifecycle_state=LifecycleState.DEAD)
        self._born("Dormant", today + timedelta(days=3), activity_state=ActivityState.INACTIVE)
        townsman = self._born("Townsman", today + timedelta(days=3))
        townsman.roster_entry.roster = npc_shelf
        townsman.roster_entry.save(update_fields=["roster"])

        told = strip_ansi(self.telnet(self.ysmay, "tidings local"))
        # The clock starts on the first of the first month, so three days on is the fourth.
        self.assertIn("Hobb's birthday, Dreaming 4 (1/4)", told)
        self.assertIn("Wren's birthday, Dreaming 21 (1/21)", told)
        for unnamed in ("Late", "Buried", "Dormant", "Townsman"):
            self.assertNotIn(unnamed, told)

    def _born(self, name: str, birthday: datetime, **sheet_fields: str) -> CharacterSheet:
        sheet = self.make_player(name, room=self.make_room()).sheet_data
        sheet.birthday_month, sheet.birthday_day = birthday.month, birthday.day
        for field, value in sheet_fields.items():
            setattr(sheet, field, value)
        sheet.save()
        return sheet

    def test_an_organization_brings_its_societys_news(self) -> None:
        realm = SocietyFactory(name="The Guild Realm")
        OrganizationMembershipFactory(
            organization=OrganizationFactory(society=realm),
            persona=self.ysmay.sheet_data.primary_persona,
        )
        LegendEntryFactory(title="guild triumph").societies_aware.add(realm)
        self.assertIn("guild triumph", self.telnet(self.ysmay, "tidings"))

    def test_a_scandal_is_named_by_its_kind_and_a_retired_deed_is_not_told(self) -> None:
        scandal = SecretFactory(content="sold the family cipher")
        scandal.archetypes.add(PhilosophicalArchetypeFactory(name="Treacherous Scandal"))
        scandal.societies_exposed.add(self.compact)
        valor = LegendEntryFactory(title="held the gate")
        valor.archetypes.add(PhilosophicalArchetypeFactory(name="Valorous"))
        valor.societies_aware.add(self.compact)
        LegendEntryFactory(title="forgotten deed", is_active=False).societies_aware.add(
            self.compact
        )
        told = strip_ansi(self.telnet(self.ysmay, "tidings"))
        self.assertIn(f"[Treacherous Scandal] {scandal.subject_name}: sold the family cipher", told)
        self.assertIn(f"[DEED] {valor.persona.name}: held the gate", told)
        self.assertNotIn("Valorous", told)
        self.assertNotIn("forgotten deed", told)

    def test_the_newest_thirty_come_first(self) -> None:
        """The feed is recency-ordered and never exceeds its limit of thirty rows (#1450)."""
        now = timezone.now()
        for age in range(31):
            deed = LegendEntryFactory(title=f"deed-{age:02d}")
            deed.societies_aware.add(self.compact)
            LegendEntry.objects.filter(pk=deed.pk).update_with_reason(
                reason="backdate a row whose time is set on save",
                updated_at=now - timedelta(hours=age),
            )
        LegendEntry.flush_instance_cache()
        told = re.findall(r"deed-\d\d", self.telnet(self.ysmay, "tidings"))
        self.assertEqual(told, [f"deed-{age:02d}" for age in range(30)])

    def test_a_sentence_is_public_and_an_acquittal_or_a_pending_case_is_not(self) -> None:
        """Only a tried case with a sentence reaches the feed (#2378)."""
        area = AreaFactory(level=AreaLevel.KINGDOM, dominant_society=self.compact)
        names = {}
        for name, fields in {
            "Jailed": {
                "status": CaseStatus.TRIED,
                "verdict": Verdict.FULL,
                "sentence_kind": SentenceKind.BRIG_TERM,
            },
            "Cleared": {
                "status": CaseStatus.TRIED,
                "verdict": Verdict.ACQUITTED,
                "sentence_kind": SentenceKind.FINE,
            },
            "Waiting": {},
        }.items():
            persona = self.make_player(name, room=self.lantern).sheet_data.primary_persona
            names[name] = persona.name
            JusticeCase.objects.create(
                persona=persona,
                area=area,
                society=self.compact,
                prosecution_weight=10,
                resolved_at=timezone.now() if fields else None,
                **fields,
            )
        told = strip_ansi(self.telnet(self.ysmay, "tidings"))
        self.assertIn(f"{names['Jailed']} sentenced (Imprisonment)", told)
        self.assertNotIn(names["Cleared"], told)
        self.assertNotIn(names["Waiting"], told)
        # The web page reads the same feed. A verdict has no label beside its kind (#5746).
        rows = self.api(self.account_of(self.ysmay)).get("/api/tidings/feed/")
        self.assertEqual(rows.status_code, 200, rows.content)
        self.assertEqual(
            [(row["kind"], row["subject"], row["category"]) for row in rows.json()],
            # A row with no category of its own is named for its kind (#5796).
            [("verdict", names["Jailed"], "Verdict")],
        )


class MindingTheAccount(JourneyCase):
    """Ysmay's player reads the account, sets its email and checks their applications."""

    def setUp(self) -> None:
        super().setUp()
        self.lantern = self.make_room("The Lantern")
        self.ysmay = self.make_player("Ysmay", room=self.lantern)
        self.account = self.account_of(self.ysmay)
        self.watch(self.account)

    def typed(self, line: str) -> str:
        """Type ``line`` as Ysmay's puppet; the account's commands answer the
        account, which on a telnet session is the same screen."""
        box = self.mailbox(self.account)
        start = len(box.lines)
        told = self.telnet(self.ysmay, line)
        return "\n".join([told, *box.lines[start:]])

    def test_the_account_is_read_and_an_email_set(self) -> None:
        told = self.typed("account")
        self.assertIn(f"Account Information for {self.account.username}", told)
        self.assertIn("Character Access: 1 character(s)", told)
        self.assertIn("  Ysmay", told)
        self.assertIn(
            "@account email <address>",
            self.typed("account frobnicate"),
        )
        self.assertIn(
            "'not-an-email' doesn't look like a valid email address.",
            self.typed("account email not-an-email"),
        )
        self.assertFalse(EmailAddress.objects.filter(user=self.account).exists())

        told = self.typed("account email NewPlayer@example.com")
        self.assertIn(
            "Account email set to newplayer@example.com. A verification link has been sent", told
        )
        address = EmailAddress.objects.get(user=self.account, email="newplayer@example.com")
        self.assertTrue(address.primary)
        self.assertFalse(address.verified)
        self.assertEqual([message.to for message in mail.outbox], [["newplayer@example.com"]])
        self.assertFalse(self.account.player_data.can_apply_for_characters())

        address.verified = True
        address.save(update_fields=["verified"])
        self.assertTrue(self.account.player_data.can_apply_for_characters())
        self.assertIn(
            "Your account email is already set and verified: newplayer@example.com",
            self.typed("account email newplayer@example.com"),
        )
        self.assertEqual(len(mail.outbox), 1)

    def test_her_applications_are_listed(self) -> None:
        self.assertIn("You have no pending roster applications.", self.typed("roster"))
        hopeful = CharacterSheetFactory(character__db_key="Hopeful")
        RosterApplicationFactory(
            player_data=self.account.player_data,
            character=hopeful,
            status=ApplicationStatus.PENDING,
        )
        RosterApplicationFactory(
            player_data=self.account.player_data,
            character=CharacterSheetFactory(character__db_key="AlreadyIn"),
            status=ApplicationStatus.APPROVED,
        )
        hobb = self.make_player("Hobb", room=self.lantern)
        RosterApplicationFactory(
            player_data=self.account_of(hobb).player_data,
            character=CharacterSheetFactory(character__db_key="NotYours"),
            status=ApplicationStatus.PENDING,
        )
        told = self.typed("roster status")
        self.assertIn("Your pending roster applications:", told)
        self.assertIn("Hopeful", told)
        self.assertIn("Pending Review", told)
        self.assertNotIn("AlreadyIn", told)
        self.assertNotIn("NotYours", told)
        self.assertIn("roster status", self.typed("roster browse"))


class FundingAProject(JourneyCase):
    """Ysmay reads a project, funds it with coin, tells how she helped, and launches a campaign."""

    def setUp(self) -> None:
        super().setUp()
        from world.currency.services import get_or_create_purse
        from world.projects.constants import (
            CompletionMode,
            ContributionKind,
            ProjectKind,
            ProjectStatus,
        )
        from world.projects.factories import ProjectFactory
        from world.projects.services import add_contribution
        from world.societies.constants import RenownMagnitude
        from world.societies.models import PropagandaCampaignTier

        self.lantern = self.make_room("The Lantern")
        self.ysmay = self.make_player("Ysmay", room=self.lantern)
        self.purse = get_or_create_purse(self.ysmay.sheet_data)
        self.purse.balance = 500
        self.purse.save(update_fields=["balance"])
        self.project = ProjectFactory(
            kind=ProjectKind.TEST_KIND,
            completion_mode=CompletionMode.SINGLE_THRESHOLD,
            status=ProjectStatus.ACTIVE,
            threshold_target=5,
            current_progress=0,
            description="Build the bridge",
        )
        self.add_contribution = add_contribution
        self.money = ContributionKind.MONEY
        self.tier = PropagandaCampaignTier.objects.create(
            name="Street Criers",
            threshold_coppers=1_000,
            magnitude=RenownMagnitude.MODERATE,
            display_order=0,
            is_active=True,
        )

    def test_a_project_is_read_funded_and_told_of(self) -> None:
        told = self.telnet(self.ysmay, f"+project {self.project.pk}")
        self.assertIn("Build the bridge", told)
        self.assertIn("Progress: 0/5", told)
        self.assertIn("Remaining to fund: 5g", told)

        told = self.telnet(self.ysmay, f"project/donate {self.project.pk}=200")
        self.assertIn(f"to project #{self.project.pk}. Progress: 2/5.", told)
        self.purse.refresh_from_db()
        self.assertEqual(self.purse.balance, 300)
        self.assertIn(
            "insufficient",
            self.telnet(self.ysmay, f"project/donate {self.project.pk}=1000").lower(),
        )

        self.assertIn(
            "Your contribution's story is recorded.",
            self.telnet(self.ysmay, f"project/story {self.project.pk}=I hauled timber all day"),
        )
        self.assertIn(
            "No 'Dig' method for this project.",
            self.telnet(self.ysmay, f"project/check {self.project.pk}=Dig"),
        )

        for line, reply in (
            ("project/donate 99999=5", "'99999' not found."),
            (
                f"project/donate {self.project.pk}=abc",
                "'amount' must be a whole number of 1 or more.",
            ),
            ("project", "project <project>"),
        ):
            self.assertIn(reply, self.telnet(self.ysmay, line), line)

    def test_a_campaign_is_launched_at_a_listed_scale(self) -> None:
        told = self.telnet(self.ysmay, "project/launch")
        self.assertIn("Street Criers - 10g", told)
        self.assertIn(
            "'Grand' not found.", self.telnet(self.ysmay, "project/launch Grand=Hear Ysmay")
        )
        told = self.telnet(self.ysmay, "project/launch Street Criers=Hear Ysmay")
        self.assertIn("Campaign 'Hear Ysmay' launched (project #", told)
