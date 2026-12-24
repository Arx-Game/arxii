"""Journeys for a table GM reading a player's hooks (#4397): the GM reads them with the truths
underneath, writes a truth the player still cannot see, adds a hook; a member, another GM and a
stranger are refused; a character not seated at the table is not found; the hooks open with the
seat (#5693). The same table's GM starts a story, answers an offer and opens a scene's link."""

from __future__ import annotations

from django.test import tag
from django.urls import reverse
from rest_framework.response import Response

from integration_tests.harness import JourneyCase
from world.gm.factories import GMProfileFactory, GMTableFactory
from world.gm.models import GMTable
from world.gm.services import join_table
from world.scenes.factories import SceneFactory
from world.secrets.factories import SecretFactory
from world.secrets.services import secrets_owned_by
from world.stories.constants import StoryGMOfferStatus, StoryOwner
from world.stories.factories import (
    ChapterFactory,
    EpisodeFactory,
    EpisodeSceneFactory,
    StoryFactory,
    StoryParticipationFactory,
)
from world.stories.models import GroupStoryProgress, Story, StoryGMOffer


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
        join_table(self.table, self.calista.sheet_data.primary_persona)
        self.dreams = SecretFactory(
            subject_sheet=self.calista.sheet_data, content="Dreams that tell."
        )
        SecretFactory(subject_sheet=self.calista.sheet_data, content="A keepsake.")
        self.url = reverse(
            "gm:gm-table-player-hooks", args=[self.table.pk, self.calista.sheet_data.pk]
        )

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

    def test_a_character_not_at_the_table_is_not_found(self) -> None:
        url = reverse("gm:gm-table-player-hooks", args=[self.table.pk, self.wat.sheet_data.pk])
        self.assertEqual(self.api(self.gm_account).get(url).status_code, 404)

    @tag("regression")
    def test_the_hooks_open_as_soon_as_the_gm_seats_the_character(self) -> None:
        """Regression for #5693. The rule of #4397: the seat is what opens the hooks."""
        wat = self.wat.sheet_data
        SecretFactory(subject_sheet=wat, content="A debt he hides.")
        gm = self.api(self.gm_account)
        seated = gm.post(
            reverse("gm:gm-table-membership-list"),
            {"table": self.table.pk, "persona": wat.primary_persona.pk},
            format="json",
        )
        self.assertEqual(seated.status_code, 201, seated.content)
        self.assertEqual(seated.data["character_sheet"], wat.pk)
        hooks = gm.get(reverse("gm:gm-table-player-hooks", args=[self.table.pk, wat.pk]))
        self.assertEqual(hooks.status_code, 200, hooks.content)
        self.assertEqual([h["content"] for h in hooks.data], ["A debt he hides."])

    @tag("regression")
    def test_a_gm_never_reads_the_hooks_of_a_character_they_play(self) -> None:
        """Regression for #5693. Hobb's player runs the table and seats Hobb at it."""
        own = self.hobb.sheet_data
        SecretFactory(subject_sheet=own, content="His brother is alive.")
        join_table(self.table, own.primary_persona)
        url = reverse("gm:gm-table-player-hooks", args=[self.table.pk, own.pk])
        gm = self.api(self.gm_account)
        self.assertEqual(gm.get(url).status_code, 403)
        written = gm.post(url, {"content": "He owns a mine."}, format="json")
        self.assertEqual(written.status_code, 403, written.content)
        self.assertEqual(gm.get(self.url).status_code, 200)

    def test_staff_read_any_table(self) -> None:
        staff = self.account_of(self.wat)
        staff.is_staff = True
        staff.save(update_fields=["is_staff"])
        self.assertEqual(self.api(staff).get(self.url).status_code, 200)

    # --- the stories at the table (#5693) ------------------------------------------------

    def other_gms_table(self) -> GMTable:
        """Wat's player runs a table of their own."""
        return GMTableFactory(gm=GMProfileFactory(account=self.account_of(self.wat)))

    def starts_as(self, story: Story, body: dict[str, object]) -> Response:
        url = reverse("story-assign", args=[story.pk])
        return self.api(self.gm_account).post(url, body, format="json")

    @tag("regression")
    def test_a_gm_starts_a_story_at_its_own_table_for_a_character_seated_there(self) -> None:
        """Regression for #5693."""
        story = StoryFactory(owner=StoryOwner.UNASSIGNED, primary_table=self.table)
        calista, wat = self.calista.sheet_data, self.wat.sheet_data

        elsewhere = self.starts_as(story, {"owner": "group", "gm_table": self.other_gms_table().pk})
        self.assertEqual(elsewhere.status_code, 400, elsewhere.content)
        self.assertEqual(elsewhere.data["gm_table"], ["Choose the table this story is at."])
        stranger = self.starts_as(story, {"owner": "character", "character_sheet": wat.pk})
        self.assertEqual(stranger.status_code, 400, stranger.content)
        self.assertEqual(
            stranger.data["character_sheet"], ["Choose a character who sits at this story's table."]
        )
        story.refresh_from_db()
        self.assertEqual(story.owner, StoryOwner.UNASSIGNED)
        self.assertFalse(GroupStoryProgress.objects.filter(story=story).exists())

        hers = self.starts_as(story, {"owner": "character", "character_sheet": calista.pk})
        self.assertEqual(hers.status_code, 200, hers.content)
        group = StoryFactory(owner=StoryOwner.UNASSIGNED, primary_table=self.table)
        ours = self.starts_as(group, {"owner": "group", "gm_table": self.table.pk})
        self.assertEqual(ours.status_code, 200, ours.content)

    @tag("regression")
    def test_an_old_offer_does_not_take_a_story_off_another_gms_table(self) -> None:
        """Regression for #5693. Calista offers her story to two GMs; the first to accept has it."""
        calista = self.calista.sheet_data
        story = StoryFactory(owner=StoryOwner.CHARACTER, character_sheet=calista)
        StoryParticipationFactory(story=story, character=calista)
        other_table = self.other_gms_table()
        player = self.api(self.account_of(self.calista))
        offers = [
            player.post(
                reverse("story-offer-to-gm", args=[story.pk]),
                {"gm_profile_id": gm.pk},
                format="json",
            ).data["id"]
            for gm in (self.table.gm, other_table.gm)
        ]
        first = self.api(self.gm_account).post(reverse("storygmoffer-accept", args=[offers[0]]))
        self.assertEqual(first.status_code, 200, first.content)

        late = self.api(self.account_of(self.wat)).post(
            reverse("storygmoffer-accept", args=[offers[1]])
        )
        self.assertEqual(late.status_code, 400, late.content)
        self.assertEqual(
            late.data["non_field_errors"],
            ["Withdraw from the current GM's table before offering this story to another GM."],
        )
        story.refresh_from_db()
        self.assertEqual(story.primary_table, self.table)
        self.assertEqual(StoryGMOffer.objects.get(pk=offers[1]).status, StoryGMOfferStatus.PENDING)

    @tag("regression")
    def test_who_takes_part_in_a_public_story_is_not_told_to_a_stranger(self) -> None:
        """Regression for #5693. The players' own list is the one route that names them."""
        story = StoryFactory(primary_table=self.table)
        row = StoryParticipationFactory(story=story, character=self.calista.sheet_data)
        stranger = self.api(self.account_of(self.wat))
        detail = reverse("story-detail", args=[story.pk])
        self.assertEqual(stranger.get(detail).status_code, 200)
        self.assertEqual(stranger.get(f"{detail}participants/").status_code, 404)
        listed = reverse("storyparticipation-list")
        self.assertEqual(stranger.get(listed).data["results"], [])
        own = self.api(self.account_of(self.calista)).get(listed).data["results"]
        self.assertEqual([entry["id"] for entry in own], [row.pk])

    @tag("regression")
    def test_the_storys_gm_opens_the_link_between_an_episode_and_its_scene(self) -> None:
        """Regression for #5693."""
        story = StoryFactory(primary_table=self.table)
        link = EpisodeSceneFactory(
            episode=EpisodeFactory(chapter=ChapterFactory(story=story)), scene=SceneFactory()
        )
        opened = self.api(self.gm_account).get(reverse("episodescene-detail", args=[link.pk]))
        self.assertEqual(opened.status_code, 200, opened.content)
        self.assertEqual(opened.data["scene_id"], link.scene_id)
