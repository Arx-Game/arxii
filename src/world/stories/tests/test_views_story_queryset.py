"""Tests for StoryViewSet.get_queryset() — Phase 5 Task 1.3 tightening.

Verifies the queryset scoping rules added in Wave 1:
- Staff see all stories.
- GM (table owner) sees all stories at their tables.
- CHARACTER-owned: visible to the character sheet's owner.
- Active StoryParticipation: visible to participants.
- Owned stories (M2M): visible to owners.
- GLOBAL owner: no rule of its own; a private one is listed for whoever takes part (#5788).
- PUBLIC privacy: visible to any authenticated user (for apply-to-participate).
- GROUP owner + no membership: not enumerable by non-members.
"""

from django.test import tag
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from evennia_extensions.factories import AccountFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.gm.factories import GMProfileFactory, GMTableFactory
from world.scenes.factories import PersonaFactory
from world.stories.constants import StoryOwner
from world.stories.factories import (
    StoryFactory,
    StoryParticipationFactory,
)
from world.stories.tests.played_by import play_as
from world.stories.types import StoryPrivacy


def _sheet_for_account(account):
    """Create a CharacterSheet that account plays and has selected."""
    sheet = CharacterSheetFactory()
    play_as(account, sheet, select=True)
    return sheet


def _persona_for_account(account):
    """Create a Persona linked to account via character_sheet -> character -> db_account."""
    sheet = _sheet_for_account(account)
    return PersonaFactory(character_sheet=sheet), sheet.character


class StoryQuerysetScopeTest(APITestCase):
    """Verify Phase 5 Task 1.3 queryset rules for StoryViewSet."""

    @classmethod
    def setUpTestData(cls):
        # --- accounts ----------------------------------------------------------
        cls.staff = AccountFactory(is_staff=True)

        cls.gm_account = AccountFactory()
        cls.gm_profile = GMProfileFactory(account=cls.gm_account)
        cls.gm_table = GMTableFactory(gm=cls.gm_profile)

        cls.owner_account = AccountFactory()

        cls.participant_account = AccountFactory()
        cls.participant_char = CharacterSheetFactory().character
        play_as(cls.participant_account, cls.participant_char.sheet_data, select=True)

        cls.character_owner_account = AccountFactory()
        cls.character_owner_sheet = _sheet_for_account(cls.character_owner_account)

        cls.outsider_account = AccountFactory()

        # --- stories -----------------------------------------------------------

        # Story at GM's table
        cls.table_story = StoryFactory(primary_table=cls.gm_table)

        # CHARACTER-owned story owned via character_sheet
        cls.character_story = StoryFactory(
            owner=StoryOwner.CHARACTER,
            character_sheet=cls.character_owner_sheet,
            privacy=StoryPrivacy.PRIVATE,  # private — only visible via character_sheet path
        )

        # Story with a participant
        cls.participant_story = StoryFactory(privacy=StoryPrivacy.PRIVATE)
        cls.participation = StoryParticipationFactory(
            story=cls.participant_story,
            character=cls.participant_char.sheet_data,
            is_active=True,
        )

        # Story owned via M2M
        cls.owned_story = StoryFactory(
            owners=[cls.owner_account],
            privacy=StoryPrivacy.PRIVATE,
        )

        # GLOBAL-owned story
        cls.global_story = StoryFactory(
            owner=StoryOwner.GLOBAL,
            privacy=StoryPrivacy.PRIVATE,
        )

        # PUBLIC-privacy story (allows apply-to-participate from any user)
        cls.public_story = StoryFactory(privacy=StoryPrivacy.PUBLIC)

        # GROUP story that nobody in our test has membership for
        cls.group_story = StoryFactory(
            owner=StoryOwner.GROUP,
            privacy=StoryPrivacy.PRIVATE,
        )

    def _ids(self, account):
        self.client.force_authenticate(user=account)
        resp = self.client.get(reverse("story-list"))
        assert resp.status_code == status.HTTP_200_OK
        return {item["id"] for item in resp.data["results"]}

    # --- staff ----------------------------------------------------------------

    def test_staff_sees_all_stories(self):
        ids = self._ids(self.staff)
        for story in [
            self.table_story,
            self.character_story,
            self.participant_story,
            self.owned_story,
            self.global_story,
            self.public_story,
            self.group_story,
        ]:
            assert story.pk in ids, f"Staff should see story {story.pk}"

    # --- GM (table owner) -----------------------------------------------------

    def test_gm_sees_stories_at_their_table(self):
        ids = self._ids(self.gm_account)
        assert self.table_story.pk in ids

    def test_gm_cannot_see_private_story_at_another_gms_table(self):
        other_gm = GMProfileFactory()
        other_table = GMTableFactory(gm=other_gm)
        private_story = StoryFactory(
            privacy=StoryPrivacy.PRIVATE,
            primary_table=other_table,
        )
        ids = self._ids(self.gm_account)
        # GM should NOT see a private story at someone else's table
        assert private_story.pk not in ids

    # --- CHARACTER-owned via character_sheet ----------------------------------

    def test_character_owner_sees_their_character_story(self):
        ids = self._ids(self.character_owner_account)
        assert self.character_story.pk in ids

    def test_outsider_cannot_see_private_character_story(self):
        ids = self._ids(self.outsider_account)
        assert self.character_story.pk not in ids

    # --- StoryParticipation ---------------------------------------------------

    def test_participant_sees_their_story(self):
        ids = self._ids(self.participant_account)
        assert self.participant_story.pk in ids

    def test_outsider_cannot_see_private_participant_story(self):
        ids = self._ids(self.outsider_account)
        assert self.participant_story.pk not in ids

    # --- Story.owners M2M -----------------------------------------------------

    def test_owner_sees_their_private_story(self):
        ids = self._ids(self.owner_account)
        assert self.owned_story.pk in ids

    def test_outsider_cannot_see_private_owned_story(self):
        ids = self._ids(self.outsider_account)
        assert self.owned_story.pk not in ids

    # --- GLOBAL owner ---------------------------------------------------------

    @tag("regression")
    def test_a_world_story_follows_its_privacy(self):
        """Regression for #5788. The list named private stories whose page refuses the reader."""
        public_world_story = StoryFactory(owner=StoryOwner.GLOBAL, privacy=StoryPrivacy.PUBLIC)
        StoryParticipationFactory(
            story=self.global_story, character=self.participant_char.sheet_data, is_active=True
        )
        for account, listed in (
            (self.outsider_account, {public_world_story.pk}),
            (self.participant_account, {public_world_story.pk, self.global_story.pk}),
        ):
            ids = self._ids(account)
            assert ids & {public_world_story.pk, self.global_story.pk} == listed
            opened = self.client.get(reverse("story-detail", args=[self.global_story.pk]))
            assert (opened.status_code == status.HTTP_200_OK) == (self.global_story.pk in ids)

    # --- PUBLIC privacy -------------------------------------------------------

    def test_any_user_sees_public_story(self):
        """PUBLIC-privacy stories are visible to allow apply-to-participate."""
        ids = self._ids(self.outsider_account)
        assert self.public_story.pk in ids

    # --- GROUP owner, no membership -------------------------------------------

    def test_non_member_cannot_see_private_group_story(self):
        """Non-participants cannot enumerate GROUP-owned private stories."""
        ids = self._ids(self.outsider_account)
        assert self.group_story.pk not in ids

    def test_lead_gm_can_see_group_story_at_their_table(self):
        """Lead GM can enumerate GROUP stories at their table."""
        group_table_story = StoryFactory(
            owner=StoryOwner.GROUP,
            privacy=StoryPrivacy.PRIVATE,
            primary_table=self.gm_table,
        )
        ids = self._ids(self.gm_account)
        assert group_table_story.pk in ids


