"""Who may change a GM table and read what its players carry (#5693).

One table, its GM, a seated player, another GM and staff. Each test sends its request through
the real URL as the account that should not get through, then as the one that should.
"""

from django.test import TestCase, tag
from django.urls import reverse
from django.utils import timezone
from evennia.accounts.models import AccountDB
from rest_framework.test import APIClient

from evennia_extensions.factories import AccountFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.character_sheets.models import CharacterSheet
from world.gm.constants import TableRequestKind
from world.gm.factories import GMProfileFactory, GMRosterInviteFactory, GMTableFactory
from world.gm.models import GMTable, GMTableMembership, TableUpdateRequest
from world.gm.services import join_table, leave_table
from world.roster.factories import RosterEntryFactory, RosterTenureFactory
from world.scenes.constants import PersonaType
from world.scenes.factories import PersonaFactory
from world.secrets.factories import SecretFactory
from world.secrets.models import Secret
from world.stories.constants import StoryGMOfferStatus, StoryOwner
from world.stories.factories import StoryFactory, StoryGMOfferFactory
from world.stories.models import Story, StoryGMOffer
from world.stories.services.tables import accept_story_offer
from world.stories.tests.played_by import play_as


class TableAccessTests(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.gm = AccountFactory()
        cls.gm_profile = GMProfileFactory(account=cls.gm)
        cls.table = GMTableFactory(gm=cls.gm_profile, name="The Lantern")
        cls.other_gm = AccountFactory()
        cls.other_gm_profile = GMProfileFactory(account=cls.other_gm)
        cls.staff = AccountFactory(is_staff=True)
        cls.player = AccountFactory()
        cls.sheet = CharacterSheetFactory()
        cls.entry = play_as(cls.player, cls.sheet, select=True)
        cls.second_player = AccountFactory()
        cls.second_sheet = CharacterSheetFactory()
        play_as(cls.second_player, cls.second_sheet, select=True)

    def api(self, account: AccountDB) -> APIClient:
        client = APIClient()
        client.force_authenticate(user=account)
        return client

    def seat(self, sheet: CharacterSheet) -> GMTableMembership:
        return join_table(self.table, sheet.primary_persona)

    def hooks_url(self) -> str:
        return reverse("gm:gm-table-player-hooks", args=[self.table.pk, self.sheet.pk])

    # --- the table ---------------------------------------------------------------

    @tag("regression")
    def test_only_a_gm_opens_a_table_and_it_is_their_own(self) -> None:
        """Regression for #5693."""
        url = reverse("gm:gm-table-list")
        body = {"gm": self.gm_profile.pk, "name": "The Borrowed Table", "description": ""}
        self.assertEqual(self.api(self.player).post(url, body, format="json").status_code, 403)
        self.assertFalse(GMTable.objects.filter(name="The Borrowed Table").exists())

        response = self.api(self.other_gm).post(url, body, format="json")
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(response.data["gm"], self.other_gm_profile.pk)

    @tag("regression")
    def test_only_its_gm_or_staff_changes_a_table_and_nobody_reassigns_it_here(self) -> None:
        """Regression for #5693."""
        self.seat(self.sheet)
        url = reverse("gm:gm-table-detail", args=[self.table.pk])
        self.assertEqual(
            self.api(self.player).patch(url, {"name": "Mine"}, format="json").status_code, 403
        )

        response = self.api(self.gm).patch(
            url, {"name": "The Lamp", "gm": self.other_gm_profile.pk}, format="json"
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.data["name"], "The Lamp")
        self.assertEqual(response.data["gm"], self.gm_profile.pk)
        self.assertEqual(
            self.api(self.staff).patch(url, {"name": "Lit"}, format="json").status_code, 200
        )

    @tag("regression")
    def test_only_staff_deletes_a_table(self) -> None:
        """Regression for #5693."""
        self.seat(self.sheet)
        url = reverse("gm:gm-table-detail", args=[self.table.pk])
        self.assertEqual(self.api(self.player).delete(url).status_code, 403)
        self.assertEqual(self.api(self.gm).delete(url).status_code, 403)
        self.assertTrue(GMTable.objects.filter(pk=self.table.pk).exists())
        self.assertEqual(self.api(self.staff).delete(url).status_code, 204)

    # --- its members ---------------------------------------------------------------

    @tag("regression")
    def test_only_the_tables_gm_or_staff_adds_a_member(self) -> None:
        """Regression for #5693."""
        url = reverse("gm:gm-table-membership-list")
        body = {"table": self.table.pk, "persona": self.sheet.primary_persona.pk}
        self.assertEqual(self.api(self.player).post(url, body, format="json").status_code, 403)
        self.assertEqual(self.api(self.other_gm).post(url, body, format="json").status_code, 400)
        self.assertFalse(GMTableMembership.objects.filter(table=self.table).exists())

        self.assertEqual(self.api(self.gm).post(url, body, format="json").status_code, 201)
        body["persona"] = self.second_sheet.primary_persona.pk
        self.assertEqual(self.api(self.staff).post(url, body, format="json").status_code, 201)

    @tag("regression")
    def test_a_membership_is_never_changed_only_ended(self) -> None:
        """Regression for #5693."""
        membership = self.seat(self.sheet)
        url = reverse("gm:gm-table-membership-detail", args=[membership.pk])
        response = self.api(self.gm).patch(
            url, {"persona": self.second_sheet.primary_persona.pk}, format="json"
        )
        self.assertEqual(response.status_code, 405)
        membership.refresh_from_db()
        self.assertEqual(membership.persona_id, self.sheet.primary_persona.pk)

    @tag("regression")
    def test_a_member_is_removed_by_the_gm_staff_or_their_own_player(self) -> None:
        """Regression for #5693."""
        self.seat(self.second_sheet)
        for account, allowed in (
            (self.second_player, False),
            (self.player, True),
            (self.gm, True),
            (self.staff, True),
        ):
            with self.subTest(account=account.username):
                membership = self.seat(self.sheet)
                url = reverse("gm:gm-table-membership-detail", args=[membership.pk])
                response = self.api(account).delete(url)
                self.assertEqual(response.status_code, 204 if allowed else 403)
                membership.refresh_from_db()
                self.assertEqual(membership.left_at is not None, allowed)

    # --- a player's hooks --------------------------------------------------------------

    @tag("regression")
    def test_hooks_stay_closed_until_the_player_agrees_to_this_gm(self) -> None:
        """Regression for #5693."""
        SecretFactory(subject_sheet=self.sheet, content="Dreams that tell.")
        self.seat(self.sheet)
        gm = self.api(self.gm)
        self.assertEqual(gm.get(self.hooks_url()).status_code, 403)
        response = gm.post(self.hooks_url(), {"content": "A debt."}, format="json")
        self.assertEqual(response.status_code, 403)
        self.assertEqual(Secret.objects.filter(subject_sheet=self.sheet).count(), 1)
        self.assertEqual(self.api(self.staff).get(self.hooks_url()).status_code, 200)

    def test_an_accepted_story_opens_the_hooks_until_the_player_takes_it_back(self) -> None:
        self.seat(self.sheet)
        story = StoryFactory(
            owner=StoryOwner.CHARACTER, character_sheet=self.sheet, primary_table=self.table
        )
        offer = StoryGMOfferFactory(
            story=story,
            offered_to=self.gm_profile,
            offered_by_account=self.player,
            status=StoryGMOfferStatus.PENDING,
        )
        gm = self.api(self.gm)
        self.assertEqual(gm.get(self.hooks_url()).status_code, 403)
        offer.status = StoryGMOfferStatus.ACCEPTED
        offer.save()
        self.assertEqual(gm.get(self.hooks_url()).status_code, 200)
        story.primary_table = None
        story.save()
        self.assertEqual(gm.get(self.hooks_url()).status_code, 403)

    def test_a_claimed_invite_opens_the_hooks(self) -> None:
        self.seat(self.sheet)
        invite = GMRosterInviteFactory(roster_entry=self.entry, created_by=self.gm_profile)
        gm = self.api(self.gm)
        self.assertEqual(gm.get(self.hooks_url()).status_code, 403)
        invite.claimed_by = self.player
        invite.claimed_at = timezone.now()
        invite.save()
        self.assertEqual(gm.get(self.hooks_url()).status_code, 200)

    def test_a_request_to_the_table_opens_the_hooks_for_that_seat_and_player_alone(self) -> None:
        membership = self.seat(self.sheet)
        TableUpdateRequest.objects.create(
            membership=membership, kind=TableRequestKind.PROFILE_TEXT, player_reasoning="It fits."
        )
        gm = self.api(self.gm)
        self.assertEqual(gm.get(self.hooks_url()).status_code, 200)

        leave_table(membership)
        fresh = self.seat(self.sheet)
        self.assertEqual(gm.get(self.hooks_url()).status_code, 403)

        TableUpdateRequest.objects.create(
            membership=fresh, kind=TableRequestKind.PROFILE_TEXT, player_reasoning="It still fits."
        )
        self.assertEqual(gm.get(self.hooks_url()).status_code, 200)
        tenure = self.entry.current_tenure
        tenure.end_date = timezone.now()
        tenure.save()
        play_as(self.second_player, self.sheet)
        self.assertEqual(gm.get(self.hooks_url()).status_code, 403)

    def test_a_gm_never_reads_the_hooks_of_a_character_they_play(self) -> None:
        own_sheet = CharacterSheetFactory()
        play_as(self.gm, own_sheet)
        membership = self.seat(own_sheet)
        TableUpdateRequest.objects.create(
            membership=membership, kind=TableRequestKind.PROFILE_TEXT, player_reasoning="It fits."
        )
        url = reverse("gm:gm-table-player-hooks", args=[self.table.pk, own_sheet.pk])
        self.assertEqual(self.api(self.gm).get(url).status_code, 403)

    @tag("regression")
    def test_leaving_the_table_ends_the_agreement_even_when_the_gm_seats_them_again(self) -> None:
        """Regression for #5693. A claimed invite counts until the player leaves."""
        membership = self.seat(self.sheet)
        GMRosterInviteFactory(
            roster_entry=self.entry,
            created_by=self.gm_profile,
            claimed_by=self.player,
            claimed_at=timezone.now(),
        )
        gm = self.api(self.gm)
        self.assertEqual(gm.get(self.hooks_url()).status_code, 200)
        leave_url = reverse("gm:gm-table-membership-detail", args=[membership.pk])
        self.assertEqual(self.api(self.player).delete(leave_url).status_code, 204)

        body = {"table": self.table.pk, "persona": self.sheet.primary_persona.pk}
        response = gm.post(reverse("gm:gm-table-membership-list"), body, format="json")
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(gm.get(self.hooks_url()).status_code, 403)

    @tag("regression")
    def test_a_story_taken_back_stays_no_agreement_when_the_gm_takes_it_again(self) -> None:
        """Regression for #5693. Only a new offer from the player opens the hooks again."""
        self.seat(self.sheet)
        story = StoryFactory(owner=StoryOwner.CHARACTER, character_sheet=self.sheet)
        gm = self.api(self.gm)
        accept_story_offer(offer=self.offer(story))
        self.assertEqual(gm.get(self.hooks_url()).status_code, 200)

        detach = reverse("story-detach-from-table", args=[story.pk])
        self.assertEqual(self.api(self.player).post(detach).status_code, 200)
        self.assertEqual(gm.get(self.hooks_url()).status_code, 403)
        assign = reverse("story-assign-to-table", args=[story.pk])
        gm.post(assign, {"table": self.table.pk}, format="json")
        self.assertEqual(gm.get(self.hooks_url()).status_code, 403)

        self.api(self.player).post(detach)
        accept_story_offer(offer=self.offer(story))
        self.assertEqual(gm.get(self.hooks_url()).status_code, 200)

    @tag("regression")
    def test_a_story_the_gm_gave_up_opens_nothing_when_the_gm_takes_it_again(self) -> None:
        """Regression for #5693. Giving a story up withdraws the offer that brought it."""
        self.seat(self.sheet)
        story = StoryFactory(owner=StoryOwner.CHARACTER, character_sheet=self.sheet)
        gm = self.api(self.gm)
        accept_story_offer(offer=self.offer(story))
        self.assertEqual(gm.get(self.hooks_url()).status_code, 200)

        surrendered = gm.post(reverse("story-surrender", args=[story.pk]))
        self.assertEqual(surrendered.status_code, 200, surrendered.content)
        self.assertEqual(gm.get(self.hooks_url()).status_code, 403)
        assign = reverse("story-assign-to-table", args=[story.pk])
        taken = gm.post(assign, {"table": self.table.pk}, format="json")
        self.assertEqual(taken.status_code, 200, taken.content)
        self.assertEqual(gm.get(self.hooks_url()).status_code, 403)

        gm.post(reverse("story-surrender", args=[story.pk]))
        accept_story_offer(offer=self.offer(story))
        self.assertEqual(gm.get(self.hooks_url()).status_code, 200)

    def offer(self, story: Story) -> StoryGMOffer:
        return StoryGMOfferFactory(
            story=story, offered_to=self.gm_profile, offered_by_account=self.player
        )

    @tag("regression")
    def test_a_character_made_for_the_table_opens_before_and_after_someone_plays_it(self) -> None:
        """Regression for #5693."""
        made = CharacterSheetFactory()
        entry = RosterEntryFactory(character_sheet=made, created_for_table=self.table)
        self.seat(made)
        url = reverse("gm:gm-table-player-hooks", args=[self.table.pk, made.pk])
        self.assertEqual(self.api(self.gm).get(url).status_code, 200)
        RosterTenureFactory(roster_entry=entry, player_data=self.second_player.player_data)
        self.assertEqual(self.api(self.gm).get(url).status_code, 200)

    @tag("regression")
    def test_the_refusal_does_not_say_which_character_sits_at_the_table(self) -> None:
        """Regression for #5693. A masked member and a character elsewhere answer alike."""
        mask = PersonaFactory(character_sheet=self.sheet, persona_type=PersonaType.ESTABLISHED)
        join_table(self.table, mask)
        gm = self.api(self.gm)
        seated = gm.get(self.hooks_url())
        elsewhere = gm.get(
            reverse("gm:gm-table-player-hooks", args=[self.table.pk, self.second_sheet.pk])
        )
        self.assertEqual(seated.status_code, 403)
        self.assertEqual((elsewhere.status_code, elsewhere.data), (403, seated.data))

    @tag("regression")
    def test_a_masked_members_character_stays_unnamed_until_the_player_agrees(self) -> None:
        """Regression for #5693."""
        mask = PersonaFactory(character_sheet=self.sheet, persona_type=PersonaType.ESTABLISHED)
        membership = join_table(self.table, mask)
        url = reverse("gm:gm-table-membership-detail", args=[membership.pk])
        gm = self.api(self.gm)
        self.assertIsNone(gm.get(url).data["character_sheet"])
        TableUpdateRequest.objects.create(
            membership=membership, kind=TableRequestKind.PROFILE_TEXT, player_reasoning="It fits."
        )
        self.assertEqual(gm.get(url).data["character_sheet"], self.sheet.pk)
