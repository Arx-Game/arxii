"""Journeys for the scenes tranche (#3657, tranche 3, step 1): running a scene,
speaking in the room, rolling at the table and reacting to a pose. Each types
what a player types or sends what the web client sends, and asserts what the
player, the room and the scene's feed were told."""

from __future__ import annotations

from unittest.mock import PropertyMock, patch
from uuid import uuid4

from django.test import override_settings, tag
from rest_framework.response import Response
from rest_framework.test import APIClient

from evennia_extensions.factories import CharacterFactory
from integration_tests.harness import JourneyCase
from world.battles.staging import stage_battle
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.constants import CheckCallTargetStatus
from world.checks.factories import CheckTypeFactory
from world.checks.models import CheckCall, CheckCallTarget, CheckType
from world.combat.interpose_content import ensure_interpose_content
from world.conditions.factories import ConditionInstanceFactory, ConditionTemplateFactory
from world.gm.constants import GMLevel
from world.gm.factories import GMProfileFactory
from world.magic.factories import CharacterResonanceFactory, ResonanceFactory
from world.player_submissions.models import CheckProposal
from world.scenes.constants import (
    InteractionMode,
    ReactionWindowKind,
    RoundStatus,
    SceneRoundMode,
    SceneRoundParticipantStatus,
    SceneRoundStartReason,
)
from world.scenes.factories import PlaceFactory, SceneGMParticipationFactory
from world.scenes.models import (
    Interaction,
    PendingSuddenHarm,
    Scene,
    SceneActionDeclaration,
    SceneParticipation,
    SceneRound,
    SceneRoundParticipant,
    WindowReaction,
    get_scene_round_defaults_config,
)
from world.scenes.narrator import narrate_room_outcome
from world.scenes.round_services import ensure_round_for_acute_condition
from world.scenes.services import active_persona_for_sheet
from world.scenes.sudden_harm import arm_or_apply_sudden_harm
from world.stories.constants import BeatPredicateType
from world.stories.factories import BeatFactory, EpisodeSceneFactory
from world.traits.factories import CheckSystemSetupFactory
from world.vitals.factories import CharacterVitalsFactory
from world.vitals.peril_designations import designate_unset_peril_conditions

# A roll of 95 lands in the top band of every chart CheckSystemSetupFactory builds.
ROLL_WELL = patch("world.checks.services.random.randint", return_value=95)

SUBMIT_POSE = "/api/interactions/submit-pose/"

#: Lines a player may write that Python's or Evennia's templates would read as their own.
LOOKS_LIKE_A_TEMPLATE = (
    "leaves a {smile} behind.",
    "opens a { and never closes it.",
    "closes a } nobody opened.",
    "writes {{twice}} and {0} and {caller}.",
    "pays $5, and $$5, and $You() $conj(wave).",
    "draws a \\ and two \\\\ and \\$pron(your) and \\{.",
    "ends with a backslash \\",
)


def active_scene(room) -> Scene | None:
    return Scene.objects.active_for_room(room).first()


def feed_of(scene: Scene) -> list[tuple[str, str]]:
    """What the scene's feed holds, oldest first, as (mode, content)."""
    rows = Interaction.objects.filter(scene=scene).order_by("pk")
    return list(rows.values_list("mode", "content"))


def is_owner(scene: Scene, character) -> bool:
    return SceneParticipation.objects.filter(
        scene=scene, account=character.db_account, is_owner=True
    ).exists()


