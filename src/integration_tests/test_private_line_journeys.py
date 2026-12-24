"""Journeys for who keeps, marks, deletes and hides a line of a scene (#5741).

The scenario is the private supper of ``test_scene_permission_checks_journeys``: Ysmay and Hobb
held it in the cellar, Ysmay wrote one line there, and Wren was never in it.

Expected values come from the issue: a scene that is not public and holds lines is not deleted,
and the refusal says why; a typed command that names a pose by its number reaches only a pose the
player may read; and only the player a line belongs to deletes it or hides it, not whoever plays
the character now.
"""

from __future__ import annotations

from datetime import timedelta

from django.test import tag
from django.urls import reverse
from django.utils import timezone
from evennia.accounts.models import AccountDB
from rest_framework import status

from integration_tests.harness import untouched_post
from integration_tests.test_scene_permission_checks_journeys import (
    YSMAYS_LINE,
    ScenePermissionJourneyCase,
)
from world.beta_reset.services import CONFIRMATION_PHRASE, wipe_pristine_world
from world.magic.factories import ResonanceFactory
from world.magic.models import PoseEndorsement
from world.roster.constants import NPCLoanStatus
from world.roster.factories import NPCLoanFactory, RosterTenureFactory
from world.roster.models import RosterTenure
from world.scenes.constants import InteractionVisibility, ScenePrivacyMode
from world.scenes.factories import InteractionFactory, SceneFactory
from world.scenes.models import (
    Interaction,
    InteractionFavorite,
    InteractionReaction,
    Scene,
)

KEPT = (
    "This scene is not public and holds lines, so it cannot be deleted. "
    "Its privacy is what keeps those lines from other readers."
)


class DeletingAPrivateScene(ScenePermissionJourneyCase):
    """Staff try to delete the supper."""

    def setUp(self) -> None:
        super().setUp()
        self.sign_in_staff()

    def assert_supper_kept(self) -> None:
        assert Scene.objects.filter(pk=self.supper_pk).exists()
        line = Interaction.objects.filter(pk=self.line_pk).values("scene_id", "content").get()
        assert line == {"scene_id": self.supper_pk, "content": YSMAYS_LINE}
        everyones = self.client_for(self.wren_pk).get("/api/interactions/")
        assert YSMAYS_LINE not in [row["content"] for row in everyones.data["results"]]

    @tag("regression")
    def test_the_api_refuses_and_says_why(self) -> None:
        """Regression for #5741. The scene and its line stay as they were."""
        warden = AccountDB.objects.get(username="warden")
        for privacy in (ScenePrivacyMode.PRIVATE, ScenePrivacyMode.EPHEMERAL):
            with self.subTest(privacy=privacy):
                supper = self.supper
                supper.privacy_mode = privacy
                supper.save()

                refused = self.api(warden).delete(f"/api/scenes/{self.supper_pk}/")

                self.assert_supper_kept()
                assert refused.status_code == status.HTTP_409_CONFLICT
                assert refused.data["detail"] == KEPT

    @tag("regression")
    def test_the_admin_page_refuses_and_says_why(self) -> None:
        """Regression for #5741. Confirming the delete changes nothing."""
        page = self.client.post(
            reverse("admin:arxii_scene_delete", args=[self.supper_pk]), {"post": "yes"}
        )

        self.assert_supper_kept()
        self.assertContains(page, KEPT)

    @tag("regression")
    def test_the_admin_bulk_delete_refuses_and_says_why(self) -> None:
        """Regression for #5741. One private scene in the selection stops all of it."""
        market = SceneFactory(room=self.character(self.square_pk), name="Market Day")

        page = self.client.post(
            reverse("admin:arxii_scene_changelist"),
            {
                "action": "delete_selected",
                "_selected_action": [self.supper_pk, market.pk],
                "post": "yes",
            },
        )

        self.assert_supper_kept()
        self.assertContains(page, KEPT)
        assert Scene.objects.filter(pk=market.pk).exists()

    def test_other_scenes_are_still_deleted(self) -> None:
        """A private scene nobody wrote in goes, and so does a public one with lines."""
        warden = AccountDB.objects.get(username="warden")
        silent = SceneFactory(name="Nobody Came", privacy_mode=ScenePrivacyMode.PRIVATE)
        market = SceneFactory(room=self.character(self.square_pk), name="Market Day")
        ysmay = self.character(self.ysmay_pk)
        InteractionFactory(persona=ysmay.sheet_data.primary_persona, scene=market)

        gone = self.api(warden).delete(f"/api/scenes/{silent.pk}/")
        assert gone.status_code == status.HTTP_204_NO_CONTENT
        self.client.post(reverse("admin:arxii_scene_delete", args=[market.pk]), {"post": "yes"})

        assert list(Scene.objects.values_list("pk", flat=True)) == [self.supper_pk]

    def test_the_beta_reset_still_clears_a_private_scene(self) -> None:
        """The reset deletes the lines before the scenes, so nothing refuses it."""
        wipe_pristine_world(
            execute=True, confirm=CONFIRMATION_PHRASE, backup_verified_at=timezone.now()
        )

        assert not Interaction.objects.filter(pk=self.line_pk).exists()
        assert not Scene.objects.filter(pk=self.supper_pk).exists()

    @tag("regression")
    def test_the_admin_page_of_a_line_keeps_it_in_its_private_scene(self) -> None:
        """Regression for #5741. Staff may edit the line, and its scene stays."""
        url = reverse("admin:arxii_interaction_change", args=[self.line_pk])
        form = untouched_post(self.client.get(url))
        form.update({"scene": "", "content": YSMAYS_LINE})

        saved = self.client.post(url, form)

        assert saved.status_code == status.HTTP_302_FOUND, saved.content
        self.assert_supper_kept()


