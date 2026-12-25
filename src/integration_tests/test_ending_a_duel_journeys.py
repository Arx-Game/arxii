"""Journeys for ending a duel with a player who is away (#5840).

The rules, from the issue:

- While the other duelist is away, the button reads "End the duel". It ends the duel
  ``ABANDONED``, with no winner. Telnet's ``combat yield`` does the same and says
  "You end the duel. Nobody wins it."
- Away: no connection, typed ``afk``, or idle on the Who list (15 minutes without input).
- The server decides when the player presses. If the other player came back a moment before,
  the duel goes on and the answer says so. "End the duel" never makes anybody lose.
- With the other player present, Yield works as before.
- The fight's answer says whether the other duelist is away, to the two duelists only.
- A choice made on the web page counts as input; a page asking for news does not.

One duel between Wynn and Tobias in the Arena, with Orla watching.
"""

from __future__ import annotations

import time
from typing import Any
from unittest.mock import MagicMock, patch

from django.test import tag
from evennia.objects.models import ObjectDB
from evennia.utils.idmapper.models import flush_cache

from integration_tests.harness import ComesAndGoes
from server.conf.inputfuncs import execute_action
from world.combat.constants import EncounterOutcome
from world.combat.duels import create_lethal_duel, create_pvp_duel
from world.combat.factories import ThreatPoolFactory
from world.combat.models import CombatEncounter
from world.conditions.constants import DurationType
from world.conditions.factories import ConditionTemplateFactory
from world.conditions.models import ConditionInstance
from world.conditions.services import apply_condition
from world.mechanics.models import CharacterEngagement
from world.scenes.constants import RoundStatus
from world.scenes.models import InteractionReceiver
from world.scenes.presence import who_listing
from world.vitals.models import CharacterVitals

ENDED = "You end the duel. Nobody wins it."
YIELDED = "You yield the duel."
BACK = "The duel goes on because Tobias is back."
FULL_HEALTH = 100
LONG_IDLE = 16 * 60  # the Who list calls 15 minutes without input idle


class DuelInTheArena(ComesAndGoes):
    """The one duel, with nobody connected yet. It has no tests, so the fuzz layer shares it."""

    wynn_pk: int
    tobias_pk: int
    orla_pk: int
    duel_pk: int

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        arena = cls.make_room("The Arena")
        for name in ("Wynn", "Tobias", "Orla"):
            character = cls.make_player(name, room=arena)
            CharacterVitals.objects.create(
                character_sheet=character.sheet_data,
                health=FULL_HEALTH,
                max_health=FULL_HEALTH,
                base_max_health=FULL_HEALTH,
            )
            setattr(cls, f"{name.lower()}_pk", character.pk)
        duel = create_pvp_duel(
            ObjectDB.objects.get(pk=cls.wynn_pk).sheet_data,
            ObjectDB.objects.get(pk=cls.tobias_pk).sheet_data,
            arena,
        )
        cls.duel_pk = duel.pk
        flush_cache()

    @property
    def wynn(self) -> ObjectDB:
        return ObjectDB.objects.get(pk=self.wynn_pk)

    @property
    def tobias(self) -> ObjectDB:
        return ObjectDB.objects.get(pk=self.tobias_pk)

    @property
    def orla(self) -> ObjectDB:
        return ObjectDB.objects.get(pk=self.orla_pk)

    def duel(self) -> CombatEncounter:
        return CombatEncounter.objects.get(pk=self.duel_pk)

    def arrive(self, character: ObjectDB) -> MagicMock:
        session = super().arrive(character)
        session.puppet = character
        session.cmd_last_visible = time.time()

        def stamp(*_args: Any, **_kwargs: Any) -> None:
            session.cmd_last_visible = time.time()

        session.update_session_counters.side_effect = stamp
        return session

    def fall_idle(self, window: MagicMock) -> None:
        window.cmd_last_visible = time.time() - LONG_IDLE

    def press(self, *, end: bool) -> tuple[bool, str]:
        """Wynn presses the panel's one button: "End the duel" when ``end``, else "Yield"."""
        kwargs = {"end_without_winner": True} if end else {}
        with self.captureOnCommitCallbacks(execute=True):
            result = self.web(self.wynn, "yield", **kwargs).detail
        return result.success, result.message

    def page(self, character: ObjectDB) -> dict[str, Any]:
        response = self.api_as(character).get(f"/api/combat/{self.duel_pk}/")
        self.assertEqual(response.status_code, 200)
        return response.json()

    def assert_nobody_won(self) -> None:
        duel = self.duel()
        self.assertEqual(duel.status, RoundStatus.COMPLETED)
        self.assertEqual(duel.outcome, EncounterOutcome.ABANDONED)
        self.assertIsNone(duel.duel_winner_id)

    def assert_goes_on(self) -> None:
        self.assertNotEqual(self.duel().status, RoundStatus.COMPLETED)
        self.assertEqual(self.duel().outcome, "")


