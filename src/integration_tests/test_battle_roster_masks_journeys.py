"""Journeys for a masked fighter on the battle roster (#4802).

Hobb and Ada are enlisted on one side of a battle. Hobb's own face carries a portrait.
Ada reads the battle over REST:

- Before the mask, she reads "Hobb" and his portrait.
- Once Hobb masks himself ("persona mask a hooded man"), she reads the mask's name and
  no portrait, because a bare mask has none and never shows the face behind it.
- Once the mask has a portrait of its own, she reads that portrait.

Expected values come from the ruling: the roster shows the face a fighter presents,
never the PRIMARY face behind a mask.
"""

from __future__ import annotations

import json

from django.test import tag
from evennia.objects.models import ObjectDB

from evennia_extensions.factories import CharacterFactory
from integration_tests.harness import JourneyCase
from world.battles.factories import BattleFactory, BattlePlaceFactory, BattleSideFactory
from world.battles.services import enlist_participant, open_place_encounter
from world.character_sheets.factories import CharacterSheetFactory
from world.combat.factories import CombatEncounterFactory
from world.conditions.thumbnail_services import BUILTIN_FACE_PLACEHOLDER_URL
from world.roster.factories import MediaFactory, RosterEntryFactory, RosterTenureFactory
from world.roster.services.selection import set_selected_entry
from world.scenes.constants import PersonaType, ScenePrivacyMode
from world.scenes.factories import SceneFactory, SceneParticipationFactory
from world.scenes.models import Persona


class AMaskedFighterOnTheBattleRoster(JourneyCase):
    def setUp(self) -> None:
        super().setUp()
        field = self.make_room("The Field")
        self.hobb = self.make_player("Hobb", room=field)
        self.ada = self.make_player("Ada", room=field)
        self.battle = BattleFactory()
        side = BattleSideFactory(battle=self.battle)
        rows = {
            fighter.key: enlist_participant(
                battle=self.battle, character_sheet=fighter.sheet_data, side=side
            )
            for fighter in (self.hobb, self.ada)
        }
        self.hobbs_row = rows["Hobb"]
        self.face = MediaFactory()
        primary = self.hobb.sheet_data.primary_persona
        primary.thumbnail = self.face
        primary.save(update_fields=["thumbnail"])

    def hobb_as_ada_reads_him(self) -> dict[str, object]:
        response = self.api(self.account_of(self.ada)).get(f"/api/battles/{self.battle.pk}/")
        self.assertEqual(response.status_code, 200, response.content)
        (row,) = (row for row in response.json()["participants"] if row["id"] == self.hobbs_row.pk)
        return row["persona"]

    def test_ada_reads_the_mask_never_hobbs_name_or_face(self) -> None:
        persona = self.hobb_as_ada_reads_him()
        self.assertEqual(
            (persona["name"], persona["thumbnail_media_url"]), ("Hobb", self.face.cloudinary_url)
        )

        told = self.telnet(self.hobb, "persona mask a hooded man")

        persona = self.hobb_as_ada_reads_him()
        # A bare mask shows the placeholder portrait (#4889), never the true face.
        self.assertEqual(
            (persona["name"], persona["thumbnail_media_url"]),
            ("a hooded man", BUILTIN_FACE_PLACEHOLDER_URL),
        )
        self.assertNotIn(self.face.cloudinary_url, str(persona), told)

        hood = MediaFactory()
        mask = Persona.objects.get(
            character_sheet=self.hobb.sheet_data, persona_type=PersonaType.TEMPORARY
        )
        mask.thumbnail = hood
        mask.save(update_fields=["thumbnail"])

        persona = self.hobb_as_ada_reads_him()
        self.assertEqual(persona["thumbnail_media_url"], hood.cloudinary_url)