class RunningAScene(JourneyCase):
    """Ysmay opens a scene in the Lantern; Hobb is there from the start and Bram wanders in."""

    def setUp(self) -> None:
        super().setUp()
        self.lantern = self.make_room("The Lantern")
        self.street = self.make_room("Lantern Street")
        self.ysmay = self.make_player("Ysmay", room=self.lantern)
        self.hobb = self.make_player("Hobb", room=self.lantern)
        self.bram = self.make_player("Bram", room=self.street)
        self.watch(self.hobb, self.bram)

    def bram_walks_in(self) -> None:
        self.bram.location = self.lantern
        self.bram.save()

    def test_an_evening_from_scene_start_to_scene_finish(self) -> None:
        told = self.telnet(self.ysmay, "scene start The Lantern Hour")
        self.assertIn("A scene begins.", told)
        scene = active_scene(self.lantern)
        self.assertIsNotNone(scene)
        self.assertEqual(scene.name, "The Lantern Hour")
        self.assertTrue(is_owner(scene, self.ysmay))
        self.assertTrue(is_owner(scene, self.hobb))

        self.assertIn(
            "Scene: The Lantern Hour (public). No active round.", self.telnet(self.hobb, "scene")
        )
        self.assertIn("A scene is already active here.", self.telnet(self.hobb, "scene start"))

        self.bram_walks_in()
        told = self.telnet(self.bram, "scene start")
        self.assertIn("A scene is already active here.", told)
        self.assertFalse(is_owner(scene, self.bram))
        self.assertTrue(
            SceneParticipation.objects.filter(scene=scene, account=self.bram.db_account).exists()
        )
        told = self.telnet(self.bram, "scene finish")
        self.assertIn("Only the scene's GM or an owner can finish the scene.", told)
        self.assertIsNotNone(active_scene(self.lantern))

        told = self.telnet(self.hobb, "scene finish")
        self.assertIn("The scene comes to a close.", told)
        self.assertIsNone(active_scene(self.lantern))
        self.assertIn("No active scene here.", self.telnet(self.ysmay, "scene status"))

    def test_nothing_to_finish_and_an_unknown_subcommand_show_the_way(self) -> None:
        self.assertIn("There is no active scene here.", self.telnet(self.ysmay, "scene finish"))
        self.assertIn("scene finish", self.telnet(self.ysmay, "scene dance"))

    def test_the_owner_names_a_present_approved_gm(self) -> None:
        self.telnet(self.ysmay, "scene start")
        scene = active_scene(self.lantern)
        GMProfileFactory(account=self.hobb.db_account)

        self.assertIn("scene gm <person>", self.telnet(self.ysmay, "scene gm"))
        self.assertIn("No character named 'Bram' here.", self.telnet(self.ysmay, "scene gm Bram"))

        told = self.telnet(self.ysmay, "scene gm Hobb")
        self.assertIn("Hobb is now a GM of this scene.", told)
        self.assertTrue(scene.is_gm(self.hobb.db_account))

        self.bram_walks_in()
        told = self.telnet(self.ysmay, "scene gm Bram")
        self.assertIn("That account is not an approved GM.", told)
        told = self.telnet(self.bram, "scene gm Hobb")
        self.assertIn("Only the scene's GM or an owner can grant GM status.", told)

    @tag("regression")
    def test_a_gm_who_came_late_runs_the_scene_she_was_given(self) -> None:
        """Regression for #5652. A scene's GM who does not own it was refused on telnet."""
        self.telnet(self.ysmay, "scene start")
        scene = active_scene(self.lantern)
        self.bram_walks_in()
        GMProfileFactory(account=self.bram.db_account)
        self.telnet(self.ysmay, "scene gm Bram")
        self.assertTrue(scene.is_gm(self.bram.db_account))
        self.assertFalse(is_owner(scene, self.bram))

        # The poses caught before the scene opened stay with its owners (#3069).
        self.assertIn(
            "Only the scene's owner or staff can remove poses captured before it started.",
            self.telnet(self.bram, "scene capture"),
        )
        self.web(self.hobb, "start_round")
        self.assertIn("Round mode set to strict.", self.telnet(self.bram, "scene round strict"))
        set_on_the_web = self.api(self.account_of(self.bram)).post(
            f"/api/scenes/{scene.pk}/set-round-mode/", {"mode": "open"}, format="json"
        )
        self.assertEqual(set_on_the_web.status_code, 200, set_on_the_web.content)
        self.assertIn("Round 1 (open).", self.telnet(self.bram, "scene"))

        GMProfileFactory(account=self.hobb.db_account)
        told = self.telnet(self.bram, "scene gm Hobb")
        self.assertIn("Hobb is now a GM of this scene.", told)

        beat = BeatFactory(predicate_type=BeatPredicateType.OUTCOME_TIER)
        EpisodeSceneFactory(episode=beat.episode, scene=scene)
        told = self.telnet(self.bram, f"scene decisive {beat.pk}")
        self.assertIn("Decisive check marked", told)

        self.assertIn("The scene comes to a close.", self.telnet(self.bram, "scene finish"))
        self.assertIsNone(active_scene(self.lantern))

    def test_a_staged_battle_does_not_block_a_scene_and_staff_may_run_any(self) -> None:
        # A staged battle has a backing scene of its own; the room's RP scene is a new one.
        battle = stage_battle(name="Siege of the Hall", location=self.lantern)
        told = self.telnet(self.ysmay, "scene start The Lantern Hour")
        self.assertIn("A scene begins.", told)
        scene = Scene.objects.get(location_id=self.lantern.pk, is_active=True, battle__isnull=True)
        self.assertNotEqual(scene.pk, battle.scene_id)

        marrow = self.make_player("Marrow", room=self.lantern)
        staff = self.account_of(marrow)
        staff.is_staff = True
        staff.save(update_fields=["is_staff"])
        GMProfileFactory(account=self.hobb.db_account)
        self.assertIn("Hobb is now a GM of this scene.", self.telnet(marrow, "scene gm Hobb"))
        self.assertEqual(self.web(self.ysmay, "start_round").detail.message, "A round begins.")
        self.assertIn("Round mode set to open.", self.telnet(marrow, "scene round open"))
        self.assertIn("The scene comes to a close.", self.telnet(marrow, "scene finish"))
        self.assertIsNone(active_scene(self.lantern))

    def test_nowhere_is_not_a_room_and_the_street_has_no_scene(self) -> None:
        self.ysmay.location = None
        for line in ("scene start", "scene finish", "scene gm Hobb", "scene round open"):
            self.assertIn("You must be in a room to do that.", self.telnet(self.ysmay, line), line)
        self.ysmay.location = self.street
        self.assertIn("There is no active scene here.", self.telnet(self.ysmay, "scene gm Bram"))

    def test_the_web_starts_and_finishes_the_same_scene(self) -> None:
        result = self.web(self.ysmay, "start_scene", name="The Lantern Hour")
        self.assertTrue(result.detail.success, result.detail.message)
        self.assertEqual(result.detail.message, "A scene begins.")
        self.assertEqual(active_scene(self.lantern).name, "The Lantern Hour")

        result = self.web(self.hobb, "finish_scene")
        self.assertTrue(result.detail.success, result.detail.message)
        self.assertEqual(result.detail.message, "The scene comes to a close.")
        self.assertIsNone(active_scene(self.lantern))


