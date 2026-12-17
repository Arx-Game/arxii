"""An invitation is for a face, and stays that face's (#5403).

Alice wears a mask in the Lantern beside Bob. Bob may name the figure and may name Alice,
and he is answered as for any two people: two invitations, each under the face he named.

Expected values come from the maintainer's rules: every record about another person names
the persona it was made about; a request that names somebody's real face while they wear
another is answered exactly as if that person were somewhere else.
"""

from __future__ import annotations

from typing import Any

from django.test import tag
from evennia.accounts.models import AccountDB
from evennia.objects.models import ObjectDB

from evennia_extensions.factories import AccountFactory
from integration_tests.harness import JourneyCase
from world.areas.services import get_room_profile
from world.conditions.constants import TreatmentTargetKind
from world.conditions.factories import TreatmentTemplateFactory
from world.gm.factories import GMProfileFactory
from world.magic.constants import ParticipationRule
from world.magic.factories import PendingAlterationFactory, RitualFactory
from world.magic.models import Ritual, RitualSessionParticipant
from world.missions.constants import ConflictMode, OptionKind, OptionSource
from world.missions.factories import (
    MissionNodeFactory,
    MissionOptionFactory,
    MissionTemplateFactory,
)
from world.missions.models import (
    MissionInstance,
    MissionInvite,
    MissionOption,
    MissionParticipant,
)
from world.missions.services.run import staff_assign_mission
from world.scenes.factories import SceneFactory, SceneParticipationFactory
from world.scenes.models import Persona
from world.scenes.services import record_persona_discovery
from world.stories.factories import StoryFactory
from world.stories.types import StoryPrivacy

_SESSIONS = "/api/magic/rituals/sessions/"


class _TheLantern(JourneyCase):
    """Alice, masked, beside Bob. Carol is across town."""

    def setUp(self) -> None:
        super().setUp()
        self.lantern = self.make_room("The Lantern")
        self.docks = self.make_room("The Docks")
        self.alice = self.make_player("Alice", room=self.lantern)
        self.bob = self.make_player("Bob", room=self.lantern)
        self.carol = self.make_player("Carol", room=self.docks)
        self.telnet(self.alice, "persona mask Owl Mask")
        self.mask = Persona.objects.get(character_sheet=self.alice.sheet_data, name="Owl Mask")
        self.alice_face = self.alice.sheet_data.primary_persona

    def get(self, who: ObjectDB, url: str) -> Any:
        client = self.api(self.account_of(who))
        return client.get(url, HTTP_X_CHARACTER_ID=str(who.pk))

    def post(self, who: ObjectDB, url: str, body: dict[str, Any] | None = None) -> Any:
        client = self.api(self.account_of(who))
        return client.post(url, body or {}, format="json", HTTP_X_CHARACTER_ID=str(who.pk))


