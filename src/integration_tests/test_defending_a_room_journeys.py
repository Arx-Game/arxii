"""Journeys for the commands that watch over a room (#5350): ``defense``, ``doorman``, and the
``consider`` threat readout. Each types what the person types through the real command handler
and asserts what they were told and what the rows now hold.

Ysmay is the tenant of the Watchhouse; Hobb is a guest in it. The Watchhouse has a gate on
the Yard."""

from __future__ import annotations

from evennia_extensions.factories import ObjectDBFactory, RoomProfileFactory
from integration_tests.harness import JourneyCase
from world.combat.factories import CombatEncounterFactory, CombatOpponentFactory
from world.combat.models import CombatParticipant
from world.conditions.factories import ConditionCategoryFactory, ConditionTemplateFactory
from world.currency.services import get_or_create_purse
from world.locations.constants import LocationRole
from world.locations.factories import LocationTenancyFactory
from world.locations.services import transfer_ownership
from world.magic.factories import ResonanceFactory
from world.magic.models.aura import CharacterResonance
from world.npc_services.factories import FunctionaryFactory
from world.npc_services.models import AssignmentRole, NPCAssignment
from world.projects.constants import ProjectKind, ProjectStatus
from world.projects.models import Project
from world.projects.services import scan_active_projects
from world.room_features.constants import DefenseKind
from world.room_features.models import DefenseProgressionDetails, RoomAlarmDetails, RoomWardDetails
from world.traits.services import ensure_canonical_check_outcome


def exit_between(name: str, room, destination):
    """An exit of the game's own typeclass from ``room`` to ``destination``."""
    exit_obj = ObjectDBFactory(db_key=name, db_typeclass_path="typeclasses.exits.Exit")
    exit_obj.location = room
    exit_obj.destination = destination
    exit_obj.save()
    return exit_obj


class WatchhouseCase(JourneyCase):
    """The Watchhouse and the two people in it."""

    def setUp(self) -> None:
        super().setUp()
        self.watchhouse = self.make_room("The Watchhouse")
        self.yard = self.make_room("The Yard")
        self.profile = RoomProfileFactory(objectdb=self.watchhouse)
        self.gate = exit_between("gate", self.watchhouse, self.yard)
        self.ysmay = self.make_player("Ysmay", room=self.watchhouse)
        self.hobb = self.make_player("Hobb", room=self.watchhouse)
        LocationTenancyFactory(
            room_profile=self.profile,
            tenant_persona=self.ysmay.sheet_data.primary_persona,
            kind=LocationRole.TENANT,
        )


