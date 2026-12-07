"""A tie is between faces (#5403).

The shared scene of ``test_masked_naming_journeys``: Rook is the Stag, Wren types, Ash
watches. What Wren records about the Stag stays about the Stag, and what Wren holds toward
Rook does not count for the Stag, until Wren learns the two are one person.
"""

from django.test import tag

from integration_tests.test_masked_naming_journeys import _StagCase
from world.character_sheets.group_writer import remove_persona
from world.relationships.factories import (
    CharacterRelationshipFactory,
    RelationshipTypeFactory,
    deepen_side_to_tier,
)
from world.relationships.services import bond_bonus, bond_depth
from world.scenes.factories import SceneFactory
from world.scenes.services import record_persona_discovery

TIES_URL = "/api/relationships/relationships/"


@tag("regression")
class MaskedTieJourneyTests(_StagCase):
    """Regression for #5403. A tie with the Stag is a tie with the Stag."""

    def setUp(self) -> None:
        super().setUp()
        RelationshipTypeFactory(name="Friend")
        self.wren_sheet = self.wren.sheet_data
        self.own_face = self.rook_sheet.primary_persona

    def web_ties(self) -> list[dict]:
        data = self.api(self.account_of(self.wren)).get(TIES_URL).data
        return data["results"] if isinstance(data, dict) else data

    def sheet_ties(self, viewer, subject_sheet) -> list[dict]:
        response = self.api(self.account_of(viewer)).get(
            f"/api/character-sheets/{subject_sheet.pk}/"
        )
        self.assertEqual(response.status_code, 200, response.data)
        return response.data["ties"]

    def unmask(self) -> None:
        self.web(self.rook, "set_active_persona", persona_id=self.own_face.pk)

    def assertStagAlone(self, row: dict) -> None:  # noqa: N802
        self.assertEqual(row["target_name"], "Stag")
        self.assertEqual(
            (row["target"], row["other_sheet_id"], row["other_entry_id"]), (None, None, None)
        )

    def test_every_view_of_the_tie_names_the_mask_alone(self) -> None:
        declared = self.told("relationship declare Stag=Friend")
        self.assertIn("Stag", declared)
        self.assertNotIn("Rook", declared)
        for line in ("relationship", "relationship show Stag", "sheet/relationships"):
            told = self.told(line)
            self.assertIn("Stag: Friend", told, line)
            self.assertNotIn("Rook", told, line)
        [row] = self.web_ties()
        self.assertStagAlone(row)
        [card] = self.sheet_ties(self.wren, self.wren_sheet)
        self.assertEqual(
            (card["other_name"], card["other_sheet_id"], card["other_entry_id"]),
            ("Stag", None, None),
        )

    def test_the_stag_and_rook_are_two_ties(self) -> None:
        self.told("relationship declare Stag=Friend")
        self.unmask()
        self.told("relationship declare Rook=Friend")
        self.assertEqual(sorted(row["target_name"] for row in self.web_ties()), ["Rook", "Stag"])
        # The mask's tie is still found by the name it was made under.
        self.assertIn("toward Stag.", self.told("relationship ap Stag=1"))

    def test_a_bond_with_rook_counts_for_the_stag_only_once_wren_knows(self) -> None:
        side = CharacterRelationshipFactory(source=self.wren_sheet, target=self.rook_sheet)
        deepen_side_to_tier(side, 3)
        self.assertEqual(bond_bonus(self.wren, self.rook), 0)
        self.assertEqual(bond_depth(self.wren_sheet, self.rook_sheet), 0)
        record_persona_discovery(self.stag, self.own_face, self.wren_sheet)
        self.assertEqual(bond_bonus(self.wren, self.rook), 3)
        self.assertEqual(bond_depth(self.wren_sheet, self.rook_sheet), 300)

    def test_a_shared_scene_ties_wren_to_the_stag(self) -> None:
        scene = SceneFactory(room=self.room)
        self.telnet(self.rook, "pose waves.")
        self.telnet(self.wren, "pose nods.")
        scene.finish_scene()
        [row] = self.web_ties()
        self.assertStagAlone(row)

    def test_a_bump_on_the_stags_pose_ties_wren_to_the_stag(self) -> None:
        SceneFactory(room=self.room)
        self.telnet(self.rook, "pose waves.")
        self.told("relationship plus Stag")
        [row] = self.web_ties()
        self.assertStagAlone(row)

    def test_a_public_tie_the_stag_holds_never_shows_on_rooks_sheet(self) -> None:
        said = self.telnet(self.rook, "relationship declare Wren=Friend,public")
        self.assertIn("Friend declared toward Wren.", said)
        [card] = self.sheet_ties(self.rook, self.rook_sheet)
        self.assertEqual(card["other_name"], "Wren")
        # The mask comes off: what the Stag said in public is not Rook's to be read.
        self.unmask()
        self.assertEqual(self.sheet_ties(self.ash, self.rook_sheet), [])

    def test_removing_the_mask_keeps_the_tie_under_its_name(self) -> None:
        self.told("relationship declare Stag=Friend")
        self.told("relationship summary Stag=Antlers at the door.")
        self.unmask()
        remove_persona(self.stag)
        [row] = self.web_ties()
        self.assertStagAlone(row)
        self.assertEqual(row["summary"], "Antlers at the door.")
