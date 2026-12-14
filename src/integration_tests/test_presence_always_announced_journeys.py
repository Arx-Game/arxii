"""Journeys for the owner's presence rule and for sneaking allies (#5534).

The owner's rules (2026-12-14), which give every expected value below:

- Nobody may watch roleplay undetected at the OOC level. While someone hidden is in a room,
  every player there is shown a nameless marker that someone is present, on telnet and on the
  web, and the scene page shows it too.
- Every arrival is announced, even a sneaking one. A hidden arrival says nobody's name; any
  other arrival is the normal named line. A quiet move may drop the flavour (where they came
  from) but never the line itself.
- Concealment hides who, never that (ADR-0228). Invisibility hides the same way sneaking does.
- A hider can let chosen people see them (``sneak/reveal <name>`` or the web control), so
  sneaking allies see each other.

Ysmay waits in the tavern and watches. Hobb is the one who hides. Odo is a third person who
is never let in on anything.
"""

from __future__ import annotations

from unittest.mock import PropertyMock, patch

from django.test import tag

from evennia_extensions.factories import RoomProfileFactory
from flows.service_functions.serializers.room_state import build_room_state_payload
from integration_tests.harness import JourneyCase
from world.checks.factories import CheckTypeFactory
from world.checks.test_helpers import force_check_outcome
from world.conditions.factories import ConditionCategoryFactory, ConditionTemplateFactory
from world.conditions.services import apply_condition, remove_condition
from world.dreams.models import DreamReflection
from world.relationships.factories import CharacterRelationshipFactory
from world.scenes.factories import SceneFactory
from world.scenes.services import active_persona_for_sheet
from world.stealth.services import is_sneaking, start_sneaking
from world.traits.factories import CheckOutcomeFactory

UNSEEN_ARRIVAL = "An unseen presence arrived"
UNSEEN_MARKER = "Someone here is hidden."


class _Tavern(JourneyCase):
    def setUp(self) -> None:
        super().setUp()
        CheckTypeFactory(name="Stealth")
        category = ConditionCategoryFactory(name="Concealed", conceals_from_perception=True)
        self.concealed = ConditionTemplateFactory(name="Concealed", category=category)
        self.invisible = ConditionTemplateFactory(name="Unseen Veil", category=category)
        self.street = self.make_room("The Test Street")
        self.tavern = self.make_room("The Test Tavern")
        self.tavern_profile = RoomProfileFactory(objectdb=self.tavern)
        self.ysmay = self.make_player("Ysmay", room=self.tavern)
        self.odo = self.make_player("Odo", room=self.tavern)
        self.hobb = self.make_player("Hobb", room=self.street)
        self.hobb_name = self.name_of(self.hobb)
        self.ysmay_name = self.name_of(self.ysmay)

    @staticmethod
    def name_of(character) -> str:
        return active_persona_for_sheet(character.character_sheet).display_ic()

    def sneak(self, who) -> None:
        self.assertTrue(start_sneaking(who))
        self.assertTrue(is_sneaking(who))

    def arrive(self, who, room, *, hidden_roll: bool = True, **move) -> None:
        """Move ``who`` into ``room``; the sneak re-roll, if one is made, passes or fails."""
        outcome = CheckOutcomeFactory(
            name="<Unseen>" if hidden_roll else "<Seen>",
            success_level=1 if hidden_roll else -1,
        )
        with self.captureOnCommitCallbacks(execute=True), force_check_outcome(outcome):
            self.assertTrue(who.move_to(room, **move))

    def payload_for(self, viewer, room=None) -> dict:
        return build_room_state_payload(viewer.scene_state, (room or viewer.location).scene_state)

    def arrivals_told(self, who) -> list[str]:
        """The lines ``who`` was sent typed ``arrive``: the web feed files them as arrivals."""
        return [
            args[0][0]
            for args, _kwargs in self.mailbox(who).calls
            if isinstance(args[0], tuple) and args[0][1] == {"type": "arrive"}
        ]

    def listed_for(self, viewer) -> list[str]:
        """Every name in the viewer's room panel (a player with no session is an object)."""
        payload = self.payload_for(viewer)
        return [row["name"] for row in payload["characters"] + payload["objects"]]

    def frames_pushed(self, who) -> list[dict]:
        return [
            kwargs["room_state"][1]
            for _args, kwargs in self.mailbox(who).calls
            if "room_state" in kwargs
        ]

    def signed_in(self, *characters):
        """Let ``characters`` receive room_state pushes, as a signed-in player does."""
        self.watch(*characters)
        for character in characters:
            self.connect_telnet(character)
        return patch.object(
            type(self.ysmay), "has_account", new_callable=PropertyMock, return_value=True
        )


