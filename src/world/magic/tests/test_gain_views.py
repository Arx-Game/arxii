"""API view tests for Spec C pose endorsement."""

from django.test import TestCase
from rest_framework.test import APITestCase


class PoseEndorsementViewTests(APITestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        from world.character_sheets.factories import CharacterSheetFactory
        from world.magic.factories import (
            CharacterResonanceFactory,
            ResonanceFactory,
        )
        from world.roster.factories import RosterTenureFactory
        from world.scenes.factories import (
            InteractionFactory,
            SceneFactory,
            SceneParticipationFactory,
        )

        cls.CharacterSheetFactory = CharacterSheetFactory
        cls.CharacterResonanceFactory = CharacterResonanceFactory
        cls.ResonanceFactory = ResonanceFactory
        cls.RosterTenureFactory = RosterTenureFactory
        cls.InteractionFactory = InteractionFactory
        cls.SceneFactory = SceneFactory
        cls.SceneParticipationFactory = SceneParticipationFactory

    def _endorser_scenario(self):
        """Build endorser (with tenure/account) + endorsee + interaction + scene."""
        from world.magic.services.gain import account_for_sheet

        endorser_tenure = self.RosterTenureFactory()
        endorser_sheet = endorser_tenure.roster_entry.character_sheet
        endorsee_tenure = self.RosterTenureFactory()
        endorsee_sheet = endorsee_tenure.roster_entry.character_sheet

        scene = self.SceneFactory()
        endorser_account = account_for_sheet(endorser_sheet)
        self.SceneParticipationFactory(scene=scene, account=endorser_account)

        resonance = self.ResonanceFactory()
        self.CharacterResonanceFactory(character_sheet=endorsee_sheet, resonance=resonance)
        interaction = self.InteractionFactory(scene=scene, persona=endorsee_sheet.primary_persona)
        return endorser_sheet, endorsee_sheet, scene, interaction, resonance, endorser_account

    def test_create_happy_path(self) -> None:
        from world.magic.models import PoseEndorsement

        endorser, _, _, interaction, resonance, account = self._endorser_scenario()
        self.client.force_authenticate(user=account)

        response = self.client.post(
            "/api/magic/pose-endorsements/",
            data={
                "interaction": interaction.pk,
                "resonance": resonance.pk,
            },
            format="json",
            HTTP_X_CHARACTER_ID=str(endorser.pk),
        )
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(PoseEndorsement.objects.count(), 1)

    def test_create_validation_error_returns_400(self) -> None:
        """Whisper interaction should return 400 with user_message."""
        from world.scenes.constants import InteractionMode

        endorser, _, _, interaction, resonance, account = self._endorser_scenario()
        interaction.mode = InteractionMode.WHISPER
        interaction.save(update_fields=["mode"])
        self.client.force_authenticate(user=account)

        response = self.client.post(
            "/api/magic/pose-endorsements/",
            data={
                "interaction": interaction.pk,
                "resonance": resonance.pk,
            },
            format="json",
            HTTP_X_CHARACTER_ID=str(endorser.pk),
        )
        self.assertEqual(response.status_code, 400)

    def test_delete_unsettled_returns_204(self) -> None:
        from world.magic.services.gain import create_pose_endorsement

        endorser, _, _, interaction, resonance, account = self._endorser_scenario()
        endorsement = create_pose_endorsement(endorser, interaction, resonance)
        self.client.force_authenticate(user=account)

        response = self.client.delete(f"/api/magic/pose-endorsements/{endorsement.pk}/")
        self.assertEqual(response.status_code, 204)

    def test_delete_settled_returns_404(self) -> None:
        from django.utils import timezone

        from world.magic.services.gain import create_pose_endorsement

        endorser, _, _, interaction, resonance, account = self._endorser_scenario()
        endorsement = create_pose_endorsement(endorser, interaction, resonance)
        endorsement.settled_at = timezone.now()
        endorsement.granted_amount = 4
        endorsement.save(update_fields=["settled_at", "granted_amount"])
        self.client.force_authenticate(user=account)

        response = self.client.delete(f"/api/magic/pose-endorsements/{endorsement.pk}/")
        self.assertEqual(response.status_code, 404)

    def test_unauthenticated_returns_401_or_403(self) -> None:
        _, _, _, interaction, resonance, _ = self._endorser_scenario()

        response = self.client.post(
            "/api/magic/pose-endorsements/",
            data={"interaction": interaction.pk, "resonance": resonance.pk},
            format="json",
        )
        self.assertIn(response.status_code, (401, 403))


class SceneEntryEndorsementViewTests(APITestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        from world.character_sheets.factories import CharacterSheetFactory
        from world.magic.factories import (
            CharacterResonanceFactory,
            ResonanceFactory,
        )
        from world.roster.factories import RosterTenureFactory
        from world.scenes.factories import (
            InteractionFactory,
            SceneFactory,
            SceneParticipationFactory,
        )

        cls.CharacterSheetFactory = CharacterSheetFactory
        cls.CharacterResonanceFactory = CharacterResonanceFactory
        cls.ResonanceFactory = ResonanceFactory
        cls.RosterTenureFactory = RosterTenureFactory
        cls.InteractionFactory = InteractionFactory
        cls.SceneFactory = SceneFactory
        cls.SceneParticipationFactory = SceneParticipationFactory

    def _scenario(self):
        """Build endorser + endorsee + scene + entry interaction + claimed resonance."""
        from world.magic.services.gain import account_for_sheet
        from world.scenes.constants import PoseKind

        endorser_tenure = self.RosterTenureFactory()
        endorser_sheet = endorser_tenure.roster_entry.character_sheet
        endorsee_tenure = self.RosterTenureFactory()
        endorsee_sheet = endorsee_tenure.roster_entry.character_sheet

        scene = self.SceneFactory()
        endorser_account = account_for_sheet(endorser_sheet)
        self.SceneParticipationFactory(scene=scene, account=endorser_account)

        resonance = self.ResonanceFactory()
        self.CharacterResonanceFactory(character_sheet=endorsee_sheet, resonance=resonance)

        self.InteractionFactory(
            scene=scene,
            persona=endorsee_sheet.primary_persona,
            pose_kind=PoseKind.ENTRY,
        )

        return endorser_sheet, endorsee_sheet, scene, resonance, endorser_account

    def test_create_happy_path(self) -> None:
        from world.magic.models import SceneEntryEndorsement

        endorser, endorsee, scene, resonance, account = self._scenario()
        self.client.force_authenticate(user=account)

        response = self.client.post(
            "/api/magic/scene-entry-endorsements/",
            data={
                "endorsee_sheet": endorsee.pk,
                "scene": scene.pk,
                "resonance": resonance.pk,
            },
            format="json",
            HTTP_X_CHARACTER_ID=str(endorser.pk),
        )
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(SceneEntryEndorsement.objects.count(), 1)

    def test_create_missing_entry_pose_returns_400(self) -> None:
        from world.scenes.models import Interaction

        endorser, endorsee, scene, resonance, account = self._scenario()
        # Nuke the entry pose
        Interaction.objects.filter(scene=scene).delete()
        self.client.force_authenticate(user=account)

        response = self.client.post(
            "/api/magic/scene-entry-endorsements/",
            data={
                "endorsee_sheet": endorsee.pk,
                "scene": scene.pk,
                "resonance": resonance.pk,
            },
            format="json",
            HTTP_X_CHARACTER_ID=str(endorser.pk),
        )
        self.assertEqual(response.status_code, 400)

    def test_delete_not_supported(self) -> None:
        """Scene entry endorsements are immutable — DELETE deferred."""
        from world.magic.services.gain import create_scene_entry_endorsement

        endorser, endorsee, scene, resonance, account = self._scenario()
        endorsement = create_scene_entry_endorsement(endorser, endorsee, scene, resonance)
        self.client.force_authenticate(user=account)

        response = self.client.delete(f"/api/magic/scene-entry-endorsements/{endorsement.pk}/")
        # Create-only viewset — DELETE returns 405 Method Not Allowed
        self.assertEqual(response.status_code, 405)


class ResonanceGrantListTests(APITestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        from world.character_sheets.factories import CharacterSheetFactory
        from world.magic.factories import ResonanceFactory
        from world.roster.factories import RosterTenureFactory

        cls.CharacterSheetFactory = CharacterSheetFactory
        cls.RosterTenureFactory = RosterTenureFactory
        cls.ResonanceFactory = ResonanceFactory

    def _account_with_grant(self):
        """Build account + sheet with one staff-grant row."""
        from world.magic.constants import GainSource
        from world.magic.services.gain import account_for_sheet
        from world.magic.services.resonance import grant_resonance

        tenure = self.RosterTenureFactory()
        sheet = tenure.roster_entry.character_sheet
        account = account_for_sheet(sheet)
        resonance = self.ResonanceFactory()
        grant_resonance(sheet, resonance, 5, source=GainSource.STAFF_GRANT)
        return account, sheet, resonance

    def test_user_sees_own_grants(self) -> None:
        account, _, _ = self._account_with_grant()
        self.client.force_authenticate(user=account)

        response = self.client.get("/api/magic/resonance-grants/")
        self.assertEqual(response.status_code, 200)
        data = response.json()
        # Paginated: either {results: [...]} or a list
        results = data["results"] if isinstance(data, dict) and "results" in data else data
        self.assertEqual(len(results), 1)

    def test_ledger_is_paginated(self) -> None:
        """The audit ledger is paginated (ADR-0138) — it grows a row per grant.

        The old endpoint returned every row in one response; a character with a
        long resonance history would have shipped hundreds of rows at once.
        """
        from world.magic.constants import GainSource
        from world.magic.services.resonance import grant_resonance

        account, sheet, resonance = self._account_with_grant()
        # Two more ledger rows (3 total for this account).
        grant_resonance(sheet, resonance, 1, source=GainSource.STAFF_GRANT)
        grant_resonance(sheet, resonance, 1, source=GainSource.STAFF_GRANT)
        self.client.force_authenticate(user=account)

        # Default page: the paginated envelope is present with all 3 rows.
        response = self.client.get("/api/magic/resonance-grants/")
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertIn("count", data)
        self.assertIn("results", data)
        self.assertEqual(data["count"], 3)
        self.assertEqual(len(data["results"]), 3)
        self.assertIsNone(data["next"])

        # A small page_size actually splits it and hands back a next link.
        response = self.client.get("/api/magic/resonance-grants/?page_size=2")
        data = response.json()
        self.assertEqual(len(data["results"]), 2)
        self.assertIsNotNone(data["next"])

    def test_user_does_not_see_others_grants(self) -> None:
        # Set up two accounts, each with a grant
        alice_account, _, _ = self._account_with_grant()
        bob_account, _, _ = self._account_with_grant()

        # Alice's view
        self.client.force_authenticate(user=alice_account)
        response = self.client.get("/api/magic/resonance-grants/")
        data = response.json()
        results = data["results"] if isinstance(data, dict) and "results" in data else data
        self.assertEqual(len(results), 1)
        # Bob's view
        self.client.force_authenticate(user=bob_account)
        response = self.client.get("/api/magic/resonance-grants/")
        data = response.json()
        results = data["results"] if isinstance(data, dict) and "results" in data else data
        self.assertEqual(len(results), 1)

    def test_filter_by_source(self) -> None:
        from evennia_extensions.factories import RoomProfileFactory
        from world.magic.constants import GainSource
        from world.magic.services.resonance import grant_resonance

        account, sheet, resonance = self._account_with_grant()
        # Add a second grant of a different source
        rp = RoomProfileFactory()
        grant_resonance(
            sheet,
            resonance,
            1,
            source=GainSource.ROOM_RESIDENCE,
            room_profile=rp,
        )

        self.client.force_authenticate(user=account)
        response = self.client.get("/api/magic/resonance-grants/?source=STAFF_GRANT")
        data = response.json()
        results = data["results"] if isinstance(data, dict) and "results" in data else data
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["source"], "STAFF_GRANT")

    def test_staff_sees_all(self) -> None:
        self._account_with_grant()  # Alice's grant
        self._account_with_grant()  # Bob's grant

        from evennia.accounts.models import AccountDB

        staff = AccountDB.objects.create_superuser(
            "specc_staff_admin", "staff@example.com", "password"
        )
        self.client.force_authenticate(user=staff)

        response = self.client.get("/api/magic/resonance-grants/")
        data = response.json()
        results = data["results"] if isinstance(data, dict) and "results" in data else data
        self.assertEqual(len(results), 2)

    def test_delete_not_supported(self) -> None:
        account, _, _ = self._account_with_grant()
        self.client.force_authenticate(user=account)

        response = self.client.get("/api/magic/resonance-grants/")
        data = response.json()
        results = data["results"] if isinstance(data, dict) and "results" in data else data
        grant_pk = results[0]["id"]

        response = self.client.delete(f"/api/magic/resonance-grants/{grant_pk}/")
        self.assertEqual(response.status_code, 405)


class StylePresentationEndorsementViewTests(APITestCase):
    """POST /api/magic/style-presentation-endorsements/ — eligible → 201; ineligible → 400."""

    def _build_scenario(self, *, private_scene: bool = False):
        """Build endorser (with tenure/account), endorsee with worn-style, public or private scene.

        Returns (endorser_sheet, endorsee_sheet, scene, resonance, endorser_account).
        """
        from world.character_sheets.factories import CharacterSheetFactory
        from world.items.constants import BodyRegion, EquipmentLayer
        from world.items.factories import (
            EquippedItemFactory,
            ItemInstanceFactory,
            ItemStyleFactory,
            ItemTemplateFactory,
            QualityTierFactory,
            StyleFactory,
            TemplateSlotFactory,
        )
        from world.magic.factories import (
            CharacterResonanceFactory,
            MotifFactory,
            MotifResonanceFactory,
            MotifResonanceStyleFactory,
            ResonanceFactory,
        )
        from world.magic.services.gain import account_for_sheet
        from world.roster.factories import RosterTenureFactory
        from world.scenes.constants import ScenePrivacyMode
        from world.scenes.factories import SceneFactory, SceneParticipationFactory

        endorser_tenure = RosterTenureFactory()
        endorser_sheet = endorser_tenure.roster_entry.character_sheet
        endorser_account = account_for_sheet(endorser_sheet)

        endorsee_sheet = CharacterSheetFactory()
        resonance = ResonanceFactory()
        CharacterResonanceFactory(character_sheet=endorsee_sheet, resonance=resonance)

        # Wire up a MotifResonanceStyle binding + equipped item for the endorsee.
        style = StyleFactory()
        motif = MotifFactory(character=endorsee_sheet)
        mr = MotifResonanceFactory(motif=motif, resonance=resonance)
        MotifResonanceStyleFactory(motif_resonance=mr, style=style)

        quality = QualityTierFactory(name=f"SPEVQual{style.pk}", stat_multiplier="1.00")
        template = ItemTemplateFactory(name=f"SPEVItem{style.pk}")
        TemplateSlotFactory(
            template=template,
            body_region=BodyRegion.TORSO,
            equipment_layer=EquipmentLayer.BASE,
        )
        item = ItemInstanceFactory(template=template, quality_tier=quality)
        ItemStyleFactory(item_instance=item, style=style, attachment_quality_tier=quality)
        char = endorsee_sheet.character
        EquippedItemFactory(
            character=char.sheet_data,
            item_instance=item,
            body_region=BodyRegion.TORSO,
            equipment_layer=EquipmentLayer.BASE,
        )
        char.equipped_items.invalidate()

        privacy = ScenePrivacyMode.PRIVATE if private_scene else ScenePrivacyMode.PUBLIC
        scene = SceneFactory(privacy_mode=privacy)
        if private_scene and endorser_account is not None:
            SceneParticipationFactory(scene=scene, account=endorser_account)

        return endorser_sheet, endorsee_sheet, scene, resonance, endorser_account

    def test_create_happy_path_returns_201_and_fires_grant(self) -> None:
        from world.magic.models import CharacterResonance, StylePresentationEndorsement

        endorser, endorsee, scene, resonance, account = self._build_scenario()
        self.client.force_authenticate(user=account)

        response = self.client.post(
            "/api/magic/style-presentation-endorsements/",
            data={"endorsee_sheet": endorsee.pk, "scene": scene.pk, "resonance": resonance.pk},
            format="json",
            HTTP_X_CHARACTER_ID=str(endorser.pk),
        )
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(StylePresentationEndorsement.objects.count(), 1)
        cr = CharacterResonance.objects.get(character_sheet=endorsee, resonance=resonance)
        self.assertGreater(cr.balance, 0)

    def test_create_ineligible_private_non_participant_returns_400(self) -> None:
        """Private scene non-participant → 400 with validation detail."""
        endorser, endorsee, _scene, resonance, account = self._build_scenario(private_scene=False)
        # Make the scene private without adding endorser as participant.
        from world.scenes.constants import ScenePrivacyMode
        from world.scenes.factories import SceneFactory

        private_scene = SceneFactory(privacy_mode=ScenePrivacyMode.PRIVATE)
        self.client.force_authenticate(user=account)

        response = self.client.post(
            "/api/magic/style-presentation-endorsements/",
            data={
                "endorsee_sheet": endorsee.pk,
                "scene": private_scene.pk,
                "resonance": resonance.pk,
            },
            format="json",
            HTTP_X_CHARACTER_ID=str(endorser.pk),
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("detail", response.json())

    def test_create_resonance_not_bound_to_worn_style_returns_400(self) -> None:
        """Endorsee doesn't wear any item bound to the resonance → 400."""
        from world.character_sheets.factories import CharacterSheetFactory
        from world.magic.factories import CharacterResonanceFactory, ResonanceFactory
        from world.magic.services.gain import account_for_sheet
        from world.roster.factories import RosterTenureFactory
        from world.scenes.constants import ScenePrivacyMode
        from world.scenes.factories import SceneFactory

        endorser_tenure = RosterTenureFactory()
        endorser_sheet = endorser_tenure.roster_entry.character_sheet
        account = account_for_sheet(endorser_sheet)

        endorsee_sheet = CharacterSheetFactory()
        resonance = ResonanceFactory()
        CharacterResonanceFactory(character_sheet=endorsee_sheet, resonance=resonance)
        # No MotifResonanceStyle binding → ineligible.

        scene = SceneFactory(privacy_mode=ScenePrivacyMode.PUBLIC)
        self.client.force_authenticate(user=account)

        response = self.client.post(
            "/api/magic/style-presentation-endorsements/",
            data={
                "endorsee_sheet": endorsee_sheet.pk,
                "scene": scene.pk,
                "resonance": resonance.pk,
            },
            format="json",
            HTTP_X_CHARACTER_ID=str(endorser_sheet.pk),
        )
        self.assertEqual(response.status_code, 400)

    def test_delete_not_supported(self) -> None:
        """StylePresentationEndorsement is immutable — DELETE returns 405."""
        from world.magic.services.gain import create_style_presentation_endorsement

        endorser, endorsee, scene, resonance, account = self._build_scenario()
        endorsement = create_style_presentation_endorsement(endorser, endorsee, scene, resonance)
        self.client.force_authenticate(user=account)

        response = self.client.delete(
            f"/api/magic/style-presentation-endorsements/{endorsement.pk}/"
        )
        self.assertEqual(response.status_code, 405)

    def test_unauthenticated_returns_401_or_403(self) -> None:
        _endorser, endorsee, scene, resonance, _ = self._build_scenario()

        response = self.client.post(
            "/api/magic/style-presentation-endorsements/",
            data={"endorsee_sheet": endorsee.pk, "scene": scene.pk, "resonance": resonance.pk},
            format="json",
        )
        self.assertIn(response.status_code, (401, 403))


class StaffGrantActionTests(TestCase):
    def test_action_writes_ledger_row(self) -> None:
        from django.contrib.admin.sites import AdminSite
        from evennia.accounts.models import AccountDB

        from world.character_sheets.factories import CharacterSheetFactory
        from world.magic.admin import CharacterResonanceAdmin, grant_resonance_action
        from world.magic.constants import GainSource
        from world.magic.factories import (
            CharacterResonanceFactory,
            ResonanceFactory,
        )
        from world.magic.models import CharacterResonance, ResonanceGrant

        staff = AccountDB.objects.create_superuser(
            "specc_admin_action_staff", "staff@example.com", "password"
        )
        sheet = CharacterSheetFactory()
        resonance = ResonanceFactory()
        cr = CharacterResonanceFactory(character_sheet=sheet, resonance=resonance)

        site = AdminSite()
        admin_instance = CharacterResonanceAdmin(CharacterResonance, site)

        class _FakeRequest:
            def __init__(self, user):
                self.user = user

        request = _FakeRequest(staff)
        grant_resonance_action(admin_instance, request, CharacterResonance.objects.filter(pk=cr.pk))

        grant = ResonanceGrant.objects.get(character_sheet=sheet)
        self.assertEqual(grant.source, GainSource.STAFF_GRANT)
        self.assertEqual(grant.source_staff_account, staff)
