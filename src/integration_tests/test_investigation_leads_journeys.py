"""Journeys: a lead to a mission, the weekly setback, and an accusation's trail (#5710).

The rules come from ``docs/systems/investigation_and_discovery.md`` (a finished investigation
grants a codex entry, a secret or a mission; "a weekly cron setback is the only negative") and
from ``ACCUSATION_CLUE_HUB_CAP`` ("at most this many hub placements per counter-clue").
"""

from __future__ import annotations

from django.test import override_settings, tag

from evennia_extensions.factories import RoomProfileFactory
from integration_tests.harness import JourneyCase
from world.action_points.models import ActionPointPool
from world.areas.constants import AreaLevel
from world.areas.factories import AreaFactory
from world.checks.factories import CheckTypeFactory
from world.checks.test_helpers import force_every_check_outcome
from world.clues.constants import ClueResolution, ClueTargetKind
from world.clues.factories import CharacterClueFactory, ClueFactory
from world.clues.models import RoomClue
from world.clues.research import resolve_research
from world.game_clock.tasks import weekly_rollover_task
from world.justice.models import AccusationNullification
from world.missions.constants import MissionStatus
from world.missions.factories import MissionNodeFactory, MissionTemplateFactory
from world.missions.models import MissionInstance
from world.projects.constants import ProjectKind, ProjectStatus
from world.projects.models import ContributionMethod, Project
from world.projects.services import register_kind_handler, scan_active_projects
from world.room_features.factories import RoomFeatureInstanceFactory
from world.room_features.seeds import ensure_lab_kind
from world.secrets.constants import SecretProvenance
from world.secrets.factories import SecretFactory
from world.secrets.models import SecretGossip
from world.seeds.investigation_checks import seed_investigation_check_content
from world.traits.factories import CheckOutcomeFactory, ensure_level_ladder