class MarkingALineByItsNumber(ScenePermissionJourneyCase):
    """Ysmay, Hobb and Wren are in a running scene in the square. Ysmay poses twice and marks
    the second pose very private."""

    HIDDEN_POSE = "slips the key into a boot."

    def setUp(self) -> None:
        super().setUp()
        square = self.character(self.square_pk)
        self.ysmay, self.hobb = self.character(self.ysmay_pk), self.character(self.hobb_pk)
        self.wren = self.character(self.wren_pk)
        for character in (self.ysmay, self.hobb):
            character.location = square
        self.telnet(self.ysmay, "scene start")
        self.telnet(self.ysmay, "pose waves.")
        self.telnet(self.ysmay, f"pose {self.HIDDEN_POSE}")
        self.make_private(self.ysmay_pk, self.HIDDEN_POSE)

    def make_private(self, character_pk: int, content: str) -> None:
        line = Interaction.objects.get(content=content)
        marked = self.client_for(character_pk).post(f"/api/interactions/{line.pk}/mark-private/")
        assert marked.status_code == status.HTTP_200_OK, marked.data

    @tag("regression")
    def test_a_very_private_line_is_answered_as_no_such_number(self) -> None:
        """Regression for #5741. Nothing is recorded, and the list leaves the line out."""
        for verb in ("react favorite Ysmay pose={}", "react emoji Ysmay pose={} emoji=:clap:"):
            with self.subTest(verb=verb):
                unreadable = self.telnet(self.hobb, verb.format(2))
                missing = self.telnet(self.hobb, verb.format(9))

                assert not InteractionFavorite.objects.exists()
                assert not InteractionReaction.objects.exists()
                self.assertIn("No visible pose #2 from Ysmay. Available: #1", unreadable)
                assert unreadable == missing.replace("#9", "#2")

        listed = self.telnet(self.hobb, "endorse poses Ysmay")
        self.assertIn("#1: waves.", listed)
        self.assertNotIn(self.HIDDEN_POSE, listed)

    def test_a_readable_line_and_a_whisper_to_the_player_are_still_marked(self) -> None:
        """The one the whisper reached marks it by number; the others in the room do not."""
        self.telnet(self.ysmay, "whisper Wren=Behind the clock.")
        self.make_private(self.wren_pk, "Behind the clock.")

        self.assertIn("Favorited.", self.telnet(self.hobb, "react favorite Ysmay pose=1"))
        self.assertIn("Favorited.", self.telnet(self.wren, "react favorite Ysmay pose=3"))
        self.assertIn("No visible pose #3", self.telnet(self.hobb, "react favorite Ysmay pose=3"))

    def test_a_staff_player_does_not_reach_a_very_private_line_they_heard(self) -> None:
        """Very private admits no staff (#1219), on telnet as on the website."""
        self.telnet(self.ysmay, "whisper Wren=Behind the clock.")
        self.make_private(self.wren_pk, "Behind the clock.")
        self.assertIn("Behind the clock.", self.telnet(self.wren, "endorse poses Ysmay"))

        wrens = self.account_of(self.wren)
        wrens.is_staff = True
        wrens.save()

        self.assertNotIn("Behind the clock.", self.telnet(self.wren, "endorse poses Ysmay"))
        self.assertIn("No visible pose #3", self.telnet(self.wren, "react favorite Ysmay pose=3"))
        assert not InteractionFavorite.objects.exists()

    def test_a_private_scene_lists_its_poses_to_those_in_it(self) -> None:
        """Bram walks in on a private scene: no numbered poses until he has posed there."""
        cellar = self.character(self.cellar_pk)
        bram = self.make_player("Bram", room=self.character(self.square_pk))
        for character in (self.ysmay, self.hobb):
            character.location = cellar
        self.telnet(self.ysmay, "scene start")
        assert Scene.objects.active_for_room(cellar).get().privacy_mode == ScenePrivacyMode.PRIVATE
        self.telnet(self.ysmay, "pose lights a lamp.")
        bram.location = cellar

        outside = self.telnet(bram, "endorse poses Ysmay")
        self.assertIn("No endorseable poses from Ysmay", outside)
        self.telnet(bram, "pose sits down.")
        self.assertIn("lights a lamp.", self.telnet(bram, "endorse poses Ysmay"))

    def test_a_pick_made_before_the_pose_was_hidden_is_still_answered(self) -> None:
        """The number of a pose already picked still names the pick, for the one who made it and
        for the poser."""
        ResonanceFactory(name="Fury")
        self.telnet(self.ysmay, "pose tips a hat.")
        for finish in ("withdraw", "accept"):
            with self.subTest(finish=finish):
                hat = Interaction.objects.get(content="tips a hat.")
                hat.visibility = InteractionVisibility.DEFAULT
                hat.save()
                self.telnet(self.hobb, "endorse pose Ysmay pose=3 resonance=Fury")
                pick = PoseEndorsement.objects.get(interaction=hat)
                assert pick.awaiting_acceptance
                self.make_private(self.ysmay_pk, "tips a hat.")

                if finish == "withdraw":
                    told = self.telnet(self.hobb, "endorse withdraw Ysmay pose=3")
                    self.assertIn("You withdraw your Fury endorsement", told)
                    assert not PoseEndorsement.objects.filter(interaction=hat).exists()
                else:
                    self.telnet(self.ysmay, "endorse accept Hobb pose=3")
                    pick.refresh_from_db()
                    assert not pick.awaiting_acceptance


