"""A bearer is never shown a condition they do not know about (``is_aware=False``)."""

from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock

from django.test import tag
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase

from evennia_extensions.factories import AccountFactory, ObjectDBFactory
from flows.object_states.character_state import CharacterState
from world.character_sheets.factories import CharacterSheetFactory
from world.combat.aftermath import build_aftermath_digest, render_aftermath_digest
from world.combat.constants import EncounterOutcome
from world.combat.factories import (
    CombatEncounterFactory,
    CombatParticipantFactory,
    CombatRoundActionFactory,
)
from world.combat.serializers import ParticipantSerializer
from world.combat.views_outcome_details import _build_outcome_detail
from world.conditions.factories import ConditionInstanceFactory, ConditionTemplateFactory
from world.magic.factories import TechniqueFactory
from world.roster.factories import RosterTenureFactory
from world.scenes.constants import InteractionMode
from world.scenes.factories import InteractionFactory, SceneFactory


def _played_sheet(account):
    """A character sheet ``account`` currently plays."""
    sheet = CharacterSheetFactory()
    RosterTenureFactory(
        roster_entry__character_sheet__character=sheet.character,
        player_data__account=account,
    )
    return sheet


@tag("regression")
class UnawareConditionsHiddenFromBearerTests(APITestCase):
    """Regression for #3771.

    Ysmay carries a hidden charm she does not know about and a fever she does.
    """

    def setUp(self) -> None:
        self.account = AccountFactory()
        self.sheet = _played_sheet(self.account)
        self.character = self.sheet.character
        self.scene = SceneFactory()
        self.encounter = CombatEncounterFactory(scene=self.scene)
        self.participant = CombatParticipantFactory(
            encounter=self.encounter, character_sheet=self.sheet
        )
        self.hidden = self._carry("Hidden Charm", "smiling at nothing", is_aware=False)
        self.known = self._carry("Known Fever", "flushed with fever", is_aware=True)
        self.client.force_authenticate(user=self.account)
        self.headers = {"HTTP_X_CHARACTER_ID": str(self.character.pk)}

    def _carry(self, name: str, seen_as: str, *, is_aware: bool):
        template = ConditionTemplateFactory(
            name=name, is_visible_to_others=True, observer_description=seen_as
        )
        return ConditionInstanceFactory(
            target=self.character, condition=template, is_aware=is_aware
        )

    def _names(self, rows) -> list[str]:
        return sorted(row["name"] for row in rows)

    def test_her_condition_list_leaves_it_out(self) -> None:
        response = self.client.get("/api/conditions/character/", **self.headers)
        self.assertEqual(self._names(response.data), ["Known Fever"])

    def test_her_summary_leaves_it_out(self) -> None:
        response = self.client.get("/api/conditions/character/summary/", **self.headers)
        self.assertEqual(self._names(response.data["conditions"]), ["Known Fever"])
        self.assertEqual(response.data["total_conditions"], 1)

    def test_she_cannot_open_it_by_id(self) -> None:
        response = self.client.get(f"/api/conditions/instances/{self.hidden.pk}/")
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_observing_herself_leaves_it_out_and_another_observer_still_sees_it(self) -> None:
        url = f"/api/conditions/character/observed/?target_id={self.character.pk}"
        own = self.client.get(url, **self.headers)
        self.assertEqual(self._names(own.data), ["Known Fever"])
        # The other observer stands in her room: nobody else is answered (#5403).
        account = AccountFactory()
        neighbour = _played_sheet(account).character
        room = ObjectDBFactory(db_key="Hall", db_typeclass_path="typeclasses.rooms.Room")
        for standing in (self.character, neighbour):
            standing.location = room
            standing.save()
        self.client.force_authenticate(user=account)
        other = self.client.get(url, HTTP_X_CHARACTER_ID=str(neighbour.pk))
        self.assertEqual(self._names(other.data), ["Hidden Charm", "Known Fever"])

    def test_her_combat_row_leaves_it_out_and_staff_still_see_it(self) -> None:
        def rows(account):
            context = {"request": SimpleNamespace(user=account)}
            return ParticipantSerializer(self.participant, context=context).data

        self.assertEqual(self._names(rows(self.account)["active_conditions"]), ["Known Fever"])
        staff = AccountFactory(is_staff=True)
        self.assertEqual(
            self._names(rows(staff)["active_conditions"]), ["Hidden Charm", "Known Fever"]
        )

    def test_looking_at_herself_leaves_it_out_and_another_looker_still_sees_it(self) -> None:
        state = CharacterState(self.character, context=MagicMock())
        own = state.get_display_status(looker=state)
        self.assertIn("flushed with fever", own)
        self.assertNotIn("smiling at nothing", own)
        other = CharacterState(CharacterSheetFactory().character, context=MagicMock())
        self.assertIn("smiling at nothing", state.get_display_status(looker=other))

    def test_the_aftermath_line_leaves_it_out(self) -> None:
        self.encounter.completed_at = timezone.now() + timedelta(minutes=5)
        self.encounter.outcome = EncounterOutcome.VICTORY
        self.encounter.save(update_fields=["completed_at", "outcome"])
        digest = build_aftermath_digest(self.encounter, self.participant)
        text = render_aftermath_digest(digest, include_secret_beat=False)
        self.assertIn("Known Fever", text)
        self.assertNotIn("Hidden Charm", text)

    def test_an_action_outcome_does_not_name_it_to_her(self) -> None:
        technique = TechniqueFactory()
        interaction = InteractionFactory(
            scene=self.scene,
            persona=self.sheet.primary_persona,
            mode=InteractionMode.ACTION,
        )
        self.encounter.round_started_at = timezone.now() - timedelta(minutes=5)
        self.encounter.save(update_fields=["round_started_at"])
        CombatRoundActionFactory(
            participant=self.participant,
            focused_action=technique,
            interaction=interaction,
            # PostgreSQL keys the row on both columns; both conditions were applied before it.
            interaction_timestamp=interaction.timestamp,
        )
        for instance in (self.hidden, self.known):
            instance.source_character = self.character
            instance.source_technique = technique
            instance.save(update_fields=["source_character", "source_technique"])

        labels = " | ".join(
            row.label for row in _build_outcome_detail(interaction.pk, self.account).effects
        )
        self.assertIn("Known Fever", labels)
        self.assertNotIn("Hidden Charm", labels)
