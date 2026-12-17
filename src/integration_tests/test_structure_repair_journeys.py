"""Journeys through repairing what was struck (#5350): ``repair``.

Hobb is a tenant of the Lantern, whose oak gate has taken damage; Ysmay is a guest. Repair is a
project: it is opened with ``repair <thing>``, funded like any project with ``project/donate``,
and the project tick empties the gate's damage when it is funded. What it costs and how long it
has are the gate's durability row's own columns, which this test authors.
"""

from __future__ import annotations

from datetime import timedelta

from django.test import tag
from django.utils import timezone

from evennia_extensions.factories import RoomProfileFactory
from integration_tests.harness import JourneyCase
from integration_tests.test_keeping_a_house_journeys import exit_between
from world.currency.services import get_or_create_purse
from world.locations.constants import LocationRole
from world.locations.factories import LocationTenancyFactory
from world.mechanics.factories import ObjectPropertyFactory, PropertyFactory
from world.mechanics.models import ObjectDamage, PropertyDurability
from world.projects.constants import ProjectKind, ProjectStatus
from world.projects.models import Project
from world.projects.services import scan_active_projects
from world.room_features.models import StructureRepairDetails
from world.traits.services import ensure_canonical_check_outcome

#: What a repair of the oak gate is funded to, and the days it has: the row's own values.
THRESHOLD = 5
DAYS = 3
#: Coppers donated for one point of progress (``add_contribution``: a hundred coppers a point).
COPPERS_A_POINT = 100


