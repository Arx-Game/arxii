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
from evennia.objects.models import ObjectDB

from integration_tests.harness import JourneyCase
from world.magic.constants import ParticipationRule
from world.magic.factories import RitualFactory
from world.magic.models import Ritual, RitualSessionParticipant
from world.scenes.models import Persona
from world.scenes.services import record_persona_discovery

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
