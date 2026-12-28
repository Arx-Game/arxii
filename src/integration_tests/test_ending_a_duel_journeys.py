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

from django.test import override_settings, tag
from evennia.objects.models import ObjectDB
from evennia.utils.idmapper.models import flush_cache
from rest_framework.test import APIClient

from actions.definitions import duels as duel_actions
from integration_tests.harness import ComesAndGoes
from server.conf.inputfuncs import execute_action
from world.combat.beat_wiring import wire_encounter_beat_triggers
from world.combat.constants import CombatAllegiance, EncounterOutcome, OpponentStatus
from world.combat.duels import create_lethal_duel, create_pvp_duel, resolve_duel_end
from world.combat.factories import CombatOpponentFactory, ThreatPoolFactory
from world.combat.models import CombatEncounter
from world.conditions.constants import DurationType
from world.conditions.factories import ConditionTemplateFactory
from world.conditions.models import ConditionInstance
from world.conditions.services import apply_condition
from world.mechanics.models import CharacterEngagement
from world.scenes.constants import RoundStatus
from world.scenes.models import InteractionReceiver
from world.scenes.presence import who_listing
from world.stories.constants import (
    BeatKind,
    BeatOutcome,
    BeatPredicateType,
    StakeResolutionColumn,
    StoryOwner,
)
from world.stories.factories import (
    BeatFactory,
    ChapterFactory,
    EpisodeFactory,
    StakeFactory,
    StakeResolutionFactory,
    StoryFactory,
    StoryProgressFactory,
)
from world.stories.models import Beat, StakeOutcome
from world.stories.services.stakes import activate_stakes_contract
from world.vitals.models import CharacterVitals