class SpeakingInTheRoom(JourneyCase):
    """Ysmay, Hobb and Bram share the Lantern; a scene is running so the feed keeps the lines."""

    def setUp(self) -> None:
        super().setUp()
        self.lantern = self.make_room("The Lantern")
        self.ysmay = self.make_player("Ysmay", room=self.lantern)
        self.hobb = self.make_player("Hobb", room=self.lantern)
        self.bram = self.make_player("Bram", room=self.lantern)
        self.watch(self.hobb, self.bram)
        self.telnet(self.ysmay, "scene start")
        self.scene = active_scene(self.lantern)

    def test_a_pose_opens_with_her_name(self) -> None:
        told = self.telnet(self.ysmay, "pose waves to the room.")
        self.assertIn("Ysmay waves to the room.", told)
        self.assertTold(self.hobb, "Ysmay waves to the room.")
        self.assertTold(self.bram, "Ysmay waves to the room.")

        self.telnet(self.ysmay, "pose 's smile fades.")
        self.assertTold(self.hobb, "Ysmay's smile fades.")

        self.telnet(self.ysmay, "emote bows.")
        self.assertTold(self.hobb, "Ysmay bows.")

        self.assertIn("Pose what?", self.telnet(self.ysmay, "pose"))
        self.assertEqual(
            feed_of(self.scene),
            [
                (InteractionMode.POSE, "waves to the room."),
                (InteractionMode.POSE, "'s smile fades."),
                (InteractionMode.POSE, "bows."),
            ],
        )

    def test_an_emit_carries_no_name(self) -> None:
        told = self.telnet(self.ysmay, "emit The wind picks up outside.")
        self.assertIn("The wind picks up outside.", told)
        self.assertTold(self.hobb, "The wind picks up outside.")
        self.assertNotTold(self.hobb, "Ysmay")
        self.assertIn("Emit what?", self.telnet(self.ysmay, "emit"))
        self.assertEqual(
            feed_of(self.scene), [(InteractionMode.EMIT, "The wind picks up outside.")]
        )

    def test_a_whisper_reaches_only_its_target(self) -> None:
        told = self.telnet(self.ysmay, "whisper Hobb=Meet me by the well.")
        self.assertIn('You whisper to Hobb, "Meet me by the well."', told)
        self.assertTold(self.hobb, 'Ysmay whispers, "Meet me by the well."')
        self.assertNotTold(self.bram, "Meet me by the well.")

        self.assertIn("'Nobody' not found.", self.telnet(self.ysmay, "whisper Nobody=hello"))
        self.assertIn("whisper <target>=<text>", self.telnet(self.ysmay, "whisper Hobb"))
        self.assertEqual(feed_of(self.scene), [(InteractionMode.WHISPER, "Meet me by the well.")])

    def test_a_mutter_gives_the_room_only_a_fragment(self) -> None:
        muttered = "The vault key is under the third hearthstone on the left."
        told = self.telnet(self.ysmay, f"mutter Hobb={muttered}")
        self.assertIn(f'You mutter to Hobb, "{muttered}"', told)
        self.assertTold(self.hobb, f'Ysmay mutters, "{muttered}"')
        self.assertTold(self.bram, "Ysmay mutters,")
        self.assertNotTold(self.bram, muttered)
        self.assertIn("mutter <receivers>=<text>", self.telnet(self.ysmay, "mutter Hobb"))

    def test_tabletalk_speaks_at_a_place(self) -> None:
        PlaceFactory(name="The Hearth", room=self.lantern.room_profile)
        self.assertIn("The Hearth", self.telnet(self.ysmay, "places"))
        self.assertIn(
            "You are not at a place. Join one first.", self.telnet(self.ysmay, "tt nods.")
        )
        self.assertIn("'Nowhere' not found.", self.telnet(self.ysmay, "places join Nowhere"))

        self.assertIn("You join The Hearth.", self.telnet(self.ysmay, "places join The Hearth"))
        self.telnet(self.ysmay, "tt nods to the empty chair.")
        self.assertTold(self.hobb, "At The Hearth, Ysmay nods to the empty chair.")
        self.assertIn("Tabletalk what?", self.telnet(self.ysmay, "tt"))

        self.assertIn("You leave The Hearth.", self.telnet(self.ysmay, "places leave"))
        self.assertIn("That cannot be done now.", self.telnet(self.ysmay, "places leave"))
        # A bare join names no place, so the player sees the generated usage line.
        self.assertIn("places join <place>", self.telnet(self.ysmay, "places join"))

    def test_the_web_poses_the_same_line(self) -> None:
        result = self.web(self.ysmay, "pose", text="waves.")
        self.assertTrue(result.detail.success, result.detail.message)
        self.assertTold(self.hobb, "Ysmay waves.")
        self.assertEqual(feed_of(self.scene), [(InteractionMode.POSE, "waves.")])

    def assert_heard_as_written(self, listener, before: int, needle: str) -> None:
        """``listener`` was told ``needle`` in one of the lines since ``before``."""
        lines = self.mailbox(listener).lines[before:]
        self.assertTrue(any(needle in line for line in lines), f"{needle!r} not in {lines!r}")

    @tag("regression")
    def test_a_line_reads_exactly_as_she_typed_it(self) -> None:
        """Regression for #5759. Every way of speaking shows and saves her own characters: a
        curly brace, a dollar sign and a backslash mean nothing to the game."""
        for written in LOOKS_LIKE_A_TEMPLATE:
            for verb, mode, heard, echoed in (
                ("pose ", InteractionMode.POSE, "Ysmay {}", "Ysmay {}"),
                ("say ", InteractionMode.SAY, 'Ysmay says "{}"', 'You say "{}"'),
                ("emit ", InteractionMode.EMIT, "{}", "{}"),
                (
                    "whisper Hobb=",
                    InteractionMode.WHISPER,
                    'Ysmay whispers, "{}"',
                    'You whisper to Hobb, "{}"',
                ),
                (
                    "mutter Hobb=",
                    InteractionMode.MUTTER,
                    'Ysmay mutters, "{}"',
                    'You mutter to Hobb, "{}"',
                ),
            ):
                with self.subTest(verb=verb, written=written):
                    before = len(self.mailbox(self.hobb).lines)
                    told = self.telnet(self.ysmay, f"{verb}{written}")
                    self.assertIn(echoed.replace("{}", written), told)
                    self.assert_heard_as_written(self.hobb, before, heard.replace("{}", written))
                    self.assertIn((mode, written), feed_of(self.scene))

    @tag("regression")
    def test_a_pose_from_the_scene_page_reads_as_written(self) -> None:
        """Regression for #5759. The scene page's own pose is saved and heard as written, once.
        The other ways the web sends a line are in ``fuzz.test_player_words_fuzz``."""
        client = self.api(self.account_of(self.ysmay))
        for written in LOOKS_LIKE_A_TEMPLATE:
            with self.subTest(written=written):
                before = len(self.mailbox(self.hobb).lines)
                posed = self.pose_from_the_scene_page(client, written)
                self.assertEqual(posed.status_code, 201, posed.content)
                self.assertEqual(posed.json()["content"], written)
                self.assert_heard_as_written(self.hobb, before, f"Ysmay {written}")
        self.assertEqual({row[1] for row in feed_of(self.scene)}, set(LOOKS_LIKE_A_TEMPLATE))

    def pose_from_the_scene_page(self, client: APIClient, content: str) -> Response:
        """Ysmay sends *content* the way the web client sends a pose into a scene."""
        return client.post(
            SUBMIT_POSE,
            {
                "client_request_id": str(uuid4()),
                "content": content,
                "scene_id": self.scene.pk,
                "persona_id": active_persona_for_sheet(self.ysmay.sheet_data).pk,
            },
            format="json",
        )

    @tag("regression")
    def test_a_pose_from_the_scene_page_opens_with_the_name_each_reader_knows(self) -> None:
        """Regression for #5759. On telnet a pose sent from a scene on the web reads as the same
        pose typed there: her name in front, once, and the mask's name while she wears one. The
        web page draws the saved pose, so the telnet line is marked as its echo there."""
        client = self.api(self.account_of(self.ysmay))
        echo = {"type": "pose", "interaction_echo": True}
        for content, heard in (
            ("waves.", "Ysmay waves."),
            ("'s cup is empty.", "Ysmay's cup is empty."),
            ("Ysmay sits.", "Ysmay sits."),
        ):
            with self.subTest(content=content):
                self.assertEqual(self.pose_both_ways(client, content), [(heard, echo)] * 2)

        self.telnet(self.ysmay, "persona mask Owl Mask")
        self.assertEqual(
            self.pose_both_ways(client, "waves."),
            [("a person wearing an Owl Mask waves.", echo)] * 2,
        )

    def pose_both_ways(self, client: APIClient, content: str) -> list[object]:
        """What Hobb was sent as text when Ysmay typed *content*, then sent it from the web."""
        calls = self.mailbox(self.hobb).calls
        before = len(calls)
        self.telnet(self.ysmay, f"pose {content}")
        self.assertEqual(self.pose_from_the_scene_page(client, content).status_code, 201)
        return [args[0] for args, _kwargs in calls[before:] if args[0] is not None]

    @tag("regression")
    def test_a_line_the_game_tells_the_room_keeps_a_players_braces(self) -> None:
        """Regression for #5759. A finished line can hold a name or words a player wrote."""
        line = "Ysmay {the $Quick} blinks to the { arch."
        narrate_room_outcome(self.lantern, line)
        self.assertShownRow(self.hobb, line)

    @tag("regression")
    def test_a_room_state_names_the_character_whose_room_it_is(self) -> None:
        """Regression for #5759. A window with a sibling open for another character tells its
        own room from the other's by this name, the one ``puppet_changed`` carries."""
        with patch.object(type(self.ysmay), "has_account", new_callable=PropertyMock) as has:
            has.return_value = True
            self.ysmay.send_room_state()
        frames = [
            kwargs["room_state"][1]
            for _args, kwargs in self.mailbox(self.ysmay).calls
            if "room_state" in kwargs
        ]
        self.assertEqual(frames[-1]["character_name"], self.ysmay.key)

    @tag("regression")
    def test_a_line_at_a_table_with_a_brace_in_its_name(self) -> None:
        """Regression for #5759. The place's name is a player's words too, and so is hers: a
        pose that opens with a name of that kind is not given a second one."""
        PlaceFactory(name="The {Long} Table", room=self.lantern.room_profile)
        self.telnet(self.ysmay, "places join The {Long} Table")
        self.telnet(self.ysmay, "tt deals {three} cards.")
        self.assertTold(self.hobb, "At The {Long} Table, Ysmay deals {three} cards.")

        face = active_persona_for_sheet(self.ysmay.sheet_data)
        face.name = "Ysmay {the $Quick}"
        face.save()
        before = len(self.mailbox(self.hobb).lines)
        self.telnet(self.ysmay, "pose Ysmay {the $Quick} bows.")
        lines = self.mailbox(self.hobb).lines[before:]
        self.assertIn("Ysmay {the $Quick} bows.", lines)

        # "$You()" is filled with the name before the braces are read, so a say and every
        # other room line in her name went the same way.
        self.assertIn('You say "Good evening."', self.telnet(self.ysmay, "say Good evening."))
        self.assertTold(self.hobb, 'Ysmay {the $Quick} says "Good evening."')


