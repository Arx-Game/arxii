"""A name with an accent in it is found by typing it without the accent (#6285).

The rule, from the issue: accents stop mattering when a name is typed, and the name is still
shown with them. A name typed exactly as it is written wins over one that differs by an accent.
A mask still hides who wears it.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

from django.test import tag
from evennia.utils.ansi import strip_ansi

from actions.definitions.relationship_inputs import OwnTie
from actions.inputs.shapes import best_named
from evennia_extensions.models import RoomProfile
from integration_tests.harness import JourneyCase
from world.messengers.factories import TransmissionMethodFactory
from world.relationships.factories import CharacterRelationshipFactory
from world.scenes.factories import SceneFactory
from world.scenes.known_faces import contact_faces_named
from world.scenes.real_person import objects_for_page, sheet_by_any_name
from world.scenes.services import create_mask, set_active_persona


@tag("regression")
class ANameTypedWithoutItsAccents(JourneyCase):
    """Regression for #6285. Wren stands in a hall with Élodie Béraud."""

    def setUp(self) -> None:
        super().setUp()
        self.hall = self.make_room("The Long Hall")
        self.wren = self.make_player("Wren", room=self.hall)
        self.elodie = self.make_player("Élodie Béraud", room=self.hall)
        self.scene = SceneFactory(room=self.hall)
        for character in (self.wren, self.elodie):
            self.telnet(character, "pose arrives.")

    def targets_of(self, line: str) -> list[str]:
        self.telnet(self.wren, line)
        row = self.scene.interactions.order_by("pk").last()
        return [persona.name for persona in row.target_personas.all()]

    def look(self, typed: str) -> str:
        return strip_ansi(self.telnet(self.wren, f"look {typed}"))

    def test_she_is_looked_at_by_either_spelling(self) -> None:
        """Regression for #6285. Only the accented spelling found her."""
        for typed in ("Élodie Béraud", "elodie beraud", "Elodie", "ELODIE", "élodie"):
            with self.subTest(typed=typed):
                self.assertIn("Élodie Béraud", self.look(typed))
        self.assertNotIn("Élodie Béraud", self.look("\u0301"))

    def test_a_line_is_addressed_to_her_by_either_spelling(self) -> None:
        """Regression for #6285. ``@Elodie`` addressed nobody."""
        for typed in ("Élodie Béraud", "Elodie Beraud", "Elodie"):
            with self.subTest(typed=typed):
                self.assertEqual(self.targets_of(f"pose @{typed} nods."), ["Élodie Béraud"])
                self.web(self.wren, "pose", text=f"@{typed} bows.", target_names=[typed])
                row = self.scene.interactions.order_by("pk").last()
                self.assertEqual(
                    [face.name for face in row.target_personas.all()], ["Élodie Béraud"]
                )

    def test_she_is_found_from_anywhere_by_either_spelling(self) -> None:
        """Regression for #6285. A letter, a page and a staff tool found nobody."""
        for typed in ("Élodie Béraud", "Elodie Beraud"):
            with self.subTest(typed=typed):
                self.assertEqual(
                    [face.name for face in contact_faces_named(typed)], ["Élodie Béraud"]
                )
                self.assertEqual(objects_for_page(typed), [self.elodie])
                self.assertEqual(sheet_by_any_name(typed), self.elodie.sheet_data)

    def test_a_letter_a_page_and_the_where_list_reach_her(self) -> None:
        """Regression for #6285. Each answered that nobody has that name."""
        RoomProfile.objects.update_or_create(objectdb=self.hall, defaults={"is_public": True})
        TransmissionMethodFactory()
        for character in (self.wren, self.elodie):
            self.connect_telnet(character)
        letter = self.telnet(self.wren, "missive/send Elodie Beraud body=Come to the masque.")
        self.assertIn("Your missive to Élodie Béraud is on its way.", letter)
        online = [MagicMock(puppet=each) for each in (self.wren, self.elodie)]
        with patch("evennia.SESSION_HANDLER.get_sessions", return_value=online):
            self.assertIn("The Long Hall", self.telnet(self.wren, "where elodie"))
        self.telnet(self.wren, "page Elodie Beraud=Are you awake?")
        self.assertTold(self.elodie, "Are you awake?")

    def test_the_web_search_finds_her_by_part_of_her_name(self) -> None:
        """Regression for #6285. The persona picker listed nobody for "elod"."""
        found = self.api(self.account_of(self.wren)).get("/api/personas/", {"search": "elod"})
        self.assertEqual([row["name"] for row in found.data["results"]], ["Élodie Béraud"])
        found = self.api(self.account_of(self.wren)).get(
            "/api/missives/addressees/", {"search": "elod"}
        )
        self.assertEqual([row["name"] for row in found.data], ["Élodie Béraud"])
        found = self.api(self.account_of(self.wren)).get("/api/roster/entries/", {"name": "elod"})
        self.assertEqual(
            [row["character"]["name"] for row in found.data["results"]], ["Élodie Béraud"]
        )

    def test_a_tie_to_someone_elsewhere_is_named_by_either_spelling(self) -> None:
        """Regression for #6285. Only the accented spelling named the tie."""
        tie = CharacterRelationshipFactory(
            source=self.wren.sheet_data, target=self.elodie.sheet_data
        )
        self.elodie.location = self.make_room("The Far Hall")
        for typed in ("Élodie Béraud", "Elodie Beraud"):
            with self.subTest(typed=typed):
                self.assertEqual(
                    [each.side for each in OwnTie().named(self.wren, typed, {})], [tie]
                )

    def test_a_name_on_a_list_of_her_own_is_found(self) -> None:
        """Regression for #6285. An input that picks a person from a list (an ally, a tie)."""
        for typed in ("Élodie Béraud", "elodie beraud", "Elodie", "beraud"):
            with self.subTest(typed=typed):
                self.assertEqual(
                    best_named(typed, ["Élodie Béraud", "Wren"], lambda name: [name]),
                    ["Élodie Béraud"],
                )
        self.assertEqual(
            best_named("Elodie", ["Élodie", "Elodie"], lambda name: [name]), ["Elodie"]
        )

    def test_the_exact_spelling_wins(self) -> None:
        """Regression for #6285. Two people whose names differ by an accent are both reached."""
        plain = self.make_player("Elodie Beraud", room=self.hall)
        self.telnet(plain, "pose arrives.")
        for typed in ("Élodie Béraud", "Elodie Beraud"):
            with self.subTest(typed=typed):
                self.assertEqual(self.targets_of(f"pose @{typed} nods."), [typed])
                self.assertIn(typed, self.look(typed))
                self.assertEqual([face.name for face in contact_faces_named(typed)], [typed])
                self.assertEqual([each.key for each in objects_for_page(typed)], [typed])

    def test_a_face_taken_off_does_not_stand_in_her_way(self) -> None:
        """Regression for #6285. Wren's old face Elodie Beraud is nobody now; Élodie is found."""
        create_mask(self.wren.sheet_data, name="Elodie Beraud")
        set_active_persona(self.wren.sheet_data, self.wren.sheet_data.primary_persona)
        self.assertEqual(
            self.wren.search("Elodie Beraud", global_search=True, quiet=True), [self.elodie]
        )

    def test_the_marks_of_another_alphabet_still_count(self) -> None:
        """Regression for #6285. й is a letter of its own, and a search for it still works."""
        self.make_player("Андрей", room=self.hall)
        self.assertIn("Андрей", self.look("андрей"))
        for typed, names in (("андрей", ["Андрей"]), ("андреи", [])):
            with self.subTest(typed=typed):
                found = self.api(self.account_of(self.wren)).get(
                    "/api/personas/", {"search": typed}
                )
                self.assertEqual([row["name"] for row in found.data["results"]], names)

    def test_a_mask_still_hides_her(self) -> None:
        """Regression for #6285. Neither spelling of her real name reaches her under a mask."""
        create_mask(self.elodie.sheet_data, name="Le Né Rouge")
        for typed in ("Élodie Béraud", "Elodie Beraud", "Elodie"):
            with self.subTest(typed=typed):
                self.assertNotIn("Né Rouge", self.look(typed))
                self.assertEqual(self.targets_of(f"pose @{typed} nods."), [])
        self.assertEqual(self.targets_of("pose @Le Ne Rouge nods."), ["Le Né Rouge"])
        self.assertEqual(self.scene.interactions.order_by("pk").last().content, "nods.")
