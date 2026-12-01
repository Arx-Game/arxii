"""Journeys for who can tie a stored roll to the character who rolled it (#5373).

Kell wears a mask and rolls in a public scene Hobb also takes part in. Hobb reads the roll
in the stored-roll list under the mask's name. Nothing Hobb can ask the endpoints, by
filter or by field, names Kell's character: asking for Kell's character returns nothing,
while Kell and staff still list Kell's rolls by that character.
"""

from __future__ import annotations

from integration_tests.harness import JourneyCase
from world.checks.factories import CheckTypeFactory
from world.checks.services import record_consequence_outcome
from world.checks.types import ModifierBreakdown
from world.scenes.constants import PersonaType, ScenePrivacyMode
from world.scenes.factories import (
    InteractionFactory,
    PersonaFactory,
    SceneFactory,
    SceneParticipationFactory,
)
from world.scenes.services import set_active_persona

OUTCOMES = "/api/checks/consequence-outcomes/"


class AMaskedRollListedByAnotherPlayer(JourneyCase):
    """Kell rolls under ``<Grey Mask>`` and Hobb, in the same scene, reads the rolls."""

    def setUp(self) -> None:
        super().setUp()
        self.room = self.make_room("The Lantern")
        self.kell = self.make_player("Kell", room=self.room)
        self.hobb = self.make_player("Hobb", room=self.room)
        self.scene = SceneFactory(room=self.room, privacy_mode=ScenePrivacyMode.PUBLIC)
        for player in (self.kell, self.hobb):
            SceneParticipationFactory(scene=self.scene, account=self.account_of(player))
        sheet = self.kell.sheet_data
        mask = PersonaFactory(
            character_sheet=sheet, name="<Grey Mask>", persona_type=PersonaType.TEMPORARY
        )
        set_active_persona(sheet, mask)
        pose = InteractionFactory(persona=mask, scene=self.scene)
        self.roll = record_consequence_outcome(
            sheet,
            CheckTypeFactory(name="<Climb>"),
            None,
            None,
            ModifierBreakdown(),
            action_interaction=pose,
        )

    def listed_by(self, player, **query: object) -> list[dict]:
        response = self.api(self.account_of(player)).get(OUTCOMES, query)
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()["results"]

    def test_hobb_reads_the_roll_under_the_mask_with_no_character(self) -> None:
        (row,) = self.listed_by(self.hobb)
        self.assertEqual(row["roller_name"], "<Grey Mask>")
        self.assertIsNone(row["character"])

    def test_asking_for_kells_character_returns_nothing_to_hobb(self) -> None:
        """Regression for #5373."""
        rows = self.listed_by(self.hobb, character=self.kell.sheet_data.pk)
        self.assertEqual(rows, [])

    def test_a_check_owned_by_her_character_is_named_by_its_category(self) -> None:
        """Regression for #5373."""
        sheet = self.kell.sheet_data
        owned = CheckTypeFactory(name=f"Magic Check - sheet {sheet.pk}", owner_sheet=sheet)
        pose = InteractionFactory(persona=sheet.active_persona, scene=self.scene)
        record_consequence_outcome(
            sheet, owned, None, None, ModifierBreakdown(), action_interaction=pose
        )

        names = {row["check_name"] for row in self.listed_by(self.hobb)}

        self.assertIn(owned.category.name, names)
        self.assertFalse(any(str(sheet.pk) in name for name in names), names)

    def test_kell_lists_her_own_rolls_by_her_character(self) -> None:
        (row,) = self.listed_by(self.kell, character=self.kell.sheet_data.pk)
        self.assertEqual(row["outcome_id"], self.roll.pk)
        self.assertEqual(row["character"], self.kell.sheet_data.pk)
