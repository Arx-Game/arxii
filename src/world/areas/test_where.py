"""`where` service (#1463) — coloured area-path rendering with colour inheritance."""

from types import SimpleNamespace
from unittest.mock import patch

from django.test import TestCase, tag

from evennia_extensions.factories import RoomProfileFactory
from world.areas.constants import AreaLevel
from world.areas.factories import AreaFactory
from world.areas.services import where_listing
from world.conditions.factories import (
    ConditionCategoryFactory,
    ConditionInstanceFactory,
    ConditionTemplateFactory,
)
from world.roster.factories import RosterEntryFactory


class WherePathColorTests(TestCase):
    """A room's path in the world, in the colors its areas are given."""

    def path(self, room) -> str:
        character = RosterEntryFactory().character_sheet.character
        character.location = room
        with patch("evennia.SESSION_HANDLER") as handler:
            handler.get_sessions.return_value = [SimpleNamespace(puppet=character)]
            (listed,) = where_listing()
        return listed.path

    def test_a_color_is_inherited_until_an_area_sets_its_own(self) -> None:
        region = AreaFactory(name="Umbros", level=AreaLevel.COUNTY, color="|y")
        ward = AreaFactory(name="Blackgate Ward", level=AreaLevel.WARD, parent=region)
        hold = AreaFactory(name="Sable Hold", level=AreaLevel.BUILDING, parent=ward, color="|r")
        room = RoomProfileFactory(area=hold).objectdb
        assert self.path(room) == (
            f"|yUmbros|n - |yBlackgate Ward|n - |rSable Hold|n - |r{room.key}|n"
        )

    @tag("regression")
    def test_an_uncolored_area_leaves_no_color_reset_in_the_path(self) -> None:
        """Regression for #5363. An area with no colour still ended its name with a reset
        code, which the Who panel drew as a raw "|n"."""
        area = AreaFactory(name="Cloister Estate", level=AreaLevel.WARD, color="")
        room = RoomProfileFactory(area=area).objectdb
        assert self.path(room) == f"Cloister Estate - {room.key}"

    def test_a_room_in_no_area_is_just_its_name(self) -> None:
        room = RoomProfileFactory(area=None).objectdb
        assert self.path(room) == room.key


class WhereListingConcealmentTests(TestCase):
    """A concealed-and-undetected character is omitted from ``where`` (#1225 review gap).

    Unlike the room-occupant list (per-observer ``can_perceive``), ``where`` is an
    anonymous global directory with no coherent per-observer detection concept, so
    omission here is unconditional — mirroring the existing quiet-mode
    (``hidden_from_viewer``) omission already in ``where_listing``.
    """

    def setUp(self) -> None:
        self.profile = RoomProfileFactory()
        self.room = self.profile.objectdb

        self.visible_sheet = RosterEntryFactory().character_sheet
        self.visible = self.visible_sheet.character
        self.visible.location = self.room

        self.concealed_sheet = RosterEntryFactory().character_sheet
        self.concealed = self.concealed_sheet.character
        self.concealed.location = self.room

        cat = ConditionCategoryFactory(conceals_from_perception=True)
        condition = ConditionTemplateFactory(category=cat)
        ConditionInstanceFactory(target=self.concealed, condition=condition)

    @staticmethod
    def _session(puppet: object) -> SimpleNamespace:
        return SimpleNamespace(puppet=puppet)

    def test_concealed_character_omitted_from_where(self) -> None:
        with patch("evennia.SESSION_HANDLER") as handler:
            handler.get_sessions.return_value = [
                self._session(self.visible),
                self._session(self.concealed),
            ]
            entries = where_listing()
        names = [person.name for room in entries for person in room.people]
        assert self.concealed_sheet.primary_persona.name not in names

    def test_unconcealed_character_still_appears_in_where(self) -> None:
        with patch("evennia.SESSION_HANDLER") as handler:
            handler.get_sessions.return_value = [
                self._session(self.visible),
                self._session(self.concealed),
            ]
            entries = where_listing()
        names = [person.name for room in entries for person in room.people]
        assert self.visible_sheet.primary_persona.name in names

    def test_where_entry_includes_room_id(self) -> None:
        with patch("evennia.SESSION_HANDLER") as handler:
            handler.get_sessions.return_value = [self._session(self.visible)]
            entries = where_listing()
        assert any(entry.room_id == self.room.id for entry in entries)