class RepairingADoor(JourneyCase):
    """A tenant opens a repair of the damaged gate, funds it, and the tick makes it whole."""

    def setUp(self) -> None:
        super().setUp()
        self.lantern = self.make_room("The Lantern")
        self.yard = self.make_room("The Yard")
        self.profile = RoomProfileFactory(objectdb=self.lantern)
        self.gate = exit_between("gate", self.lantern, self.yard)
        self.hobb = self.make_player("Hobb", room=self.lantern)
        self.ysmay = self.make_player("Ysmay", room=self.lantern)
        LocationTenancyFactory(
            room_profile=self.profile,
            tenant_persona=self.hobb.sheet_data.primary_persona,
            kind=LocationRole.TENANT,
        )
        durable = PropertyFactory(name="Oak")
        PropertyDurability.objects.create(
            property=durable, repair_threshold=THRESHOLD, repair_days=DAYS
        )
        ObjectPropertyFactory(object=self.gate, property=durable, value=1)
        ObjectDamage.objects.create(objectdb=self.gate, damage_taken=30)
        purse = get_or_create_purse(self.hobb.sheet_data)
        purse.balance = THRESHOLD * COPPERS_A_POINT * 4
        purse.save(update_fields=["balance"])
        self.watch(self.hobb)

    def set_damage(self, taken: int, *, broken: bool = False) -> None:
        """What the gate has taken, as a blow would have left it."""
        row = ObjectDamage.objects.get(objectdb=self.gate)
        row.damage_taken = taken
        row.broken_at = timezone.now() if broken else None
        row.save(update_fields=["damage_taken", "broken_at"])

    def damage_taken(self) -> int:
        return ObjectDamage.objects.get(objectdb=self.gate).damage_taken

    def tick(self) -> None:
        """The project tick runs with the canonical outcomes its verdict is read from."""
        ensure_canonical_check_outcome("Success")
        ensure_canonical_check_outcome("Failure")
        scan_active_projects()

    def project(self) -> Project:
        return Project.objects.get(kind=ProjectKind.STRUCTURE_REPAIR)

    def start_and_fund(self) -> Project:
        self.assertIn("A project to repair gate begins.", self.telnet(self.hobb, "repair gate"))
        project = self.project()
        told = self.telnet(self.hobb, f"project/donate {project.pk}={THRESHOLD * COPPERS_A_POINT}")
        self.assertIn(f"Progress: {THRESHOLD}/{THRESHOLD}.", told)
        return project

    def test_a_tenant_opens_a_repair_and_funding_it_makes_the_gate_whole(self) -> None:
        told = self.telnet(self.hobb, "repair gate")

        self.assertIn("A project to repair gate begins.", told)
        project = self.project()
        self.assertEqual(project.status, ProjectStatus.ACTIVE)
        self.assertEqual(project.threshold_target, THRESHOLD)
        self.assertEqual(
            StructureRepairDetails.objects.get(project=project).damage.pk, self.gate.pk
        )
        # Opening it repairs nothing: the damage stays until it is funded.
        self.assertEqual(self.damage_taken(), 30)
        # The days it has are the row's.
        lapses_in = project.time_limit - project.started_at
        self.assertEqual(lapses_in, timedelta(days=DAYS))

        told = self.telnet(self.hobb, f"project/donate {project.pk}={THRESHOLD * COPPERS_A_POINT}")
        self.assertIn(f"Progress: {THRESHOLD}/{THRESHOLD}.", told)
        self.assertEqual(self.damage_taken(), 30)
        self.tick()

        self.assertEqual(self.damage_taken(), 0)
        self.assertIsNone(ObjectDamage.objects.get(objectdb=self.gate).broken_at)
        project.refresh_from_db()
        self.assertEqual(project.status, ProjectStatus.COMPLETED)

    def test_running_the_handler_again_changes_nothing(self) -> None:
        from world.room_features.services import complete_structure_repair

        project = self.start_and_fund()
        self.tick()
        self.assertEqual(self.damage_taken(), 0)
        # Struck again after the repair: a second run of the handler must not undo that.
        self.set_damage(7)
        complete_structure_repair(project)

        self.assertEqual(self.damage_taken(), 7)

    def test_a_repair_that_lapses_unfunded_leaves_the_damage(self) -> None:
        self.telnet(self.hobb, "repair gate")
        project = self.project()
        project.time_limit = timezone.now() - timedelta(minutes=1)
        project.save(update_fields=["time_limit"])
        self.tick()

        self.assertEqual(self.damage_taken(), 30)
        project.refresh_from_db()
        self.assertEqual(project.status, ProjectStatus.FAILED)

    def test_a_broken_gate_is_repaired_and_stands_again(self) -> None:
        self.set_damage(500, broken=True)
        self.start_and_fund()
        self.tick()

        row = ObjectDamage.objects.get(objectdb=self.gate)
        self.assertEqual((row.damage_taken, row.broken_at), (0, None))

    def test_the_refusals_are_the_shared_lines(self) -> None:
        # Not her house: the shared line for a lack of permission.
        self.assertIn("You are not able to do that.", self.telnet(self.ysmay, "repair gate"))
        self.assertFalse(Project.objects.filter(kind=ProjectKind.STRUCTURE_REPAIR).exists())
        # A repair already open for it.
        self.telnet(self.hobb, "repair gate")
        self.assertIn(
            "That cannot be done now. The gate is already being repaired.",
            self.telnet(self.hobb, "repair gate"),
        )
        self.assertEqual(Project.objects.filter(kind=ProjectKind.STRUCTURE_REPAIR).count(), 1)
        # Nothing of that name here, and the usage.
        self.assertIn("'tower' not found.", self.telnet(self.hobb, "repair tower"))
        self.assertIn("repair <thing>", self.telnet(self.hobb, "repair"))

    def test_a_thing_that_has_taken_no_damage_is_not_a_valid_target(self) -> None:
        self.set_damage(0)

        self.assertIn(
            "That is not a valid target. The gate is not damaged.",
            self.telnet(self.hobb, "repair gate"),
        )
        self.assertFalse(Project.objects.filter(kind=ProjectKind.STRUCTURE_REPAIR).exists())

    @tag("regression")
    def test_a_door_that_was_never_struck_is_found_and_refused_as_not_damaged(self) -> None:
        """Regression for #5350. ``repair wicket`` read ``'wicket' not found.`` for a visible
        door with no damage row: the shape offered only damaged things, so the refusal named
        no reason. A person is no thing: a character is not found by her name."""
        exit_between("wicket", self.lantern, self.yard)

        self.assertIn(
            "That is not a valid target. The wicket is not damaged.",
            self.telnet(self.hobb, "repair wicket"),
        )
        self.assertIn("'Ysmay' not found.", self.telnet(self.hobb, "repair Ysmay"))
        self.assertFalse(Project.objects.filter(kind=ProjectKind.STRUCTURE_REPAIR).exists())

    def test_the_web_opens_the_same_project(self) -> None:
        result = self.web(self.hobb, "start_structure_repair", thing_id=self.gate.pk)

        self.assertTrue(result.detail.success, result.detail.message)
        self.assertEqual(Project.objects.filter(kind=ProjectKind.STRUCTURE_REPAIR).count(), 1)
        refused = self.web(self.ysmay, "start_structure_repair", thing_id=self.gate.pk)
        self.assertEqual(refused.detail.message, "You are not able to do that.")
