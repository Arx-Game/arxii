"""Tests for scene action request and place API endpoints."""

from unittest.mock import MagicMock, patch

from django.test import tag
from django.urls import reverse
from evennia.objects.models import ObjectDB
from rest_framework import status
from rest_framework.test import APITestCase

from actions.constants import CANNOT_SEE_THEM_MESSAGE, ResolutionPhase
from actions.factories import ActionTemplateFactory
from actions.models import ActionEnhancement
from actions.types import PendingActionResolution, StepResult, TargetType
from evennia_extensions.factories import (
    AccountFactory,
    CharacterFactory,
    ObjectDBFactory,
    RoomProfileFactory,
)
from world.battles.factories import BattleFactory, BattleParticipantFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.character_sheets.models import CharacterSheet
from world.checks.test_helpers import make_check_double_recordable
from world.magic.factories import (
    BinaryEffectTypeFactory,
    CharacterAnimaFactory,
    CharacterTechniqueFactory,
    TechniqueFactory,
)
from world.roster.factories import PlayerDataFactory, RosterEntryFactory, RosterTenureFactory
from world.scenes.action_constants import ActionRequestStatus, ConsentDecision
from world.scenes.action_models import (
    SceneActionRequest,
    SceneActionTarget,
)
from world.scenes.constants import RoundStatus
from world.scenes.factories import (
    PlaceFactory,
    SceneActionRequestFactory,
    SceneActionTargetFactory,
    SceneFactory,
)
from world.scenes.models import Scene
from world.scenes.services import create_mask, set_active_persona
from world.scenes.tests.cast_test_helpers import (
    attach_behavior_altering_condition,
    make_cast_pull_fixture,
    make_castable_technique,
    make_enhanced_result as _make_enhanced_result,
)


def _make_pending_resolution(success: bool = True) -> PendingActionResolution:
    """Build a minimal PendingActionResolution for mocking start_action_resolution.

    Mirrors test_action_services.py's identically-named helper (Task 1, #2214).
    """
    check_result = MagicMock()
    check_result.success_level = 1 if success else -1
    check_result.outcome = None
    check_result.outcome = None  # a hand-built double rolls no outcome tier
    check_result.outcome_name = "Success" if success else "Failure"
    make_check_double_recordable(check_result)
    main_result = StepResult(
        step_label="main",
        check_result=check_result,
        consequence_id=None,
    )
    return PendingActionResolution(
        template_id=1,
        character_id=1,
        target_difficulty=45,
        resolution_context_data={"character_id": 1, "challenge_instance_id": None},
        current_phase=ResolutionPhase.COMPLETE,
        main_result=main_result,
    )


def _stand_together(*characters: ObjectDB) -> None:
    """Put the characters in one room, since a request reaches only somebody who is there."""
    room = ObjectDBFactory(db_key="Shared Room", db_typeclass_path="typeclasses.rooms.Room")
    for character in characters:
        character.db_location = room
        character.save(update_fields=["db_location"])