class TheStandingMarker(_Tavern):
    @tag("regression")
    def test_telnet_look_shows_a_nameless_marker_while_someone_hidden_is_here(self) -> None:
        """Regression for #5534. Telnet `look` printed no sign of a hidden occupant."""
        self.arrive(self.hobb, self.tavern)
        self.sneak(self.hobb)

        told = self.telnet(self.ysmay, "look")

        self.assertIn(UNSEEN_MARKER, told)
        self.assertNotIn(self.hobb_name, told)

    def test_telnet_look_shows_no_marker_when_nobody_is_hidden(self) -> None:
        self.arrive(self.hobb, self.tavern)

        self.assertNotIn(UNSEEN_MARKER, self.telnet(self.ysmay, "look"))

    @tag("regression")
    def test_the_scene_page_carries_the_marker(self) -> None:
        """Regression for #5534. The `/scenes/:id` payload carried no presence flag."""
        scene = SceneFactory(location=self.tavern_profile, is_active=True)
        self.arrive(self.hobb, self.tavern)
        self.sneak(self.hobb)

        page = self.api(self.account_of(self.ysmay)).get(f"/api/scenes/{scene.pk}/")

        self.assertEqual(page.status_code, 200)
        self.assertIs(page.json()["has_unseen_presence"], True)
        self.assertNotIn(self.hobb_name, page.content.decode())

    @tag("regression")
    def test_the_scene_badge_follows_the_hider_in_and_out(self) -> None:
        """Regression for #5534. The scene badge was written once, where concealment began."""
        SceneFactory(location=self.tavern_profile, is_active=True)
        self.sneak(self.hobb)  # hidden out on the street, before the scene's room

        self.arrive(self.hobb, self.tavern)
        self.assertIs(self.payload_for(self.ysmay)["scene"]["has_unseen_observer"], True)

        with self.signed_in(self.ysmay):
            self.arrive(self.hobb, self.street)
            last_pushed = self.frames_pushed(self.ysmay)[-1]
        self.assertIs(last_pushed["scene"]["has_unseen_observer"], False)
        self.assertIs(last_pushed["has_unseen_presence"], False)
        self.assertIs(self.payload_for(self.ysmay)["scene"]["has_unseen_observer"], False)

    @tag("regression")
    def test_a_concealment_cast_in_place_pushes_the_marker(self) -> None:
        """Regression for #5534. Only the sneak verbs pushed fresh room state."""
        self.arrive(self.hobb, self.tavern)
        with self.signed_in(self.ysmay):
            apply_condition(target=self.hobb, condition=self.invisible)
            pushed = self.frames_pushed(self.ysmay)
            self.assertTrue(pushed)
            self.assertIs(pushed[-1]["has_unseen_presence"], True)
            self.assertNotIn(self.hobb_name, str(pushed[-1]))

            remove_condition(self.hobb, self.invisible)
            self.assertIs(self.frames_pushed(self.ysmay)[-1]["has_unseen_presence"], False)

    @tag("regression")
    def test_the_hider_does_not_see_his_own_marker(self) -> None:
        """Regression for #5534. The marker was the room's, so a hider was told about himself."""
        scene = SceneFactory(location=self.tavern_profile, is_active=True)
        self.arrive(self.hobb, self.tavern)
        self.sneak(self.hobb)

        self.assertNotIn(UNSEEN_MARKER, self.telnet(self.hobb, "look"))
        payload = self.payload_for(self.hobb)
        self.assertIs(payload["has_unseen_presence"], False)
        self.assertIs(payload["scene"]["has_unseen_observer"], False)
        page = self.api(self.account_of(self.hobb)).get(f"/api/scenes/{scene.pk}/")
        self.assertIs(page.json()["has_unseen_presence"], False)
        # Ysmay, who cannot see him, still reads it everywhere.
        self.assertIn(UNSEEN_MARKER, self.telnet(self.ysmay, "look"))
        self.assertIs(self.payload_for(self.ysmay)["scene"]["has_unseen_observer"], True)
        page = self.api(self.account_of(self.ysmay)).get(f"/api/scenes/{scene.pk}/")
        self.assertIs(page.json()["has_unseen_presence"], True)

    @tag("regression")
    def test_a_revealed_ally_sees_no_marker_while_a_stranger_does(self) -> None:
        """Regression for #5534. An ally the hider let see him was still shown the marker."""
        self.arrive(self.hobb, self.tavern)
        self.sneak(self.hobb)

        with self.signed_in(self.ysmay, self.odo):
            self.telnet(self.hobb, f"sneak/reveal {self.ysmay_name}")
            ysmay_pushed = self.frames_pushed(self.ysmay)[-1]

        self.assertIs(ysmay_pushed["has_unseen_presence"], False)
        self.assertNotIn(UNSEEN_MARKER, self.telnet(self.ysmay, "look"))
        self.assertIs(self.payload_for(self.odo)["has_unseen_presence"], True)
        self.assertIn(UNSEEN_MARKER, self.telnet(self.odo, "look"))


