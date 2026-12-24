"""Journeys for a table GM reading a player's hooks (#4397): the GM reads them with the truths
underneath, writes a truth the player still cannot see, adds a hook; a member, another GM and a
stranger are refused; a character not seated at the table is refused; the GM who seated a
character waits for its player's word (#5693)."""

from __future__ import annotations

from django.test import tag
from django.urls import reverse
from evennia.objects.models import ObjectDB

from integration_tests.harness import JourneyCase
from world.character_sheets.types import ProfileTextField
from world.gm.constants import TableRequestKind
from world.gm.factories import GMProfileFactory, GMTableFactory
from world.gm.models import GMTableMembership
from world.gm.services import join_table
from world.secrets.factories import SecretFactory
from world.secrets.services import secrets_owned_by
from world.stories.constants import StoryOwner
from world.stories.factories import StoryFactory, StoryParticipationFactory


class ATableGMReadsHooks(JourneyCase):
    def setUp(self) -> None:
        super().setUp()
        room = self.make_room("The Lantern")
        self.calista = self.make_player("Calista", room=room)
        self.hobb = self.make_player("Hobb", room=room)
        self.wat = self.make_player("Wat", room=room)
        self.gm_account = self.account_of(self.hobb)
        self.table = GMTableFactory(
            gm=GMProfileFactory(account=self.gm_account), name="The Lantern"
        )
        seat = join_table(self.table, self.calista.sheet_data.primary_persona)
        self.sends_the_table_a_request(self.calista, seat)
        self.dreams = SecretFactory(
            subject_sheet=self.calista.sheet_data, content="Dreams that tell."
        )
        SecretFactory(subject_sheet=self.calista.sheet_data, content="A keepsake.")
        self.url = reverse(
            "gm:gm-table-player-hooks", args=[self.table.pk, self.calista.sheet_data.pk]
        )

    def sends_the_table_a_request(self, character: ObjectDB, seat: GMTableMembership) -> None:
        """The player asks this table's GM to change their sheet: their agreement to the table."""
        response = self.api(self.account_of(character)).post(
            reverse("gm:table-update-request-list"),
            {
                "membership": seat.pk,
                "kind": TableRequestKind.PROFILE_TEXT,
                "field": ProfileTextField.BACKGROUND,
                "proposed_text": "Raised on the river.",
                "reasoning": "The last scene.",
            },
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.content)

    def test_the_gm_reads_the_hooks_and_writes_the_truth_the_player_cannot_see(self) -> None:
        gm = self.api(self.gm_account)
        response = gm.get(self.url)
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(
            [h["content"] for h in response.data], ["Dreams that tell.", "A keepsake."]
        )
        self.assertEqual(response.data[0]["kind"], "Unknown")
        self.assertEqual(response.data[0]["truths"], [])

        response = gm.post(
            self.url,
            {"hook": self.dreams.pk, "content": "The naga schemer sends them."},
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(response.data["id"], self.dreams.pk)
        self.assertEqual(response.data["truths"][0]["content"], "The naga schemer sends them.")
        self.assertFalse(response.data["truths"][0]["subject_aware"])

        shelf = list(secrets_owned_by(self.calista.sheet_data).values_list("content", flat=True))
        self.assertIn("Dreams that tell.", shelf)
        self.assertNotIn("The naga schemer sends them.", shelf)

    def test_the_gm_adds_a_hook_of_their_own(self) -> None:
        gm = self.api(self.gm_account)
        response = gm.post(self.url, {"content": "Someone paid for her passage."}, format="json")
        self.assertEqual(response.status_code, 201, response.content)
        self.assertTrue(response.data["aware"])
        self.assertEqual(response.data["provenance"], "gm")
        hooks = [h["content"] for h in gm.get(self.url).data]
        self.assertIn("Someone paid for her passage.", hooks)

    def test_a_member_another_gm_and_a_stranger_are_refused(self) -> None:
        # Calista sits at the table; what she does not know stays off this route.
        self.assertEqual(self.api(self.account_of(self.calista)).get(self.url).status_code, 403)
        # Another GM does not see this table at all (the table viewset's own scoping).
        other_gm = GMProfileFactory(account=self.account_of(self.wat))
        GMTableFactory(gm=other_gm)
        self.assertEqual(self.api(self.account_of(self.wat)).get(self.url).status_code, 404)
        self.assertEqual(self.api(None).get(self.url).status_code, 403)

    def test_a_character_not_at_the_table_is_refused_like_one_who_has_not_agreed(self) -> None:
        url = reverse("gm:gm-table-player-hooks", args=[self.table.pk, self.wat.sheet_data.pk])
        refused = self.api(self.gm_account).get(url)
        self.assertEqual(refused.status_code, 403)
        self.assertIn("has not agreed to play at this table yet", refused.data["detail"])

    def test_a_seat_the_gm_gave_alone_opens_no_hooks_until_the_player_agrees(self) -> None:
        """#5693: the GM seats Wat, whose player has said nothing to this table."""
        wat = self.wat.sheet_data
        SecretFactory(subject_sheet=wat, content="A debt he hides.")
        gm = self.api(self.gm_account)
        response = gm.post(
            reverse("gm:gm-table-membership-list"),
            {"table": self.table.pk, "persona": wat.primary_persona.pk},
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.content)
        url = reverse("gm:gm-table-player-hooks", args=[self.table.pk, wat.pk])
        refused = gm.get(url)
        self.assertEqual(refused.status_code, 403)
        self.assertIn("has not agreed to play at this table yet", refused.data["detail"])
        self.assertEqual(gm.post(url, {"content": "A new hook."}, format="json").status_code, 403)

        seat = GMTableMembership.objects.get(pk=response.data["id"])
        self.sends_the_table_a_request(self.wat, seat)
        self.assertEqual([h["content"] for h in gm.get(url).data], ["A debt he hides."])

    @tag("regression")
    def test_a_claimed_invite_outlasts_the_story_and_ends_when_the_player_leaves(self) -> None:
        """Regression for #5693. Taking a story back ends the agreement its offer gave; an
        invite the player claimed counts until they leave the table."""
        wat = self.wat.sheet_data
        SecretFactory(subject_sheet=wat, content="A debt he hides.")
        gm = self.api(self.gm_account)
        player = self.api(self.account_of(self.wat))
        seats_url = reverse("gm:gm-table-membership-list")
        seat_body = {"table": self.table.pk, "persona": wat.primary_persona.pk}
        seat = gm.post(seats_url, seat_body, format="json")
        self.assertEqual(seat.status_code, 201, seat.content)
        hooks_url = reverse("gm:gm-table-player-hooks", args=[self.table.pk, wat.pk])

        story = StoryFactory(owner=StoryOwner.CHARACTER, character_sheet=wat)
        StoryParticipationFactory(story=story, character=wat)
        offer = player.post(
            reverse("story-offer-to-gm", args=[story.pk]),
            {"gm_profile_id": self.table.gm.pk},
            format="json",
        )
        self.assertEqual(offer.status_code, 201, offer.content)
        self.assertEqual(gm.get(hooks_url).status_code, 403)
        accepted = gm.post(
            reverse("storygmoffer-accept", args=[offer.data["id"]]), {}, format="json"
        )
        self.assertEqual(accepted.status_code, 200, accepted.content)
        self.assertEqual(gm.get(hooks_url).status_code, 200)

        invite = gm.post(
            reverse("gm:gm-invite-list"),
            {"roster_entry": wat.roster_entry.pk, "is_public": True},
            format="json",
        )
        self.assertEqual(invite.status_code, 201, invite.content)
        claimed = player.post(
            reverse("gm:gm-invite-claim"), {"code": invite.data["code"]}, format="json"
        )
        self.assertIn(claimed.status_code, (200, 201), claimed.content)

        taken_back = player.post(reverse("story-detach-from-table", args=[story.pk]))
        self.assertEqual(taken_back.status_code, 200, taken_back.content)
        self.assertEqual([h["content"] for h in gm.get(hooks_url).data], ["A debt he hides."])

        left = player.delete(reverse("gm:gm-table-membership-detail", args=[seat.data["id"]]))
        self.assertEqual(left.status_code, 204)
        self.assertEqual(gm.get(hooks_url).status_code, 403)

        again = gm.post(seats_url, seat_body, format="json")
        self.assertEqual(again.status_code, 201, again.content)
        self.assertNotEqual(again.data["id"], seat.data["id"])
        refused = gm.get(hooks_url)
        self.assertEqual(refused.status_code, 403)
        self.assertIn("has not agreed to play at this table yet", refused.data["detail"])

    def test_staff_read_any_table(self) -> None:
        staff = self.account_of(self.wat)
        staff.is_staff = True
        staff.save(update_fields=["is_staff"])
        self.assertEqual(self.api(staff).get(self.url).status_code, 200)
