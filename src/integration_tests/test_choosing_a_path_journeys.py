"""Journeys for a character's Path: the first one, and the one she means to walk next.

A character made outside character creation has no Path on record, which would keep the Durance
from her for good; ``durance selectpath`` or the web picks one, once (#2121). A character on a Path
may declare the next she intends (#543). The rules are docs/systems/progression.md, "Launch
Bootstrap + Late-Selection Recovery", "Path Options", "Path Intent" and "Select Path".
"""

from __future__ import annotations

from typing import cast

from django.test import tag
from evennia.accounts.models import AccountDB
from evennia.objects.models import ObjectDB
from evennia.utils.idmapper.models import flush_cache
from rest_framework.response import Response

from evennia_extensions.factories import AccountFactory
from integration_tests.harness import JourneyCase
from world.classes.factories import CharacterClassLevelFactory, PathFactory
from world.classes.models import CharacterClassLevel, PathStage
from world.classes.services import DEFAULT_CHARACTER_CLASS_NAME
from world.magic.factories import GiftFactory, PathGiftGrantFactory, TechniqueFactory
from world.magic.models import CharacterGift, CharacterTechnique
from world.progression.factories import CharacterPathHistoryFactory
from world.progression.models import PathIntent
from world.progression.selectors import current_path_for_character

SELECT = "/api/progression/select-path/"
OPTIONS = "/api/progression/path-options/"
INTENT = "/api/progression/path-intent/"
ALREADY = "You have already selected a path."