class EveryArrivalIsAnnounced(_Tavern):
    @tag("regression")
    def test_a_quiet_move_of_a_hidden_character_is_announced_without_a_name(self) -> None:
        """Regression for #5534. A quiet move skipped the arrival line and the sneak re-roll."""
        self.sneak(self.hobb)
        self.watch(self.ysmay)

        self.arrive(self.hobb, self.tavern, quiet=True)

        self.assertTold(self.ysmay, UNSEEN_ARRIVAL)
        self.assertTrue(any(UNSEEN_ARRIVAL in line for line in self.arrivals_told(self.ysmay)))
        self.assertNotTold(self.ysmay, self.hobb_name)
        self.assertTrue(is_sneaking(self.hobb))

    @tag("regression")
    def test_a_quiet_move_still_rerolls_and_a_failed_roll_names_him(self) -> None:
        """Regression for #5534. A quiet move kept a sneaker hidden with no roll at all."""
        self.sneak(self.hobb)
        self.watch(self.ysmay)

        self.arrive(self.hobb, self.tavern, hidden_roll=False, quiet=True)

        self.assertFalse(is_sneaking(self.hobb))
        self.assertTold(self.ysmay, f"{self.hobb_name} arrives to The Test Tavern.")

    @tag("regression")
    def test_a_quiet_move_of_a_visible_character_names_him_without_where_from(self) -> None:
        """Regression for #5534. A quiet move of anyone said nothing at all."""
        self.watch(self.ysmay)

        self.arrive(self.hobb, self.tavern, quiet=True)

        self.assertTold(self.ysmay, f"{self.hobb_name} arrives to The Test Tavern.")
        self.assertNotTold(self.ysmay, "The Test Street")

    @tag("regression")
    def test_staff_tel_quiet_is_announced(self) -> None:
        """Regression for #5534. Staff `tel/quiet` arrived with no line anywhere."""
        self.account_of(self.hobb).permissions.add("Admin")
        self.watch(self.ysmay)

        self.telnet(self.hobb, f"tel/quiet #{self.tavern.pk}")

        self.assertEqual(self.hobb.location, self.tavern)
        self.assertTold(self.ysmay, "arrives to The Test Tavern.")

    @tag("regression")
    def test_invisibility_arrives_and_leaves_without_a_name(self) -> None:
        """Regression for #5534. Concealment other than sneaking used the named lines."""
        apply_condition(target=self.hobb, condition=self.invisible)
        self.watch(self.ysmay)

        self.arrive(self.hobb, self.tavern)
        self.assertTold(self.ysmay, UNSEEN_ARRIVAL)

        self.arrive(self.hobb, self.street)
        self.assertNotTold(self.ysmay, self.hobb_name)

    @tag("regression")
    def test_logging_in_while_hidden_is_announced_without_a_name(self) -> None:
        """Regression for #5534. Logging in while concealed announced the character by name."""
        self.arrive(self.hobb, self.tavern)
        self.sneak(self.hobb)
        self.watch(self.ysmay)

        self.hobb.at_post_puppet()

        self.assertTold(self.ysmay, UNSEEN_ARRIVAL)
        self.assertNotTold(self.ysmay, self.hobb_name)

    @tag("regression")
    def test_a_sleeper_in_the_room_does_not_hear_the_sneaking_arrival(self) -> None:
        """Regression for #5534. The sneak arrival line skipped the dreamside exclusion."""
        self.sneak(self.hobb)
        self.watch(self.ysmay, self.odo)
        ysmay_sheet = self.ysmay.character_sheet

        with patch(
            "world.vitals.services.perceives_dreamside",
            side_effect=lambda sheet: sheet == ysmay_sheet,
        ):
            self.arrive(self.hobb, self.tavern)

        self.assertNotTold(self.ysmay, UNSEEN_ARRIVAL)
        self.assertTold(self.odo, UNSEEN_ARRIVAL)

    @tag("regression")
    def test_a_hidden_npc_is_not_listed_by_name_in_room_state(self) -> None:
        """Regression for #5534. A concealed character with no session was listed by name."""
        self.arrive(self.hobb, self.tavern)
        apply_condition(target=self.hobb, condition=self.invisible)

        payload = self.payload_for(self.ysmay)

        self.assertNotIn(self.hobb_name, self.listed_for(self.ysmay))
        self.assertIs(payload["has_unseen_presence"], True)

    @tag("regression")
    def test_a_dreamwalker_is_announced_in_the_dreamspace(self) -> None:
        """Regression for #5534. Dreamwalking arrived with no line and no pushed state."""
        CharacterRelationshipFactory(
            source=self.hobb.character_sheet,
            target=self.ysmay.character_sheet,
            is_soul_tether=True,
        )
        DreamReflection.objects.create(
            waking_room=self.tavern_profile,
            dream_room=RoomProfileFactory(objectdb=self.make_room("The Test Dream")),
        )
        ysmay_face = active_persona_for_sheet(self.ysmay.character_sheet)

        with (
            patch("world.vitals.services.perceives_dreamside", return_value=True),
            self.signed_in(self.ysmay),
        ):
            result = self.web(self.hobb, "dreamwalk", target_persona_id=ysmay_face.pk).detail
            self.assertTrue(result.success, result.message)
            pushed = self.frames_pushed(self.ysmay)

        self.assertTrue(any(UNSEEN_ARRIVAL in line for line in self.arrivals_told(self.ysmay)))
        self.assertTrue(pushed)


