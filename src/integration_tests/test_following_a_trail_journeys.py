"""Journeys for how a character comes by a clue and what the clue then gives (#5697, group D).

A clue is found four ways: a search of the room, walking into a room that gives it up, picking
up or being handed an item that carries it, and a research project that finishes the trail. The
expected results come from the docstrings of ``world.clues.services`` and
``world.clues.research``: an AUTOMATIC clue teaches its target the moment it is found, a
RESEARCH clue is only a lead; a clue already held is not granted again; a precondition that
does not hold and a placement that is switched off give nothing; a failed investigation grants
nothing, and a finished one pays every distinct contributor.

One situation serves every test (docs/testing/README.md, "One scenario, many variations"): the
Street, and the Study north of it. Ysmay and Hobb stand in the Street.
"""

from __future__ import annotations

from typing import Any

from django.test import override_settings
from django.utils import timezone
from evennia.utils import create as evennia_create
from evennia.utils.idmapper.models import flush_cache

from evennia_extensions.factories import ObjectDBFactory, RoomProfileFactory
from integration_tests.harness import JourneyCase
from world.action_points.models import ActionPointPool
from world.areas.constants import AreaLevel
from world.areas.factories import AreaFactory
from world.captivity.constants import CaptivityStatus
from world.captivity.services import capture_character, resolve_captivity
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.factories import CheckTypeFactory
from world.checks.test_helpers import force_every_check_outcome
from world.clues.constants import ClueResolution, ClueTargetKind
from world.clues.factories import (
    CharacterClueFactory,
    ClueFactory,
    ClueTriggerFactory,
    ItemClueTriggerFactory,
    RoomClueFactory,
)
from world.clues.models import CharacterClue, Clue, RoomClue
from world.clues.research import resolve_research, start_research_project
from world.clues.services import create_accusation_counter_clue, plant_rescue_clue
from world.codex.constants import CodexKnowledgeStatus
from world.codex.factories import CodexEntryFactory
from world.codex.models import CharacterCodexKnowledge
from world.items.factories import ItemInstanceFactory, ItemTemplateFactory
from world.justice.models import AccusationNullification
from world.missions.constants import MissionStatus
from world.missions.factories import MissionNodeFactory, MissionTemplateFactory
from world.missions.models import MissionInstance
from world.missions.services.run import staff_assign_mission
from world.projects.constants import ProjectKind, ProjectStatus
from world.projects.models import ContributionMethod, Project
from world.projects.services import register_kind_handler, scan_active_projects
from world.room_features.factories import RoomFeatureInstanceFactory
from world.room_features.seeds import ensure_lab_kind
from world.roster.factories import RosterEntryFactory
from world.scenes.factories import PersonaFactory
from world.scenes.persona_display import resolve_display_for_viewer
from world.secrets.constants import SecretProvenance
from world.secrets.factories import SecretFactory
from world.secrets.models import SecretKnowledge
from world.seeds.investigation_checks import seed_investigation_check_content
from world.traits.factories import CheckOutcomeFactory, ensure_level_ladder

#: An "any of nothing" rule: no character meets it.
NOBODY = {"op": "OR", "of": []}
NOTHING_FOUND = "You search but turn up nothing."


def mission_template(name: str):
    """A mission with the entry node a grant needs."""
    template = MissionTemplateFactory(name=name)
    MissionNodeFactory(template=template, key="entry", is_entry=True)
    return template


