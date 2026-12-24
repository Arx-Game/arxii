"""Tests for the treatment-candidate discovery endpoint (#1486).

Verifies ``GET /api/conditions/treatments/?target_persona_id=<id>`` resolves the
helper via the ``X-Character-ID`` header, resolves the active scene at the
helper's location, lists the treatments on offer there, and refuses a request that
lacks any of them.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

from django.db import connection
from django.test import TestCase, tag
from django.test.utils import CaptureQueriesContext
from rest_framework import status
from rest_framework.test import APIClient

from evennia_extensions.factories import AccountFactory, CharacterFactory, ObjectDBFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.conditions.constants import TARGET_EFFECT_CONDITION, TreatmentTargetKind
from world.conditions.factories import (
    ConditionInstanceFactory,
    ConditionTemplateFactory,
    TreatmentTemplateFactory,
)
from world.roster.factories import (
    PlayerDataFactory,
    RosterEntryFactory,
    RosterTenureFactory,
)
from world.scenes.factories import SceneFactory


def _give_account_character(account, character) -> None:
    """Wire ``account`` so ``get_available_characters()`` returns ``character``.

    Mirrors the helper in ``test_condition_instance_retrieve.py``: a PlayerData
    with a RosterTenure on a RosterEntry whose CharacterSheet points at the
    character, so the roster ownership check in ``ActingPersonaMixin`` passes.
    """
    player_data = PlayerDataFactory(account=account)
    roster_entry = RosterEntryFactory(character_sheet__character=character)
    RosterTenureFactory(player_data=player_data, roster_entry=roster_entry)


class TreatmentCandidateViewTests(TestCase):
    """Tests for the TreatmentCandidateViewSet discovery endpoint."""

    def setUp(self) -> None:
        # Evennia ObjectDB fixtures must be built in setUp, not setUpTestData:
        # the idmapper's DbHolder is un-deepcopyable, so the classmethod
        # snapshot machinery raises copy.Error (the DbHolder setUpTestData trap;
        # see test_consent_commands.py for the same note).
        self.room = ObjectDBFactory(
            db_key="Clinic",
            db_typeclass_path="typeclasses.rooms.Room",
        )
        self.helper_char = CharacterFactory(location=self.room)
        self.target_char = CharacterFactory(location=self.room)
        self.helper_sheet = CharacterSheetFactory(character=self.helper_char)
        self.target_sheet = CharacterSheetFactory(character=self.target_char)

        self.user = AccountFactory()
        _give_account_character(self.user, self.helper_char)

        self.condition = ConditionTemplateFactory(name="Test Ailment")
        self.treatment = TreatmentTemplateFactory(
            target_condition=self.condition,
            target_kind=TreatmentTargetKind.PRIMARY,
            requires_bond=False,
            scene_required=True,
        )
        self.instance = ConditionInstanceFactory(
            target=self.target_char,
            condition=self.condition,
        )

        self.client = APIClient()
        self.client.force_authenticate(user=self.user)

    def _bust_scene_cache(self) -> None:
        """Clear the per-location active-scene cache the telnet test busts."""
        if hasattr(self.room, "_active_scene_cache"):
            del self.room._active_scene_cache

    def _get(
        self,
        *,
        character_header: str | None = "present",
        target_persona_id: str | None = "present",
    ) -> object:
        """Issue a GET with the X-Character-ID header and target_persona_id.

        ``character_header``/``target_persona_id`` of ``"present"`` mean "use the
        real fixture id"; pass ``None`` to omit that param/header.
        """
        headers: dict[str, str] = {}
        if character_header == "present":
            headers["HTTP_X_CHARACTER_ID"] = str(self.helper_char.id)
        elif character_header is not None:
            headers["HTTP_X_CHARACTER_ID"] = character_header

        query = ""
        if target_persona_id == "present":
            query = f"?target_persona_id={self.target_sheet.primary_persona.id}"
        elif target_persona_id is not None:
            query = f"?target_persona_id={target_persona_id}"

        return self.client.get(f"/api/conditions/treatments/{query}", **headers)

    def test_requires_target_persona_id(self) -> None:
        """No target_persona_id param -> 400 with the required-message."""
        response = self._get(target_persona_id=None)
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.data["detail"] == "target_persona_id is required."

    def test_unknown_target_persona_returns_404(self) -> None:
        """Bogus target_persona_id -> 404 with 'Target persona not found.'"""
        response = self._get(target_persona_id="99999999")
        assert response.status_code == status.HTTP_404_NOT_FOUND
        assert response.data["detail"] == "Target persona not found."

    def test_no_character_header_returns_404(self) -> None:
        """Missing X-Character-ID header -> 404 with 'No character found.'"""
        response = self._get(character_header=None)
        assert response.status_code == status.HTTP_404_NOT_FOUND
        assert response.data["detail"] == "No character found."

    def test_a_signed_out_request_is_refused(self) -> None:
        """Whose wounds can be treated is for a signed-in player to ask."""
        self.client.force_authenticate(user=None)
        response = self._get()
        assert response.status_code in (
            status.HTTP_401_UNAUTHORIZED,
            status.HTTP_403_FORBIDDEN,
        )
        assert "candidates" not in response.data

    def test_she_cannot_ask_as_another_players_character(self) -> None:
        """The X-Character-ID header must name a character the account plays."""
        SceneFactory(is_active=True, room=self.room)
        _give_account_character(AccountFactory(), self.target_char)
        response = self._get(character_header=str(self.target_char.id))
        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert "candidates" not in response.data

    def test_no_active_scene_returns_400(self) -> None:
        """Helper + target exist but no active scene at the location -> 400."""
        self._bust_scene_cache()
        response = self._get()
        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.data["detail"] == "You are not in an active scene."

    @patch("world.conditions.services._scene_participant", return_value=True)
    @patch(
        "world.mechanics.engagement.CharacterEngagement.objects.filter",
        return_value=MagicMock(exists=MagicMock(return_value=False)),
    )
    def test_list_returns_candidates(
        self,
        mock_engagement_filter: MagicMock,
        mock_scene_participant: MagicMock,
    ) -> None:
        """Helper & target in an active scene -> 200 with one condition candidate."""
        self._bust_scene_cache()
        SceneFactory(is_active=True, room=self.room)

        response = self._get()
        assert response.status_code == status.HTTP_200_OK, response.data
        assert response.data["scene_id"] is not None
        candidates = response.data["candidates"]
        assert len(candidates) == 1
        candidate = candidates[0]
        assert candidate["target_effect_type"] == TARGET_EFFECT_CONDITION
        assert candidate["treatment"]["name"] == self.treatment.name
        assert candidate["target_effect"]["id"] == self.instance.id
        assert candidate["bond_thread"] is None


class TreatmentCandidateQueryCountTests(TestCase):
    """The candidate list loads its context once, not once per (treatment, effect) pair."""

    def setUp(self) -> None:
        self.room = ObjectDBFactory(
            db_key="Clinic",
            db_typeclass_path="typeclasses.rooms.Room",
        )
        self.helper_sheet = CharacterSheetFactory(character=CharacterFactory(location=self.room))
        self.target_sheet = CharacterSheetFactory(character=CharacterFactory(location=self.room))
        self.scene = SceneFactory(is_active=True, room=self.room)

    def _add_pair_rows(self, count: int) -> None:
        """Add *count* treatments, each matching its own open condition on the patient."""
        for index in range(count):
            condition = ConditionTemplateFactory()
            TreatmentTemplateFactory(
                target_condition=condition,
                target_kind=TreatmentTargetKind.PRIMARY,
                scene_required=bool(index % 2),
                once_per_scene_per_helper=True,
                once_per_wound_per_helper=bool(index % 3 == 2),
            )
            ConditionInstanceFactory(target=self.target_sheet.character, condition=condition)

    def _count_queries(self) -> int:
        from world.conditions.services import get_treatment_candidates

        with CaptureQueriesContext(connection) as captured:
            get_treatment_candidates(self.helper_sheet, self.target_sheet, self.scene)
        return len(captured)

    @tag("regression")
    def test_candidate_queries_do_not_grow_with_pairs(self) -> None:
        """Regression for #5363.

        A list over one treatment and one effect and a list over four of each run the
        same number of queries.
        """
        self._add_pair_rows(1)
        few = self._count_queries()
        self._add_pair_rows(3)
        many = self._count_queries()
        assert many == few, f"{few} queries for 1 pair, {many} for 4 pairs"
