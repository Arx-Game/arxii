"""Journeys for a character whose Beginning starts them in a city of its own (ADR-5747).

Such a character starts in the city, and once they are out, neither ``home`` nor a rescue takes
them back into it. Everybody else goes on as before. Wrenna's Beginning
starts her in the Gate Cell of a walled city. The Yard is in a ward of it, and the way out ends
in the Hall of another city.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from evennia.accounts.models import AccountDB
from evennia.objects.models import ObjectDB
from evennia.utils import create

from evennia_extensions.factories import AccountFactory
from integration_tests.harness import ComesAndGoes
from world.areas.constants import AreaLevel
from world.areas.factories import AreaFactory
from world.areas.services import get_room_profile
from world.captivity.factories import CaptivityFactory
from world.captivity.services import rescue_captive
from world.character_creation.constants import FALLBACK_STARTING_ROOM_FIXTURE_KEY
from world.character_creation.tests.finalization_fixtures import FinalizationTestMixin
from world.character_sheets.models import CharacterSheet, Gender
from world.conditions.constants import UNCONSCIOUS_CONDITION_NAME
from world.conditions.factories import ConditionInstanceFactory, ConditionTemplateFactory
from world.dreams.models import DreamReflection

if TYPE_CHECKING:
    from evennia_extensions.models import RoomProfile
    from world.areas.models import Area


class LeavingTheStartingCity(FinalizationTestMixin, ComesAndGoes):
    def setUp(self) -> None:
        super().setUp()
        self._flush_common_caches()
        self._setup_finalization_base(self, prefix="Walled", height_min=700, height_max=800)
        Gender.objects.get_or_create(key="female", defaults={"display_name": "Female"})
        walled, arx = AreaFactory(name="Walled City"), AreaFactory(name="Elsewhere")
        self.cell = self.room("Gate Cell", walled)
        ward = AreaFactory(name="Gate Ward", level=AreaLevel.WARD, parent=walled)
        self.yard = self.room("Yard", ward)
        self.hall = self.room("Hall", arx)
        self.center = self.room("Center", arx, FALLBACK_STARTING_ROOM_FIXTURE_KEY)
        self.door("onward", self.cell, self.yard)
        self.door("back", self.yard, self.cell)
        self.door("academy", self.yard, self.hall)
        self.door("out", self.hall, self.center)
        self.staff = AccountDB.objects.create(username="reviewer", is_staff=True)

    def room(self, name: str, area: Area | None, fixture_key: str | None = None) -> RoomProfile:
        profile = get_room_profile(self.make_room(name))
        profile.area = area
        profile.fixture_key = fixture_key
        profile.save()
        return profile

    @staticmethod
    def door(name: str, source: RoomProfile, destination: RoomProfile) -> None:
        create.create_object(
            "typeclasses.exits.Exit",
            key=name,
            location=source.objectdb,
            destination=destination.objectdb,
        )

    def approve(self) -> ObjectDB:
        self.account = AccountFactory(username="player")
        draft = self._create_base_draft(first_name="Wrenna")
        sent = self.api(self.account).post(f"/api/character-creation/drafts/{draft.pk}/submit/")
        self.assertEqual(sent.status_code, 201, sent.content)
        url = f"/api/character-creation/applications/{sent.json()['id']}/"
        staff = self.api(self.staff)
        self.assertEqual(staff.post(f"{url}claim/").status_code, 200)
        approved = staff.post(f"{url}approve/", {"comment": ""}, format="json")
        self.assertEqual(approved.status_code, 200, approved.content)
        sheet = CharacterSheet.objects.get(character__db_key__startswith="Wrenna")
        character = sheet.character
        character.db_account = self.account
        character.save()
        self.arrive(character)
        return character

    def start_in_the_city(self) -> ObjectDB:
        self.beginnings.starting_room_override = self.cell
        self.beginnings.save()
        return self.approve()

    def assertAt(self, character: ObjectDB, room: RoomProfile) -> None:  # noqa: N802
        self.assertEqual(character.location, room.objectdb)

    def test_home_is_in_the_city_until_they_are_out_and_never_again(self) -> None:
        wrenna = self.start_in_the_city()
        self.assertAt(wrenna, self.cell)

        self.telnet(wrenna, "onward")
        self.telnet(wrenna, "home")
        self.assertAt(wrenna, self.cell)

        self.telnet(wrenna, "onward")
        self.telnet(wrenna, "academy")
        self.assertAt(wrenna, self.hall)
        self.telnet(wrenna, "home")
        self.assertAt(wrenna, self.center)

    def test_a_freed_captive_who_got_out_is_not_brought_back(self) -> None:
        wrenna = self.start_in_the_city()
        self.telnet(wrenna, "onward")
        self.telnet(wrenna, "academy")
        captivity = CaptivityFactory(captive=wrenna.sheet_data)
        self.assertIsNone(captivity.cell.return_location)
        wrenna.move_to(captivity.cell.room.objectdb)

        self.assertTrue(rescue_captive(wrenna.sheet_data))

        self.assertAt(wrenna, self.center)

    def test_waking_somewhere_else_counts_as_being_out(self) -> None:
        wrenna = self.start_in_the_city()

        wrenna.place_directly_in(self.hall.objectdb)

        self.telnet(wrenna, "home")
        self.assertAt(wrenna, self.center)

    def test_a_dream_is_not_outside_the_city(self) -> None:
        wrenna = self.start_in_the_city()
        plane = AreaFactory(name="Dreaming", level=AreaLevel.PLANE)
        DreamReflection.objects.create(
            waking_room=self.cell,
            dream_room=self.room("Cell in a Dream", plane),
            descent_target=self.room("Deep Dream", plane),
        )
        asleep = ConditionInstanceFactory(
            target=wrenna,
            condition=ConditionTemplateFactory(name=UNCONSCIOUS_CONDITION_NAME),
        )

        self.assertTrue(self.web(wrenna, "descend").detail.success)
        self.assertEqual(wrenna.home, self.cell.objectdb)

        # Woken in another city, they are out.
        asleep.delete()
        wrenna.place_directly_in(self.hall.objectdb)
        self.assertEqual(wrenna.home, self.center.objectdb)

    def test_a_room_in_no_area_is_not_outside_the_city(self) -> None:
        wrenna = self.start_in_the_city()

        wrenna.move_to(self.room("Den", None).objectdb)

        self.telnet(wrenna, "home")
        self.assertAt(wrenna, self.cell)

    def test_who_lives_in_the_start_room_by_choice_keeps_it(self) -> None:
        wrenna = self.start_in_the_city()
        sheet = wrenna.sheet_data
        sheet.current_residence = self.cell
        sheet.save()
        self.telnet(wrenna, "onward")
        self.telnet(wrenna, "academy")

        self.telnet(wrenna, "home")

        self.assertAt(wrenna, self.cell)

    def test_a_beginning_with_no_room_of_its_own_keeps_its_home(self) -> None:
        self.area.default_starting_room = self.hall
        self.area.save()
        wrenna = self.approve()
        self.assertAt(wrenna, self.hall)
        wrenna.move_to(self.yard.objectdb)

        self.telnet(wrenna, "home")

        self.assertAt(wrenna, self.hall)
