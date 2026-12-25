"""Journeys through a lock's level (#5350): ``lock``, ``unlock`` and ``door pick``.

A lock is two columns on the exit's profile, ``is_locked`` and ``lock_level``. Hobb is a tenant
of the Yard, behind the Lantern's gate, and locks it; Ysmay is a guest who tries to pick it.
Picking rolls against the difficulty of the lock's level, read from the CHECK lane's rows, which
these journeys author with the doubling ladder (level 1 is 10 points, level 3 is 70).
"""

from __future__ import annotations

from django.urls import reverse

from evennia_extensions.factories import RoomProfileFactory
from evennia_extensions.models import ExitProfile
from evennia_extensions.services.exits import is_locked
from integration_tests.harness import AdminJourneyCase, JourneyCase
from integration_tests.test_keeping_a_house_journeys import exit_between
from world.checks.factories import CheckTypeFactory
from world.checks.test_helpers import force_check_outcome, seed_doubling_ladder
from world.locations.constants import LocationRole
from world.locations.factories import LocationTenancyFactory
from world.traits.factories import CheckOutcomeFactory


class ALockHasALevel(JourneyCase):
    """The gate's lock is a row on its profile, and the roll to pick it follows its level."""

    def setUp(self) -> None:
        super().setUp()
        seed_doubling_ladder()
        self.lantern = self.make_room("The Lantern")
        self.yard = self.make_room("The Yard")
        self.profile = RoomProfileFactory(objectdb=self.yard)
        self.gate = exit_between("gate", self.lantern, self.yard)
        exit_between("back", self.yard, self.lantern)
        self.hobb = self.make_player("Hobb", room=self.lantern)
        self.ysmay = self.make_player("Ysmay", room=self.lantern)
        LocationTenancyFactory(
            room_profile=self.profile,
            tenant_persona=self.hobb.sheet_data.primary_persona,
            kind=LocationRole.TENANT,
        )
        CheckTypeFactory(name="Lockpicking")
        self.fumble = CheckOutcomeFactory(name="Fumbled", success_level=-1)

    def set_level(self, level: int) -> None:
        profile = ExitProfile.get_or_create_for_exit(self.gate)
        profile.lock_level = level
        profile.save(update_fields=["lock_level"])

    def level(self) -> int:
        return ExitProfile.objects.get(objectdb=self.gate).lock_level

    def points_rolled_to_pick(self) -> int | None:
        with force_check_outcome(self.fumble) as roll:
            self.telnet(self.ysmay, "door pick gate")
        return roll.target_difficulty

    def test_a_locked_gate_keeps_a_stranger_out_and_holds_no_attribute(self) -> None:
        self.assertIn("You lock gate.", self.telnet(self.hobb, "lock gate"))

        self.assertIn("You cannot go that way.", self.telnet(self.ysmay, "gate"))
        self.assertEqual(self.ysmay.location, self.lantern)
        self.telnet(self.hobb, "gate")
        self.assertEqual(self.hobb.location, self.yard)
        self.telnet(self.hobb, "back")
        # The lock is a column; the exit holds no Evennia Attribute named "locked".
        self.assertTrue(ExitProfile.objects.get(objectdb=self.gate).is_locked)
        self.assertFalse(self.gate.attributes.has("locked"))

        self.assertIn("You unlock gate.", self.telnet(self.hobb, "unlock gate"))
        self.assertFalse(is_locked(self.gate))
        self.assertFalse(self.gate.attributes.has("locked"))

    def test_a_stale_locked_attribute_is_ignored(self) -> None:
        """The old release's Attribute is still on an exit until a later migration deletes it;
        nothing reads it, so it neither keeps a stranger out nor counts as a lock to pick."""
        self.gate.db.locked = True

        self.telnet(self.ysmay, "gate")
        self.assertEqual(self.ysmay.location, self.yard)
        self.assertIn(
            "That is not a valid target. The gate is not locked.",
            self.telnet(self.hobb, "door pick gate"),
        )

    def test_locking_and_unlocking_delete_the_old_release_attribute(self) -> None:
        """The held cleanup migration re-copies any true ``locked`` Attribute onto the column, so
        a door unlocked after this release must not keep one, or the cleanup locks it again."""
        self.gate.db.locked = True

        self.telnet(self.hobb, "lock gate")
        self.assertFalse(self.gate.attributes.has("locked"))

        self.gate.db.locked = True  # a stale copy left by the previous release
        self.telnet(self.hobb, "unlock gate")
        self.assertFalse(is_locked(self.gate))
        self.assertFalse(self.gate.attributes.has("locked"))

    def test_picking_rolls_against_the_difficulty_of_the_locks_level(self) -> None:
        self.telnet(self.hobb, "lock gate")

        self.set_level(3)
        self.assertEqual(self.points_rolled_to_pick(), 70)
        self.set_level(1)
        self.assertEqual(self.points_rolled_to_pick(), 10)
        self.assertTrue(is_locked(self.gate))

    def test_unlocking_leaves_the_level_as_it_was(self) -> None:
        self.telnet(self.hobb, "lock gate")
        self.set_level(3)

        self.telnet(self.hobb, "unlock gate")
        self.assertEqual(self.level(), 3)
        self.telnet(self.hobb, "lock gate")
        self.assertEqual(self.level(), 3)
        self.assertEqual(self.points_rolled_to_pick(), 70)

    def test_the_web_locks_and_unlocks_the_same_columns(self) -> None:
        refused = self.web(self.ysmay, "lock_exit", exit_id=self.gate.pk)
        self.assertFalse(refused.detail.success)
        self.assertFalse(is_locked(self.gate))

        self.assertTrue(self.web(self.hobb, "lock_exit", exit_id=self.gate.pk).detail.success)
        self.assertTrue(is_locked(self.gate))
        self.assertFalse(self.gate.attributes.has("locked"))
        self.set_level(3)
        with force_check_outcome(self.fumble) as roll:
            told = self.web(self.ysmay, "pick_lock", exit_id=self.gate.pk).detail.message
        self.assertEqual(roll.target_difficulty, 70)
        self.assertEqual(told, "You fail to pick the lock on gate.")
        self.assertTrue(self.web(self.hobb, "unlock_exit", exit_id=self.gate.pk).detail.success)
        self.assertFalse(is_locked(self.gate))
        self.assertEqual(self.level(), 3)


class StaffSetALocksLevel(AdminJourneyCase):
    """Staff open the exit's profile in the admin and lock the gate at level 4."""

    def test_staff_lock_a_gate_at_a_level_from_its_admin_page(self) -> None:
        lantern = self.make_room("The Lantern")
        yard = self.make_room("The Yard")
        gate = exit_between("gate", lantern, yard)
        ExitProfile.get_or_create_for_exit(gate)
        url = reverse("admin:arxii_exitprofile_change", args=[gate.pk])

        posted = self.change_post(url)
        self.assertIn("lock_level", posted)
        posted.update({"is_locked": "on", "lock_level": "4"})
        response = self.client.post(url, posted)

        self.assertEqual(response.status_code, 302)
        profile = ExitProfile.objects.get(objectdb=gate)
        self.assertTrue(profile.is_locked)
        self.assertEqual(profile.lock_level, 4)
        self.assertTrue(is_locked(gate))