class DefendingARoom(WatchhouseCase):
    """``defense``: bars on an exit, a ward and an alarm on the room."""

    def test_the_hub_names_the_actions_and_what_stands_here(self) -> None:
        hub = self.telnet(self.ysmay, "defense")
        self.assertIn("Defense actions", hub)
        self.assertNotIn("stands here", hub)
        RoomWardDetails.objects.create(
            room_profile=self.profile, resonance=ResonanceFactory(), level=2
        )
        self.assertIn("A ward stands here: L2, reserve 0", self.telnet(self.ysmay, "defense"))

    def test_an_alarm_is_raised_at_level_one_and_upgraded_to_a_named_level(self) -> None:
        told = self.telnet(self.ysmay, "defense install alarm")
        self.assertIn("A project to raise this defense to level 1 begins.", told)
        details = DefenseProgressionDetails.objects.get()
        self.assertEqual((details.defense_kind, details.target_level), (DefenseKind.ROOM_ALARM, 1))
        self.assertEqual(details.target_room_profile_id, self.profile.pk)
        self.assertEqual(details.project.kind, ProjectKind.ROOM_DEFENSE_INSTALLATION)
        # An upgrade names its level.
        self.assertIn(
            "'level' must be a whole number of 1 or more.",
            self.telnet(self.ysmay, "defense upgrade alarm"),
        )
        self.assertIn(
            "A project to raise this defense to level 2 begins.",
            self.telnet(self.ysmay, "defense upgrade alarm level=2"),
        )
        self.assertEqual(DefenseProgressionDetails.objects.filter(target_level=2).count(), 1)
        self.assertIn(
            "Level 99 exceeds the maximum of",
            self.telnet(self.ysmay, "defense install alarm level=99"),
        )

    def test_a_defense_project_opens_active_so_donations_fund_it_and_the_alarm_stands(self) -> None:
        self.telnet(self.ysmay, "defense install alarm")
        project = Project.objects.get(kind=ProjectKind.ROOM_DEFENSE_INSTALLATION)
        self.assertEqual(project.status, ProjectStatus.ACTIVE)
        purse = get_or_create_purse(self.ysmay.sheet_data)
        purse.balance = project.threshold_target * 100
        purse.save(update_fields=["balance"])

        told = self.telnet(
            self.ysmay, f"project/donate {project.pk}={project.threshold_target * 100}"
        )
        self.assertIn(f"Progress: {project.threshold_target}/{project.threshold_target}.", told)
        ensure_canonical_check_outcome("Success")
        ensure_canonical_check_outcome("Failure")
        scan_active_projects()

        self.assertTrue(RoomAlarmDetails.objects.filter(room_profile=self.profile).exists())

    def test_a_guest_holds_no_standing_and_a_stray_word_reads_the_usage(self) -> None:
        self.assertIn(
            "You don't have standing to build here.",
            self.telnet(self.hobb, "defense install alarm"),
        )
        self.assertFalse(Project.objects.exists())
        usage = self.telnet(self.ysmay, "defense frobnicate")
        # On the wire each bar is doubled, so Evennia prints it as one (``on_screen``).
        self.assertIn("defense install <bars||ward||alarm>", usage)
        self.assertIn("defense fund amount=<number>", usage)
        self.assertIn(
            "'level' must be a whole number of 1 or more.",
            self.telnet(self.ysmay, "defense install alarm level=two"),
        )

    def test_bars_are_set_on_an_exit_found_in_the_room(self) -> None:
        self.assertIn("Choose a target first.", self.telnet(self.ysmay, "defense install bars"))
        self.assertIn(
            "'nowhere' not found.", self.telnet(self.ysmay, "defense install bars exit=nowhere")
        )
        self.assertFalse(Project.objects.exists())
        self.assertIn(
            "A project to raise this defense to level 1 begins.",
            self.telnet(self.ysmay, "defense install bars exit=gate"),
        )
        details = DefenseProgressionDetails.objects.get()
        self.assertEqual(details.defense_kind, DefenseKind.EXIT_BARS)
        self.assertEqual(details.target_exit_profile.objectdb_id, self.gate.pk)

    def test_a_ward_names_a_resonance_and_may_react_with_a_harmful_condition(self) -> None:
        resonance = ResonanceFactory(name="Wrath")
        burning = ConditionTemplateFactory(
            name="Burning", category=ConditionCategoryFactory(is_negative=True)
        )
        ConditionTemplateFactory(
            name="Empowered", category=ConditionCategoryFactory(is_negative=False)
        )
        self.assertIn("Choose a target first.", self.telnet(self.ysmay, "defense install ward"))
        self.assertIn(
            "'Nonexistent' not found.",
            self.telnet(self.ysmay, "defense install ward resonance=Nonexistent"),
        )
        self.assertIn(
            "'Phantom' not found.",
            self.telnet(self.ysmay, "defense install ward resonance=Wrath condition=Phantom"),
        )
        self.assertIn(
            "That is not a valid target.",
            self.telnet(self.ysmay, "defense install ward resonance=Wrath condition=Empowered"),
        )
        self.assertFalse(Project.objects.exists())
        self.assertIn(
            "A project to raise this defense to level 1 begins.",
            self.telnet(
                self.ysmay,
                "defense install ward resonance=Wrath condition=Burning damage=5",
            ),
        )
        details = DefenseProgressionDetails.objects.get()
        self.assertEqual(
            (details.resonance, details.reaction_condition, details.reaction_damage_amount),
            (resonance, burning, 5),
        )
        self.assertIn(
            "'damage' must be a whole number of 1 or more.",
            self.telnet(self.ysmay, "defense install ward resonance=Wrath damage=abc"),
        )

    def test_a_ward_may_hold_a_damage_amount_with_no_condition(self) -> None:
        resonance = ResonanceFactory(name="Wrath")
        self.assertIn(
            "A project to raise this defense to level 1 begins.",
            self.telnet(self.ysmay, "defense install ward resonance=Wrath damage=10"),
        )
        details = DefenseProgressionDetails.objects.get()
        self.assertEqual(
            (details.resonance, details.reaction_condition, details.reaction_damage_amount),
            (resonance, None, 10),
        )

    def test_funding_a_ward_spends_resonance_into_its_reserve(self) -> None:
        self.assertIn(
            "'amount' must be a whole number of 1 or more.",
            self.telnet(self.ysmay, "defense fund amount=0"),
        )
        self.assertIn(
            "There is no ward here to fund.", self.telnet(self.ysmay, "defense fund amount=5")
        )
        resonance = ResonanceFactory()
        ward = RoomWardDetails.objects.create(room_profile=self.profile, resonance=resonance)
        sheet = self.ysmay.sheet_data
        CharacterResonance.objects.create(character_sheet=sheet, resonance=resonance, balance=30)
        self.assertIn(
            "You channel 20 resonance into the ward.",
            self.telnet(self.ysmay, "defense fund amount=20"),
        )
        ward.refresh_from_db()
        self.assertEqual(ward.resonance_reserve, 20)
        self.assertIn(
            "You don't have enough resonance.", self.telnet(self.ysmay, "defense fund amount=20")
        )
        self.assertIn(
            "You don't have standing to build here.",
            self.telnet(self.hobb, "defense fund amount=1"),
        )