class RollingAtTheTable(JourneyCase):
    """Ysmay rolls a catalog check in front of Hobb; Ravenna, a Junior GM, calls for one."""

    def setUp(self) -> None:
        super().setUp()
        CheckSystemSetupFactory.create()
        self.climbing = CheckTypeFactory(name="Climbing", description="Scale a wall or a cliff.")
        self.lantern = self.make_room("The Lantern")
        self.ysmay = self.make_player("Ysmay", room=self.lantern)
        self.hobb = self.make_player("Hobb", room=self.lantern)
        self.ravenna = self.make_player("Ravenna", room=self.lantern)
        self.watch(self.ysmay, self.hobb)
        self.telnet(self.ravenna, "scene start")
        self.scene = active_scene(self.lantern)

    def test_she_finds_a_check_and_rolls_it_for_the_room(self) -> None:
        told = self.telnet(self.ysmay, "check find climb")
        self.assertIn(f"[{self.climbing.pk}] Climbing", told)
        self.assertIn("Check catalog:", self.telnet(self.ysmay, "check"))

        with ROLL_WELL:
            told = self.telnet(self.ysmay, "check Climbing band=hard")
        self.assertIn("[Climbing", told)
        self.assertIn("] Ysmay: ", told)
        mode, narration = feed_of(self.scene)[-1]
        self.assertEqual(mode, InteractionMode.OUTCOME)
        self.assertTrue(narration.startswith("[Climbing"), narration)
        self.assertIn("] Ysmay: ", narration)

        self.assertIn("'Flying' not found.", self.telnet(self.ysmay, "check Flying"))
        self.assertIn(
            "'band' must be one of: trivial, easy, normal, hard, daunting, harrowing.",
            self.telnet(self.ysmay, "check Climbing band=impossible"),
        )

    def test_the_gm_calls_for_a_check_and_the_targets_answer(self) -> None:
        self.assertIn("GM trust required.", self.telnet(self.ysmay, "check call Climbing=Hobb"))
        GMProfileFactory(account=self.ravenna.db_account, level=GMLevel.JUNIOR)
        self.assertIn(
            "check call <check>=<targets>",
            self.telnet(self.ravenna, "check call Climbing"),
        )

        # A harness character has no session, and a call's prompt goes only to non-web
        # sessions; stand one in so it has somewhere to land.
        on_telnet = patch(
            "world.scenes.interaction_services.non_web_sessions", return_value=[object()]
        )
        with on_telnet:
            told = self.telnet(self.ravenna, "check call Climbing=Ysmay,Hobb band=easy")
        # The room's line names who was called and carries no difficulty word.
        room_line = "[Climbing] Ravenna calls for a check from Ysmay, Hobb."
        self.assertIn(room_line, told)
        self.assertEqual(feed_of(self.scene)[-1], (InteractionMode.OUTCOME, room_line))
        call = CheckCall.objects.get(scene=self.scene)
        prompt = f"Type 'check answer {call.pk}' to roll or 'check decline {call.pk}' to refuse."
        # Each target is told their own word.
        self.assertTold(self.ysmay, "] Ravenna calls for a check. " + prompt)
        self.assertTold(self.hobb, "] Ravenna calls for a check. " + prompt)
        self.assertTold(self.ysmay, "[Climbing · ")

        with ROLL_WELL:
            told = self.telnet(self.ysmay, f"check answer {call.pk}")
        self.assertIn("[Climbing", told)
        self.assertIn("] Ysmay: ", told)
        self.assertEqual(
            CheckCallTarget.objects.get(call=call, target_sheet=self.ysmay.sheet_data).status,
            CheckCallTargetStatus.ANSWERED,
        )
        self.assertIn(
            f"'{call.pk}' not found.",
            self.telnet(self.ysmay, f"check answer {call.pk}"),
        )

        self.assertIn("You decline to roll.", self.telnet(self.hobb, f"check decline {call.pk}"))
        self.assertEqual(
            CheckCallTarget.objects.get(call=call, target_sheet=self.hobb.sheet_data).status,
            CheckCallTargetStatus.DECLINED,
        )
        self.assertIn(
            f"'{call.pk}' not found.",
            self.telnet(self.ravenna, f"check answer {call.pk}"),
        )

    def test_a_bystander_on_telnet_hears_the_call_once_it_commits(self) -> None:
        # A harness character has no session, and the bystander echo goes only to
        # non-web sessions; stand one in so the on-commit echo has somewhere to land.
        GMProfileFactory(account=self.ravenna.db_account, level=GMLevel.JUNIOR)
        on_telnet = patch(
            "world.scenes.interaction_services.non_web_sessions", return_value=[object()]
        )
        with on_telnet, self.captureOnCommitCallbacks(execute=True):
            self.telnet(self.ravenna, "check call Climbing=Ysmay band=easy")
        call = CheckCall.objects.get(scene=self.scene)
        self.assertTold(self.hobb, "[Climbing] Ravenna calls for a check from Ysmay.")
        self.assertNotTold(self.hobb, f"check answer {call.pk}")
        self.assertEqual(self.said(self.ysmay).count("Ravenna calls for a check"), 1)

    def test_she_proposes_a_check_the_catalog_lacks(self) -> None:
        told = self.telnet(
            self.ysmay, "check propose Haggling intent=Talk a merchant down from their price"
        )
        self.assertIn("Proposal for 'Haggling' sent to staff.", told)
        self.assertIn("check propose", self.telnet(self.ysmay, "check propose Haggling"))

    def test_the_web_rolls_the_same_check(self) -> None:
        with ROLL_WELL:
            result = self.web(
                self.ysmay, "scene_self_check", check_type_ref="Climbing", difficulty="hard"
            )
        self.assertTrue(result.detail.success, result.detail.message)
        self.assertIn("[Climbing", result.detail.message)
        self.assertIn("] Ysmay: ", result.detail.message)

        # The band is a named choice, never a number, and the invention-shaped kwargs
        # a client might send (a stat, a skill, a pool) change nothing.
        result = self.web(self.ysmay, "scene_self_check", check_type_ref="Climbing", difficulty=60)
        self.assertFalse(result.detail.success)
        self.assertIn("difficulty band", result.detail.message)
        with ROLL_WELL:
            result = self.web(
                self.ysmay,
                "scene_self_check",
                check_type_ref="Climbing",
                difficulty="trivial",
                stat="strength",
                skill="athletics",
                consequence_pool_id=999,
            )
        self.assertTrue(result.detail.success, result.detail.message)
        self.assertIn("[Climbing", result.detail.message)
        self.assertIn("] Ysmay: ", result.detail.message)

    def test_a_signature_working_is_hers_alone(self) -> None:
        # A check synthesized for one character resolves for her and for nobody else,
        # and a GM's call never reaches it.
        working = CheckTypeFactory(
            name="Ysmay's Signature Working", owner_sheet=self.ysmay.sheet_data
        )
        CheckTypeFactory(name="Hobb's Signature Working", owner_sheet=self.hobb.sheet_data)
        with ROLL_WELL:
            told = self.telnet(self.ysmay, "check Ysmay's Signature Working band=normal")
        # The line is the one every reader of the roll sees, so it names the working by its
        # category (``public_name``), never by the name made for her.
        self.assertIn(f"[{working.category.name}", told)
        self.assertNotIn("Signature Working", told)
        self.assertIn("] Ysmay: ", told)
        self.assertIn(
            "'Hobb's Signature Working' not found.",
            self.telnet(self.ysmay, "check Hobb's Signature Working band=normal"),
        )
        GMProfileFactory(account=self.ravenna.db_account, level=GMLevel.JUNIOR)
        self.assertIn(
            "'Ysmay's Signature Working' not found.",
            self.telnet(self.ravenna, "check call Ysmay's Signature Working=Ysmay band=normal"),
        )
        self.assertFalse(CheckCall.objects.exists())

    def test_a_call_needs_a_scene_and_is_answered_or_declined_once(self) -> None:
        GMProfileFactory(account=self.ravenna.db_account, level=GMLevel.JUNIOR)
        street = self.make_room("Lantern Street")
        self.ravenna.location = street
        self.hobb.location = street
        self.assertIn(
            "You must be running an active scene to call for a check.",
            self.telnet(self.ravenna, "check call Climbing=Hobb band=normal"),
        )
        self.assertFalse(CheckCall.objects.exists())
        self.ravenna.location = self.lantern
        self.hobb.location = self.lantern

        # The web names its targets by id; the call lands the same.
        result = self.web(
            self.ravenna,
            "call_for_check",
            check_type_ref="Climbing",
            difficulty="hard",
            targets=[self.hobb.pk],
        )
        self.assertTrue(result.detail.success, result.detail.message)
        call = CheckCall.objects.get(scene=self.scene)
        self.assertEqual(CheckCallTarget.objects.filter(call=call).count(), 1)
        self.assertIn("You decline to roll.", self.telnet(self.hobb, f"check decline {call.pk}"))
        self.assertIn(
            f"'{call.pk}' not found.",
            self.telnet(self.hobb, f"check decline {call.pk}"),
        )
        self.assertIn(
            f"'{call.pk}' not found.",
            self.telnet(self.hobb, f"check answer {call.pk}"),
        )
        self.assertEqual(
            CheckCallTarget.objects.get(call=call).status, CheckCallTargetStatus.DECLINED
        )

    def test_a_proposal_needs_its_parts_and_mints_nothing(self) -> None:
        result = self.web(
            self.ysmay, "propose_check_type", proposed_name="", intent="", situation_text=""
        )
        self.assertFalse(result.detail.success)
        self.assertIn(
            "A proposal needs a name, its intent, and the situation it serves.",
            result.detail.message,
        )
        told = self.telnet(
            self.ysmay, "check propose Haggling intent=Talk a merchant down from their price"
        )
        self.assertIn("Proposal for 'Haggling' sent to staff.", told)
        proposal = CheckProposal.objects.get(proposed_name="Haggling")
        self.assertEqual(proposal.submitted_by_account, self.ysmay.db_account)
        self.assertFalse(CheckType.objects.filter(name="Haggling").exists())


