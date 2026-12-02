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
from world.roster.constants import NPCLoanStatus
from world.roster.factories import NPCLoanFactory


class _AMissionParty(JourneyCase):
    """A mission run in the Quarry, and the ways a member arrives at and leaves the game.

    A member's sessions are the account's: ``arrive`` connects the account the way a browser
    tab does and runs the hook a puppeting session ends in; ``leave`` runs the hook an
    unpuppeting session ends in while that session is still the account's (the Server drops
    it afterwards), then drops it.
    """

    def setUp(self) -> None:
        super().setUp()
        self.room = self.make_room("The Quarry")
        template = MissionTemplateFactory(name="The Quarry Climb")
        self.entry = MissionNodeFactory(template=template, key="entry", is_entry=True)
        self.option = MissionOptionFactory(
            node=self.entry,
            order=0,
            option_kind=OptionKind.BRANCH,
            source_kind=OptionSource.AUTHORED,
            authored_ic_framing="[Press on]",
        )
        self.template = template
        self.sessions: dict[int, MagicMock] = {}

    def join(self, member) -> None:
        """Add ``member`` to the party."""
        MissionParticipantFactory(instance=self.instance, character=member.sheet_data)

    def arrive(self, member) -> None:
        """Connect ``member``'s account and run the hook a puppeting session ends in."""
        self.sessions[member.pk] = self.connect_session(member.db_account)
        self._patch_sessions(member, [self.sessions[member.pk]])
        member.at_post_puppet()

    def leave(self, member) -> None:
        """Run the hook an unpuppeting session ends in, then drop the account's session."""
        session = self.sessions.pop(member.pk)
        self._patch_sessions(member, [])
        member.at_post_unpuppet(session=session)
        self._account_sessions[member.db_account.pk].remove(session)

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


class AMissionPartyComesAndGoes(_AMissionParty):
    def setUp(self) -> None:
        super().setUp()
        self.ysmay = self.make_player("Ysmay", room=self.room)
        self.hobb = self.make_player("Hobb", room=self.room)
        self.wren = self.make_player("Wren", room=self.room)
        self.instance = staff_assign_mission(self.template, self.ysmay)
        for member in (self.hobb, self.wren):
            self.join(member)
        for member in (self.ysmay, self.hobb, self.wren):
            self.arrive(member)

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


class AMissionPartyWithAnUnplayedAlt(_AMissionParty):
    """Ysmay plays two characters, both in the party; Hobb is the third member."""

    def setUp(self) -> None:
        super().setUp()
        self.ysmay = self.make_player("Ysmay", room=self.room)
        self.alt = self.make_player("Ysmay Alt", room=self.room)
        tenure = self.alt.sheet_data.roster_entry.current_tenure
        tenure.player_data = self.ysmay.sheet_data.roster_entry.current_tenure.player_data
        tenure.save()
        self.alt.db_account = self.ysmay.db_account
        self.alt.save()
        self.hobb = self.make_player("Hobb", room=self.room)
        self.instance = staff_assign_mission(self.template, self.ysmay)
        for member in (self.alt, self.hobb):
            self.join(member)
        self.arrive(self.hobb)

    def test_the_run_resumes_when_her_one_character_returns_after_a_reload(self) -> None:
        """Regression for #5373. The run stayed paused after a reload while her other
        character was unplayed, though she was back."""
        self.arrive(self.ysmay)
        self.assertFalse(self.is_paused())

        self.leave(self.ysmay)
        self.assertTrue(self.is_paused())

        self.arrive(self.ysmay)
        self.assertFalse(self.is_paused())

    def test_a_first_connection_does_not_pause_a_run_with_her_unplayed_alt(self) -> None:
        """Regression for #5373. Her first connection paused the run for the alt she was
        not playing."""
        self.arrive(self.ysmay)

        self.assertFalse(self.is_paused())


class AMissionPartyWithALentNpc(_AMissionParty):
    """Captain Vael is in the party and lent to Wren, who plays her own character."""

    def setUp(self) -> None:
        super().setUp()
        self.ysmay = self.make_player("Ysmay", room=self.room)
        self.vael = self.make_player("Captain Vael", room=self.room)
        self.wren = self.make_player("Wren", room=self.room)
        NPCLoanFactory(
            roster_entry=self.vael.sheet_data.roster_entry,
            borrower=self.wren.db_account,
            status=NPCLoanStatus.ACTIVE,
        )
        self.instance = staff_assign_mission(self.template, self.ysmay)
        self.join(self.vael)
        self.arrive(self.ysmay)

    def test_the_run_waits_for_the_borrower_and_not_for_the_npcs_own_holder(self) -> None:
        """Regression for #5373. The lent NPC has no session of its own, so the run stayed
        paused while the player of it was here."""
        self.assertTrue(self.is_paused())

        self.arrive(self.wren)

        self.assertFalse(self.is_paused())

        self.leave(self.wren)

        self.assertTrue(self.is_paused())