class SneakingAllies(_Tavern):
    def setUp(self) -> None:
        super().setUp()
        self.arrive(self.hobb, self.tavern)
        self.sneak(self.hobb)

    @tag("regression")
    def test_sneak_reveal_lets_one_person_see_him(self) -> None:
        """Regression for #5534. A hider had no way to let an ally see them."""
        told = self.telnet(self.hobb, f"sneak/reveal {self.ysmay_name}")

        self.assertIn(self.ysmay_name, told)
        self.assertIn(self.hobb_name, self.telnet(self.ysmay, "look"))
        self.assertNotIn(self.hobb_name, self.telnet(self.odo, "look"))
        # Odo still cannot see him, so Odo still reads the nameless marker.
        self.assertIn(UNSEEN_MARKER, self.telnet(self.odo, "look"))

    @tag("regression")
    def test_the_web_control_lets_one_person_see_him(self) -> None:
        """Regression for #5534. The web had no control to let an ally see a hider."""
        ysmay_face = active_persona_for_sheet(self.ysmay.character_sheet)

        with self.signed_in(self.ysmay):
            result = self.web(self.hobb, "reveal_to", target_persona_id=ysmay_face.pk).detail
            pushed = self.frames_pushed(self.ysmay)

        self.assertTrue(result.success, result.message)
        self.assertIn(self.ysmay_name, result.message)
        self.assertTold(self.ysmay, f"{self.hobb_name} lets you see them.")
        frame = pushed[-1]
        self.assertIn(
            self.hobb_name, [row["name"] for row in frame["characters"] + frame["objects"]]
        )
        self.assertIn(self.hobb_name, self.listed_for(self.ysmay))
        self.assertNotIn(self.hobb_name, self.listed_for(self.odo))

    def test_revealing_when_not_hidden_is_refused(self) -> None:
        self.telnet(self.hobb, "unsneak")

        self.assertIn(
            "You aren't hiding.", self.telnet(self.hobb, f"sneak/reveal {self.ysmay_name}")
        )

    def test_a_failed_reroll_ends_the_list_with_the_concealment(self) -> None:
        self.telnet(self.hobb, f"sneak/reveal {self.ysmay_name}")
        self.arrive(self.hobb, self.street, hidden_roll=False)
        self.arrive(self.ysmay, self.street)
        self.hobb.ndb.sneak_rolled_room_pk = None
        self.sneak(self.hobb)

        self.assertNotIn(self.hobb_name, self.telnet(self.ysmay, "look"))

    def test_two_sneaking_allies_end_up_seeing_each_other(self) -> None:
        """Hobb hides and lets Wren see him; Wren hides too and, seeing Hobb, lets him in."""
        wren = self.make_player("Wren", room=self.tavern)
        wren_name = self.name_of(wren)
        self.telnet(self.hobb, f"sneak/reveal {wren_name}")
        self.sneak(wren)

        self.telnet(wren, f"sneak/reveal {self.hobb_name}")

        self.assertIn(wren_name, self.telnet(self.hobb, "look"))
        self.assertIn(self.hobb_name, self.telnet(wren, "look"))
        odo_sees = self.telnet(self.odo, "look")
        self.assertNotIn(wren_name, odo_sees)
        self.assertNotIn(self.hobb_name, odo_sees)