class StoryQuerysetCharacterScopeTest(APITestCase):
    """The story list follows the selected character, not the account (#5288)."""

    @classmethod
    def setUpTestData(cls):
        cls.account = AccountFactory()
        cls.first_sheet = CharacterSheetFactory()
        cls.second_sheet = CharacterSheetFactory()
        # Nobody is puppeting the first character. The account is logged in as the second.
        second_character = cls.second_sheet.character
        second_character.db_account = cls.account
        second_character.save()
        cls.first_entry = play_as(cls.account, cls.first_sheet, select=True)
        cls.second_entry = play_as(cls.account, cls.second_sheet)
        cls.first_story = StoryFactory(privacy=StoryPrivacy.PRIVATE)
        StoryParticipationFactory(story=cls.first_story, character=cls.first_sheet, is_active=True)
        cls.second_story = StoryFactory(privacy=StoryPrivacy.PRIVATE)
        StoryParticipationFactory(
            story=cls.second_story, character=cls.second_sheet, is_active=True
        )

    def _ids(self):
        self.client.force_authenticate(user=self.account)
        response = self.client.get(reverse("story-list"))
        assert response.status_code == status.HTTP_200_OK
        return {item["id"] for item in response.data["results"]}

    @tag("regression")
    def test_logged_out_selected_character_keeps_its_story(self):
        """Regression for #5288. A character nobody is puppeting still sees its story."""
        assert self.first_sheet.character.db_account is None
        assert self.first_story.pk in self._ids()

    @tag("regression")
    def test_other_character_on_the_account_is_not_merged(self):
        """Regression for #5288. A second character's private story is not listed."""
        assert self.second_story.pk not in self._ids()
