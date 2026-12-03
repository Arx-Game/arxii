"""API tests for the read-only NPCAsset endpoint (#1872, #3561)."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

from django.test import tag
from evennia.utils.test_resources import EvenniaTestCase
from rest_framework.test import APIClient

from evennia_extensions.factories import AccountFactory
from world.assets.factories import NPCAssetFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.gm.constants import GMLevel
from world.gm.factories import GMProfileFactory, GMTableFactory
from world.roster.factories import RosterEntryFactory, RosterTenureFactory
from world.roster.services.selection import set_selected_entry
from world.scenes.factories import PersonaFactory
from world.stories.factories import StoryFactory, StoryParticipationFactory
from world.stories.tests.played_by import play_as


class NPCAssetViewSetTests(EvenniaTestCase):
    def setUp(self) -> None:
        self.sheet = CharacterSheetFactory()
        self.entry = RosterEntryFactory(character_sheet=self.sheet)
        # RosterEntryFactory doesn't auto-create a tenure — first_tenure needs
        # an explicit player_number=1 RosterTenure to resolve.
        self.tenure = RosterTenureFactory(roster_entry=self.entry, player_number=1)
        self.account = self.tenure.player_data.account
        set_selected_entry(self.tenure.player_data, self.tenure.roster_entry)
        self.client = APIClient()
        self.client.force_authenticate(user=self.account)

    def test_list_scoped_to_own_persona(self) -> None:
        mine = NPCAssetFactory(promoter_persona=self.sheet.primary_persona)
        NPCAssetFactory()  # someone else's — must not appear
        response = self.client.get("/api/assets/")
        self.assertEqual(response.status_code, 200)
        ids = [row["id"] for row in response.data["results"]]
        self.assertEqual(ids, [mine.pk])

    @tag("regression")
    def test_list_uses_selected_character_not_first_of_account(self) -> None:
        """Regression for #5288. An account that plays two characters sees the assets of
        the one it has selected, even when the other holds the older tenure."""
        account = AccountFactory()
        first_sheet = CharacterSheetFactory()
        selected_sheet = CharacterSheetFactory()
        play_as(account, first_sheet)
        play_as(account, selected_sheet, select=True)
        NPCAssetFactory(promoter_persona=first_sheet.primary_persona)
        mine = NPCAssetFactory(promoter_persona=selected_sheet.primary_persona)
        client = APIClient()
        client.force_authenticate(user=account)

        response = client.get("/api/assets/")

        self.assertEqual(response.status_code, 200)
        self.assertEqual([row["id"] for row in response.data["results"]], [mine.pk])

    @patch("actions.registry.get_action")
    def test_introduce_uses_selected_character(self, get_action) -> None:
        """Introduce passes the selected character, not Account.puppet's list."""
        action = MagicMock()
        action.run.return_value = MagicMock(success=True, message="Introduced.")
        get_action.return_value = action

        response = self.client.post(
            "/api/assets/introduce/",
            {"asset_id": 1, "ally_persona_id": 2},
            format="json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(action.run.call_args.kwargs["actor"].pk, self.sheet.character.pk)

    def test_introduce_without_selection_returns_400(self) -> None:
        set_selected_entry(self.tenure.player_data, None)

        response = self.client.post(
            "/api/assets/introduce/",
            {"asset_id": 1, "ally_persona_id": 2},
            format="json",
        )

        self.assertEqual(response.status_code, 400)

    def test_unauthenticated_rejected(self) -> None:
        # DRF returns 403, not 401, here: SessionAuthentication is the only
        # authenticator configured (REST_FRAMEWORK.DEFAULT_AUTHENTICATION_CLASSES)
        # and its authenticate_header() returns None, so there's no
        # WWW-Authenticate challenge to trigger a 401 — matches
        # world.companions.tests.test_views's identical test_unauthenticated_is_denied.
        self.client.force_authenticate(user=None)
        response = self.client.get("/api/assets/")
        self.assertEqual(response.status_code, 403)

    def test_staff_sees_every_asset(self) -> None:
        self.account.is_staff = True
        self.account.save()
        NPCAssetFactory(promoter_persona=self.sheet.primary_persona)
        elsewhere = NPCAssetFactory()

        response = self.client.get("/api/assets/")
        self.assertEqual(response.status_code, 200)
        ids = {row["id"] for row in response.data["results"]}
        self.assertIn(elsewhere.pk, ids)

    def test_non_gm_name_search_still_scoped_to_own_persona(self) -> None:
        mine = NPCAssetFactory(promoter_persona=self.sheet.primary_persona)
        NPCAssetFactory()  # someone else's, matching name search too

        response = self.client.get(f"/api/assets/?name={mine.asset_persona.name}")
        self.assertEqual(response.status_code, 200)
        ids = [row["id"] for row in response.data["results"]]
        self.assertEqual(ids, [mine.pk])

    def test_lead_gm_sees_asset_of_a_participant_in_their_led_story(self) -> None:
        """#3561 (review fix) - a non-staff GM's search scope is assets
        promoted by a character participating in a story that GM LEADS
        (Story.primary_table.gm == this GM's profile), not every asset in
        the game.
        """
        gm_profile = GMProfileFactory(account=self.account)
        table = GMTableFactory(gm=gm_profile)
        story = StoryFactory(primary_table=table)
        participant_sheet = CharacterSheetFactory()
        StoryParticipationFactory(story=story, character=participant_sheet)

        theirs = NPCAssetFactory(
            promoter_persona=participant_sheet.primary_persona,
            asset_persona=PersonaFactory(name="Quiet Informant"),
        )

        response = self.client.get("/api/assets/?name=quiet")
        self.assertEqual(response.status_code, 200)
        ids = [row["id"] for row in response.data["results"]]
        self.assertEqual(ids, [theirs.pk])

    def test_lead_gm_does_not_see_asset_of_a_participant_in_another_story(self) -> None:
        """The privacy leak this test replaces: a GM who leads story S must
        not see an asset of a character who participates only in story T.
        """
        gm_profile = GMProfileFactory(account=self.account)
        table = GMTableFactory(gm=gm_profile)
        StoryFactory(primary_table=table)  # the story this GM leads - no participants

        other_story = StoryFactory()  # a story this GM does NOT lead
        other_sheet = CharacterSheetFactory()
        StoryParticipationFactory(story=other_story, character=other_sheet)
        NPCAssetFactory(
            promoter_persona=other_sheet.primary_persona,
            asset_persona=PersonaFactory(name="Loud Bruiser"),
        )

        response = self.client.get("/api/assets/?name=loud")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["results"], [])

    def test_junior_gm_who_leads_no_story_sees_only_own_assets(self) -> None:
        GMProfileFactory(account=self.account, level=GMLevel.JUNIOR)
        mine = NPCAssetFactory(promoter_persona=self.sheet.primary_persona)

        other_sheet = CharacterSheetFactory()
        other_story = StoryFactory()
        StoryParticipationFactory(story=other_story, character=other_sheet)
        NPCAssetFactory(promoter_persona=other_sheet.primary_persona)  # not led, not mine

        response = self.client.get("/api/assets/")
        self.assertEqual(response.status_code, 200)
        ids = [row["id"] for row in response.data["results"]]
        self.assertEqual(ids, [mine.pk])