class PostingADoorman(WatchhouseCase):
    """``doorman``: the owner posts a functionary placed here, and takes the post away."""

    def setUp(self) -> None:
        super().setUp()
        transfer_ownership(
            room_profile=self.profile, to_persona=self.ysmay.sheet_data.primary_persona
        )
        self.functionary = FunctionaryFactory(room=self.profile, name_override="Brannoc")

    def test_the_owner_posts_lists_and_retires_a_doorman(self) -> None:
        self.assertIn("No doorman assignments.", self.telnet(self.ysmay, "doorman"))
        self.assertIn("'Ghost' not found.", self.telnet(self.ysmay, "doorman assign Ghost"))
        self.assertIn(
            "Brannoc is now posted at the door.", self.telnet(self.ysmay, "doorman assign Brannoc")
        )
        assignment = NPCAssignment.objects.get(assignment_role=AssignmentRole.DOORMAN)
        self.assertEqual(
            (assignment.functionary_id, assignment.is_active), (self.functionary.pk, True)
        )
        self.assertIn("1 doorman(s) assigned.", self.telnet(self.ysmay, "doorman"))
        self.assertIn("1 doorman(s) assigned.", self.telnet(self.ysmay, "doorman/list"))
        self.assertIn("Doorman unassigned.", self.telnet(self.ysmay, "doorman unassign"))
        self.assertFalse(
            NPCAssignment.objects.filter(
                assignment_role=AssignmentRole.DOORMAN, is_active=True
            ).exists()
        )
        self.assertIn(
            "There is no doorman assigned here.", self.telnet(self.ysmay, "doorman unassign")
        )

    def test_a_guest_may_not_post_one_and_a_bare_assign_reads_the_usage(self) -> None:
        self.assertNotIn("posted at the door", self.telnet(self.hobb, "doorman assign Brannoc"))
        self.assertFalse(NPCAssignment.objects.exists())
        self.assertIn("doorman assign <npc>", self.telnet(self.ysmay, "doorman assign"))


class ConsideringAFoe(WatchhouseCase):
    """``consider``: how dangerous an opponent of your fight looks next to you."""

    def test_a_foe_of_the_fight_is_read_and_a_stranger_is_not_found(self) -> None:
        self.assertIn("'Gutterhound' not found.", self.telnet(self.ysmay, "consider Gutterhound"))
        encounter = CombatEncounterFactory(room=self.watchhouse)
        CombatParticipant.objects.create(encounter=encounter, character_sheet=self.ysmay.sheet_data)
        CombatOpponentFactory(encounter=encounter, name="Gutterhound")
        told = self.telnet(self.ysmay, "consider Gutterhound")
        self.assertNotIn("not found", told)
        self.assertTrue(told.strip())
        self.assertIn("consider <opponent>", self.telnet(self.ysmay, "consider"))