class PathCase(JourneyCase):
    """Two starting Paths, the two that grow from Nails, one of them no longer offered."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        room = cls.make_room("The Threshold")
        nails = PathFactory(name="Path of Nails", stage=PathStage.PROSPECT)
        reeds = PathFactory(name="Path of Reeds", stage=PathStage.PROSPECT)
        gift = GiftFactory(name="Iron Word")
        PathGiftGrantFactory(path=nails, gift=gift).starter_techniques.add(
            TechniqueFactory(name="Nail Down", gift=gift)
        )
        cls.path_pks = {"nails": nails.pk, "reeds": reeds.pk}
        for name, active in (("Anvil", True), ("Hammer", True), ("Rust", False)):
            path = PathFactory(
                name=f"Path of the {name}", stage=PathStage.POTENTIAL, is_active=active
            )
            path.parent_paths.add(nails)
            cls.path_pks[name.lower()] = path.pk
        cls.wren_pk = cls.make_player("Wren", room=room).pk
        flush_cache()

    @property
    def wren(self) -> ObjectDB:
        return ObjectDB.objects.get(pk=self.wren_pk)

    def walk(self, path: str) -> None:
        CharacterPathHistoryFactory(character=self.wren.sheet_data, path_id=self.path_pks[path])

    def assert_walks(self, path: str | None) -> None:
        current = current_path_for_character(self.wren)
        self.assertEqual(current and current.pk, self.path_pks[path] if path else None)


class PickingAFirstPath(PathCase):
    def test_a_name_that_is_no_starting_path_is_refused(self) -> None:
        self.assertIn("durance selectpath <path>", self.telnet(self.wren, "durance selectpath"))
        for name in ("Path of Glass", "Path of the Anvil"):  # unknown; not a starting Path
            self.assertIn(
                f"'{name}' not found.", self.telnet(self.wren, f"durance selectpath {name}")
            )
        self.assert_walks(None)

    def test_she_names_a_starting_path_and_is_given_level_one_and_no_magic(self) -> None:
        self.assertIn(
            "You have chosen to walk Path of Nails.",
            self.telnet(self.wren, "durance selectpath Path of Nails"),
        )

        self.assert_walks("nails")
        # Level 1 comes with it, so the Durance can raise her; the Path's magic does not.
        level = CharacterClassLevel.objects.get(character_id=self.wren_pk)
        self.assertEqual(
            (level.level, level.is_primary, level.character_class.name),
            (1, True, DEFAULT_CHARACTER_CLASS_NAME),
        )
        self.assertFalse(CharacterGift.objects.filter(character_id=self.wren_pk).exists())
        self.assertFalse(CharacterTechnique.objects.filter(character_id=self.wren_pk).exists())

    def test_a_path_on_record_is_not_changed_here(self) -> None:
        self.walk("nails")
        self.assertIn(ALREADY, self.telnet(self.wren, "durance selectpath Path of Reeds"))
        self.assert_walks("nails")

    def test_a_path_is_picked_by_its_number_and_a_level_she_has_is_kept(self) -> None:
        CharacterClassLevelFactory(character=self.wren.sheet_data, level=7, is_primary=True)
        self.assertIn(
            "You have chosen to walk Path of Reeds.",
            self.telnet(self.wren, f"durance selectpath {self.path_pks['reeds']}"),
        )
        self.assert_walks("reeds")
        self.assertEqual(CharacterClassLevel.objects.get(character_id=self.wren_pk).level, 7)

    def test_the_web_offers_the_starting_paths_and_takes_one_once(self) -> None:
        client = self.api(self.account_of(self.wren))
        page = client.get(SELECT)
        self.assertEqual(page.status_code, 200)
        self.assertIsNone(page.data["current_path"])
        offered = {path["id"] for path in page.data["options"]}
        self.assertLessEqual({self.path_pks["nails"], self.path_pks["reeds"]}, offered)
        self.assertNotIn(self.path_pks["anvil"], offered)

        refused = client.post(SELECT, {"path_id": self.path_pks["anvil"]}, format="json")
        self.assertEqual(refused.status_code, 400)
        self.assertIn("is not a starting (Prospect) path", str(refused.data))
        self.assert_walks(None)
        picked = client.post(SELECT, {"path_id": self.path_pks["nails"]}, format="json")
        self.assertEqual(picked.status_code, 201)
        self.assertEqual(picked.data["current_path"]["name"], "Path of Nails")
        self.assert_walks("nails")
        again = client.post(SELECT, {"path_id": self.path_pks["reeds"]}, format="json")
        self.assertEqual(again.status_code, 400)
        self.assertIn(ALREADY, again.data["detail"])
        self.assert_walks("nails")

    def test_an_account_playing_nobody_has_no_path_to_pick(self) -> None:
        client = self.api(cast(AccountDB, AccountFactory()))
        path = {"path_id": self.path_pks["nails"]}
        for reply in (
            client.get(OPTIONS),
            client.get(SELECT),
            client.post(SELECT, path, format="json"),
        ):
            self.assertEqual(reply.status_code, 404)
            self.assertEqual(reply.data["detail"], "No character found.")


class LookingAhead(PathCase):
    def options(self) -> tuple[str | None, set[str]]:
        page = self.api(self.account_of(self.wren)).get(OPTIONS)
        self.assertEqual(page.status_code, 200)
        current = page.data["current_path"]
        return current and current["name"], {path["name"] for path in page.data["options"]}

    def test_the_paths_ahead_grow_from_the_one_she_walks(self) -> None:
        self.assertEqual(self.options(), (None, set()))
        self.walk("nails")
        self.assertEqual(
            self.options(), ("Path of Nails", {"Path of the Anvil", "Path of the Hammer"})
        )
        self.walk("anvil")  # nothing grows from it
        self.assertEqual(self.options(), ("Path of the Anvil", set()))

    def declare(self, name: str) -> Response:
        return self.api(self.account_of(self.wren)).put(
            self.mine, {"path_id": self.path_pks[name]}, format="json"
        )

    @property
    def mine(self) -> str:
        return f"{INTENT}?character_sheet={self.wren_pk}"

    def test_an_intent_is_declared_and_replaced(self) -> None:
        self.walk("nails")
        client = self.api(self.account_of(self.wren))
        self.assertEqual(client.get(self.mine).data, {"intent": None})

        for name in ("Anvil", "Hammer"):
            declared = self.declare(name.lower())
            self.assertEqual(declared.status_code, 200)
            for reply in (declared, client.get(self.mine)):
                self.assertEqual(reply.status_code, 200)
                intended = reply.data["intent"]["intended_path"]
                self.assertEqual(
                    (intended["name"], intended["stage"]),
                    (f"Path of the {name}", PathStage.POTENTIAL),
                )
                self.assertIsNotNone(reply.data["intent"]["declared_at"])
            # One intent, her own, for the Path named last.
            intent = PathIntent.objects.get()
            self.assertEqual(
                (intent.character_sheet_id, intent.intended_path_id),
                (self.wren_pk, self.path_pks[name.lower()]),
            )
        self.assertIn("Declared intent: Path of the Hammer.", self.telnet(self.wren, "durance"))

    @tag("regression")
    def test_a_typed_intent_names_the_path_once(self) -> None:
        """Regression for "You intend to walk the path of Path of the Hammer."."""
        self.walk("nails")

        told = self.telnet(self.wren, "durance intent Path of the Hammer")

        self.assertEqual(told.strip(), "You intend to walk the Path of the Hammer.")

    def test_a_refused_intent_leaves_the_one_she_declared(self) -> None:
        self.walk("nails")
        self.assertEqual(self.declare("hammer").status_code, 200)
        client = self.api(self.account_of(self.wren))
        # Not hers to walk next, no longer offered, unknown, or left out.
        for asked, told in (
            ({"path_id": self.path_pks["reeds"]}, "not found"),
            ({"path_id": self.path_pks["rust"]}, "Path does not exist or is not active."),
            ({"path_id": 999999}, "Path does not exist or is not active."),
            ({}, "This field is required."),
        ):
            with self.subTest(asked=asked):
                refused = client.put(self.mine, asked, format="json")
                self.assertEqual(refused.status_code, 400)
                self.assertIn(told, str(refused.data))
        for unnamed in (
            client.get(INTENT),
            client.delete(INTENT),
            client.put(INTENT, {"path_id": self.path_pks["anvil"]}, format="json"),
        ):
            self.assertEqual(unnamed.status_code, 400)
            self.assertIn("character_sheet is required.", str(unnamed.data))
        intent = PathIntent.objects.get(character_sheet_id=self.wren_pk)
        self.assertEqual(intent.intended_path_id, self.path_pks["hammer"])

    def test_an_intent_is_withdrawn_and_withdrawing_it_again_is_no_error(self) -> None:
        self.walk("nails")
        self.assertEqual(self.declare("hammer").status_code, 200)
        client = self.api(self.account_of(self.wren))
        for _ in range(2):
            self.assertEqual(client.delete(self.mine).status_code, 204)
            self.assertFalse(PathIntent.objects.filter(character_sheet_id=self.wren_pk).exists())
        self.assertIn("No path intent declared.", self.telnet(self.wren, "durance"))