@override_settings(SEED_SAMPLE_CONTENT=True)  # the Search check is sample content
class TrailCase(JourneyCase):
    """The Street and the Study north of it, with Ysmay and Hobb in the Street."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        ensure_level_ladder()
        seed_investigation_check_content()
        street = cls.make_room("The Street")
        study = cls.make_room("The Study")
        evennia_create.create_object(
            "typeclasses.exits.Exit", key="north", location=street, destination=study
        )
        evennia_create.create_object(
            "typeclasses.exits.Exit", key="south", location=study, destination=street
        )
        cls.street_pk = street.pk
        cls.study_profile_pk = RoomProfileFactory(objectdb=study).pk
        cls.people = {name: cls.make_player(name, room=street).pk for name in ("Ysmay", "Hobb")}
        for name in cls.people:
            pool = ActionPointPool.get_or_create_for_character(cls.person(name))
            pool.current = 200
            pool.save()
        cls.found_pk = CheckOutcomeFactory(name="<found>", success_level=1).pk
        cls.missed_pk = CheckOutcomeFactory(name="<missed>", success_level=-1).pk
        flush_cache()

    # -- accessors ----------------------------------------------------------------

    @classmethod
    def person(cls, name: str) -> Any:
        from evennia.objects.models import ObjectDB

        return ObjectDB.objects.get(pk=cls.people[name])

    @property
    def ysmay(self) -> Any:
        return self.person("Ysmay")

    @property
    def hobb(self) -> Any:
        return self.person("Hobb")

    @property
    def study(self) -> Any:
        from evennia_extensions.models import RoomProfile

        return RoomProfile.objects.get(pk=self.study_profile_pk)

    def roll(self, pk: int) -> Any:
        from world.traits.models import CheckOutcome

        return force_every_check_outcome(CheckOutcome.objects.get(pk=pk))

    # -- steps ----------------------------------------------------------------------

    def type(self, character: Any, line: str) -> str:
        """Type ``line`` and let the work a commit releases run, as it does in play."""
        with self.captureOnCommitCallbacks(execute=True):
            return self.telnet(character, line)

    def search_the_study(self) -> str:
        """Ysmay walks north and searches, and makes every roll."""
        self.type(self.ysmay, "north")
        with self.roll(self.found_pk) as self.search_roll:
            return self.type(self.ysmay, "search")

    # -- what they hold ---------------------------------------------------------------

    @staticmethod
    def entry(character: Any) -> Any:
        return character.sheet_data.roster_entry

    def held(self, character: Any) -> list[str]:
        """The names of the clues ``character`` holds."""
        rows = CharacterClue.objects.filter(roster_entry=self.entry(character))
        return sorted(rows.values_list("clue__name", flat=True))

    def knows(self, character: Any, codex_entry: Any) -> bool:
        return CharacterCodexKnowledge.objects.filter(
            roster_entry=self.entry(character),
            entry=codex_entry,
            status=CodexKnowledgeStatus.KNOWN,
        ).exists()

    @staticmethod
    def missions(character: Any, template: Any) -> int:
        """How many active runs of ``template`` ``character`` holds the contract for."""
        return MissionInstance.objects.filter(
            template=template,
            status=MissionStatus.ACTIVE,
            participants__character_id=character.pk,
            participants__is_contract_holder=True,
        ).count()


class SearchingAPlace(TrailCase):
    """What a search of the Study turns up, and what each kind of clue gives."""

    def test_a_search_finds_what_she_may_find_and_nothing_else(self) -> None:
        RoomClueFactory(room_profile=self.study, clue=ClueFactory(name="<a torn page>"))
        RoomClueFactory(
            room_profile=self.study,
            clue=ClueFactory(name="<a mark for others>"),
            eligibility_rule=NOBODY,
        )
        RoomClueFactory(
            room_profile=self.study, clue=ClueFactory(name="<cleared away>"), is_active=False
        )
        old = ClueFactory(name="<found last week>")
        RoomClueFactory(room_profile=self.study, clue=old)
        CharacterClueFactory(roster_entry=self.entry(self.ysmay), clue=old)

        told = self.search_the_study()

        self.assertIn("<a torn page>", told)
        for absent in ("<a mark for others>", "<cleared away>", "<found last week>"):
            self.assertNotIn(absent, told)
        self.assertEqual(self.held(self.ysmay), ["<a torn page>", "<found last week>"])

    def test_an_automatic_clue_teaches_and_a_lead_does_not(self) -> None:
        taught = CodexEntryFactory(learn_threshold=5)
        led_to = CodexEntryFactory(learn_threshold=5)
        RoomClueFactory(
            room_profile=self.study,
            clue=ClueFactory(target_codex_entry=taught, resolution_mode=ClueResolution.AUTOMATIC),
        )
        RoomClueFactory(
            room_profile=self.study,
            clue=ClueFactory(target_codex_entry=led_to, resolution_mode=ClueResolution.RESEARCH),
        )

        self.search_the_study()

        self.assertEqual(len(self.held(self.ysmay)), 2)
        self.assertTrue(self.knows(self.ysmay, taught))
        self.assertFalse(self.knows(self.ysmay, led_to))

    def test_two_clues_to_one_mission_hand_it_over_once(self) -> None:
        template = mission_template("<the drowned bell>")
        for _ in range(2):
            RoomClueFactory(
                room_profile=self.study,
                clue=ClueFactory(
                    target_kind=ClueTargetKind.MISSION,
                    target_codex_entry=None,
                    target_mission=template,
                    resolution_mode=ClueResolution.AUTOMATIC,
                ),
            )

        self.search_the_study()

        self.assertEqual(len(self.held(self.ysmay)), 2)
        self.assertEqual(self.missions(self.ysmay, template), 1)

    def test_a_clue_to_a_mask_shows_the_finder_alone_who_wears_it(self) -> None:
        wearer = RosterEntryFactory().character_sheet
        real = wearer.primary_persona
        mask = PersonaFactory(character_sheet=wearer, is_fake_name=True, name="raven mask")
        for name in ("<a signet ring>", "<a tailor's bill>"):
            RoomClueFactory(
                room_profile=self.study,
                clue=ClueFactory(
                    name=name,
                    target_kind=ClueTargetKind.PERSONA_LINK,
                    target_codex_entry=None,
                    target_persona=mask,
                    target_persona_linked=real,
                    resolution_mode=ClueResolution.AUTOMATIC,
                ),
            )

        self.assertIn("<a signet ring>", self.search_the_study())

        self.assertEqual(self.ysmay.sheet_data.persona_discoveries.count(), 1)
        self.assertEqual(
            resolve_display_for_viewer(mask, viewer_sheet=self.ysmay.sheet_data),
            (f"raven mask ({real.name})", True),
        )
        shown, discovered = resolve_display_for_viewer(mask, viewer_sheet=self.hobb.sheet_data)
        self.assertFalse(discovered)
        self.assertNotIn(real.name, shown)


class FreeingACaptive(TrailCase):
    """Signs of a captive lie in the Study."""

    def setUp(self) -> None:
        super().setUp()
        self.captive = CharacterSheetFactory()
        self.captivity = capture_character(captive=self.captive)

    def plant(self) -> None:
        plant_rescue_clue(
            self.captivity,
            self.study,
            name="<signs of a struggle>",
            description="<a boot>",
            detect_difficulty_level=2,
        )

    def give_it_a_rescue(self) -> Any:
        self.captivity.rescue_template = mission_template("<the rescue>")
        self.captivity.save()
        return self.captivity.rescue_template

    def test_whoever_finds_the_signs_is_handed_the_rescue(self) -> None:
        rescue = self.give_it_a_rescue()
        self.plant()

        self.assertIn("<signs of a struggle>", self.search_the_study())

        self.assertEqual(self.search_roll.target_difficulty, 26)  # level 2's baseline
        self.assertEqual(self.missions(self.ysmay, rescue), 1)
        self.assertEqual(MissionInstance.objects.get(template=rescue).rescue_target, self.captive)

    def test_a_captivity_with_no_rescue_written_hands_over_nothing(self) -> None:
        self.plant()

        self.assertIn("<signs of a struggle>", self.search_the_study())

        self.assertFalse(MissionInstance.objects.exists())

    def test_the_signs_are_gone_once_the_captive_is_free(self) -> None:
        self.give_it_a_rescue()
        self.plant()
        resolve_captivity(self.captivity, status=CaptivityStatus.ESCAPED)

        self.assertIn(NOTHING_FOUND, self.search_the_study())

        self.assertFalse(MissionInstance.objects.exists())
        self.assertFalse(RoomClue.objects.filter(clue__name="<signs of a struggle>").exists())
        self.assertFalse(Clue.objects.filter(name="<signs of a struggle>").exists())


class WalkingIntoIt(TrailCase):
    """A room gives its clue to whoever walks in, if they meet its precondition."""

    def test_walking_in_gives_the_clue_once(self) -> None:
        taught = CodexEntryFactory(learn_threshold=5)
        ClueTriggerFactory(
            room_profile=self.study,
            clue=ClueFactory(
                name="<the smell of pitch>",
                description="<Someone burned papers here.>",
                target_codex_entry=taught,
                resolution_mode=ClueResolution.AUTOMATIC,
            ),
        )
        ClueTriggerFactory(
            room_profile=self.study,
            clue=ClueFactory(name="<for others>", description="<not hers to read>"),
            eligibility_rule=NOBODY,
        )
        ClueTriggerFactory(
            room_profile=self.study,
            clue=ClueFactory(name="<switched off>", description="<long gone>"),
            is_active=False,
        )
        self.connect_telnet(self.ysmay)

        self.type(self.ysmay, "north")

        self.assertEqual(self.held(self.ysmay), ["<the smell of pitch>"])
        self.assertTrue(self.knows(self.ysmay, taught))
        self.assertTold(self.ysmay, "<Someone burned papers here.>")
        self.assertNotTold(self.ysmay, "<not hers to read>")
        self.assertNotTold(self.ysmay, "<long gone>")

        # She holds it now, so a second visit says nothing about it.
        self.type(self.ysmay, "south")
        before = self.said(self.ysmay).count("<Someone burned papers here.>")
        self.type(self.ysmay, "north")
        self.assertEqual(self.said(self.ysmay).count("<Someone burned papers here.>"), before)
        self.assertEqual(self.held(self.ysmay), ["<the smell of pitch>"])


class TakingUpAThing(TrailCase):
    """A kind of item carries a clue for whoever comes to hold one."""

    def lay_down(self, name: str, **trigger: Any) -> Any:
        """One ``name`` lying in the Street, whose kind carries a clue."""
        template = ItemTemplateFactory(name=name)
        thing = ObjectDBFactory(
            db_key=name,
            db_typeclass_path="typeclasses.objects.Object",
            location=self.person("Ysmay").location,
        )
        ItemInstanceFactory(template=template, game_object=thing, holder_character_sheet=None)
        if trigger:
            ItemClueTriggerFactory(item_template=template, **trigger)
        return template

    def test_picking_it_up_gives_the_clue_to_the_one_who_may_have_it(self) -> None:
        taught = CodexEntryFactory(learn_threshold=5)
        locket = self.lay_down(
            "locket",
            clue=ClueFactory(
                name="<a name in the lid>",
                target_codex_entry=taught,
                resolution_mode=ClueResolution.AUTOMATIC,
            ),
        )
        old = ClueFactory(name="<known already>")
        ItemClueTriggerFactory(item_template=locket, clue=old)
        CharacterClueFactory(roster_entry=self.entry(self.ysmay), clue=old)
        self.lay_down("ring", clue=ClueFactory(name="<for others>"), eligibility_rule=NOBODY)
        self.lay_down("brooch", clue=ClueFactory(name="<switched off>"), is_active=False)
        self.lay_down("spoon")

        for name in ("ring", "brooch", "spoon"):
            self.type(self.ysmay, f"get {name}")
            self.assertEqual(self.held(self.ysmay), ["<known already>"], name)
        self.type(self.ysmay, "get locket")

        self.assertEqual(self.held(self.ysmay), ["<a name in the lid>", "<known already>"])
        self.assertTrue(self.knows(self.ysmay, taught))

    def test_being_handed_it_gives_the_clue_to_the_one_who_is_handed_it(self) -> None:
        locket = self.lay_down("locket")
        self.type(self.ysmay, "get locket")
        ItemClueTriggerFactory(item_template=locket, clue=ClueFactory(name="<a name in the lid>"))

        self.type(self.ysmay, "give locket to Hobb")

        self.assertEqual(self.held(self.hobb), ["<a name in the lid>"])
        self.assertEqual(self.held(self.ysmay), [])


class RunningAnInvestigation(TrailCase):
    """Ysmay opens an investigation at a lab, Hobb helps, and the weekly tick settles it."""

    def setUp(self) -> None:
        super().setUp()
        # Another package's tests may clear the shared registry the app fills at startup.
        register_kind_handler(ProjectKind.RESEARCH, resolve_research)
        CheckOutcomeFactory(name="Success", success_level=1)
        CheckOutcomeFactory(name="Failure", success_level=-1)
        ContributionMethod.objects.create(
            kind=ProjectKind.RESEARCH,
            name="Study",
            check_type=CheckTypeFactory(name="<archive work>"),
            ap_cost=1,
            progress_on_success=5,
        )
        RoomFeatureInstanceFactory(room_profile=self.study, feature_kind=ensure_lab_kind())
        self.type(self.ysmay, "north")

    def open_on(self, **clue: Any) -> Project:
        """Ysmay holds a lead and opens the investigation on it."""
        lead = ClueFactory(resolution_mode=ClueResolution.RESEARCH, **clue)
        CharacterClueFactory(roster_entry=self.entry(self.ysmay), clue=lead)
        told = self.type(self.ysmay, f"search start {lead.name}")
        self.assertIn(f"You open an investigation: {lead.name}.", told)
        return Project.objects.get(kind=ProjectKind.RESEARCH, research_details__clue=lead)

    def mission_trail(self, template: Any) -> Project:
        """An investigation of a lead to a mission. ``search start`` lists such a lead and then
        refuses it, so the project is opened by the service ``search start`` calls."""
        lead = ClueFactory(
            target_kind=ClueTargetKind.MISSION,
            target_codex_entry=None,
            target_mission=template,
            resolution_mode=ClueResolution.RESEARCH,
        )
        return start_research_project(lead, self.ysmay.sheet_data.primary_persona)

    def study_it(self, character: Any, project: Project, *, made: bool = True) -> None:
        with self.roll(self.found_pk if made else self.missed_pk):
            self.type(character, f"project/check {project.pk}=Study")

    def settle(self, project: Project) -> str:
        """The tick that finishes a funded project; returns the state it ends in."""
        scan_active_projects()
        project.refresh_from_db()
        return project.status

    def let_it_lapse(self, project: Project) -> str:
        project.time_limit = timezone.now()
        project.save(update_fields=["time_limit"])
        return self.settle(project)

    def test_a_missed_check_takes_nothing_back_and_everyone_who_helped_learns(self) -> None:
        taught = CodexEntryFactory(learn_threshold=5)
        project = self.open_on(target_codex_entry=taught)
        self.assertEqual(project.threshold_target, 10)

        self.study_it(self.ysmay, project)
        self.study_it(self.hobb, project, made=False)
        project.refresh_from_db()
        self.assertEqual(project.current_progress, 5)
        self.assertFalse(self.knows(self.ysmay, taught))

        self.study_it(self.ysmay, project)
        self.assertEqual(self.settle(project), ProjectStatus.COMPLETED)
        self.assertTrue(self.knows(self.ysmay, taught))
        self.assertTrue(self.knows(self.hobb, taught))

    def test_a_trail_to_a_mission_opens_it_once_to_each(self) -> None:
        template = mission_template("<the drowned bell>")
        held = staff_assign_mission(
            template, self.hobb, persona=self.hobb.sheet_data.primary_persona
        )
        project = self.mission_trail(template)
        self.connect_telnet(self.ysmay)
        self.study_it(self.ysmay, project)
        self.study_it(self.hobb, project)

        self.assertEqual(self.settle(project), ProjectStatus.COMPLETED)

        self.assertEqual(self.missions(self.ysmay, template), 1)
        self.assertEqual(self.missions(self.hobb, template), 1)  # the one he held already
        self.assertTrue(MissionInstance.objects.filter(pk=held.pk).exists())
        self.assertTold(
            self.ysmay, "Your research pays off: <the drowned bell> is now open to you."
        )

    def test_a_proven_frame_is_struck_down_and_a_plain_secret_is_only_learned(self) -> None:
        subject = CharacterSheetFactory()
        frame = SecretFactory(subject_sheet=subject, provenance=SecretProvenance.ACCUSATION)
        plain = SecretFactory(subject_sheet=subject)
        for secret in (plain, frame):
            project = self.open_on(
                target_kind=ClueTargetKind.SECRET, target_codex_entry=None, target_secret=secret
            )
            self.study_it(self.ysmay, project)
            self.study_it(self.ysmay, project)
            self.assertEqual(self.settle(project), ProjectStatus.COMPLETED)
            self.assertTrue(
                SecretKnowledge.objects.filter(
                    roster_entry=self.entry(self.ysmay), secret=secret
                ).exists()
            )
        self.assertEqual(
            list(AccusationNullification.objects.values_list("secret_id", flat=True)), [frame.pk]
        )

    def test_a_trail_that_runs_out_of_time_gives_nothing(self) -> None:
        template = mission_template("<the drowned bell>")
        taught = CodexEntryFactory(learn_threshold=5)
        frame = SecretFactory(provenance=SecretProvenance.ACCUSATION)
        for project in (
            self.open_on(target_codex_entry=taught),
            self.open_on(
                target_kind=ClueTargetKind.SECRET, target_codex_entry=None, target_secret=frame
            ),
            self.mission_trail(template),
        ):
            self.study_it(self.ysmay, project)
            self.assertEqual(self.let_it_lapse(project), ProjectStatus.FAILED)

        self.assertFalse(self.knows(self.ysmay, taught))
        self.assertFalse(MissionInstance.objects.filter(template=template).exists())
        self.assertFalse(SecretKnowledge.objects.filter(secret=frame).exists())
        self.assertFalse(AccusationNullification.objects.exists())


class TheTrailAFrameLeaves(TrailCase):
    """A false accusation leaves a trail in the social hubs of the region it reached."""

    def test_the_trail_lies_in_three_hubs_of_the_region_and_keeps_its_difficulty(self) -> None:
        region = AreaFactory(level=AreaLevel.COUNTY)
        hubs = {RoomProfileFactory(area=region, is_social_hub=True).pk for _ in range(2)}
        RoomProfileFactory(area=region, is_social_hub=False)
        RoomProfileFactory(area=AreaFactory(level=AreaLevel.COUNTY), is_social_hub=True)
        secret = SecretFactory(provenance=SecretProvenance.ACCUSATION)

        trail = create_accusation_counter_clue(secret, area=region, level=4)

        self.assertEqual(trail.target_secret, secret)
        self.assertEqual(trail.resolution_mode, ClueResolution.RESEARCH)
        placed = dict(
            RoomClue.objects.filter(clue=trail).values_list(
                "room_profile_id", "detect_difficulty_level"
            )
        )
        self.assertEqual(placed, dict.fromkeys(hubs, 4))

        # Running it again lays nothing new, and the trail keeps the difficulty it was laid at.
        again = create_accusation_counter_clue(secret, area=region, level=30)
        self.assertEqual(again.pk, trail.pk)
        self.assertEqual(
            dict(
                RoomClue.objects.filter(clue=trail).values_list(
                    "room_profile_id", "detect_difficulty_level"
                )
            ),
            dict.fromkeys(hubs, 4),
        )

        for _ in range(5):
            RoomProfileFactory(area=region, is_social_hub=True)
        crowded = create_accusation_counter_clue(SecretFactory(), area=region, level=6)
        self.assertEqual(RoomClue.objects.filter(clue=crowded).count(), 3)
