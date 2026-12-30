"""Tests for start_scenario_for_scene (#3565): the beat-run scenario starter
that starts (or rejoins) a beat's mission scenario for a whole scene's party.
"""

from __future__ import annotations

from django.test import TestCase, tag

from evennia_extensions.factories import (
    AccountFactory,
    CharacterFactory,
    ObjectDBFactory,
    RoomProfileFactory,
)
from world.character_sheets.factories import CharacterSheetFactory
from world.character_sheets.models import CharacterSheet
from world.missions.constants import OptionKind
from world.missions.factories import (
    MissionNodeFactory,
    MissionOptionFactory,
    MissionOptionRouteFactory,
    MissionParticipantFactory,
    MissionTemplateFactory,
)
from world.missions.models import MissionInstance, MissionNode
from world.missions.services.play import cast_group_vote, submit_group_pick
from world.missions.services.resolution import gm_sheets_of
from world.missions.services.run import gm_assign_mission, start_scenario_for_scene
from world.narrative.models import NarrativeMessageDelivery
from world.roster.factories import RosterTenureFactory
from world.scenes.factories import SceneFactory, SceneParticipationFactory
from world.stories.factories import BeatFactory, ChapterFactory, EpisodeFactory, StoryFactory
from world.stories.tests.played_by import play_as


def _make_room(label: str = "Room") -> tuple[object, object]:
    room = ObjectDBFactory(db_key=label, db_typeclass_path="typeclasses.rooms.Room")
    profile = RoomProfileFactory(objectdb=room)
    return room, profile


def _make_actor_with_account(db_key: str, room: object, account: object) -> tuple[object, object]:
    """Create a PC in *room* whose ``active_account`` is *account*.

    ``CharacterSheetFactory``'s post-generation hook wires a PRIMARY persona,
    and ``RosterTenureFactory`` wires the account -> player_data -> roster
    chain, so this character is a full member of ``active_participant_personas()``.
    """
    char = CharacterFactory(db_key=db_key, location=room)
    sheet = CharacterSheetFactory(character=char)
    entry = RosterTenureFactory(
        roster_entry__character_sheet=sheet,
        player_data__account=account,
        end_date=None,
    ).roster_entry
    return char, entry.character_sheet


def _make_template_with_entry():
    template = MissionTemplateFactory()
    MissionNodeFactory(template=template, key="entry", is_entry=True)
    return template


class StartScenarioForSceneTestBase(TestCase):
    """Shared fixture: a room+scene with two participant accounts, each puppeting
    a character with a wired PRIMARY persona, and a beat carrying a scenario.
    """

    def setUp(self) -> None:
        self.room, self.room_profile = _make_room("ScenarioRoom")

        self.account_a = AccountFactory(username="scenario_party_a")
        self.actor_a, self.sheet_a = _make_actor_with_account(
            "scenario_actor_a", self.room, self.account_a
        )

        self.account_b = AccountFactory(username="scenario_party_b")
        self.actor_b, self.sheet_b = _make_actor_with_account(
            "scenario_actor_b", self.room, self.account_b
        )

        self.scene = SceneFactory(room=self.room, is_active=True)
        SceneParticipationFactory(scene=self.scene, account=self.account_a, is_gm=False)
        SceneParticipationFactory(scene=self.scene, account=self.account_b, is_gm=False)

        self.story = StoryFactory()
        self.chapter = ChapterFactory(story=self.story)
        self.episode = EpisodeFactory(chapter=self.chapter)

        self.template = _make_template_with_entry()
        self.beat = BeatFactory(episode=self.episode, required_mission=self.template)