ENDED = "You end the duel. Nobody wins it."
YIELDED = "You yield the duel."
BACK = "The duel goes on because Tobias is back."
OVER = "The duel is already over."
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

    def signed_in(self, character: ObjectDB) -> APIClient:
        """A browser tab with a session cookie, which is how a real page is signed in."""
        client = self.api_as(character)
        client.force_login(character.db_account)
        return client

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

    @tag("regression")
    def test_the_page_marks_which_opponent_is_the_duelist_herself(self) -> None:
        """Regression for #5987. The page offered each duelist her own body as a target."""
        for viewer, own in ((self.wynn, "Wynn"), (self.tobias, "Tobias"), (self.orla, None)):
            marked = [o["name"] for o in self.page(viewer)["opponents"] if o["is_viewer"]]
            self.assertEqual(marked, [own] if own else [])

    @tag("regression")
    def test_the_page_says_whose_companion_fights_in_the_duel(self) -> None:
        """Regression for #5991. The panel listed the rival's companion under Allies."""
        CombatOpponentFactory(
            encounter=self.duel(),
            name="Ash",
            allegiance=CombatAllegiance.ALLY,
            summoned_by=self.tobias.sheet_data,
        )
        for viewer, own in ((self.tobias, ["Ash"]), (self.wynn, []), (self.orla, [])):
            opponents = self.page(viewer)["opponents"]
            self.assertEqual([o["name"] for o in opponents if o["belongs_to_viewer"]], own)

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

    def test_a_staked_duel_that_nobody_won_was_walked_away_from(self) -> None:
        """The scene's running beat is the fight itself, and Wynn has a stake in it."""
        with override_settings(SEED_SAMPLE_CONTENT=True):
            wire_encounter_beat_triggers()
        sheet = self.wynn.sheet_data
        story = StoryFactory(owner=StoryOwner.CHARACTER, character_sheet=sheet)
        beat = BeatFactory(
            episode=EpisodeFactory(chapter=ChapterFactory(story=story)),
            predicate_type=BeatPredicateType.OUTCOME_TIER,
            kind=BeatKind.ENCOUNTER,
            outcome=BeatOutcome.UNSATISFIED,
        )
        stake = StakeFactory(beat=beat)
        walked_away = StakeResolutionFactory(stake=stake, column=StakeResolutionColumn.WITHDRAWAL)
        StoryProgressFactory(story=story, character_sheet=sheet)
        activate_stakes_contract(beat, [sheet])
        scene = self.duel().scene
        scene.running_beat = beat
        scene.save(update_fields=["running_beat"])
        self.leave(self.tobias)

        self.end_it()

        self.assertEqual(StakeOutcome.objects.get(stake=stake).resolution_id, walked_away.pk)
        self.assertEqual(Beat.objects.get(pk=beat.pk).outcome, BeatOutcome.UNSATISFIED)

    @tag("regression")
    def test_telnet_yield_ends_it_and_says_so(self) -> None:
        """Regression for #5840. ``combat yield`` gave the win to the absent player."""
        self.leave(self.tobias)

        with self.captureOnCommitCallbacks(execute=True):
            told = self.telnet(self.wynn, "combat yield")

        self.assertIn(ENDED, told)
        self.assert_nobody_won()

    def test_telnet_duel_status_says_what_yield_does_now(self) -> None:
        self.assertIn("Type 'combat yield' to concede.", self.telnet(self.wynn, "duel"))
        self.leave(self.tobias)

        self.assertIn(
            "You are in a duel. Type 'combat yield' to end it. Nobody wins it.",
            self.telnet(self.wynn, "duel"),
        )

    @tag("regression")
    def test_a_press_on_yield_ends_it_with_no_winner_too(self) -> None:
        """Regression for #5840. A page not yet redrawn must not hand over the win."""
        self.fall_idle(self.tobias_window)

        self.assertEqual(self.press(end=False), (True, ENDED))
        self.assert_nobody_won()

    @tag("regression")
    def test_a_no_sent_as_text_is_a_plain_yield(self) -> None:
        """Regression for #5840. The string "false" was read as "End the duel"."""
        with self.captureOnCommitCallbacks(execute=True):
            result = self.web(self.wynn, "yield", end_without_winner="false").detail

        self.assertEqual((result.success, result.message), (True, YIELDED))

    # -- the duel is decided while the press is on its way ---------------------

    def decided_during_the_press(self, winner: ObjectDB, loser: ObjectDB, *, end: bool) -> None:
        """A round gives ``winner`` the duel just after Wynn's press found it still open."""
        find = duel_actions._active_duel_participant

        def find_then_decide(actor: ObjectDB) -> Any:
            participant = find(actor)
            duel = participant.encounter
            body = duel.opponents.get(mirrors_participant__character_sheet_id=loser.sheet_data.pk)
            body.status = OpponentStatus.DEFEATED
            body.save(update_fields=["status"])
            resolve_duel_end(duel)
            return participant

        with patch.object(duel_actions, "_active_duel_participant", find_then_decide):
            self.assertEqual(self.press(end=end), (False, OVER))

        self.assertEqual(self.duel().outcome, EncounterOutcome.VICTORY)
        self.assertEqual(self.duel().duel_winner_id, winner.sheet_data.pk)

    @tag("regression")
    def test_ending_a_duel_that_was_just_decided_keeps_its_winner(self) -> None:
        """Regression for #5840. "End the duel" wrote nobody over the round's winner."""
        self.fall_idle(self.tobias_window)

        self.decided_during_the_press(self.tobias, self.wynn, end=True)

    @tag("regression")
    def test_yielding_a_duel_that_was_just_decided_keeps_its_winner(self) -> None:
        """Regression for #5840. Yield wrote the other player over the round's winner."""
        self.decided_during_the_press(self.wynn, self.tobias, end=False)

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

        response = self.signed_in(self.tobias).post(
            f"/api/actions/characters/{self.tobias_pk}/dispatch/",
            {"ref": {"backend": "registry", "registry_key": "duel_status"}, "kwargs": {}},
            format="json",
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.who("Tobias"), "")
        self.back_again()

    @tag("regression")
    def test_a_choice_still_being_handled_already_counts(self) -> None:
        """Regression for #5840. The press was answered as if the player were still idle."""
        self.fall_idle(self.tobias_window)
        answers: list[tuple[bool, str]] = []

        def press_meanwhile(_actor: ObjectDB) -> list[str]:
            answers.append(self.press(end=True))
            return []

        with patch.object(duel_actions, "duel_status_lines", press_meanwhile):
            self.signed_in(self.tobias).post(
                f"/api/actions/characters/{self.tobias_pk}/dispatch/",
                {"ref": {"backend": "registry", "registry_key": "duel_status"}, "kwargs": {}},
                format="json",
            )

        self.assertEqual(answers, [(False, BACK)])
        self.assert_goes_on()

    @tag("regression")
    def test_a_choice_over_the_websocket_ends_the_idle_time(self) -> None:
        """Regression for #5840. A player who played by clicking read as idle."""
        self.fall_idle(self.tobias_window)

        execute_action(self.tobias_window, action="duel_status", kwargs={})

        self.back_again()

    @tag("regression")
    def test_a_page_asking_for_news_or_marking_it_read_is_not_input(self) -> None:
        """Regression for #5840. The open fight page kept an absent player here."""
        self.fall_idle(self.tobias_window)
        client = self.signed_in(self.tobias)

        self.page(self.tobias)
        client.post("/api/play/read/", {"poses": []}, format="json")
        client.post("/api/magic/applicable-pulls/", {}, format="json")
        client.post("/api/magic/thread-pull-preview/", {}, format="json")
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