class AFightInASceneAdaCannotSee(JourneyCase):
    """Hobb and Ada serve in one public battle. Hobb's duel at the Court has a private scene."""

    @tag("regression")
    def test_the_front_list_shows_the_duel_to_those_in_its_scene(self) -> None:
        """Regression for #5700. The typed list and the web map follow the duel's own scene.

        Gwen runs the battle and Wren is staff. Neither is in the duel's scene, and both see it.
        """
        field = self.make_room("The Field")
        hobb, ada, gwen, wren = (
            self.make_player(name, room=field) for name in ("Hobb", "Ada", "Gwen", "Wren")
        )
        battle = BattleFactory()
        side = BattleSideFactory(battle=battle)
        SceneParticipationFactory(scene=battle.scene, account=self.account_of(gwen), is_gm=True)
        staff = self.account_of(wren)
        staff.is_staff = True
        staff.save()
        for fighter in (hobb, ada, gwen, wren):
            enlist_participant(battle=battle, character_sheet=fighter.sheet_data, side=side)
        duel = CombatEncounterFactory(scene=SceneFactory(privacy_mode=ScenePrivacyMode.PRIVATE))
        BattlePlaceFactory(battle=battle, name="Court", combat_encounter=duel)
        SceneParticipationFactory(scene=duel.scene, account=self.account_of(hobb))

        for player, sees_it in ((hobb, True), (ada, False), (gwen, True), (wren, True)):
            with self.subTest(player=player.key):
                told = self.telnet(player, "battle encounters")
                read = self.api(self.account_of(player)).get(f"/api/battles/{battle.pk}/")
                (court,) = read.json()["places"]
                self.assertEqual(
                    (
                        duel.get_status_display() in told,
                        court["encounter_roster"] is not None,
                        court["encounter_scene_id"],
                    ),
                    (sees_it, sees_it, duel.scene_id if sees_it else None),
                )
                # Everyone in the battle learns that the front is taken, and no more.
                self.assertIs(court["has_encounter"], True)
                self.assertEqual("Court: taken" in told, not sees_it, told)


class AFightAtAFrontOfAPrivateBattle(JourneyCase):
    """Hobb is enlisted in a battle whose scene is private; he has not joined that scene."""

    @tag("regression")
    def test_an_enlisted_fighter_is_told_of_the_fight_they_may_join(self) -> None:
        """Regression for #5700. A front's open fight takes place in the battle's own scene."""
        hobb = self.make_player("Hobb", room=self.make_room("The Field"))
        battle = BattleFactory(scene=SceneFactory(privacy_mode=ScenePrivacyMode.PRIVATE))
        side = BattleSideFactory(battle=battle)
        gates = BattlePlaceFactory(battle=battle, name="Gates")
        enlist_participant(battle=battle, character_sheet=hobb.sheet_data, side=side, place=gates)
        open_place_encounter(battle_place=gates)

        self.assertIn("Gates", self.telnet(hobb, "battle encounters"))
        self.assertIn("You join the fight at Gates!", self.telnet(hobb, "battle join Gates"))


class AMaskedFighterIsNotNamedByASheetId(JourneyCase):
    """Hobb fights in a mask; Ada, a stranger, reads the battle the way her browser does.

    The roster already shows Hobb as the mask. It must not also hand Ada his character
    sheet id, which names the character behind the mask. Each player's own browser still
    finds the player's own row, which is how the action panel knows where to act.
    """

    def setUp(self) -> None:
        super().setUp()
        field = self.make_room("The Field")
        self.hobb = self.make_player("Hobb", room=field)
        self.ada = self.make_player("Ada", room=field)
        self.battle = BattleFactory()
        side = BattleSideFactory(battle=self.battle)
        self.rows = {
            fighter.key: enlist_participant(
                battle=self.battle, character_sheet=fighter.sheet_data, side=side
            )
            for fighter in (self.hobb, self.ada)
        }
        self.telnet(self.hobb, "persona mask a hooded man")

    def roster_as(self, player: ObjectDB) -> list[dict[str, object]]:
        """The roster as ``player``'s browser asks for it: as the character the tab plays."""
        response = self.api(self.account_of(player)).get(
            f"/api/battles/{self.battle.pk}/", HTTP_X_CHARACTER_ID=str(player.pk)
        )
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()["participants"]

    @tag("regression")
    def test_regression_a_stranger_gets_no_sheet_id_for_the_masked_fighter(self) -> None:
        """Regression for #5290. Ada's roster carries no character sheet id for Hobb."""
        roster = self.roster_as(self.ada)

        (hobbs_row,) = (row for row in roster if row["id"] == self.rows["Hobb"].pk)
        self.assertEqual(hobbs_row["persona"]["name"], "a hooded man", roster)
        self.assertNotIn("character_sheet_id", hobbs_row)
        self.assertNotIn("character_sheet_id", json.dumps(roster))

    @tag("regression")
    def test_regression_each_player_still_finds_their_own_row(self) -> None:
        """Regression for #5290. Each browser marks exactly the viewer's own row."""
        for viewer in (self.hobb, self.ada):
            with self.subTest(viewer=viewer.key):
                roster = self.roster_as(viewer)
                mine = [row["id"] for row in roster if row["is_mine"]]
                self.assertEqual(mine, [self.rows[viewer.key].pk], roster)