class EndingADuel(DuelInTheArena):
    def setUp(self) -> None:
        super().setUp()
        self.wynn_window = self.arrive(self.wynn)
        self.tobias_window = self.arrive(self.tobias)

    # -- the other player is here ---------------------------------------------

    def test_with_the_other_player_here_yield_loses_as_before(self) -> None:
        self.assertIs(self.page(self.wynn)["other_duelist_away"], False)

        self.assertEqual(self.press(end=False), (True, YIELDED))

        duel = self.duel()
        self.assertEqual(duel.outcome, EncounterOutcome.VICTORY)
        self.assertEqual(duel.duel_winner_id, self.tobias.sheet_data.pk)

    def test_telnet_yield_with_the_other_player_here_loses_as_before(self) -> None:
        self.assertIn(YIELDED, self.telnet(self.wynn, "combat yield"))

        self.assertEqual(self.duel().duel_winner_id, self.tobias.sheet_data.pk)

    def test_a_duel_against_an_enemy_the_game_runs_is_yielded_as_before(self) -> None:
        duel = create_lethal_duel(
            self.orla.sheet_data,
            {"name": "The Red Knight", "threat_pool": ThreatPoolFactory(), "max_health": 100},
            self.wynn.location,
        )
        response = self.api_as(self.orla).get(f"/api/combat/{duel.pk}/")

        self.assertIs(response.json()["other_duelist_away"], False)
        self.assertEqual(self.web(self.orla, "yield").detail.message, YIELDED)
        self.assertEqual(CombatEncounter.objects.get(pk=duel.pk).outcome, EncounterOutcome.DEFEAT)

    def test_a_second_window_in_use_keeps_the_player_here(self) -> None:
        self.arrive(self.tobias)
        self.fall_idle(self.tobias_window)

        self.assertIs(self.page(self.wynn)["other_duelist_away"], False)
        self.assertEqual(self.press(end=True), (False, BACK))
        self.assert_goes_on()

    # -- the other player is away ---------------------------------------------

    def end_it(self) -> None:
        """The page offers "End the duel", and pressing it ends the duel with no winner."""
        offered = self.page(self.wynn).get("other_duelist_away")
        self.assertEqual(self.press(end=True), (True, ENDED))
        self.assert_nobody_won()
        self.assertIs(offered, True)

    @tag("regression")
    def test_a_lost_connection_lets_the_other_end_the_duel(self) -> None:
        """Regression for #5840. The only button made the player who stayed lose."""
        self.leave(self.tobias)

        self.end_it()

    @tag("regression")
    def test_an_afk_player_lets_the_other_end_the_duel(self) -> None:
        """Regression for #5840. The only button made the player who stayed lose."""
        self.telnet(self.tobias, "afk")

        self.end_it()

    @tag("regression")
    def test_an_idle_player_lets_the_other_end_the_duel(self) -> None:
        """Regression for #5840. The only button made the player who stayed lose."""
        self.fall_idle(self.tobias_window)

        self.end_it()

    @tag("regression")
    def test_telnet_yield_ends_it_and_says_so(self) -> None:
        """Regression for #5840. ``combat yield`` gave the win to the absent player."""
        self.leave(self.tobias)

        with self.captureOnCommitCallbacks(execute=True):
            told = self.telnet(self.wynn, "combat yield")

        self.assertIn(ENDED, told)
        self.assert_nobody_won()

    def test_telnet_duel_status_says_what_yield_does_now(self) -> None:
        self.assertIn("combat yield to concede.", self.telnet(self.wynn, "duel"))
        self.leave(self.tobias)

        self.assertIn(
            "You are in a duel; combat yield ends it, and nobody wins.",
            self.telnet(self.wynn, "duel"),
        )

    @tag("regression")
    def test_a_press_on_yield_ends_it_with_no_winner_too(self) -> None:
        """Regression for #5840. A page not yet redrawn must not hand over the win."""
        self.fall_idle(self.tobias_window)

        self.assertEqual(self.press(end=False), (True, ENDED))
        self.assert_nobody_won()

    # -- the other player is back a moment before the press --------------------

    def back_again(self) -> None:
        self.assertEqual(self.press(end=True), (False, BACK))
        self.assert_goes_on()
        self.assertIs(self.page(self.wynn)["other_duelist_away"], False)

    @tag("regression")
    def test_reconnected_before_the_press(self) -> None:
        """Regression for #5840. "End the duel" must never make anybody lose."""
        self.leave(self.tobias)
        self.arrive(self.tobias)

        self.back_again()

    @tag("regression")
    def test_no_longer_afk_before_the_press(self) -> None:
        """Regression for #5840. "End the duel" must never make anybody lose."""
        self.telnet(self.tobias, "afk")
        self.telnet(self.tobias, "afk")

        self.back_again()

    @tag("regression")
    def test_a_choice_on_the_page_ends_the_idle_time(self) -> None:
        """Regression for #5840. A player who played by clicking read as idle."""
        self.fall_idle(self.tobias_window)

        response = self.api_as(self.tobias).post(
            f"/api/actions/characters/{self.tobias_pk}/dispatch/",
            {"ref": {"backend": "registry", "registry_key": "duel_status"}, "kwargs": {}},
            format="json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.who("Tobias"), "")
        self.back_again()

    @tag("regression")
    def test_a_choice_over_the_websocket_ends_the_idle_time(self) -> None:
        """Regression for #5840. A player who played by clicking read as idle."""
        self.fall_idle(self.tobias_window)

        execute_action(self.tobias_window, action="duel_status", kwargs={})

        self.back_again()

    def test_a_page_asking_for_news_or_marking_it_read_is_not_input(self) -> None:
        self.fall_idle(self.tobias_window)
        client = self.api_as(self.tobias)

        self.page(self.tobias)
        client.post("/api/play/read/", {"poses": []}, format="json")
        client.post("/api/magic/applicable-pulls/", {}, format="json")
        client.post("/api/channels/subscriptions/999/mark-read/", format="json")

        self.assertEqual(self.who("Tobias"), "idle")

    def who(self, name: str) -> str:
        """The idle state the Who list shows beside ``name``."""
        windows = [self.wynn_window, self.tobias_window]
        with patch("evennia.SESSION_HANDLER.get_sessions", return_value=windows):
            return next(row.idle for row in who_listing() if row.name == name)

    # -- what the fight's answer says, and to whom -----------------------------

    def test_only_the_duelists_are_told_who_is_away(self) -> None:
        self.arrive(self.orla)
        self.leave(self.tobias)

        self.assertIs(self.page(self.wynn)["other_duelist_away"], True)
        self.assertIs(self.page(self.orla)["other_duelist_away"], False)

    # -- after it --------------------------------------------------------------

    def test_both_are_free_and_neither_record_shows_a_loss_or_a_win(self) -> None:
        template = ConditionTemplateFactory(default_duration_type=DurationType.UNTIL_END_OF_COMBAT)
        for character in (self.wynn, self.tobias):
            apply_condition(character, template)
        characters = [self.wynn_pk, self.tobias_pk]
        engagements = CharacterEngagement.objects.filter(character_id__in=characters)
        self.assertEqual(engagements.count(), 2)
        self.leave(self.tobias)

        self.end_it()

        self.assertFalse(engagements.exists())
        self.assertFalse(
            ConditionInstance.objects.filter(target_id__in=characters, condition=template).exists()
        )
        for character in (self.wynn, self.tobias):
            stats = character.sheet_data.stat_trackers.filter(stat__key__startswith="combat.")
            self.assertEqual(list(stats), [])
        self.arrive(self.tobias)
        self.assertIn(
            "You issue a duel challenge to Tobias.",
            self.telnet(self.wynn, "duel challenge Tobias"),
        )

    def test_the_absent_player_finds_how_it_ended_on_their_return(self) -> None:
        self.leave(self.tobias)

        self.end_it()

        kept = InteractionReceiver.objects.filter(
            persona=self.tobias.sheet_data.primary_persona,
            interaction__content__startswith="Aftermath: Abandoned.",
        )
        self.assertEqual(kept.count(), 1)