@override_settings(SEED_SAMPLE_CONTENT=True)
class FollowingALead(JourneyCase):
    """Ysmay stands in a study with a lab. One good Study roll adds 5 of the 10 needed."""

    def setUp(self) -> None:
        super().setUp()
        ensure_level_ladder()
        seed_investigation_check_content()
        # Another package's tests may clear the registry the app fills at startup.
        register_kind_handler(ProjectKind.RESEARCH, resolve_research)
        self.made = CheckOutcomeFactory(name="Success", success_level=1)
        study = self.make_room("The Study")
        RoomFeatureInstanceFactory(
            room_profile=RoomProfileFactory(objectdb=study), feature_kind=ensure_lab_kind()
        )
        ContributionMethod.objects.create(
            kind=ProjectKind.RESEARCH,
            name="Study",
            check_type=CheckTypeFactory(name="Archive Work"),
            ap_cost=1,
            progress_on_success=5,
        )
        self.ysmay = self.make_player("Ysmay", room=study)
        pool = ActionPointPool.get_or_create_for_character(self.ysmay)
        pool.current = 200
        pool.save()

    def hold(self, name: str, **clue) -> None:
        lead = ClueFactory(name=name, resolution_mode=ClueResolution.RESEARCH, **clue)
        CharacterClueFactory(roster_entry=self.ysmay.sheet_data.roster_entry, clue=lead)

    def open(self, name: str) -> Project:
        self.assertIn(f"  1. {name}", self.telnet(self.ysmay, "search start"))
        told = self.telnet(self.ysmay, "search start 1")
        self.assertIn(f"You open an investigation: {name}.", told)
        return Project.objects.get(kind=ProjectKind.RESEARCH, research_details__clue__name=name)

    def study(self, project: Project) -> None:
        with force_every_check_outcome(self.made):
            self.telnet(self.ysmay, f"project/check {project.pk}=Study")

    def progress(self, project: Project) -> int:
        return Project.objects.values_list("current_progress", flat=True).get(pk=project.pk)

    @tag("regression")
    def test_a_lead_to_a_mission_is_researched_and_opens_it(self) -> None:
        """Regression for #5710. ``search start`` listed the lead and then refused it."""
        bell = MissionTemplateFactory(name="The Drowned Bell")
        MissionNodeFactory(template=bell, key="entry", is_entry=True)
        self.hold(
            "A bell under the water",
            target_kind=ClueTargetKind.MISSION,
            target_codex_entry=None,
            target_mission=bell,
        )

        project = self.open("A bell under the water")
        self.study(project)
        self.study(project)
        scan_active_projects()

        project.refresh_from_db()
        self.assertEqual(project.status, ProjectStatus.COMPLETED)
        self.assertTrue(
            MissionInstance.objects.filter(
                template=bell, participants__character_id=self.ysmay.pk
            ).exists()
        )

    @tag("regression")
    def test_a_mission_she_has_run_is_not_opened_again(self) -> None:
        """Regression for #5710. A lead whose mission she already has is used up, so research
        pays each mission out once, to her and to whoever helped."""
        bell = MissionTemplateFactory(name="The Drowned Bell")
        MissionNodeFactory(template=bell, key="entry", is_entry=True)
        about_the_bell = {
            "target_kind": ClueTargetKind.MISSION,
            "target_codex_entry": None,
            "target_mission": bell,
        }
        self.hold("A bell under the water", **about_the_bell)
        self.hold("A rope that goes down", **about_the_bell)
        first = self.open("A bell under the water")
        # The second lead is opened while she has yet to earn the mission.
        self.assertIn("You open an investigation", self.telnet(self.ysmay, "search start 2"))
        second = Project.objects.exclude(pk=first.pk).get(kind=ProjectKind.RESEARCH)
        for project in (first, second):
            self.study(project)
        self.study(first)
        scan_active_projects()
        run = MissionInstance.objects.get(template=bell)
        run.status = MissionStatus.COMPLETE
        run.save(update_fields=["status"])

        self.assertIn("You hold no leads", self.telnet(self.ysmay, "search start"))
        told = self.telnet(self.ysmay, "search start A bell under the water")
        self.assertIn("That is not a valid target.", told)

        self.study(second)
        scan_active_projects()
        second.refresh_from_db()
        self.assertEqual(second.status, ProjectStatus.COMPLETED)
        self.assertEqual(MissionInstance.objects.filter(template=bell).count(), 1)

    @tag("regression")
    def test_the_weekly_rollover_sets_an_open_investigation_back(self) -> None:
        """Regression for #5710. No weekly job ran the setback the docs describe."""
        self.hold("A ledger in a false drawer")
        project = self.open("A ledger in a false drawer")
        self.study(project)
        self.assertEqual(self.progress(project), 5)

        weekly_rollover_task()
        self.assertEqual(self.progress(project), 4)

        for _ in range(5):
            weekly_rollover_task()
        self.assertEqual(self.progress(project), 0)

        # Work that has reached its goal is done, and only waits for the job that pays it out.
        self.study(project)
        self.study(project)
        weekly_rollover_task()
        scan_active_projects()
        project.refresh_from_db()
        self.assertEqual(project.status, ProjectStatus.COMPLETED)

    @tag("regression")
    def test_the_trail_to_a_framer_lies_in_three_hubs(self) -> None:
        """Regression for #5710. A rumor heard in two towns left a trail in six hubs."""
        framer = self.make_player("Marrow", room=self.make_room("The Alley"))
        frame = SecretFactory(
            provenance=SecretProvenance.ACCUSATION,
            author_persona=framer.sheet_data.primary_persona,
        )
        quiet, loud = (AreaFactory(level=AreaLevel.COUNTY) for _ in range(2))
        for town, heat in ((quiet, 3), (loud, 7)):
            for _ in range(3):
                RoomProfileFactory(area=town, is_social_hub=True)
            SecretGossip.objects.create(secret=frame, area=town, heat=heat)
        self.hold(
            "Whispers",
            target_kind=ClueTargetKind.SECRET,
            target_codex_entry=None,
            target_secret=frame,
        )

        project = self.open("Whispers")
        self.study(project)
        self.study(project)
        scan_active_projects()

        trail = AccusationNullification.objects.get(secret=frame).authorship_secret
        hubs = RoomClue.objects.filter(clue__target_secret=trail)
        self.assertEqual(hubs.count(), 3)
        # They are the three hubs of the town where the rumor was loudest.
        self.assertEqual(set(hubs.values_list("room_profile__area_id", flat=True)), {loud.pk})