class ReactingToAPose(JourneyCase):
    """Hobb poses; Ysmay favorites it, reacts to it and gives it kudos."""

    def setUp(self) -> None:
        super().setUp()
        self.lantern = self.make_room("The Lantern")
        self.ysmay = self.make_player("Ysmay", room=self.lantern)
        self.hobb = self.make_player("Hobb", room=self.lantern)
        self.telnet(self.ysmay, "scene start")
        self.telnet(self.hobb, "pose bows low.")

    def test_a_favorite_and_an_emoji_toggle(self) -> None:
        self.assertIn("Favorited.", self.telnet(self.ysmay, "react favorite Hobb"))
        self.assertIn("Favorite removed.", self.telnet(self.ysmay, "react favorite Hobb"))
        self.assertIn("Reacted :clap:.", self.telnet(self.ysmay, "react emoji Hobb emoji=:clap:"))
        self.assertIn(
            "Removed your :clap: reaction.",
            self.telnet(self.ysmay, "react emoji Hobb emoji=:clap:"),
        )

    def test_kudos_open_a_moment_once_per_reactor_and_never_for_the_poser(self) -> None:
        # A pose opens its entrance window on its own; kudos open theirs on the first reaction.
        told = self.telnet(self.ysmay, "react")
        self.assertIn("#entrance bows low.", told)
        self.assertNotIn("#kudos", told)
        self.assertIn("Reaction recorded.", self.telnet(self.ysmay, "react kudos Hobb"))
        self.assertIn(
            "You have already reacted to this.", self.telnet(self.ysmay, "react kudos Hobb")
        )
        self.assertIn(
            "You cannot react to your own moment.", self.telnet(self.hobb, "react kudos Hobb")
        )
        told = self.telnet(self.ysmay, "react")
        self.assertIn("You can react to these in this scene:", told)
        self.assertIn("#kudos bows low.", told)

    def test_a_wrong_pose_number_or_kind_is_named_back(self) -> None:
        self.assertIn(
            "No visible pose #4 from Hobb. Available: #1",
            self.telnet(self.ysmay, "react favorite Hobb pose=4"),
        )
        self.assertIn(
            "You can see no pose by Ysmay here that you can endorse.",
            self.telnet(self.hobb, "react favorite Ysmay"),
        )
        self.assertIn("react favorite <face>", self.telnet(self.ysmay, "react applause Hobb"))
        self.assertIn("'Nobody' not found.", self.telnet(self.ysmay, "react favorite Nobody"))

    def test_a_character_off_the_roster_has_nothing_to_react_with(self) -> None:
        # A staff puppet or a stray body: a sheet but no roster entry and no account.
        stray = CharacterFactory(db_key="Stray", location=self.lantern)
        CharacterSheetFactory(character=stray)
        self.assertIn(
            "Only a character on the roster can favorite a pose.",
            self.telnet(stray, "react favorite Hobb"),
        )
        self.assertIn(
            "You have no account to react with.",
            self.telnet(stray, "react emoji Hobb emoji=:clap:"),
        )

    def test_an_entrance_is_answered_with_one_of_the_posers_resonances(self) -> None:
        # The pose opened its entrance window on its own; the answer names one of
        # Hobb's resonances, so he has to hold one first.
        CharacterResonanceFactory(
            character_sheet=self.hobb.sheet_data, resonance=ResonanceFactory(name="Ember")
        )
        self.assertIn(
            "Reaction recorded.", self.telnet(self.ysmay, "react entrance Hobb choice=Ember")
        )
        self.assertEqual(
            WindowReaction.objects.filter(window__kind=ReactionWindowKind.ENTRANCE).count(), 1
        )
        self.assertIn(
            "You have already reacted to this.",
            self.telnet(self.ysmay, "react entrance Hobb choice=Ember"),
        )