class SceneActionRequestViewSetTestCase(APITestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.account = AccountFactory()
        cls.character = CharacterSheetFactory().character
        cls.roster_entry = RosterEntryFactory(character_sheet__character=cls.character)
        cls.player_data = PlayerDataFactory(account=cls.account)
        cls.tenure = RosterTenureFactory(
            player_data=cls.player_data,
            roster_entry=cls.roster_entry,
        )
        cls.identity = CharacterSheetFactory(character=cls.character)
        cls.persona = cls.identity.primary_persona

        cls.target_account = AccountFactory()
        cls.target_character = CharacterFactory()
        cls.target_roster_entry = RosterEntryFactory(
            character_sheet__character=cls.target_character
        )
        cls.target_player_data = PlayerDataFactory(account=cls.target_account)
        cls.target_tenure = RosterTenureFactory(
            player_data=cls.target_player_data,
            roster_entry=cls.target_roster_entry,
        )
        cls.target_identity = CharacterSheetFactory(character=cls.target_character)
        cls.target_persona = cls.target_identity.primary_persona

        cls.scene = SceneFactory(participants=[cls.account])
        _stand_together(cls.character, cls.target_character)

    def setUp(self) -> None:
        self.client.force_authenticate(user=self.account)

    def test_create_action_request(self) -> None:
        url = reverse("sceneactionrequest-list")
        data = {
            "scene": self.scene.pk,
            "initiator_persona": self.persona.pk,
            "target_persona": self.target_persona.pk,
            "action_key": "intimidate",
        }
        response = self.client.post(url, data, format="json")
        assert response.status_code == status.HTTP_201_CREATED
        assert response.data["action_key"] == "intimidate"
        assert response.data["status"] == ActionRequestStatus.PENDING

    @tag("regression")
    def test_a_request_at_a_face_not_worn_is_refused(self) -> None:
        """Regression for #5403."""
        # She wore the Fox, then took it off.
        mask = create_mask(self.target_identity, name="Grey Fox")
        set_active_persona(mask.character_sheet, mask.character_sheet.primary_persona)
        data = {
            "scene": self.scene.pk,
            "initiator_persona": self.persona.pk,
            "target_persona": mask.pk,
            "action_key": "intimidate",
        }
        response = self.client.post(reverse("sceneactionrequest-list"), data, format="json")
        assert response.status_code == status.HTTP_400_BAD_REQUEST, response.data
        assert response.data == {"detail": CANNOT_SEE_THEM_MESSAGE}
        assert not SceneActionRequest.objects.exists()

        options = self._boon_options({"target_persona": mask.pk})
        assert options.status_code == status.HTTP_400_BAD_REQUEST
        assert options.data == {"detail": CANNOT_SEE_THEM_MESSAGE}

    def _fund_target(self, coppers: int) -> None:
        from world.currency.services import get_or_create_purse

        purse = get_or_create_purse(self.target_identity)
        purse.balance = coppers
        purse.save(update_fields=["balance"])

    def test_boon_dispatch_attaches_payload_and_read_side_shows_it(self) -> None:
        """#2540: the web ask carries the sum tier; the defender's read shows the ask."""
        self._fund_target(1000)
        url = reverse("sceneactionrequest-list")
        data = {
            "scene": self.scene.pk,
            "initiator_persona": self.persona.pk,
            "target_persona": self.target_persona.pk,
            "action_key": "boon",
            "boon": {"kind": "money", "sum_tier": "fair"},
        }
        response = self.client.post(url, data, format="json")
        assert response.status_code == status.HTTP_201_CREATED, response.data
        boon = response.data["boon"]
        assert boon["kind"] == "money"
        assert boon["sum_tier"] == "fair"
        assert boon["amount"] == 200  # 20% of 1000, frozen at ask time

    def test_boon_dispatch_rejects_ineligible_ask(self) -> None:
        """A penniless target presents no money option — the ask 400s, no orphan row."""
        url = reverse("sceneactionrequest-list")
        data = {
            "scene": self.scene.pk,
            "initiator_persona": self.persona.pk,
            "target_persona": self.target_persona.pk,
            "action_key": "boon",
            "boon": {"kind": "money", "sum_tier": "fair"},
        }
        response = self.client.post(url, data, format="json")
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def _boon_options(self, extra: dict | None = None) -> object:
        url = reverse("sceneactionrequest-boon-options")
        params = {"target_persona": self.target_persona.pk, "initiator_persona": self.persona.pk}
        params.update(extra or {})
        return self.client.get(url, params)

    def test_boon_options_lists_tier_values_for_target(self) -> None:
        """The ask UI's display seam: tier → concrete coppers against THIS target."""
        self._fund_target(1000)
        response = self._boon_options()
        assert response.status_code == status.HTTP_200_OK
        by_tier = {row["tier"]: row["coppers"] for row in response.data["sum_tiers"]}
        assert by_tier == {"minor": 50, "fair": 200, "great": 500}

    def test_boon_options_empty_for_penniless_target(self) -> None:
        response = self._boon_options()
        assert response.status_code == status.HTTP_200_OK
        assert response.data["sum_tiers"] == []  # the option never shows

    def test_boon_options_material_categories_are_never_holdings_filtered(self) -> None:
        """#2540 slice 3 ruling: the STATIC public category list, regardless of the
        target's actual bucket — a holdings-filtered picker would leak wealth OOC."""
        from world.items.factories import MaterialCategoryFactory

        MaterialCategoryFactory(name="Precious Gemstones")
        response = self._boon_options()
        assert response.status_code == status.HTTP_200_OK
        names = {row["name"] for row in response.data["material_categories"]}
        assert "Precious Gemstones" in names  # present even though the target holds none

    def test_boon_options_requires_initiator_persona(self) -> None:
        url = reverse("sceneactionrequest-boon-options")
        response = self.client.get(url, {"target_persona": self.target_persona.pk})
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_boon_options_rejects_initiator_not_owned_by_caller(self) -> None:
        """#2540 slice 3: pointer knowledge is private — can't probe as another persona."""
        response = self._boon_options({"initiator_persona": self.target_persona.pk})
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_boon_options_pointer_items_empty_with_no_knowledge(self) -> None:
        from world.items.factories import ItemInstanceFactory

        ItemInstanceFactory(holder_character_sheet=self.target_identity)
        response = self._boon_options()
        assert response.status_code == status.HTTP_200_OK
        assert response.data["pointer_items"] == []

    def _co_locate_asker_and_target(self) -> None:
        """2026-08-27 co-presence ruling (#2540 slice 3 fix wave 3): ``pointer_items``
        is only ever computed when the asker and target currently share an active
        scene — puts both characters in the same room under the class's existing
        ``self.scene``."""
        room = RoomProfileFactory().objectdb
        self.character.move_to(room, quiet=True)
        self.target_character.move_to(room, quiet=True)
        self.scene.room = room
        self.scene.save(update_fields=["location"])

    def test_boon_options_pointer_items_lists_held_item_the_asker_knows_of(self) -> None:
        from world.clues.constants import ClueTargetKind
        from world.clues.factories import CharacterClueFactory, ClueFactory
        from world.items.factories import ItemInstanceFactory

        self._co_locate_asker_and_target()
        item = ItemInstanceFactory(holder_character_sheet=self.target_identity)
        clue = ClueFactory(
            target_kind=ClueTargetKind.ITEM,
            target_codex_entry=None,
            target_item_template=item.template,
            target_item_instance=item,
        )
        CharacterClueFactory(roster_entry=self.roster_entry, clue=clue)

        response = self._boon_options()
        assert response.status_code == status.HTTP_200_OK
        assert response.data["pointer_items"] == [
            {"item_instance_id": item.pk, "name": str(item), "source": "held"}
        ]

    def test_boon_options_pointer_items_empty_without_a_shared_scene(self) -> None:
        """2026-08-27 co-presence ruling: a valid pointer to a currently-held item is
        not enough on its own — ``pointer_items`` stays empty (never an error, 200)
        without the asker and target sharing an active scene."""
        from world.clues.constants import ClueTargetKind
        from world.clues.factories import CharacterClueFactory, ClueFactory
        from world.items.factories import ItemInstanceFactory

        item = ItemInstanceFactory(holder_character_sheet=self.target_identity)
        clue = ClueFactory(
            target_kind=ClueTargetKind.ITEM,
            target_codex_entry=None,
            target_item_template=item.template,
            target_item_instance=item,
        )
        CharacterClueFactory(roster_entry=self.roster_entry, clue=clue)
        # Deliberately no _co_locate_asker_and_target() call.

        response = self._boon_options()
        assert response.status_code == status.HTTP_200_OK
        assert response.data["pointer_items"] == []

    def test_boon_options_pointer_items_never_lists_a_held_item_the_asker_has_no_pointer_to(
        self,
    ) -> None:
        """#2540 slice 3: NEVER a browse of target inventory — a pointer is the only window."""
        from world.items.factories import ItemInstanceFactory

        self._co_locate_asker_and_target()
        ItemInstanceFactory(holder_character_sheet=self.target_identity)  # no pointer granted
        response = self._boon_options()
        assert response.status_code == status.HTTP_200_OK
        assert response.data["pointer_items"] == []

    def test_material_boon_dispatch_succeeds_when_target_holds_any(self) -> None:
        from world.items.factories import MaterialCategoryFactory
        from world.items.gems.buckets import credit_materials

        category = MaterialCategoryFactory()
        credit_materials(self.target_identity, category, 100)
        url = reverse("sceneactionrequest-list")
        data = {
            "scene": self.scene.pk,
            "initiator_persona": self.persona.pk,
            "target_persona": self.target_persona.pk,
            "action_key": "boon",
            "boon": {
                "kind": "material",
                "sum_tier": "fair",
                "material_category_id": category.pk,
            },
        }
        response = self.client.post(url, data, format="json")
        assert response.status_code == status.HTTP_201_CREATED, response.data
        boon = response.data["boon"]
        assert boon["kind"] == "material"
        assert boon["sum_tier"] == "fair"
        assert boon["material_category_name"] == category.name
        assert boon["amount"] == 0  # no computed value shown for material

    def test_material_boon_dispatch_to_piloted_target_stays_pending(self) -> None:
        """#2540 slice 3 review fold-in: a funded PILOTED target's material ask must
        create a normal PENDING request — never auto-resolved (auto-resolve only
        fires for NPC targets, and this target is explicitly given a db_account) and
        never honestly refused (their bucket is funded)."""
        from world.items.factories import MaterialCategoryFactory
        from world.items.gems.buckets import credit_materials

        self.target_character.db_account = AccountFactory()
        self.target_character.save(update_fields=["db_account"])
        category = MaterialCategoryFactory()
        credit_materials(self.target_identity, category, 100)
        url = reverse("sceneactionrequest-list")
        data = {
            "scene": self.scene.pk,
            "initiator_persona": self.persona.pk,
            "target_persona": self.target_persona.pk,
            "action_key": "boon",
            "boon": {
                "kind": "material",
                "sum_tier": "fair",
                "material_category_id": category.pk,
            },
        }
        response = self.client.post(url, data, format="json")
        assert response.status_code == status.HTTP_201_CREATED, response.data
        assert response.data["status"] == ActionRequestStatus.PENDING
        assert "result" not in response.data  # never auto-resolved
        assert response.data.get("boon_refused") is None  # never refused
        assert SceneActionRequest.objects.filter(pk=response.data["id"]).exists()

    def test_material_boon_dispatch_honestly_refuses_an_empty_bucket(self) -> None:
        """#2540 slice 3: an honest refusal is a 200, not a 400 — the ask was
        well-formed, the target just can't grant it (never a client error)."""
        from world.items.factories import MaterialCategoryFactory

        category = MaterialCategoryFactory()  # target's bucket is empty
        url = reverse("sceneactionrequest-list")
        data = {
            "scene": self.scene.pk,
            "initiator_persona": self.persona.pk,
            "target_persona": self.target_persona.pk,
            "action_key": "boon",
            "boon": {
                "kind": "material",
                "sum_tier": "fair",
                "material_category_id": category.pk,
            },
        }
        response = self.client.post(url, data, format="json")
        assert response.status_code == status.HTTP_200_OK
        assert response.data["boon_refused"] is True
        assert not SceneActionRequest.objects.exists()  # no orphan row

    @patch("world.scenes.action_views.respond_to_action_request")
    def test_respond_accept(self, mock_respond: MagicMock) -> None:
        mock_respond.return_value = _make_enhanced_result("persuade")
        request = SceneActionRequestFactory(
            scene=self.scene,
            initiator_persona=self.persona,
            target_persona=self.target_persona,
            action_key="persuade",
        )
        # Authenticate as target
        self.client.force_authenticate(user=self.target_account)
        url = reverse("sceneactionrequest-respond", kwargs={"pk": request.pk})
        response = self.client.post(url, {"decision": ConsentDecision.ACCEPT}, format="json")
        assert response.status_code == status.HTTP_200_OK
        assert "result" in response.data
        assert response.data["result"]["action_key"] == "persuade"

    def test_respond_deny(self) -> None:
        request = SceneActionRequestFactory(
            scene=self.scene,
            initiator_persona=self.persona,
            target_persona=self.target_persona,
            action_key="intimidate",
        )
        self.client.force_authenticate(user=self.target_account)
        url = reverse("sceneactionrequest-respond", kwargs={"pk": request.pk})
        response = self.client.post(url, {"decision": ConsentDecision.DENY}, format="json")
        assert response.status_code == status.HTTP_200_OK
        assert response.data["status"] == ActionRequestStatus.DENIED

    def test_list_own_action_requests(self) -> None:
        SceneActionRequestFactory(
            scene=self.scene,
            initiator_persona=self.persona,
            target_persona=self.target_persona,
        )
        url = reverse("sceneactionrequest-list")
        response = self.client.get(url)
        assert response.status_code == status.HTTP_200_OK
        assert len(response.data["results"]) == 1

    def test_role_incoming_scopes_across_all_played_characters(self) -> None:
        """#2166 — ConsentAttentionNotifier's account-wide poll: role=incoming must
        return pending requests addressed to ANY of the account's played
        characters (not just one persona), exclude the account's own outgoing
        requests, and never leak another account's requests.
        """
        # A second character played by the SAME account (multi-character play) —
        # the request below is addressed to this background character, not
        # `self.persona`, so a single-persona filter would miss it.
        second_character = CharacterFactory()
        second_roster_entry = RosterEntryFactory(character_sheet__character=second_character)
        RosterTenureFactory(player_data=self.player_data, roster_entry=second_roster_entry)
        second_persona = CharacterSheetFactory(character=second_character).primary_persona

        incoming_to_background_char = SceneActionRequestFactory(
            scene=self.scene,
            initiator_persona=self.target_persona,
            target_persona=second_persona,
        )
        # Outgoing (the account's own character initiated it) — must be excluded.
        SceneActionRequestFactory(
            scene=self.scene,
            initiator_persona=self.persona,
            target_persona=self.target_persona,
        )
        # Involves neither of the account's personas at all — must never leak.
        other_account = AccountFactory()
        other_character = CharacterFactory()
        other_roster_entry = RosterEntryFactory(character_sheet__character=other_character)
        other_player_data = PlayerDataFactory(account=other_account)
        RosterTenureFactory(player_data=other_player_data, roster_entry=other_roster_entry)
        other_persona = CharacterSheetFactory(character=other_character).primary_persona
        SceneActionRequestFactory(
            scene=self.scene,
            initiator_persona=self.target_persona,
            target_persona=other_persona,
        )

        url = reverse("sceneactionrequest-list")
        response = self.client.get(url, {"status": ActionRequestStatus.PENDING, "role": "incoming"})
        assert response.status_code == status.HTTP_200_OK
        ids = {row["id"] for row in response.data["results"]}
        assert ids == {incoming_to_background_char.pk}

    @patch("world.scenes.action_services.start_action_resolution")
    def test_single_target_npc_auto_resolves_with_result(self, mock_resolve: MagicMock) -> None:
        """POST at a lone NPC target_persona -> 201, RESOLVED, result key present (#2214)."""
        from world.scenes.factories import PersonaFactory

        mock_resolve.return_value = _make_pending_resolution(success=True)
        ActionTemplateFactory(name="Intimidate")
        npc_persona = PersonaFactory()
        set_active_persona(npc_persona.character_sheet, npc_persona)
        _stand_together(self.character, npc_persona.character_sheet.character)
        url = reverse("sceneactionrequest-list")
        data = {
            "scene": self.scene.pk,
            "initiator_persona": self.persona.pk,
            "target_persona": npc_persona.pk,
            "action_key": "intimidate",
        }
        response = self.client.post(url, data, format="json")
        assert response.status_code == status.HTTP_201_CREATED, response.data
        assert response.data["status"] == ActionRequestStatus.RESOLVED
        assert "result" in response.data
        assert response.data["result"]["action_key"] == "intimidate"


def _make_area_action_mock() -> MagicMock:
    """Return a mock action object with target_type = AREA."""
    mock = MagicMock()
    mock.target_type = TargetType.AREA
    return mock


def _make_single_action_mock() -> MagicMock:
    """Return a mock action object with target_type = SINGLE."""
    mock = MagicMock()
    mock.target_type = TargetType.SINGLE
    return mock


def _make_self_action_mock() -> MagicMock:
    """Return a mock action object with target_type = SELF."""
    mock = MagicMock()
    mock.target_type = TargetType.SELF
    return mock


def _make_filtered_group_action_mock() -> MagicMock:
    """Return a mock action object with target_type = FILTERED_GROUP."""
    mock = MagicMock()
    mock.target_type = TargetType.FILTERED_GROUP
    return mock


class MultiTargetDispatchTestCase(APITestCase):
    """Tests for multi-target dispatch via target_persona_ids (#572 Task 4)."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.account = AccountFactory()
        cls.character = CharacterSheetFactory().character
        cls.roster_entry = RosterEntryFactory(character_sheet__character=cls.character)
        cls.player_data = PlayerDataFactory(account=cls.account)
        cls.tenure = RosterTenureFactory(
            player_data=cls.player_data,
            roster_entry=cls.roster_entry,
        )
        cls.identity = CharacterSheetFactory(character=cls.character)
        cls.persona = cls.identity.primary_persona

        cls.target_account = AccountFactory()
        cls.target_character = CharacterFactory()
        cls.target_roster_entry = RosterEntryFactory(
            character_sheet__character=cls.target_character
        )
        cls.target_player_data = PlayerDataFactory(account=cls.target_account)
        cls.target_tenure = RosterTenureFactory(
            player_data=cls.target_player_data,
            roster_entry=cls.target_roster_entry,
        )
        cls.target_identity = CharacterSheetFactory(character=cls.target_character)
        cls.target_persona = cls.target_identity.primary_persona

        cls.extra_account = AccountFactory()
        cls.extra_character = CharacterFactory()
        cls.extra_roster_entry = RosterEntryFactory(character_sheet__character=cls.extra_character)
        cls.extra_player_data = PlayerDataFactory(account=cls.extra_account)
        cls.extra_tenure = RosterTenureFactory(
            player_data=cls.extra_player_data,
            roster_entry=cls.extra_roster_entry,
        )
        cls.extra_identity = CharacterSheetFactory(character=cls.extra_character)
        cls.extra_persona = cls.extra_identity.primary_persona

        cls.extra2_account = AccountFactory()
        cls.extra2_character = CharacterFactory()
        cls.extra2_roster_entry = RosterEntryFactory(
            character_sheet__character=cls.extra2_character
        )
        cls.extra2_player_data = PlayerDataFactory(account=cls.extra2_account)
        cls.extra2_tenure = RosterTenureFactory(
            player_data=cls.extra2_player_data,
            roster_entry=cls.extra2_roster_entry,
        )
        cls.extra2_identity = CharacterSheetFactory(character=cls.extra2_character)
        cls.extra2_persona = cls.extra2_identity.primary_persona

        cls.scene = SceneFactory(participants=[cls.account])
        _stand_together(
            cls.character, cls.target_character, cls.extra_character, cls.extra2_character
        )

    def setUp(self) -> None:
        self.client.force_authenticate(user=self.account)
        self.url = reverse("sceneactionrequest-list")

    @patch("world.scenes.action_services._auto_resolve_npc_targets")
    @patch("world.scenes.action_views.get_action")
    def test_area_action_with_three_ids_creates_primary_and_two_additional_rows(
        self, mock_get_action: MagicMock, mock_auto_resolve: MagicMock
    ) -> None:
        """An AREA action with 3 ids creates 1 primary FK + 2 SceneActionTarget rows."""
        mock_get_action.return_value = _make_area_action_mock()
        data = {
            "scene": self.scene.pk,
            "initiator_persona": self.persona.pk,
            "target_persona_ids": [
                self.target_persona.pk,
                self.extra_persona.pk,
                self.extra2_persona.pk,
            ],
            "action_key": "test_area_action",
        }
        before_count = SceneActionRequest.objects.count()
        response = self.client.post(self.url, data, format="json")
        assert response.status_code == status.HTTP_201_CREATED, response.data

        # One new SceneActionRequest row
        assert SceneActionRequest.objects.count() == before_count + 1
        request_id = response.data["id"]
        action_request = SceneActionRequest.objects.get(pk=request_id)

        # Primary target is on the FK
        assert action_request.target_persona_id == self.target_persona.pk

        # Two additional SceneActionTarget rows
        additional = SceneActionTarget.objects.filter(action_request=action_request)
        assert additional.count() == 2
        additional_ids = set(additional.values_list("target_persona_id", flat=True))
        assert self.extra_persona.pk in additional_ids
        assert self.extra2_persona.pk in additional_ids

        # _auto_resolve_npc_targets called exactly once (multi-target path)
        mock_auto_resolve.assert_called_once()

    @patch("world.scenes.action_views.get_action")
    def test_single_action_rejects_more_than_one_target_id(
        self, mock_get_action: MagicMock
    ) -> None:
        """A SINGLE action with >1 target_persona_ids returns 400."""
        mock_get_action.return_value = _make_single_action_mock()
        data = {
            "scene": self.scene.pk,
            "initiator_persona": self.persona.pk,
            "target_persona_ids": [self.target_persona.pk, self.extra_persona.pk],
            "action_key": "intimidate",
        }
        response = self.client.post(self.url, data, format="json")
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "target_persona_ids" in response.data

    def test_disagreeing_target_persona_and_target_persona_ids_returns_400(self) -> None:
        """Sending target_persona != target_persona_ids[0] returns 400 from the serializer."""
        data = {
            "scene": self.scene.pk,
            "initiator_persona": self.persona.pk,
            "target_persona": self.extra_persona.pk,
            "target_persona_ids": [self.target_persona.pk],
            "action_key": "intimidate",
        }
        response = self.client.post(self.url, data, format="json")
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "target_persona" in response.data

    @patch("world.scenes.action_services._auto_resolve_npc_targets")
    @patch("world.scenes.action_views.get_action")
    def test_duplicate_ids_are_deduped(
        self, mock_get_action: MagicMock, mock_auto_resolve: MagicMock
    ) -> None:
        """Duplicate ids in target_persona_ids are silently deduped; only unique targets created."""
        mock_get_action.return_value = _make_area_action_mock()
        data = {
            "scene": self.scene.pk,
            "initiator_persona": self.persona.pk,
            "target_persona_ids": [
                self.target_persona.pk,
                self.extra_persona.pk,
                self.extra_persona.pk,  # duplicate
            ],
            "action_key": "test_area_action",
        }
        response = self.client.post(self.url, data, format="json")
        assert response.status_code == status.HTTP_201_CREATED, response.data
        request_id = response.data["id"]
        action_request = SceneActionRequest.objects.get(pk=request_id)
        # Primary = target_persona, additional = 1 row for extra_persona (deduped)
        assert action_request.target_persona_id == self.target_persona.pk
        additional = SceneActionTarget.objects.filter(action_request=action_request)
        assert additional.count() == 1
        assert additional.first().target_persona_id == self.extra_persona.pk

    def test_existing_single_target_path_unchanged(self) -> None:
        """Existing single-target dispatch (target_persona only) still works."""
        data = {
            "scene": self.scene.pk,
            "initiator_persona": self.persona.pk,
            "target_persona": self.target_persona.pk,
            "action_key": "intimidate",
        }
        response = self.client.post(self.url, data, format="json")
        assert response.status_code == status.HTTP_201_CREATED
        assert response.data["action_key"] == "intimidate"
        assert response.data["status"] == ActionRequestStatus.PENDING

    @patch("world.scenes.action_views.get_action")
    def test_self_action_rejects_any_target_ids(self, mock_get_action: MagicMock) -> None:
        """A SELF action with any target_persona_ids returns 400."""
        mock_get_action.return_value = _make_self_action_mock()
        data = {
            "scene": self.scene.pk,
            "initiator_persona": self.persona.pk,
            "target_persona_ids": [self.target_persona.pk],
            "action_key": "self_action",
        }
        response = self.client.post(self.url, data, format="json")
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "target_persona_ids" in response.data

    @patch("world.scenes.action_services._auto_resolve_npc_targets")
    @patch("world.scenes.action_views.get_action")
    def test_filtered_group_requires_at_least_one_id(
        self, mock_get_action: MagicMock, mock_auto_resolve: MagicMock
    ) -> None:
        """A FILTERED_GROUP action with no ids returns 400; with a list it succeeds."""
        mock_get_action.return_value = _make_filtered_group_action_mock()

        # No ids → 400.
        data_empty = {
            "scene": self.scene.pk,
            "initiator_persona": self.persona.pk,
            "target_persona_ids": [],
            "action_key": "group_action",
        }
        response_empty = self.client.post(self.url, data_empty, format="json")
        assert response_empty.status_code == status.HTTP_400_BAD_REQUEST
        assert "target_persona_ids" in response_empty.data

        # Providing ids → 201.
        data_with_ids = {
            "scene": self.scene.pk,
            "initiator_persona": self.persona.pk,
            "target_persona_ids": [self.target_persona.pk, self.extra_persona.pk],
            "action_key": "group_action",
        }
        response_ok = self.client.post(self.url, data_with_ids, format="json")
        assert response_ok.status_code == status.HTTP_201_CREATED, response_ok.data


class PlaceViewSetTestCase(APITestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.account = AccountFactory()
        cls.character = CharacterSheetFactory().character
        cls.roster_entry = RosterEntryFactory(character_sheet__character=cls.character)
        cls.player_data = PlayerDataFactory(account=cls.account)
        cls.tenure = RosterTenureFactory(
            player_data=cls.player_data,
            roster_entry=cls.roster_entry,
        )
        cls.identity = CharacterSheetFactory(character=cls.character)
        cls.persona = cls.identity.primary_persona
        cls.room = ObjectDBFactory(
            db_key="Tavern",
            db_typeclass_path="typeclasses.rooms.Room",
        )
        # A place is joined from its own room.
        cls.character.location = cls.room

    def setUp(self) -> None:
        self.client.force_authenticate(user=self.account)
        self.client.credentials(HTTP_X_CHARACTER_ID=str(self.character.pk))

    def test_list_places(self) -> None:
        PlaceFactory(room=RoomProfileFactory(objectdb=self.room), name="Bar")
        PlaceFactory(room=RoomProfileFactory(objectdb=self.room), name="Corner")
        url = reverse("place-list")
        response = self.client.get(url)
        assert response.status_code == status.HTTP_200_OK
        assert len(response.data["results"]) == 2

    def test_join_place(self) -> None:
        place = PlaceFactory(room=RoomProfileFactory(objectdb=self.room), name="Bar")
        url = reverse("place-join", kwargs={"pk": place.pk})
        response = self.client.post(url)
        assert response.status_code == status.HTTP_200_OK
        assert response.data["persona"] == self.persona.pk

    def test_leave_place(self) -> None:
        place = PlaceFactory(room=RoomProfileFactory(objectdb=self.room), name="Bar")
        # Join first
        join_url = reverse("place-join", kwargs={"pk": place.pk})
        self.client.post(join_url)

        leave_url = reverse("place-leave", kwargs={"pk": place.pk})
        response = self.client.post(leave_url)
        assert response.status_code == status.HTTP_204_NO_CONTENT

    def test_filter_by_room(self) -> None:
        other_room = ObjectDBFactory(
            db_key="Inn",
            db_typeclass_path="typeclasses.rooms.Room",
        )
        PlaceFactory(room=RoomProfileFactory(objectdb=self.room), name="Bar")
        PlaceFactory(room=RoomProfileFactory(objectdb=other_room), name="Lobby")
        url = reverse("place-list")
        response = self.client.get(url, {"room": self.room.pk})
        assert response.status_code == status.HTTP_200_OK
        assert len(response.data["results"]) == 1


class CastEndpointTestCase(APITestCase):
    """Tests for POST /api/action-requests/cast/."""

    @classmethod
    def setUpTestData(cls) -> None:
        from evennia import create_object

        from world.traits.factories import CheckSystemSetupFactory
        from world.vitals.models import CharacterVitals

        CheckSystemSetupFactory.create()
        room = create_object("typeclasses.rooms.Room", key="Cast Room API", nohome=True)
        cls.scene = SceneFactory(room=room)

        cls.account = AccountFactory()
        cls.character = CharacterSheetFactory().character
        cls.roster_entry = RosterEntryFactory(character_sheet__character=cls.character)
        cls.player_data = PlayerDataFactory(account=cls.account)
        cls.tenure = RosterTenureFactory(
            player_data=cls.player_data,
            roster_entry=cls.roster_entry,
        )
        cls.identity = CharacterSheetFactory(character=cls.character)
        cls.persona = cls.identity.primary_persona
        # A cast names a running scene only from that scene's room.
        cls.character.db_location = room
        cls.character.save(update_fields=["db_location"])

        CharacterAnimaFactory(character=cls.character.sheet_data, current=20, maximum=30)
        CharacterVitals.objects.create(
            character_sheet=cls.identity,
            health=50,
            max_health=50,
            base_max_health=50,
        )

        cls.target_account = AccountFactory()
        cls.target_character = CharacterFactory(location=room)
        cls.target_roster_entry = RosterEntryFactory(
            character_sheet__character=cls.target_character
        )
        cls.target_player_data = PlayerDataFactory(account=cls.target_account)
        cls.target_tenure = RosterTenureFactory(
            player_data=cls.target_player_data,
            roster_entry=cls.target_roster_entry,
        )
        cls.target_identity = CharacterSheetFactory(character=cls.target_character)
        cls.target_persona = cls.target_identity.primary_persona
        CharacterVitals.objects.create(
            character_sheet=cls.target_identity,
            health=50,
            max_health=50,
            base_max_health=50,
        )

    def setUp(self) -> None:
        self.client.force_authenticate(user=self.account)
        self.accrue_patcher = patch("world.scenes.action_services.accrue")
        self.accrue_patcher.start()

    def tearDown(self) -> None:
        self.accrue_patcher.stop()

    def _cast_url(self) -> str:
        return reverse("sceneactionrequest-cast")

    @tag("regression")
    def test_a_cast_at_a_face_not_worn_is_refused(self) -> None:
        """Regression for #5403."""
        # She wore the Fox, then took it off.
        mask = create_mask(self.target_identity, name="Grey Fox")
        set_active_persona(mask.character_sheet, mask.character_sheet.primary_persona)
        technique = make_castable_technique()
        CharacterTechniqueFactory(character=self.identity, technique=technique)
        for named in ({"target_persona": mask.pk}, {"target_persona_ids": [mask.pk]}):
            data = {
                "scene": self.scene.pk,
                "initiator_persona": self.persona.pk,
                "technique_id": technique.pk,
                **named,
            }
            response = self.client.post(self._cast_url(), data, format="json")
            assert response.status_code == status.HTTP_400_BAD_REQUEST, response.data
            assert response.data == {"detail": CANNOT_SEE_THEM_MESSAGE}
        assert not SceneActionRequest.objects.exists()

    def test_immediate_cast_resolves_and_returns_result(self) -> None:
        """Self-cast (no target) resolves immediately; response includes result."""
        technique = make_castable_technique()
        CharacterTechniqueFactory(character=self.identity, technique=technique)
        data = {
            "scene": self.scene.pk,
            "initiator_persona": self.persona.pk,
            "technique_id": technique.pk,
        }
        response = self.client.post(self._cast_url(), data, format="json")
        assert response.status_code == status.HTTP_201_CREATED
        assert response.data["status"] == ActionRequestStatus.RESOLVED
        assert "result" in response.data
        assert response.data["result"]["action_key"] == "cast"
        assert "encounter" not in response.data

    def test_immediate_cast_power_ledger_in_result(self) -> None:
        """Immediate cast includes power_ledger in the result payload."""
        technique = make_castable_technique()
        CharacterTechniqueFactory(character=self.identity, technique=technique)
        data = {
            "scene": self.scene.pk,
            "initiator_persona": self.persona.pk,
            "technique_id": technique.pk,
        }
        response = self.client.post(self._cast_url(), data, format="json")
        assert response.status_code == status.HTTP_201_CREATED
        # power_ledger may be None if no environment modifiers are present, but
        # the key must be present in the result payload.
        assert "power_ledger" in response.data["result"]

    def test_immediate_cast_defaults_soulfray_consented_false(self) -> None:
        """#3573: omitting soulfray_consented reaches _resolve_and_pose_cast as False.

        The web cast path's confirm_soulfray_risk defaults True (must never halt on
        the caster's own soulfray warning), so soulfray_consented must be threaded
        as an explicit bool rather than derived from confirm_soulfray_risk - a client
        that never mentions soulfray_consented must not be silently stamped consented.
        """
        technique = make_castable_technique()
        CharacterTechniqueFactory(character=self.identity, technique=technique)
        data = {
            "scene": self.scene.pk,
            "initiator_persona": self.persona.pk,
            "technique_id": technique.pk,
        }
        with patch(
            "world.scenes.cast_services._resolve_and_pose_cast",
            return_value=(None, None, None),
        ) as mock_resolve:
            response = self.client.post(self._cast_url(), data, format="json")
        assert response.status_code == status.HTTP_201_CREATED
        assert mock_resolve.call_args.kwargs["soulfray_consented"] is False

    def test_immediate_cast_forwards_soulfray_consented_true(self) -> None:
        """#3573: soulfray_consented=true in the request reaches _resolve_and_pose_cast."""
        technique = make_castable_technique()
        CharacterTechniqueFactory(character=self.identity, technique=technique)
        data = {
            "scene": self.scene.pk,
            "initiator_persona": self.persona.pk,
            "technique_id": technique.pk,
            "soulfray_consented": True,
        }
        with patch(
            "world.scenes.cast_services._resolve_and_pose_cast",
            return_value=(None, None, None),
        ) as mock_resolve:
            response = self.client.post(self._cast_url(), data, format="json")
        assert response.status_code == status.HTTP_201_CREATED
        assert mock_resolve.call_args.kwargs["soulfray_consented"] is True

    @tag("regression")
    def test_an_ephemeral_scene_cast_response_names_no_stored_row(self) -> None:
        """Regression for #5373.

        An ephemeral scene stores no outcome row, so the cast response carries no
        ``outcome_interaction`` id (the row's id is a negative stand-in, not a stored pk).
        """
        from evennia_extensions.factories import RoomProfileFactory
        from world.scenes.constants import ScenePrivacyMode

        room_profile = RoomProfileFactory(is_public=False)
        room = room_profile.objectdb
        scene = SceneFactory(location=room_profile, privacy_mode=ScenePrivacyMode.EPHEMERAL)
        home = self.character.db_location
        self.addCleanup(setattr, self.character, "db_location", home)
        self.character.db_location = room
        self.character.save(update_fields=["db_location"])
        technique = make_castable_technique()
        CharacterTechniqueFactory(character=self.identity, technique=technique)
        data = {
            "scene": scene.pk,
            "initiator_persona": self.persona.pk,
            "technique_id": technique.pk,
        }

        response = self.client.post(self._cast_url(), data, format="json")

        assert response.status_code == status.HTTP_201_CREATED
        assert response.data["status"] == ActionRequestStatus.RESOLVED
        assert "outcome_interaction" not in response.data

    def test_a_charm_cast_at_another_pc_resolves_at_once(self) -> None:
        """A cast carrying a behaviour-changing condition at another PC resolves now (#5347).

        Only the condition waits for her answer; the cast itself never does.
        """
        technique = make_castable_technique(hostile=False)
        attach_behavior_altering_condition(technique)
        CharacterTechniqueFactory(character=self.identity, technique=technique)
        data = {
            "scene": self.scene.pk,
            "initiator_persona": self.persona.pk,
            "technique_id": technique.pk,
            "target_persona": self.target_persona.pk,
        }
        response = self.client.post(self._cast_url(), data, format="json")
        assert response.status_code == status.HTTP_201_CREATED
        assert response.data["status"] == ActionRequestStatus.RESOLVED
        assert "result" in response.data

    def test_cast_unknown_technique_returns_400(self) -> None:
        """Casting a technique the initiator does not know → 400."""
        technique = make_castable_technique()
        # Do NOT grant the technique to the persona
        data = {
            "scene": self.scene.pk,
            "initiator_persona": self.persona.pk,
            "technique_id": technique.pk,
        }
        response = self.client.post(self._cast_url(), data, format="json")
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_cast_wrong_persona_returns_400(self) -> None:
        """Using a persona belonging to a different account → 400."""
        technique = make_castable_technique()
        data = {
            "scene": self.scene.pk,
            "initiator_persona": self.target_persona.pk,
            "technique_id": technique.pk,
        }
        response = self.client.post(self._cast_url(), data, format="json")
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_cast_missing_scene_returns_404(self) -> None:
        """Non-existent (or inactive) scene id → 404."""
        technique = make_castable_technique()
        CharacterTechniqueFactory(character=self.identity, technique=technique)
        data = {
            "scene": 999999,
            "initiator_persona": self.persona.pk,
            "technique_id": technique.pk,
        }
        response = self.client.post(self._cast_url(), data, format="json")
        assert response.status_code == status.HTTP_404_NOT_FOUND

    @tag("regression")
    def test_cast_naming_a_scene_in_another_room_is_refused(self) -> None:
        """Regression for #3771. The web cast accepted the id of any running scene."""
        technique = make_castable_technique()
        CharacterTechniqueFactory(character=self.identity, technique=technique)
        elsewhere = SceneFactory(room=RoomProfileFactory().objectdb)
        data = {
            "scene": elsewhere.pk,
            "initiator_persona": self.persona.pk,
            "technique_id": technique.pk,
        }
        response = self.client.post(self._cast_url(), data, format="json")
        assert response.status_code == status.HTTP_404_NOT_FOUND, response.data
        assert response.data["detail"] == "Active scene not found."
        assert not SceneActionRequest.objects.filter(scene=elsewhere).exists()

    @tag("regression")
    def test_enhanced_action_naming_a_scene_in_another_room_is_refused(self) -> None:
        """Regression for #3771. An action carrying a technique casts it, and also accepted
        the id of any running scene."""
        technique = make_castable_technique()
        CharacterTechniqueFactory(character=self.identity, technique=technique)
        ActionEnhancement.objects.create(
            base_action_key="intimidate",
            variant_name="Looming Intimidation",
            source_type="technique",
            technique=technique,
        )
        elsewhere = SceneFactory(room=RoomProfileFactory().objectdb)
        data = {
            "scene": elsewhere.pk,
            "initiator_persona": self.persona.pk,
            "target_persona": self.target_persona.pk,
            "action_key": "intimidate",
            "technique_id": technique.pk,
        }
        response = self.client.post(reverse("sceneactionrequest-list"), data, format="json")
        assert response.status_code == status.HTTP_404_NOT_FOUND, response.data
        assert response.data["detail"] == "Active scene not found."
        assert not SceneActionRequest.objects.filter(scene=elsewhere).exists()

    @tag("regression")
    def test_plain_action_naming_a_scene_in_another_room_is_refused(self) -> None:
        """Regression for #3771. An action with no technique accepted the id of any
        running scene."""
        elsewhere = SceneFactory(room=RoomProfileFactory().objectdb)
        data = {
            "scene": elsewhere.pk,
            "initiator_persona": self.persona.pk,
            "target_persona": self.target_persona.pk,
            "action_key": "intimidate",
        }
        response = self.client.post(reverse("sceneactionrequest-list"), data, format="json")
        assert response.status_code == status.HTTP_404_NOT_FOUND, response.data
        assert response.data["detail"] == "Active scene not found."
        assert not SceneActionRequest.objects.filter(scene=elsewhere).exists()

    def _name_scene_twice(self, scene: Scene) -> list[int]:
        """The statuses of a plain action and a cast that name ``scene``."""
        technique = make_castable_technique()
        CharacterTechniqueFactory(character=self.identity, technique=technique)
        body = {"scene": scene.pk, "initiator_persona": self.persona.pk}
        action = {**body, "target_persona": self.target_persona.pk, "action_key": "intimidate"}
        cast = {**body, "technique_id": technique.pk}
        return [
            self.client.post(reverse("sceneactionrequest-list"), action, format="json").status_code,
            self.client.post(self._cast_url(), cast, format="json").status_code,
        ]

    @tag("regression")
    def test_a_scene_with_no_room_takes_no_action_from_an_outsider(self) -> None:
        """Regression for #5034. Any player could act and cast in a running roomless scene."""
        battlefield = SceneFactory()
        assert self._name_scene_twice(battlefield) == [status.HTTP_404_NOT_FOUND] * 2
        assert not SceneActionRequest.objects.filter(scene=battlefield).exists()

    @tag("regression")
    def test_a_character_who_is_nowhere_takes_part_in_no_roomless_scene(self) -> None:
        """Regression for #5034. A character with no room read as standing in a roomless scene."""
        self.character.location = None
        assert self._name_scene_twice(SceneFactory()) == [status.HTTP_404_NOT_FOUND] * 2

    def test_a_scene_with_no_room_takes_actions_from_the_people_in_it(self) -> None:
        joined = SceneFactory(participants=[self.account])
        assert self._name_scene_twice(joined) == [status.HTTP_201_CREATED] * 2

    def test_a_battle_takes_actions_from_the_characters_enlisted_in_it(self) -> None:
        battle = BattleFactory()
        BattleParticipantFactory(battle=battle, character_sheet=self.identity)
        assert self._name_scene_twice(battle.scene) == [status.HTTP_201_CREATED] * 2

    def test_unauthenticated_cast_returns_403(self) -> None:
        """Unauthenticated request → 403 (session auth returns forbidden, not 401)."""
        self.client.force_authenticate(user=None)
        technique = make_castable_technique()
        data = {
            "scene": self.scene.pk,
            "initiator_persona": self.persona.pk,
            "technique_id": technique.pk,
        }
        response = self.client.post(self._cast_url(), data, format="json")
        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_hostile_cast_at_other_pc_returns_201_with_encounter(self) -> None:
        """Hostile cast at another PC → 201, response contains an encounter in DECLARING status."""
        technique = make_castable_technique(hostile=True)
        CharacterTechniqueFactory(character=self.identity, technique=technique)
        data = {
            "scene": self.scene.pk,
            "initiator_persona": self.persona.pk,
            "technique_id": technique.pk,
            "target_persona": self.target_persona.pk,
        }
        response = self.client.post(self._cast_url(), data, format="json")
        assert response.status_code == status.HTTP_201_CREATED
        assert "encounter" in response.data
        encounter_data = response.data["encounter"]
        assert encounter_data["status"] == RoundStatus.DECLARING

    def test_cast_technique_without_action_template_returns_400(self) -> None:
        """Casting a known technique that has no action_template → 400 with the shared line."""
        technique = TechniqueFactory(
            effect_type=BinaryEffectTypeFactory(),
            damage_profile=False,
            # action_template intentionally omitted → None
        )
        CharacterTechniqueFactory(character=self.identity, technique=technique)
        data = {
            "scene": self.scene.pk,
            "initiator_persona": self.persona.pk,
            "technique_id": technique.pk,
        }
        response = self.client.post(self._cast_url(), data, format="json")
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.data["detail"] == "That cannot be done now."

    # ------------------------------------------------------------------
    # Pull-declaration tests (#854)
    # ------------------------------------------------------------------

    _PULL_TIER = 2
    _PULL_RESONANCE_COST = 3
    _STARTING_BALANCE = 10

    def _make_pull_fixture(self, *, hostile: bool = False):
        """Build a TECHNIQUE-anchored thread, resonance balance, and pull tier cost.

        Returns (technique, character_resonance, resonance, thread) so the
        caller can compose the POST payload and verify balance changes.
        Fresh rows per test — balance mutations must not leak via the identity map.
        """
        technique, character_resonance, resonance, thread = make_cast_pull_fixture(
            self.identity,
            hostile=hostile,
            tier=self._PULL_TIER,
            resonance_cost=self._PULL_RESONANCE_COST,
            starting_balance=self._STARTING_BALANCE,
        )
        CharacterTechniqueFactory(character=self.identity, technique=technique)
        return technique, character_resonance, resonance, thread

    def test_immediate_cast_with_pull_charges_and_succeeds(self) -> None:
        """POST with pull declaration on a self-cast → 201 RESOLVED; balance debited."""
        technique, character_resonance, resonance, thread = self._make_pull_fixture()
        data = {
            "scene": self.scene.pk,
            "initiator_persona": self.persona.pk,
            "technique_id": technique.pk,
            "pull": {
                "resonance_id": resonance.pk,
                "tier": self._PULL_TIER,
                "thread_ids": [thread.pk],
            },
        }
        response = self.client.post(self._cast_url(), data, format="json")
        assert response.status_code == status.HTTP_201_CREATED
        assert response.data["status"] == ActionRequestStatus.RESOLVED
        character_resonance.refresh_from_db()
        assert character_resonance.balance == self._STARTING_BALANCE - self._PULL_RESONANCE_COST

    def test_cast_pull_unaffordable_returns_400(self) -> None:
        """Zero balance on a pull attempt → 400; no new RESOLVED request row created."""
        technique, character_resonance, resonance, thread = self._make_pull_fixture()
        character_resonance.balance = 0
        character_resonance.save(update_fields=["balance"])

        before_count = SceneActionRequest.objects.count()
        data = {
            "scene": self.scene.pk,
            "initiator_persona": self.persona.pk,
            "technique_id": technique.pk,
            "pull": {
                "resonance_id": resonance.pk,
                "tier": self._PULL_TIER,
                "thread_ids": [thread.pk],
            },
        }
        response = self.client.post(self._cast_url(), data, format="json")
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        # The whole cast rolled back — no new request rows.
        assert SceneActionRequest.objects.count() == before_count

    def test_hostile_cast_with_pull_rejected(self) -> None:
        """Declaring a pull on a hostile cast → 400; 'pull' key in the error payload."""
        technique, _cr, resonance, thread = self._make_pull_fixture(hostile=True)
        data = {
            "scene": self.scene.pk,
            "initiator_persona": self.persona.pk,
            "technique_id": technique.pk,
            "target_persona": self.target_persona.pk,
            "pull": {
                "resonance_id": resonance.pk,
                "tier": self._PULL_TIER,
                "thread_ids": [thread.pk],
            },
        }
        response = self.client.post(self._cast_url(), data, format="json")
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "pull" in response.data

    def test_benign_cast_at_another_pc_charges_its_pull_at_once(self) -> None:
        """A benign cast at another PC resolves now, so its pull is charged now (#5347)."""
        technique, character_resonance, resonance, thread = self._make_pull_fixture()
        data = {
            "scene": self.scene.pk,
            "initiator_persona": self.persona.pk,
            "technique_id": technique.pk,
            "target_persona": self.target_persona.pk,
            "pull": {
                "resonance_id": resonance.pk,
                "tier": self._PULL_TIER,
                "thread_ids": [thread.pk],
            },
        }
        response = self.client.post(self._cast_url(), data, format="json")
        assert response.status_code == status.HTTP_201_CREATED
        assert response.data["status"] == ActionRequestStatus.RESOLVED
        character_resonance.refresh_from_db()
        assert character_resonance.balance == self._STARTING_BALANCE - self._PULL_RESONANCE_COST

    def test_pull_validation_does_not_fetch_character_sheet(self) -> None:
        """Serializer pull validation uses persona.character_sheet_id (free cached FK).

        Regression guard for the query-avoidance fix in #1455: previously
        ``_validate_cast_pull`` called ``build_cast_pull_declaration(persona.character_sheet, ...)``
        which triggered a SELECT on CharacterSheet.  The fix passes
        ``persona.character_sheet_id`` so no extra round-trip is issued.

        This test counts queries for the validation path (400 on hostile cast —
        aborts before the cast itself) and asserts the sheet SELECT is absent.
        We reuse the hostile fixture because it short-circuits early, giving us a
        tight query window around exactly the validation code.
        """
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        technique, _cr, resonance, thread = self._make_pull_fixture(hostile=True)
        data = {
            "scene": self.scene.pk,
            "initiator_persona": self.persona.pk,
            "technique_id": technique.pk,
            "target_persona": self.target_persona.pk,
            "pull": {
                "resonance_id": resonance.pk,
                "tier": self._PULL_TIER,
                "thread_ids": [thread.pk],
            },
        }
        with CaptureQueriesContext(connection) as ctx:
            response = self.client.post(self._cast_url(), data, format="json")
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        # No query should touch CharacterSheet's table for the persona lookup
        # (persona.character_sheet_id is a cached FK id — no SELECT needed). Table
        # name is derived, not hardcoded: a stale string here would go silently
        # vacuous (never matching any real table) rather than catching a regression.
        sheet_table = CharacterSheet._meta.db_table
        sheet_fetches = [q["sql"] for q in ctx.captured_queries if sheet_table in q["sql"]]
        assert sheet_fetches == [], (
            f"Unexpected CharacterSheet SELECT(s) in pull validation: {sheet_fetches}"
        )

    def test_cast_response_includes_action_interaction(self) -> None:
        """Immediate cast response exposes action_interaction as the FK integer."""
        technique = make_castable_technique()
        CharacterTechniqueFactory(character=self.identity, technique=technique)
        data = {
            "scene": self.scene.pk,
            "initiator_persona": self.persona.pk,
            "technique_id": technique.pk,
        }
        response = self.client.post(self._cast_url(), data, format="json")
        assert response.status_code == status.HTTP_201_CREATED
        assert "action_interaction" in response.data
        assert response.data["action_interaction"] is not None
        request_id = response.data["id"]
        db_request = SceneActionRequest.objects.get(pk=request_id)
        assert response.data["action_interaction"] == db_request.action_interaction_id


class CastableTechniquesEndpointTestCase(APITestCase):
    """Tests for GET /api/action-requests/castable-techniques/."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.account = AccountFactory()
        cls.character = CharacterSheetFactory().character
        cls.roster_entry = RosterEntryFactory(character_sheet__character=cls.character)
        cls.player_data = PlayerDataFactory(account=cls.account)
        cls.tenure = RosterTenureFactory(
            player_data=cls.player_data,
            roster_entry=cls.roster_entry,
        )
        cls.identity = CharacterSheetFactory(character=cls.character)
        cls.persona = cls.identity.primary_persona

        cls.other_account = AccountFactory()
        cls.other_character = CharacterFactory()
        cls.other_roster_entry = RosterEntryFactory(character_sheet__character=cls.other_character)
        cls.other_player_data = PlayerDataFactory(account=cls.other_account)
        cls.other_tenure = RosterTenureFactory(
            player_data=cls.other_player_data,
            roster_entry=cls.other_roster_entry,
        )
        cls.other_identity = CharacterSheetFactory(character=cls.other_character)
        cls.other_persona = cls.other_identity.primary_persona

    def setUp(self) -> None:
        self.client.force_authenticate(user=self.account)

    def _url(self) -> str:
        return reverse("sceneactionrequest-castable-techniques")

    def test_returns_only_castable_techniques(self) -> None:
        """Only techniques with action_template (castable standalone) are returned."""
        castable = make_castable_technique()
        non_castable = TechniqueFactory(effect_type=BinaryEffectTypeFactory(), damage_profile=False)
        CharacterTechniqueFactory(character=self.identity, technique=castable)
        CharacterTechniqueFactory(character=self.identity, technique=non_castable)
        response = self.client.get(self._url(), {"initiator_persona": self.persona.pk})
        assert response.status_code == status.HTTP_200_OK
        ids = [t["id"] for t in response.data]
        assert castable.pk in ids
        assert non_castable.pk not in ids

    def test_includes_hostile_flag(self) -> None:
        """Each technique in the list includes a boolean hostile field."""
        benign = make_castable_technique(hostile=False)
        CharacterTechniqueFactory(character=self.identity, technique=benign)
        response = self.client.get(self._url(), {"initiator_persona": self.persona.pk})
        assert response.status_code == status.HTTP_200_OK
        assert len(response.data) >= 1
        result = next(t for t in response.data if t["id"] == benign.pk)
        assert result["hostile"] is False

    def test_includes_reactive_anima_cost_for_ward_bearing_technique(self) -> None:
        """#3573: a ward-bearing technique's reactive_anima_cost is exposed; a
        mundane technique's is None. Same resolution PlayerAction.reactive_anima_cost
        uses (protective_condition_and_flavor), so the standalone cast UI can offer
        a Soulfray consent toggle before the caster commits to holding the ward."""
        from world.magic.effect_palette_content import (
            FORCE_FIELD_TECHNIQUE_NAME,
            ensure_force_field_content,
        )
        from world.magic.models import Technique

        ensure_force_field_content()
        aegis_field = Technique.objects.get(name=FORCE_FIELD_TECHNIQUE_NAME)
        CharacterTechniqueFactory(character=self.identity, technique=aegis_field)
        expected = aegis_field.condition_applications.get().condition.reactive_anima_cost

        mundane = make_castable_technique(hostile=False)
        CharacterTechniqueFactory(character=self.identity, technique=mundane)

        response = self.client.get(self._url(), {"initiator_persona": self.persona.pk})
        assert response.status_code == status.HTTP_200_OK
        warded_result = next(t for t in response.data if t["id"] == aegis_field.pk)
        assert warded_result["reactive_anima_cost"] == expected
        mundane_result = next(t for t in response.data if t["id"] == mundane.pk)
        assert mundane_result["reactive_anima_cost"] is None

    def test_does_not_return_other_characters_techniques(self) -> None:
        """Techniques known only by another character do not appear."""
        technique = make_castable_technique()
        CharacterTechniqueFactory(character=self.other_identity, technique=technique)
        response = self.client.get(self._url(), {"initiator_persona": self.persona.pk})
        assert response.status_code == status.HTTP_200_OK
        ids = [t["id"] for t in response.data]
        assert technique.pk not in ids

    def test_missing_initiator_persona_returns_400(self) -> None:
        """Missing initiator_persona query param → 400."""
        response = self.client.get(self._url())
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_wrong_account_persona_returns_400(self) -> None:
        """Passing a persona that belongs to a different account → 400."""
        response = self.client.get(self._url(), {"initiator_persona": self.other_persona.pk})
        assert response.status_code == status.HTTP_400_BAD_REQUEST

    def test_unauthenticated_castable_techniques_returns_403(self) -> None:
        """Unauthenticated request to castable-techniques → 403."""
        self.client.force_authenticate(user=None)
        response = self.client.get(self._url(), {"initiator_persona": self.persona.pk})
        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_shows_owners_custom_description_falling_back_to_catalog(self) -> None:
        """#4099 fix round 1: the web list used to always show the catalog
        description, while telnet's bare ``cast`` already showed the owner's own
        one — this closed that gap."""
        technique = make_castable_technique()
        CharacterTechniqueFactory(
            character=self.identity,
            technique=technique,
            custom_description="Frost blooms where the strike lands.",
        )
        plain = make_castable_technique()
        CharacterTechniqueFactory(character=self.identity, technique=plain)

        response = self.client.get(self._url(), {"initiator_persona": self.persona.pk})
        assert response.status_code == status.HTTP_200_OK
        personalized = next(t for t in response.data if t["id"] == technique.pk)
        assert personalized["description"] == "Frost blooms where the strike lands."
        catalog_only = next(t for t in response.data if t["id"] == plain.pk)
        assert catalog_only["description"] == plain.description

    def test_response_contains_expected_fields(self) -> None:
        """Each entry has id, name, anima_cost, tier, intensity, control, hostile."""
        technique = make_castable_technique()
        CharacterTechniqueFactory(character=self.identity, technique=technique)
        response = self.client.get(self._url(), {"initiator_persona": self.persona.pk})
        assert response.status_code == status.HTTP_200_OK
        assert len(response.data) >= 1
        entry = next(t for t in response.data if t["id"] == technique.pk)
        for field in ("id", "name", "anima_cost", "tier", "intensity", "control", "hostile"):
            assert field in entry, f"Field {field!r} missing from castable-technique entry"


class PerTargetRespondTestCase(APITestCase):
    """Tests for per-target consent via POST /api/action-requests/{id}/respond/ (#572 Task 5)."""

    @classmethod
    def setUpTestData(cls) -> None:
        # Initiator account + persona
        cls.account = AccountFactory()
        cls.character = CharacterSheetFactory().character
        cls.roster_entry = RosterEntryFactory(character_sheet__character=cls.character)
        cls.player_data = PlayerDataFactory(account=cls.account)
        cls.tenure = RosterTenureFactory(
            player_data=cls.player_data,
            roster_entry=cls.roster_entry,
        )
        cls.identity = CharacterSheetFactory(character=cls.character)
        cls.persona = cls.identity.primary_persona

        # Primary target account + persona
        cls.target_account = AccountFactory()
        cls.target_character = CharacterFactory()
        cls.target_roster_entry = RosterEntryFactory(
            character_sheet__character=cls.target_character
        )
        cls.target_player_data = PlayerDataFactory(account=cls.target_account)
        cls.target_tenure = RosterTenureFactory(
            player_data=cls.target_player_data,
            roster_entry=cls.target_roster_entry,
        )
        cls.target_identity = CharacterSheetFactory(character=cls.target_character)
        cls.target_persona = cls.target_identity.primary_persona

        # Additional target account + persona
        cls.extra_account = AccountFactory()
        cls.extra_character = CharacterFactory()
        cls.extra_roster_entry = RosterEntryFactory(character_sheet__character=cls.extra_character)
        cls.extra_player_data = PlayerDataFactory(account=cls.extra_account)
        cls.extra_tenure = RosterTenureFactory(
            player_data=cls.extra_player_data,
            roster_entry=cls.extra_roster_entry,
        )
        cls.extra_identity = CharacterSheetFactory(character=cls.extra_character)
        cls.extra_persona = cls.extra_identity.primary_persona

        cls.scene = SceneFactory()

    def _make_request_with_additional(self) -> tuple:
        """Create a SceneActionRequest + a SceneActionTarget row for extra_persona."""
        action_request = SceneActionRequestFactory(
            scene=self.scene,
            initiator_persona=self.persona,
            target_persona=self.target_persona,
            action_key="persuade",
        )
        action_target = SceneActionTargetFactory(
            action_request=action_request,
            target_persona=self.extra_persona,
        )
        return action_request, action_target

    @patch("world.scenes.action_views.respond_to_action_target")
    def test_per_target_accept_resolves_that_row(self, mock_respond: MagicMock) -> None:
        """POSTing target_persona_id with accept calls respond_to_action_target on that row."""
        mock_respond.return_value = _make_enhanced_result("persuade")
        action_request, action_target = self._make_request_with_additional()
        self.client.force_authenticate(user=self.extra_account)
        url = reverse("sceneactionrequest-respond", kwargs={"pk": action_request.pk})
        response = self.client.post(
            url,
            {"decision": ConsentDecision.ACCEPT, "target_persona_id": self.extra_persona.pk},
            format="json",
        )
        assert response.status_code == status.HTTP_200_OK, response.data
        mock_respond.assert_called_once_with(
            action_target=action_target,
            decision=ConsentDecision.ACCEPT,
            difficulty=None,
            resist_effort="",
            blacklist_actor=False,
        )
        # Response carries the row's id and action_request_id
        assert response.data["action_target_id"] == action_target.pk
        assert response.data["action_request_id"] == action_request.pk

    @patch("world.scenes.action_views.respond_to_action_target")
    def test_per_target_accept_primary_request_untouched(self, mock_respond: MagicMock) -> None:
        """Responding to an additional target row leaves the primary request PENDING."""
        mock_respond.return_value = None
        action_request, _action_target = self._make_request_with_additional()
        self.client.force_authenticate(user=self.extra_account)
        url = reverse("sceneactionrequest-respond", kwargs={"pk": action_request.pk})
        self.client.post(
            url,
            {"decision": ConsentDecision.DENY, "target_persona_id": self.extra_persona.pk},
            format="json",
        )
        action_request.refresh_from_db()
        assert action_request.status == ActionRequestStatus.PENDING

    def test_unknown_target_persona_id_returns_404(self) -> None:
        """A target_persona_id with no matching SceneActionTarget row → 404."""
        action_request, _ = self._make_request_with_additional()
        self.client.force_authenticate(user=self.extra_account)
        url = reverse("sceneactionrequest-respond", kwargs={"pk": action_request.pk})
        response = self.client.post(
            url,
            {"decision": ConsentDecision.ACCEPT, "target_persona_id": 999999},
            format="json",
        )
        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_wrong_account_cannot_respond_for_another_persona_returns_403(self) -> None:
        """Requester who does not control that persona → 403."""
        action_request, _ = self._make_request_with_additional()
        # target_account controls target_persona, NOT extra_persona
        self.client.force_authenticate(user=self.target_account)
        url = reverse("sceneactionrequest-respond", kwargs={"pk": action_request.pk})
        response = self.client.post(
            url,
            {"decision": ConsentDecision.ACCEPT, "target_persona_id": self.extra_persona.pk},
            format="json",
        )
        assert response.status_code == status.HTTP_403_FORBIDDEN

    @patch("world.scenes.action_views.respond_to_action_request")
    def test_absent_target_persona_id_uses_primary_path(self, mock_respond: MagicMock) -> None:
        """Omitting target_persona_id falls through to the original primary-target branch."""
        mock_respond.return_value = _make_enhanced_result("persuade")
        action_request, _ = self._make_request_with_additional()
        self.client.force_authenticate(user=self.target_account)
        url = reverse("sceneactionrequest-respond", kwargs={"pk": action_request.pk})
        response = self.client.post(
            url,
            {"decision": ConsentDecision.ACCEPT},
            format="json",
        )
        assert response.status_code == status.HTTP_200_OK, response.data
        mock_respond.assert_called_once()

    @patch("world.scenes.action_views.respond_to_action_target")
    def test_per_target_accept_value_error_returns_400(self, mock_respond: MagicMock) -> None:
        """A ValueError from respond_to_action_target (e.g. no action_template) returns 400."""
        mock_respond.side_effect = ValueError("Cannot resolve action: no ActionTemplate set.")
        action_request, _action_target = self._make_request_with_additional()
        self.client.force_authenticate(user=self.extra_account)
        url = reverse("sceneactionrequest-respond", kwargs={"pk": action_request.pk})
        response = self.client.post(
            url,
            {"decision": ConsentDecision.ACCEPT, "target_persona_id": self.extra_persona.pk},
            format="json",
        )
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.data["detail"] == "That action request could not be carried out."


class TestSceneActionTargetViewSet(APITestCase):
    """GET /api/action-targets/ lists the requester's pending additional-target rows (#1177)."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.account = AccountFactory()
        cls.character = CharacterSheetFactory().character
        cls.roster_entry = RosterEntryFactory(character_sheet__character=cls.character)
        cls.player_data = PlayerDataFactory(account=cls.account)
        cls.tenure = RosterTenureFactory(
            player_data=cls.player_data,
            roster_entry=cls.roster_entry,
        )
        cls.identity = CharacterSheetFactory(character=cls.character)
        cls.my_persona = cls.identity.primary_persona

        cls.other_account = AccountFactory()
        cls.other_character = CharacterFactory()
        cls.other_roster_entry = RosterEntryFactory(character_sheet__character=cls.other_character)
        cls.other_player_data = PlayerDataFactory(account=cls.other_account)
        cls.other_tenure = RosterTenureFactory(
            player_data=cls.other_player_data,
            roster_entry=cls.other_roster_entry,
        )
        cls.other_identity = CharacterSheetFactory(character=cls.other_character)
        cls.other_persona = cls.other_identity.primary_persona

        cls.scene = SceneFactory(participants=[cls.account])

    def setUp(self) -> None:
        self.client.force_authenticate(user=self.account)

    def test_lists_only_my_pending_target_rows(self) -> None:
        request = SceneActionRequestFactory(scene=self.scene, initiator_persona=self.other_persona)
        mine = SceneActionTargetFactory(
            action_request=request,
            target_persona=self.my_persona,
            status=ActionRequestStatus.PENDING,
        )
        SceneActionTargetFactory(  # someone else's row — must not appear
            action_request=request,
            target_persona=self.other_persona,
            status=ActionRequestStatus.PENDING,
        )

        resp = self.client.get(f"/api/action-targets/?scene={self.scene.pk}&status=pending")

        self.assertEqual(resp.status_code, 200)
        ids = [r["action_target_id"] for r in resp.json()["results"]]
        self.assertEqual(ids, [mine.pk])
        row = resp.json()["results"][0]
        self.assertEqual(row["target_persona_id"], self.my_persona.pk)
        self.assertEqual(row["initiator_name"], self.other_persona.name)
        self.assertIn("action_key", row)
        self.assertIn("pose_text", row)

    def test_status_filter_excludes_resolved(self) -> None:
        request = SceneActionRequestFactory(scene=self.scene, initiator_persona=self.other_persona)
        SceneActionTargetFactory(
            action_request=request,
            target_persona=self.my_persona,
            status=ActionRequestStatus.RESOLVED,
        )
        resp = self.client.get(f"/api/action-targets/?scene={self.scene.pk}&status=pending")
        self.assertEqual(resp.json()["results"], [])