class AnAccountWithTwoFightersInOneBattle(JourneyCase):
    """One account plays Hobb and his cousin Hal, and both fight on the same side.

    The battle page asks as the character the tab is playing (the `X-Character-ID` header),
    so exactly that character's row is the viewer's own. A tab with no header plays the saved
    selection, and a character the account does not play is refused (#5593).
    """

    def setUp(self) -> None:
        super().setUp()
        field = self.make_room("The Field")
        self.hobb = self.make_player("Hobb", room=field)
        self.hal = CharacterFactory(db_key="Hal", location=field)
        CharacterSheetFactory(character=self.hal)
        entry = RosterEntryFactory(character_sheet__character=self.hal)
        RosterTenureFactory(
            roster_entry=entry,
            player_data=self.account_of(self.hobb).player_data,
            end_date=None,
        )
        self.ada = self.make_player("Ada", room=field)
        self.battle = BattleFactory()
        side = BattleSideFactory(battle=self.battle)
        self.rows = {
            fighter.key: enlist_participant(
                battle=self.battle, character_sheet=fighter.sheet_data, side=side
            )
            for fighter in (self.hobb, self.hal, self.ada)
        }

    def mine_as(self, player: ObjectDB, character_id: int | None) -> list[int]:
        headers = {} if character_id is None else {"HTTP_X_CHARACTER_ID": str(character_id)}
        response = self.api(self.account_of(player)).get(
            f"/api/battles/{self.battle.pk}/", **headers
        )
        self.assertEqual(response.status_code, 200, response.content)
        return [row["id"] for row in response.json()["participants"] if row["is_mine"]]

    @tag("regression")
    def test_regression_the_header_picks_which_fighter_is_mine(self) -> None:
        """Regression for #5290. Only the character the tab plays is the viewer's own row."""
        self.assertEqual(self.mine_as(self.hobb, self.hobb.pk), [self.rows["Hobb"].pk])
        self.assertEqual(self.mine_as(self.hobb, self.hal.pk), [self.rows["Hal"].pk])

    @tag("regression")
    def test_regression_without_a_played_character_no_row_is_mine(self) -> None:
        """Regression for #5290. Without a played character there is no row of the viewer's own."""
        self.assertEqual(self.mine_as(self.hobb, None), [self.rows["Hobb"].pk])
        set_selected_entry(self.account_of(self.hobb).player_data, None)
        self.assertEqual(self.mine_as(self.hobb, None), [])

    def test_a_character_the_account_does_not_play_is_refused(self) -> None:
        refused = self.api(self.account_of(self.hobb)).get(
            f"/api/battles/{self.battle.pk}/", HTTP_X_CHARACTER_ID=str(self.ada.pk)
        )
        self.assertEqual(refused.status_code, 403, refused.content)
        self.assertEqual(refused.json()["detail"], "That isn't one of your characters.")