class PacingTheRoom(JourneyCase):
    """Ysmay runs a round in her scene: sets its pace, guards an ally, resolves it."""

    def setUp(self) -> None:
        super().setUp()
        self.lantern = self.make_room("The Lantern")
        self.street = self.make_room("Lantern Street")
        self.ysmay = self.make_player("Ysmay", room=self.lantern)
        self.hobb = self.make_player("Hobb", room=self.lantern)
        self.bram = self.make_player("Bram", room=self.street)
        self.watch(self.hobb, self.bram)

    def current_round(self) -> SceneRound:
        return SceneRound.objects.filter(room=self.lantern.room_profile).order_by("-pk").first()

    def test_the_round_s_doors_open_close_and_a_pass_waits_for_the_round(self) -> None:
        # These verbs have no telnet face; the web client dispatches them.
        for key in ("join_round", "pass_round", "end_round", "force_resolve_round"):
            result = self.web(self.hobb, key)
            self.assertFalse(result.detail.success, key)
            self.assertEqual(result.detail.message, "There is no active round here.", key)
        self.assertEqual(self.web(self.hobb, "leave_round").detail.message, "You leave the round.")

        # Ordering a round's pace needs a scene; a plain round does not, and takes the
        # staff defaults.
        result = self.web(self.ysmay, "start_round", mode="strict")
        self.assertFalse(result.detail.success)
        self.assertIn(
            "Only the scene's GM or an owner can choose the round mode at the start. "
            "Start a scene first.",
            result.detail.message,
        )
        self.assertEqual(self.web(self.ysmay, "start_round").detail.message, "A round begins.")
        cfg = get_scene_round_defaults_config()
        rnd = self.current_round()
        self.assertIsNone(rnd.scene_id)
        self.assertEqual(
            (rnd.mode, rnd.advance_quorum_pct, rnd.max_actions_per_round),
            (cfg.default_mode, cfg.advance_quorum_pct, cfg.max_actions_per_round),
        )
        self.assertIn(
            "You need an active scene here to set the round mode. Start one first.",
            self.telnet(self.ysmay, "scene round open"),
        )

        result = self.web(self.hobb, "pass_round")
        self.assertFalse(result.detail.success)
        self.assertEqual(result.detail.message, "You are not in this round.")
        self.assertEqual(self.web(self.hobb, "join_round").detail.message, "You join the round.")
        self.assertEqual(self.web(self.hobb, "pass_round").detail.message, "You pass.")
        passed = SceneActionDeclaration.objects.get(scene_round=rnd, round_number=1, is_pass=True)
        self.assertFalse(passed.is_immediate)
        self.assertEqual(self.web(self.hobb, "leave_round").detail.message, "You leave the round.")
        # The seat is marked by a queryset update, which the identity map does not see;
        # read the column.
        status = SceneRoundParticipant.objects.filter(
            scene_round=rnd, character_sheet=self.hobb.sheet_data
        ).values_list("status", flat=True)
        self.assertEqual(list(status), [SceneRoundParticipantStatus.LEFT])
        self.assertEqual(self.web(self.ysmay, "end_round").detail.message, "The round ends.")
        rnd.refresh_from_db()
        self.assertEqual(rnd.status, RoundStatus.COMPLETED)

    @tag("regression")
    def test_only_the_scenes_gm_ends_a_round_danger_began(self) -> None:
        """Regression for #5034. A round that danger began keeps someone's peril moving, and any
        onlooker could end it. It ends by itself when the danger is over."""
        bleeding_out = ConditionTemplateFactory(name="Bleeding Out")
        designate_unset_peril_conditions(bleed_out=bleeding_out)
        self.telnet(self.ysmay, "scene start")
        peril = ConditionInstanceFactory(target=self.ysmay, condition=bleeding_out)
        ensure_round_for_acute_condition(self.ysmay.sheet_data)
        rnd = self.current_round()
        self.assertEqual(rnd.start_reason, SceneRoundStartReason.DANGER)

        # Hobb was here when the scene began, so he co-owns it; that is not enough.
        self.assert_not_cut_short(rnd)

        garrow = self.make_player("Garrow", room=self.lantern)
        SceneGMParticipationFactory(
            scene=active_scene(self.lantern), account=self.account_of(garrow)
        )
        self.assertTrue(self.web(garrow, "set_round_mode", max_actions_per_round=2).detail.success)
        self.assertTrue(self.web(garrow, "force_resolve_round").detail.success)
        self.assertEqual(self.web(garrow, "end_round").detail.message, "The round ends.")

        # Once nobody is in danger, a round that danger began is an ordinary one.
        ensure_round_for_acute_condition(self.ysmay.sheet_data)
        rnd = self.current_round()
        self.assertEqual(rnd.start_reason, SceneRoundStartReason.DANGER)
        peril.delete()
        self.assertTrue(
            self.web(self.hobb, "set_round_mode", max_actions_per_round=2).detail.success
        )
        self.assertEqual(self.web(self.hobb, "end_round").detail.message, "The round ends.")
        rnd.refresh_from_db()
        self.assertEqual(rnd.status, RoundStatus.COMPLETED)

    @tag("regression")
    def test_danger_that_joins_an_open_round_keeps_it_going(self) -> None:
        """Regression for #5034. Danger can join a round that somebody opened before, and then
        that round is what keeps the peril moving."""
        bleeding_out = ConditionTemplateFactory(name="Bleeding Out")
        designate_unset_peril_conditions(bleed_out=bleeding_out)
        self.telnet(self.ysmay, "scene start")
        self.assertEqual(self.web(self.ysmay, "start_round").detail.message, "A round begins.")
        rnd = self.current_round()
        self.assertEqual(rnd.start_reason, SceneRoundStartReason.OPT_IN)
        self.assertTrue(self.web(self.hobb, "force_resolve_round").detail.success)

        peril = ConditionInstanceFactory(target=self.ysmay, condition=bleeding_out)
        self.assertEqual(ensure_round_for_acute_condition(self.ysmay.sheet_data), rnd)
        self.assert_not_cut_short(rnd)

        peril.delete()
        self.assertEqual(self.web(self.hobb, "end_round").detail.message, "The round ends.")

    @tag("regression")
    def test_somebody_who_left_a_round_can_join_it_again(self) -> None:
        """Regression for a join that said "You join the round." and gave no seat, because the
        seat of somebody who had left stayed marked as left."""
        self.web(self.ysmay, "start_round")
        self.web(self.hobb, "join_round")
        for back in ("join_round", "start_round"):
            with self.subTest(back=back):
                for key in ("leave_round", back):
                    self.assertTrue(self.web(self.hobb, key).detail.success)
                self.assertEqual(self.web(self.hobb, "pass_round").detail.message, "You pass.")

    @tag("regression")
    def test_the_one_in_danger_does_not_leave_the_round(self) -> None:
        """Regression for a round that lost its danger when the one in danger left it: the
        peril stopped moving, and an onlooker could end the round."""
        bleeding_out = ConditionTemplateFactory(name="Bleeding Out")
        designate_unset_peril_conditions(bleed_out=bleeding_out)
        self.telnet(self.ysmay, "scene start")
        self.web(self.ysmay, "start_round")
        self.web(self.hobb, "join_round")
        self.assertTrue(self.web(self.ysmay, "leave_round").detail.success)

        # Danger seats her again, though she had left the round before it came.
        peril = ConditionInstanceFactory(target=self.ysmay, condition=bleeding_out)
        rnd = ensure_round_for_acute_condition(self.ysmay.sheet_data)
        self.assert_not_cut_short(rnd)
        self.assertEqual(
            self.web(self.ysmay, "leave_round").detail.message,
            "You cannot leave the round while you are in danger.",
        )
        self.assert_not_cut_short(rnd)

        # An onlooker still leaves as they like, and she does once the danger is over.
        self.assertTrue(self.web(self.hobb, "leave_round").detail.success)
        peril.delete()
        self.assertTrue(self.web(self.ysmay, "leave_round").detail.success)

    @tag("regression")
    def test_a_blow_on_its_way_keeps_its_round(self) -> None:
        """Regression for #5034. A blow that a friend may still take waits in the round, and the
        blow was gone when an onlooker ended that round."""
        with override_settings(SEED_SAMPLE_CONTENT=True):
            ensure_interpose_content()
        self.telnet(self.ysmay, "scene start")
        vitals = CharacterVitalsFactory(
            character_sheet=self.ysmay.sheet_data, health=100, max_health=100
        )
        amount = get_scene_round_defaults_config().sudden_harm_interpose_threshold
        arm_or_apply_sudden_harm(self.ysmay, amount, None, source_description="a falling beam")
        rnd = self.current_round()
        self.assertTrue(PendingSuddenHarm.objects.filter(scene_round=rnd).exists())
        self.assert_not_cut_short(rnd)

        garrow = self.make_player("Garrow", room=self.lantern)
        SceneGMParticipationFactory(
            scene=active_scene(self.lantern), account=self.account_of(garrow)
        )
        self.assertTrue(self.web(garrow, "force_resolve_round").detail.success)
        vitals.refresh_from_db()
        # The beam's 10 reads as damage level 1, and her toughness of 0.5 takes 32.5 percent
        # off: 6.75, so 7.
        self.assertEqual(amount, 10)
        self.assertEqual(vitals.health, 93)

    def assert_not_cut_short(self, rnd: SceneRound) -> None:
        """Hobb, who is no GM here, can neither end the round, force it on nor reset its pace."""
        rnd.refresh_from_db()
        number, pace = rnd.round_number, rnd.advance_quorum_pct
        for key, settings in (
            ("end_round", {}),
            ("force_resolve_round", {}),
            ("set_round_mode", {"advance_quorum_pct": pace - 1}),
        ):
            with self.subTest(key=key):
                refused = self.web(self.hobb, key, **settings)
                self.assertFalse(refused.detail.success)
                self.assertIn("is in danger", refused.detail.message)
                self.assertIn("the scene's GM or staff", refused.detail.message)
        self.assertIn(
            "is in danger", self.telnet(self.hobb, f"scene round strict quorum={pace - 1}")
        )
        rnd.refresh_from_db()
        self.assertEqual(
            (rnd.status, rnd.round_number, rnd.advance_quorum_pct),
            (RoundStatus.DECLARING, number, pace),
        )

    def test_the_owner_opens_the_round_at_her_own_pace(self) -> None:
        self.telnet(self.ysmay, "scene start The Lantern Hour")
        self.bram.location = self.lantern
        result = self.web(self.bram, "start_round", mode="open")
        self.assertFalse(result.detail.success)
        self.assertIsNone(self.current_round())
        result = self.web(self.ysmay, "start_round", mode="strict", advance_quorum_pct=80)
        self.assertEqual(result.detail.message, "A round begins.")
        rnd = self.current_round()
        self.assertEqual((rnd.mode, rnd.advance_quorum_pct), (SceneRoundMode.STRICT, 80))
        self.assertEqual(rnd.scene_id, active_scene(self.lantern).pk)
        # A knob on its own, without a mode, is a settings update.
        result = self.web(self.ysmay, "set_round_mode", advance_quorum_pct=75)
        self.assertEqual(result.detail.message, "Round settings updated.")
        rnd.refresh_from_db()
        self.assertEqual(rnd.advance_quorum_pct, 75)
        # With nothing declared yet, forcing a resolve has nothing to gather.
        self.assertEqual(
            self.web(self.ysmay, "force_resolve_round").detail.message,
            "You force the round to resolve.",
        )
        self.assertIn("The scene comes to a close.", self.telnet(self.ysmay, "scene finish"))

    def test_the_owner_sets_the_pace_and_a_declaration_holds_it(self) -> None:
        self.telnet(self.ysmay, "scene start The Lantern Hour")
        self.assertIn(
            "There is no active round here.", self.telnet(self.ysmay, "scene round strict")
        )
        self.assertEqual(self.web(self.ysmay, "start_round").detail.message, "A round begins.")
        self.assertIn(
            "Scene: The Lantern Hour (public). Round 1 (pose_order).",
            self.telnet(self.hobb, "scene"),
        )
        self.assertEqual(self.web(self.hobb, "join_round").detail.message, "You join the round.")

        self.assertIn(
            "'quorum' must be a whole number of 1 or more.",
            self.telnet(self.ysmay, "scene round strict quorum=abc"),
        )
        self.assertIn(
            "'cap' must be a whole number of 1 or more.",
            self.telnet(self.ysmay, "scene round strict cap=xyz"),
        )
        self.assertIn(
            "Round mode set to strict.",
            self.telnet(self.ysmay, "scene round strict quorum=70 cap=2 lock=on"),
        )
        rnd = self.current_round()
        self.assertEqual(rnd.mode, SceneRoundMode.STRICT)
        self.assertEqual(rnd.advance_quorum_pct, 70)
        self.assertEqual(rnd.max_actions_per_round, 2)
        self.assertTrue(rnd.per_target_repeat_lock)
        self.telnet(self.ysmay, "scene round strict lock=off")
        rnd.refresh_from_db()
        self.assertFalse(rnd.per_target_repeat_lock)
        self.assertIn(
            "Scene: The Lantern Hour (public). Round 1 (strict).", self.telnet(self.hobb, "scene")
        )

        self.bram.location = self.lantern
        self.bram.save()
        self.assertIn(
            "Only the scene's GM or an owner can set the round mode.",
            self.telnet(self.bram, "scene round open"),
        )

        # Guarding and sheltering an ally are declarations into the strict round.
        self.assertIn("scene interpose <ally>", self.telnet(self.ysmay, "scene interpose"))
        self.assertIn("scene succor <ally>", self.telnet(self.ysmay, "scene succor"))
        self.assertIn(
            "They aren't an active participant here.",
            self.telnet(self.ysmay, "scene interpose Bram"),
        )
        self.assertIn(
            "You ready yourself to guard your ally.",
            self.telnet(self.ysmay, "scene interpose Hobb"),
        )
        self.assertIn(
            "You move to shelter your ally.", self.telnet(self.ysmay, "scene succor Hobb")
        )

        # A third participant keeps the round short of its quorum here, so a lone
        # declaration holds rather than resolving the round on its own.
        self.assertEqual(self.web(self.bram, "join_round").detail.message, "You join the round.")
        # A declaration on the table holds the mode until the round resolves.
        self.assertEqual(self.web(self.hobb, "pass_round").detail.message, "You pass.")
        self.assertIn(
            "Resolve the current declarations first (force-resolve), then change the mode.",
            self.telnet(self.ysmay, "scene round pose_order"),
        )
        self.assertEqual(rnd.mode, SceneRoundMode.STRICT)
        self.assertEqual(
            self.web(self.ysmay, "force_resolve_round").detail.message,
            "You force the round to resolve.",
        )
        self.assertIn(
            "Round mode set to pose_order.", self.telnet(self.ysmay, "scene round pose_order")
        )
        self.assertEqual(self.current_round().mode, SceneRoundMode.POSE_ORDER)
        self.assertIn("The scene comes to a close.", self.telnet(self.ysmay, "scene finish"))