@tag("regression")
class ARiteInvitationIsForAFace(_TheLantern):
    """Regression for #5403."""

    def setUp(self) -> None:
        super().setUp()
        self.rite = RitualFactory(name="<a circle>", participation_rule=ParticipationRule.FORMATION)

    def drafted(self, **invited: Any) -> int:
        response = self.post(self.bob, _SESSIONS, {"ritual_id": self.rite.pk, **invited})
        self.assertEqual(response.status_code, 201, response.content)
        return response.json()["id"]

    def listed(self, session: int) -> list[tuple[str, str]]:
        """Who Bob's session page lists besides himself, with what each has answered."""
        rows = self.get(self.bob, f"{_SESSIONS}{session}/").json()["participants"]
        return sorted(
            (row["character_name"], row["state"]) for row in rows if row["character_name"] != "Bob"
        )

    def test_the_figure_and_her_own_name_are_two_invitations(self) -> None:
        """Regression for #5403."""
        two = [("Alice", "INVITED"), ("Owl Mask", "INVITED")]
        by_faces = self.drafted(invitee_persona_ids=[self.mask.pk, self.alice_face.pk])
        self.assertEqual(self.listed(by_faces), two)
        by_number = self.drafted(invitee_persona_ids=[self.mask.pk], invitee_ids=[self.alice.pk])
        self.assertEqual(self.listed(by_number), two)
        once = self.drafted(invitee_persona_ids=[self.alice_face.pk], invitee_ids=[self.alice.pk])
        self.assertEqual(self.listed(once), [("Alice", "INVITED")])

    def test_she_joins_once_and_the_other_stays_unanswered(self) -> None:
        """Regression for #5403."""
        session = self.drafted(invitee_persona_ids=[self.alice_face.pk, self.mask.pk])
        accept = f"{_SESSIONS}{session}/accept/"
        self.assertEqual(self.post(self.alice, accept).status_code, 200)
        joined = [("Alice", "INVITED"), ("Owl Mask", "ACCEPTED")]
        self.assertEqual(self.listed(session), joined)
        mine = self.get(self.alice, f"{_SESSIONS}?as_invitee=me").json()
        self.assertEqual([row["my_role"]["state"] for row in mine], ["ACCEPTED"])
        self.assertEqual(self.post(self.alice, accept).status_code, 400)
        self.assertEqual(self.post(self.alice, f"{_SESSIONS}{session}/decline/").status_code, 400)
        self.assertIn("already responded", self.telnet(self.alice, f"ritual join {session}"))
        self.assertIn("already responded", self.telnet(self.alice, f"ritual decline {session}"))
        self.assertEqual(self.listed(session), joined)
        # Firing waits for it as it waits for anybody who has not answered.
        other = self.drafted(invitee_persona_ids=[self.carol.sheet_data.primary_persona.pk])
        hers = self.post(self.bob, f"{_SESSIONS}{session}/fire/")
        theirs = self.post(self.bob, f"{_SESSIONS}{other}/fire/")
        self.assertEqual((hers.status_code, hers.json()), (theirs.status_code, theirs.json()))
        self.assertEqual(self.listed(session), joined)

    def test_telnet_invites_each_name_it_is_given(self) -> None:
        """Regression for #5403."""
        record_persona_discovery(self.mask, self.alice_face, self.bob.sheet_data)
        told = self.telnet(self.bob, "ritual draft <a circle> invite=Owl,Alice")
        self.assertIn("drafted", told)
        rows = RitualSessionParticipant.objects.filter(
            session__ritual=Ritual.objects.get(name="<a circle>"),
            character_sheet=self.alice.sheet_data,
        )
        self.assertEqual({row.persona_id for row in rows}, {self.mask.pk, self.alice_face.pk})


def _a_job_for(holder: ObjectDB) -> tuple[MissionInstance, MissionOption]:
    """A run ``holder`` holds, whose first decision the whole party votes on."""
    template = MissionTemplateFactory(name="<a job>")
    entry = MissionNodeFactory(
        template=template, key="entry", is_entry=True, conflict_mode=ConflictMode.GROUP_VOTE
    )
    option = MissionOptionFactory(
        node=entry,
        option_kind=OptionKind.BRANCH,
        source_kind=OptionSource.AUTHORED,
        authored_ic_framing="<go on>",
        branch_target=MissionNodeFactory(template=template, key="beyond"),
    )
    return staff_assign_mission(template, holder), option