class ALineAfterItsCharacterChangesHands(ScenePermissionJourneyCase):
    """Ysmay wrote in the market, which is public, and then another player took her up."""

    def setUp(self) -> None:
        super().setUp()
        self.market = SceneFactory(room=self.character(self.square_pk), name="Market Day")
        ysmay = self.character(self.ysmay_pk)
        self.persona = ysmay.sheet_data.primary_persona
        self.first_player = self.account_of(ysmay)
        self.old_line = self.write("sells a lamp.", self.first_player)
        # A line from before the game recorded which account wrote it.
        self.unsigned_line = self.write("sells a chair.", None)
        self.new_player = self.hand_over()

    def write(self, content: str, account: AccountDB | None) -> Interaction:
        return InteractionFactory(
            persona=self.persona, scene=self.market, content=content, writer_account=account
        )

    def tenure_of(self, account: AccountDB) -> RosterTenure:
        return RosterTenure.objects.get(
            player_data__account=account,
            roster_entry__character_sheet_id=self.persona.character_sheet_id,
        )

    def hand_over(self) -> AccountDB:
        old = self.tenure_of(self.first_player)
        old.end_date = timezone.now()
        old.save()
        new = RosterTenureFactory(
            roster_entry=old.roster_entry, start_date=old.end_date + timedelta(microseconds=1)
        )
        return new.player_data.account

    def delete(self, account: AccountDB, line: Interaction):
        return self.api(account).delete(f"/api/interactions/{line.pk}/")

    def hide(self, account: AccountDB, line: Interaction):
        return self.api(account).post(f"/api/interactions/{line.pk}/mark-private/")

    def assert_refused(self, account: AccountDB, line: Interaction) -> None:
        deleted, hidden = self.delete(account, line), self.hide(account, line)

        kept = Interaction.objects.filter(pk=line.pk).values_list("visibility", flat=True)
        assert list(kept) == [InteractionVisibility.DEFAULT]
        assert deleted.status_code == status.HTTP_403_FORBIDDEN
        assert hidden.status_code == status.HTTP_403_FORBIDDEN

    @tag("regression")
    def test_the_new_player_leaves_the_old_lines_alone(self) -> None:
        """Regression for #5741. The lines are the player's who wrote them."""
        for line in (self.old_line, self.unsigned_line):
            with self.subTest(line=line.content):
                self.assert_refused(self.new_player, line)

    def test_the_new_player_deletes_and_hides_their_own(self) -> None:
        for signed in (self.new_player, None):
            with self.subTest(signed=signed):
                line = self.write("sells a clock.", signed)
                hidden = self.hide(self.new_player, line)
                assert hidden.status_code == status.HTTP_200_OK, hidden.data
                line.refresh_from_db()
                assert line.visibility == InteractionVisibility.VERY_PRIVATE

                other = self.write("sells a bell.", signed)
                gone = self.delete(self.new_player, other)
                assert gone.status_code == status.HTTP_204_NO_CONTENT
                assert not Interaction.objects.filter(pk=other.pk).exists()

    @tag("regression")
    def test_a_player_who_returns_leaves_the_lines_written_between(self) -> None:
        """Regression for #5741. A returning player is seated on their first tenure again
        (#2728), so that tenure spans the time somebody else played."""
        between = self.write("sells a mirror.", self.new_player)
        second = self.tenure_of(self.new_player)
        second.end_date = timezone.now()
        second.save()
        first = self.tenure_of(self.first_player)
        first.end_date = None
        first.save()

        self.assert_refused(self.first_player, between)
        assert self.hide(self.first_player, self.old_line).status_code == status.HTTP_200_OK

    def test_the_borrower_of_a_lent_character_deletes_their_own_lines(self) -> None:
        """A borrower plays the character without a tenure on it (#4418)."""
        borrower = self.account_of(self.character(self.wren_pk))
        NPCLoanFactory(
            roster_entry=self.tenure_of(self.new_player).roster_entry,
            borrower=borrower,
            status=NPCLoanStatus.ACTIVE,
        )
        line = self.write("sells a kettle.", borrower)

        self.assert_refused(borrower, self.old_line)
        assert self.delete(borrower, line).status_code == status.HTTP_204_NO_CONTENT