class StartScenarioForSceneTests(StartScenarioForSceneTestBase):
    @tag("regression")
    def test_an_accounts_character_elsewhere_is_not_in_the_party(self) -> None:
        """Regression for #5288. A scene's participation row is per account, so every
        character the account played joined the party, even one in another room."""
        elsewhere, _ = _make_room("Elsewhere")
        away_sheet = CharacterSheetFactory(
            character=CharacterFactory(db_key="scenario_actor_away", location=elsewhere)
        )
        play_as(self.account_a, away_sheet)

        instance = start_scenario_for_scene(self.beat, self.scene)

        participant_ids = set(instance.participants.values_list("character_id", flat=True))
        self.assertEqual(participant_ids, {self.sheet_a.pk, self.sheet_b.pk})
        self.assertNotIn(away_sheet.pk, participant_ids)

    def test_creates_instance_with_every_scene_participant(self) -> None:
        instance = start_scenario_for_scene(self.beat, self.scene)

        self.assertEqual(MissionInstance.objects.filter(source_beat=self.beat).count(), 1)
        self.assertEqual(instance.template_id, self.template.pk)

        participants = list(instance.participants.all())
        self.assertEqual(len(participants), 2)
        participant_ids = {p.character_id for p in participants}
        self.assertEqual(participant_ids, {self.sheet_a.pk, self.sheet_b.pk})
        holders = [p for p in participants if p.is_contract_holder]
        self.assertEqual(len(holders), 1)

        entry_node = MissionNode.objects.get(template=self.template, is_entry=True)
        self.assertEqual(instance.current_node_id, entry_node.pk)
        self.assertEqual(instance.anchor_room_id, self.room_profile.pk)

    def test_second_call_returns_same_instance_and_adds_newcomers(self) -> None:
        first = start_scenario_for_scene(self.beat, self.scene)

        account_c = AccountFactory(username="scenario_party_c")
        _actor_c, sheet_c = _make_actor_with_account("scenario_actor_c", self.room, account_c)
        SceneParticipationFactory(scene=self.scene, account=account_c, is_gm=False)

        second = start_scenario_for_scene(self.beat, self.scene)

        self.assertEqual(first.pk, second.pk)
        participant_ids = set(second.participants.values_list("character_id", flat=True))
        self.assertEqual(participant_ids, {self.sheet_a.pk, self.sheet_b.pk, sheet_c.pk})

    def test_reuses_instance_from_gm_assign_mission(self) -> None:
        assigned = gm_assign_mission(self.template, self.actor_a, beat=self.beat)

        instance = start_scenario_for_scene(self.beat, self.scene)

        self.assertEqual(assigned.pk, instance.pk)
        participant_ids = set(instance.participants.values_list("character_id", flat=True))
        self.assertEqual(participant_ids, {self.sheet_a.pk, self.sheet_b.pk})

    def test_beat_without_scenario_raises(self) -> None:
        beat = BeatFactory(episode=self.episode, required_mission=None)

        with self.assertRaises(ValueError):
            start_scenario_for_scene(beat, self.scene)

    def test_scene_with_no_participants_raises(self) -> None:
        empty_scene = SceneFactory(room=self.room, is_active=True)

        with self.assertRaises(ValueError):
            start_scenario_for_scene(self.beat, empty_scene)


class ScenarioIsToldTests(StartScenarioForSceneTestBase):
    """Who reads what a scenario run in a scene says."""

    def setUp(self) -> None:
        super().setUp()
        gm_account = AccountFactory(username="scenario_gm")
        _actor, self.gm_sheet = _make_actor_with_account("scenario_gm_actor", self.room, gm_account)
        SceneParticipationFactory(scene=self.scene, account=gm_account, is_gm=True)
        self.scene.running_beat = self.beat
        self.scene.save(update_fields=["running_beat"])

    def _read_by(self, sheet: CharacterSheet) -> list[str]:
        return list(
            NarrativeMessageDelivery.objects.filter(recipient_character_sheet=sheet).values_list(
                "message__body", flat=True
            )
        )

    @tag("regression")
    def test_each_player_is_told_once_that_it_started(self) -> None:
        """Regression for #6134. The GM pressed Run and the players were told nothing."""
        with self.captureOnCommitCallbacks(execute=True):
            start_scenario_for_scene(self.beat, self.scene)
            start_scenario_for_scene(self.beat, self.scene)

        for sheet in (self.sheet_a, self.sheet_b):
            told = [body for body in self._read_by(sheet) if self.template.name in body]
            self.assertEqual(len(told), 1)

    @tag("regression")
    def test_the_gm_reads_what_the_group_reads(self) -> None:
        """Regression for #6134. The GM of the scene never read how a step came out."""
        option = MissionOptionFactory(
            node=self.template.nodes.get(is_entry=True), option_kind=OptionKind.BRANCH
        )
        MissionOptionRouteFactory(
            option=option, outcome_tier=None, target_node=None, outcome_text="PLACEHOLDER it opens."
        )
        instance = start_scenario_for_scene(self.beat, self.scene)

        for actor in (self.actor_a, self.actor_b):
            submit_group_pick(instance, actor, option_id=option.pk)
        for actor in (self.actor_a, self.actor_b):
            cast_group_vote(instance, actor, option_id=option.pk)

        self.assertIn("PLACEHOLDER it opens.", self._read_by(self.sheet_a))
        self.assertIn("PLACEHOLDER it opens.", self._read_by(self.gm_sheet))

    def test_a_gm_whose_character_is_on_the_run_is_told_once(self) -> None:
        instance = start_scenario_for_scene(self.beat, self.scene)
        self.assertEqual(gm_sheets_of(instance), [self.gm_sheet])

        MissionParticipantFactory(instance=instance, character=self.gm_sheet)

        self.assertEqual(gm_sheets_of(instance), [])