@tag("regression")
class AJobInvitationKeepsTheFaceInvited(_TheLantern):
    """Regression for #5403."""

    def setUp(self) -> None:
        super().setUp()
        self.job, self.option = _a_job_for(self.bob)
        self.page = f"/api/missions/journal/{self.job.pk}/"

    def invite(self, **invitee: int) -> Any:
        return self.post(self.bob, f"{self.page}invite/", invitee)

    def pending(self) -> list[dict[str, Any]]:
        return self.get(self.alice, "/api/missions/journal/pending-invites/").json()

    def accept(self, invite_id: int) -> Any:
        body = {"invite_id": invite_id, "response": "accept"}
        return self.post(self.alice, "/api/missions/journal/respond/", body)

    def card(self) -> list[str]:
        """The names on Bob's group card."""
        ballots = self.get(self.bob, f"{self.page}group-beat/").json()["group_beat"]["ballots"]
        return sorted(ballot["character_name"] for ballot in ballots)

    def test_invited_by_her_own_name_she_joins_under_it(self) -> None:
        """Regression for #5403."""
        self.assertEqual(self.invite(invitee_character_id=self.alice.pk).status_code, 201)
        (waiting,) = self.pending()
        self.assertEqual(waiting["invited_as"], "Alice")
        self.assertIn("<a job> (Alice)", self.telnet(self.alice, "mission"))
        self.assertEqual(self.accept(waiting["invite_id"]).status_code, 200)
        self.post(self.alice, f"{self.page}group-pick/", {"option_id": self.option.pk})
        self.post(self.bob, f"{self.page}group-pick/", {"option_id": self.option.pk})
        self.assertEqual(self.card(), ["Alice", "Bob"])
        # "Already part of it" is said of the face on the card, and of no other.
        again = self.invite(invitee_persona_id=self.alice_face.pk)
        self.assertEqual(again.json(), ["They are already part of that mission."])
        self.assertEqual(self.invite(invitee_persona_id=self.mask.pk).status_code, 201)

    def test_she_joins_once_and_the_other_invitation_stays_unanswered(self) -> None:
        """Regression for #5403."""
        self.invite(invitee_character_id=self.alice.pk)
        self.invite(invitee_persona_id=self.mask.pk)
        by_face = {row["invited_as"]: row["invite_id"] for row in self.pending()}
        self.assertEqual(sorted(by_face), ["Alice", "Owl Mask"])
        self.assertEqual(self.accept(by_face["Owl Mask"]).status_code, 200)
        self.assertEqual(self.accept(by_face["Alice"]).status_code, 400)
        self.assertEqual([row["invited_as"] for row in self.pending()], ["Alice"])
        self.assertEqual(MissionParticipant.objects.filter(instance=self.job).count(), 2)

    def test_the_same_face_invited_twice_is_refused(self) -> None:
        """Regression for #5403."""
        self.assertEqual(self.invite(invitee_persona_id=self.mask.pk).status_code, 201)
        again = self.invite(invitee_persona_id=self.mask.pk)
        self.assertEqual((again.status_code, again.json()), (400, ["You've already invited them."]))
        told = self.telnet(self.bob, f"mission invite Owl to {self.job.pk}")
        self.assertIn("You've already invited them.", told)

    def test_telnet_invites_the_face_it_names(self) -> None:
        """Regression for #5403."""
        record_persona_discovery(self.mask, self.alice_face, self.bob.sheet_data)
        self.telnet(self.bob, f"mission invite Alice to {self.job.pk}")
        self.telnet(self.bob, f"mission invite Owl to {self.job.pk}")
        invited = MissionInvite.objects.filter(instance=self.job)
        self.assertEqual(
            {invite.target_persona_id for invite in invited}, {self.alice_face.pk, self.mask.pk}
        )


@tag("regression")
class TreatmentsForHerOwnNameWhileMasked(_TheLantern):
    """Regression for #5403."""

    def offered(self, face: int) -> list[tuple[int, str, int]]:
        url = f"/api/conditions/treatments/?target_persona_id={face}"
        response = self.get(self.bob, url)
        self.assertEqual(response.status_code, 200, response.content)
        return [
            (
                offer["target_effect"]["id"],
                offer["target_effect"]["character_name"],
                offer["target_effect"]["character_id"],
            )
            for offer in response.json()["candidates"]
        ]

    def test_she_is_answered_as_somebody_elsewhere_is(self) -> None:
        """Regression for #5403."""
        hers = PendingAlterationFactory(character=self.alice.sheet_data)
        carols = PendingAlterationFactory(character=self.carol.sheet_data)
        TreatmentTemplateFactory(
            target_kind=TreatmentTargetKind.PENDING_ALTERATION, scene_required=False
        )
        TreatmentTemplateFactory(
            target_kind=TreatmentTargetKind.PENDING_ALTERATION, scene_required=True
        )
        scene = SceneFactory(location=get_room_profile(self.lantern), is_active=True)
        for who in (self.bob, self.alice):
            SceneParticipationFactory(scene=scene, account=self.account_of(who))
        self.assertEqual(
            self.offered(self.carol.sheet_data.primary_persona.pk),
            [(carols.pk, "Carol", self.carol.pk)],
        )
        self.assertEqual(self.offered(self.alice_face.pk), [(hers.pk, "Alice", self.alice.pk)])


@tag("regression")
class AStoryPageNamesItsOwnersToFewPeople(_TheLantern):
    """Regression for #5403."""

    def test_only_the_owner_the_gms_and_staff_read_an_owners_username(self) -> None:
        """Regression for #5403."""
        alice, carol = (self.account_of(who) for who in (self.alice, self.carol))
        gm = GMProfileFactory()
        story = StoryFactory(privacy=StoryPrivacy.PUBLIC, active_gms=[gm])
        story.owners.add(alice, carol)
        url = f"/api/stories/{story.pk}/"

        def owners(account: AccountDB) -> list[str]:
            response = self.api(account).get(url)
            self.assertEqual(response.status_code, 200, response.content)
            return sorted(response.json()["owners"])

        both = sorted([str(alice), str(carol)])
        self.assertEqual(owners(self.account_of(self.bob)), [])
        self.assertEqual(owners(alice), [str(alice)])
        self.assertEqual(owners(gm.account), both)
        self.assertEqual(owners(AccountFactory(is_staff=True)), both)
