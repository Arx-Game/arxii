"""Journeys for when a mission is paused by someone being away (#5373).

Ysmay, Hobb and Wren are one mission's party. A run is paused while any member of the party
is away from the game, and resumes once every member is back; a page reload (the
connection dropping and coming back) therefore never leaves it paused. A run paused by a
fight keeps its own rule: coming and going does not lift it.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

from integration_tests.harness import JourneyCase
from world.combat.constants import RiskLevel
from world.missions.constants import OptionKind, OptionSource
from world.missions.factories import (
    MissionNodeFactory,
    MissionOptionFactory,
    MissionParticipantFactory,
    MissionTemplateFactory,
)
from world.missions.models import MissionDeedRecord
from world.missions.services.run import staff_assign_mission


class AMissionPartyComesAndGoes(JourneyCase):
    def setUp(self) -> None:
        super().setUp()
        room = self.make_room("The Quarry")
        self.ysmay = self.make_player("Ysmay", room=room)
        self.hobb = self.make_player("Hobb", room=room)
        self.wren = self.make_player("Wren", room=room)
        template = MissionTemplateFactory(name="The Quarry Climb")
        self.entry = MissionNodeFactory(template=template, key="entry", is_entry=True)
        self.option = MissionOptionFactory(
            node=self.entry,
            order=0,
            option_kind=OptionKind.BRANCH,
            source_kind=OptionSource.AUTHORED,
            authored_ic_framing="[Press on]",
        )
        self.instance = staff_assign_mission(template, self.ysmay)
        for member in (self.hobb, self.wren):
            MissionParticipantFactory(instance=self.instance, character=member.sheet_data)
        self.sessions: dict[int, MagicMock] = {}
        for member in (self.ysmay, self.hobb, self.wren):
            self.arrive(member)

    def arrive(self, member) -> None:
        """Give ``member`` a session and run the hook a puppeting session ends in."""
        self.sessions[member.pk] = MagicMock(protocol_key="websocket")
        self._patch_sessions(member, [self.sessions[member.pk]])
        member.at_post_puppet()

    def leave(self, member) -> None:
        """Take every session from ``member`` and run the hook an unpuppeting session ends in."""
        self._patch_sessions(member, [])
        member.at_post_unpuppet()

    def _patch_sessions(self, member, sessions) -> None:
        patcher = patch.object(member.sessions, "all", return_value=sessions)
        patcher.start()
        self.addCleanup(patcher.stop)

    def is_paused(self) -> bool:
        response = self.api(self.account_of(self.ysmay)).get(
            f"/api/missions/journal/{self.instance.pk}/beat/"
        )
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()["is_paused"]

    def test_the_run_is_not_paused_while_the_whole_party_is_here(self) -> None:
        self.assertFalse(self.is_paused())

    def test_a_member_leaving_pauses_the_run_and_coming_back_resumes_it(self) -> None:
        """Regression for #5373. The run stayed paused after the member returned."""
        self.leave(self.hobb)
        self.assertTrue(self.is_paused())

        self.arrive(self.hobb)

        self.assertFalse(self.is_paused())

    def test_the_run_stays_paused_until_every_absent_member_is_back(self) -> None:
        """Regression for #5373."""
        self.leave(self.hobb)
        self.leave(self.wren)

        self.arrive(self.hobb)
        self.assertTrue(self.is_paused())

        self.arrive(self.wren)
        self.assertFalse(self.is_paused())

    def test_a_run_paused_by_a_fight_stays_paused_when_members_come_and_go(self) -> None:
        """Regression for #5373."""
        fight_option = MissionOptionFactory(
            node=self.entry,
            order=1,
            option_kind=OptionKind.ENCOUNTER,
            source_kind=OptionSource.AUTHORED,
            encounter_risk_level=RiskLevel.MODERATE,
        )
        MissionDeedRecord.objects.create(
            instance=self.instance,
            actor=self.ysmay.sheet_data,
            node=self.entry,
            option=fight_option,
            outcome=None,
        )
        self.instance.is_paused = True
        self.instance.save(update_fields=["is_paused"])

        self.leave(self.hobb)
        self.arrive(self.hobb)

        self.assertTrue(self.is_paused())
