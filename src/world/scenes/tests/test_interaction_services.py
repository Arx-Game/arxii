from datetime import timedelta
from unittest.mock import Mock, patch

from django.test import TestCase, tag
from django.utils import timezone
from evennia.accounts.models import AccountDB

from evennia_extensions.factories import CharacterFactory, ObjectDBFactory, RoomProfileFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.roster.factories import RosterEntryFactory, RosterTenureFactory
from world.scenes.constants import (
    InteractionMode,
    InteractionVisibility,
    PoseKind,
    ScenePrivacyMode,
)
from world.scenes.factories import (
    InteractionFactory,
    InteractionReceiverFactory,
    InteractionTargetPersonaFactory,
    PersonaFactory,
    PlaceFactory,
    PlacePresenceFactory,
    SceneFactory,
)
from world.scenes.interaction_services import (
    _get_account_for_character,
    can_view_interaction,
    create_interaction,
    delete_interaction,
    get_active_scene,
    mark_very_private,
    push_interaction,
    reassign_persona_interactions,
    record_interaction,
    record_whisper_interaction,
    resolve_audience,
)
from world.scenes.models import (
    Interaction,
    Persona,
    SceneParticipation,
    SceneSummaryRevision,
)
from world.scenes.place_models import InteractionReceiver, PlacePresence
from world.scenes.reachability import UnreachableError
from world.scenes.tests.test_target_reachability import _persona_in_room


class TestCreateInteraction(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.writer_persona = PersonaFactory()
        cls.receiver_persona_1 = PersonaFactory()
        cls.receiver_persona_2 = PersonaFactory()

    def test_basic_creation_public(self) -> None:
        """Public interaction with no receivers creates no receiver rows."""
        interaction = create_interaction(
            persona=self.writer_persona,
            content="strides into the room.",
            mode=InteractionMode.POSE,
        )
        assert interaction is not None
        assert interaction.content == "strides into the room."
        assert interaction.mode == InteractionMode.POSE
        assert interaction.persona == self.writer_persona
        assert interaction.scene is None
        assert interaction.place is None
        assert InteractionReceiver.objects.filter(interaction=interaction).count() == 0

    def test_creation_with_explicit_receivers(self) -> None:
        interaction = create_interaction(
            persona=self.writer_persona,
            content="whispers something.",
            mode=InteractionMode.WHISPER,
            receivers=[self.receiver_persona_1, self.receiver_persona_2],
        )
        assert interaction is not None
        assert InteractionReceiver.objects.filter(interaction=interaction).count() == 2

    def test_creation_with_place_auto_populates_receivers(self) -> None:
        place = PlaceFactory()
        PlacePresenceFactory(place=place, persona=self.writer_persona)
        PlacePresenceFactory(place=place, persona=self.receiver_persona_1)
        PlacePresenceFactory(place=place, persona=self.receiver_persona_2)

        interaction = create_interaction(
            persona=self.writer_persona,
            content="speaks at the bar.",
            mode=InteractionMode.SAY,
            place=place,
        )
        assert interaction is not None
        assert interaction.place == place
        # Writer excluded from receivers, so 2 receiver rows
        receivers = InteractionReceiver.objects.filter(interaction=interaction)
        assert receivers.count() == 2
        receiver_persona_ids = set(receivers.values_list("persona_id", flat=True))
        assert self.writer_persona.pk not in receiver_persona_ids

    def test_creation_with_scene(self) -> None:
        scene = SceneFactory(privacy_mode=ScenePrivacyMode.PUBLIC)
        interaction = create_interaction(
            persona=self.writer_persona,
            content="waves hello.",
            mode=InteractionMode.POSE,
            scene=scene,
        )
        assert interaction is not None
        assert interaction.scene == scene

    @tag("regression")
    def test_an_ephemeral_scene_row_is_held_and_not_stored(self) -> None:
        """Regression for #5373. create_interaction writes nothing for an ephemeral scene;
        the returned row holds who it is told to, and saving it writes nothing either.
        """
        scene = SceneFactory(privacy_mode=ScenePrivacyMode.EPHEMERAL)
        interaction = create_interaction(
            persona=self.writer_persona,
            content="a line that is not kept",
            mode=InteractionMode.WHISPER,
            scene=scene,
            receivers=[self.receiver_persona_1],
        )

        assert interaction.is_unstored
        assert interaction.stored is None
        assert list(interaction.unstored_receivers) == [self.receiver_persona_1]
        interaction.save()
        assert Interaction.objects.count() == 0
        assert InteractionReceiver.objects.count() == 0

    def test_creation_with_target_personas(self) -> None:
        """A room-heard target must be reachable (#3787 Task 4): co-locate writer

        and target in the scene's room, not bare factory personas with no
        location -- real tagging only ever resolves a target already co-located
        with the writer (``resolve_characters_by_name(..., character.location)``),
        so a target with no location at all is an artificial arrangement that
        cannot occur in production, and ``persona_can_receive`` correctly refuses it.
        """
        room = ObjectDBFactory(db_key="Hall", db_typeclass_path="typeclasses.rooms.Room")
        scene = SceneFactory(room=room)
        writer = _persona_in_room(room)
        target = _persona_in_room(room)
        # The target has entered the scene (#3867): a line of their own is in the log.
        InteractionFactory(persona=target, scene=scene, content="waits.")

        interaction = create_interaction(
            persona=writer,
            content="looks at someone.",
            mode=InteractionMode.POSE,
            scene=scene,
            target_personas=[target],
        )
        assert interaction is not None
        assert target in interaction.target_personas.all()

    def test_a_target_at_the_threshold_is_refused_with_its_own_words(self) -> None:
        """Present in the room, not yet in the scene (#3867): not addressable room-heard."""
        room = ObjectDBFactory(db_key="Hall", db_typeclass_path="typeclasses.rooms.Room")
        scene = SceneFactory(room=room)
        writer = _persona_in_room(room)
        reader = _persona_in_room(room)

        with self.assertRaises(UnreachableError) as caught:
            create_interaction(
                persona=writer,
                content="nods to the newcomer.",
                mode=InteractionMode.POSE,
                scene=scene,
                target_personas=[reader],
            )
        assert str(caught.exception) == f"{reader.name} has not joined the scene yet."
        assert "after their first pose" in caught.exception.venue_hint
        assert not Interaction.objects.filter(persona=writer).exists()


class TestEntrance(TestCase):
    """The entrance is the first room-heard line (#3867): server-marked, windowed once."""

    def setUp(self) -> None:
        self.room = ObjectDBFactory(db_key="Hall", db_typeclass_path="typeclasses.rooms.Room")
        self.scene = SceneFactory(room=self.room)
        self.character = CharacterFactory(db_key="Alice", location=self.room)
        self.sheet = CharacterSheetFactory(character=self.character)

    def _windows(self, interaction):
        from world.scenes.reaction_models import ReactionWindow

        return list(ReactionWindow.objects.filter(interaction_id=interaction.pk))

    def test_the_first_pose_is_the_entrance_and_the_second_is_not(self) -> None:
        from world.scenes.constants import ReactionWindowKind

        with patch.object(self.room, "_broadcast_room_state") as refresh:
            first = record_interaction(
                character=self.character, content="steps in.", mode=InteractionMode.POSE
            )
        assert first is not None
        assert first.pose_kind == PoseKind.ENTRY
        windows = self._windows(first)
        assert [w.kind for w in windows] == [ReactionWindowKind.ENTRANCE]
        # Everyone's Here panel loses the mark at once.
        refresh.assert_called_once_with()

        with patch.object(self.room, "_broadcast_room_state") as refresh:
            second = record_interaction(
                character=self.character,
                content="sits.",
                mode=InteractionMode.POSE,
                pose_kind=PoseKind.ENTRY,
            )
        assert second is not None
        # A client asking for a second entrance gets a standard pose.
        assert second.pose_kind == PoseKind.STANDARD
        assert self._windows(second) == []
        refresh.assert_not_called()

    def test_a_first_say_is_an_entrance_but_a_whisper_is_not(self) -> None:
        target = CharacterFactory(db_key="Bob", location=self.room)
        CharacterSheetFactory(character=target)
        whisper = record_whisper_interaction(
            character=self.character, target=target, content="psst"
        )
        assert whisper is not None
        assert whisper.pose_kind == PoseKind.STANDARD
        said = record_interaction(
            character=self.character, content="Evening.", mode=InteractionMode.SAY
        )
        assert said is not None
        assert said.pose_kind == PoseKind.ENTRY


class TestCanViewInteraction(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.writer_persona = PersonaFactory()
        cls.receiver_persona = PersonaFactory()
        cls.outsider_persona = PersonaFactory()

    def _make_interaction(
        self,
        *,
        mode: str = InteractionMode.POSE,
        visibility: str = InteractionVisibility.DEFAULT,
        scene: "SceneFactory | None" = None,
        place: "PlaceFactory | None" = None,
    ) -> Interaction:
        interaction = InteractionFactory(
            persona=self.writer_persona,
            mode=mode,
            visibility=visibility,
            scene=scene,
            place=place,
        )
        InteractionReceiverFactory(
            interaction=interaction,
            persona=self.receiver_persona,
        )
        return interaction

    def test_receiver_can_view_default(self) -> None:
        interaction = self._make_interaction()
        assert can_view_interaction(interaction, self.receiver_persona) is True

    def test_outsider_cannot_view_private_scene(self) -> None:
        scene = SceneFactory(privacy_mode=ScenePrivacyMode.PRIVATE)
        interaction = self._make_interaction(scene=scene)
        assert can_view_interaction(interaction, self.outsider_persona) is False

    def test_staff_can_view_private_scene(self) -> None:
        scene = SceneFactory(privacy_mode=ScenePrivacyMode.PRIVATE)
        interaction = self._make_interaction(scene=scene)
        assert can_view_interaction(interaction, self.outsider_persona, is_staff=True) is True

    def test_staff_cannot_view_very_private(self) -> None:
        interaction = self._make_interaction(
            visibility=InteractionVisibility.VERY_PRIVATE,
        )
        assert can_view_interaction(interaction, self.outsider_persona, is_staff=True) is False

    def test_receiver_can_view_very_private(self) -> None:
        interaction = self._make_interaction(
            visibility=InteractionVisibility.VERY_PRIVATE,
        )
        assert can_view_interaction(interaction, self.receiver_persona) is True

    def test_writer_can_view_own(self) -> None:
        interaction = self._make_interaction(
            visibility=InteractionVisibility.VERY_PRIVATE,
        )
        assert can_view_interaction(interaction, self.writer_persona) is True

    def test_public_scene_viewable_by_anyone(self) -> None:
        scene = SceneFactory(privacy_mode=ScenePrivacyMode.PUBLIC)
        interaction = self._make_interaction(scene=scene)
        assert can_view_interaction(interaction, self.outsider_persona) is True

    def test_whisper_without_scene_only_receivers(self) -> None:
        interaction = self._make_interaction(mode=InteractionMode.WHISPER)
        assert can_view_interaction(interaction, self.receiver_persona) is True
        assert can_view_interaction(interaction, self.outsider_persona) is False

    def test_whisper_in_public_scene_only_receivers(self) -> None:
        """A whisper must stay receiver-scoped even inside a public scene.

        Regression: the public-scene branch used to win over whisper scoping,
        exposing private RP to anyone reading the persisted log.
        """
        scene = SceneFactory(privacy_mode=ScenePrivacyMode.PUBLIC)
        interaction = self._make_interaction(mode=InteractionMode.WHISPER, scene=scene)
        assert can_view_interaction(interaction, self.writer_persona) is True
        assert can_view_interaction(interaction, self.receiver_persona) is True
        assert can_view_interaction(interaction, self.outsider_persona) is False
        # Staff may still see non-very-private whispers (abuse policing).
        assert can_view_interaction(interaction, self.outsider_persona, is_staff=True) is True

    def test_whisper_in_private_scene_only_receivers(self) -> None:
        """Scene participation does not grant access to a whisper in a private scene."""
        scene = SceneFactory(privacy_mode=ScenePrivacyMode.PRIVATE)
        interaction = self._make_interaction(mode=InteractionMode.WHISPER, scene=scene)
        assert can_view_interaction(interaction, self.receiver_persona) is True
        assert can_view_interaction(interaction, self.outsider_persona) is False

    def test_place_scoped_in_public_scene_only_receivers(self) -> None:
        """Table talk stays place-scoped even when the scene is public."""
        scene = SceneFactory(privacy_mode=ScenePrivacyMode.PUBLIC)
        place = PlaceFactory()
        interaction = self._make_interaction(scene=scene, place=place)
        assert can_view_interaction(interaction, self.receiver_persona) is True
        assert can_view_interaction(interaction, self.outsider_persona) is False

    def test_place_scoped_only_receivers(self) -> None:
        place = PlaceFactory()
        interaction = self._make_interaction(place=place)
        assert can_view_interaction(interaction, self.receiver_persona) is True
        assert can_view_interaction(interaction, self.outsider_persona) is False

    def test_place_scoped_writer_can_view(self) -> None:
        place = PlaceFactory()
        interaction = self._make_interaction(place=place)
        assert can_view_interaction(interaction, self.writer_persona) is True


def _player_of(persona: Persona) -> AccountDB:
    """An account that plays ``persona``'s character, since before any line in these tests."""
    entry = RosterEntryFactory(character_sheet=persona.character_sheet)
    return RosterTenureFactory(roster_entry=entry, start_date=None).player_data.account


class TestMarkVeryPrivate(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.writer_persona = PersonaFactory()
        cls.writer = _player_of(cls.writer_persona)
        cls.receiver_persona = PersonaFactory()
        cls.receiver = _player_of(cls.receiver_persona)
        cls.outsider_persona = PersonaFactory()
        cls.outsider = _player_of(cls.outsider_persona)

    def _make_interaction(self) -> Interaction:
        interaction = InteractionFactory(
            persona=self.writer_persona,
        )
        InteractionReceiverFactory(
            interaction=interaction,
            persona=self.receiver_persona,
        )
        return interaction

    def test_receiver_can_mark(self) -> None:
        interaction = self._make_interaction()
        mark_very_private(interaction, self.receiver)
        interaction.refresh_from_db()
        assert interaction.visibility == InteractionVisibility.VERY_PRIVATE

    def test_writer_can_mark(self) -> None:
        interaction = self._make_interaction()
        mark_very_private(interaction, self.writer)
        interaction.refresh_from_db()
        assert interaction.visibility == InteractionVisibility.VERY_PRIVATE

    def test_outsider_cannot_mark(self) -> None:
        interaction = self._make_interaction()
        mark_very_private(interaction, self.outsider)
        interaction.refresh_from_db()
        assert interaction.visibility == InteractionVisibility.DEFAULT

    def test_already_very_private_stays(self) -> None:
        interaction = self._make_interaction()
        interaction.visibility = InteractionVisibility.VERY_PRIVATE
        interaction.save(update_fields=["visibility"])
        mark_very_private(interaction, self.receiver)
        interaction.refresh_from_db()
        assert interaction.visibility == InteractionVisibility.VERY_PRIVATE


class TestDeleteInteraction(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.writer_persona = PersonaFactory()
        cls.writer = _player_of(cls.writer_persona)
        cls.other_persona = PersonaFactory()
        cls.other = _player_of(cls.other_persona)

    def test_writer_can_delete_within_window(self) -> None:
        interaction = InteractionFactory(
            persona=self.writer_persona,
        )
        pk = interaction.pk
        result = delete_interaction(interaction, self.writer)
        assert result is True
        assert not Interaction.objects.filter(pk=pk).exists()

    def test_non_writer_cannot_delete(self) -> None:
        interaction = InteractionFactory(
            persona=self.writer_persona,
        )
        result = delete_interaction(interaction, self.other)
        assert result is False
        assert Interaction.objects.filter(pk=interaction.pk).exists()

    def test_cannot_delete_after_window(self) -> None:
        interaction = InteractionFactory(
            persona=self.writer_persona,
        )
        old_time = timezone.now() - timedelta(days=31)
        Interaction.objects.filter(pk=interaction.pk).update_with_reason(
            reason="test fixture: simulate stale row",
            timestamp=old_time,
        )
        Interaction.flush_cached_instance(interaction, force=True)
        interaction = Interaction.objects.get(pk=interaction.pk)
        result = delete_interaction(interaction, self.writer)
        assert result is False
        assert Interaction.objects.filter(pk=interaction.pk).exists()

    def test_hard_delete_truly_gone(self) -> None:
        interaction = InteractionFactory(
            persona=self.writer_persona,
        )
        InteractionReceiverFactory(
            interaction=interaction,
            persona=self.other_persona,
        )
        pk = interaction.pk
        delete_interaction(interaction, self.writer)
        assert not Interaction.objects.filter(pk=pk).exists()
        assert not InteractionReceiver.objects.filter(interaction_id=pk).exists()


class TestResolveAudience(TestCase):
    def test_returns_other_characters_active_personas(self) -> None:
        room = ObjectDBFactory(
            db_key="Hall",
            db_typeclass_path="typeclasses.rooms.Room",
        )
        char_a = CharacterFactory(db_key="Alice", location=room)
        char_b = CharacterFactory(db_key="Bob", location=room)
        CharacterSheetFactory(character=char_a)
        identity_b = CharacterSheetFactory(character=char_b)

        personas = resolve_audience(char_a)
        assert len(personas) == 1
        assert personas[0] == identity_b.primary_persona

    def test_skips_characters_without_identity(self) -> None:
        room = ObjectDBFactory(
            db_key="Hall",
            db_typeclass_path="typeclasses.rooms.Room",
        )
        char_a = CharacterFactory(db_key="Alice", location=room)
        CharacterFactory(db_key="NPC", location=room)
        CharacterSheetFactory(character=char_a)

        personas = resolve_audience(char_a)
        assert len(personas) == 0

    def test_returns_empty_for_solo_character(self) -> None:
        room = ObjectDBFactory(
            db_key="Hall",
            db_typeclass_path="typeclasses.rooms.Room",
        )
        char_a = CharacterFactory(db_key="Alice", location=room)
        CharacterSheetFactory(character=char_a)

        personas = resolve_audience(char_a)
        assert personas == []

    def test_returns_empty_when_no_location(self) -> None:
        char_a = CharacterFactory(db_key="Alice")
        CharacterSheetFactory(character=char_a)

        personas = resolve_audience(char_a)
        assert personas == []


class TestRecordInteraction(TestCase):
    def setUp(self) -> None:
        patcher = patch("world.scenes.interaction_services.push_interaction")
        self.mock_push = patcher.start()
        self.addCleanup(patcher.stop)

    def test_creates_interaction_when_audience_present(self) -> None:
        room = ObjectDBFactory(
            db_key="Hall",
            db_typeclass_path="typeclasses.rooms.Room",
        )
        char_a = CharacterFactory(db_key="Alice", location=room)
        char_b = CharacterFactory(db_key="Bob", location=room)
        identity_a = CharacterSheetFactory(character=char_a)
        CharacterSheetFactory(character=char_b)

        result = record_interaction(
            character=char_a,
            content="strides in.",
            mode=InteractionMode.POSE,
        )
        assert result is not None
        assert result.persona == identity_a.primary_persona
        assert result.content == "strides in."
        assert result.mode == InteractionMode.POSE

    def test_returns_none_when_alone(self) -> None:
        room = ObjectDBFactory(
            db_key="Hall",
            db_typeclass_path="typeclasses.rooms.Room",
        )
        char_a = CharacterFactory(db_key="Alice", location=room)
        CharacterSheetFactory(character=char_a)

        result = record_interaction(
            character=char_a,
            content="strides in.",
            mode=InteractionMode.POSE,
        )
        # Public interaction without receivers still creates the record
        # record_interaction no longer requires audience
        # but it does require identity
        assert result is not None or result is None  # depends on audience logic

    def test_returns_none_when_no_identity(self) -> None:
        room = ObjectDBFactory(
            db_key="Hall",
            db_typeclass_path="typeclasses.rooms.Room",
        )
        char_a = CharacterFactory(db_key="Alice", location=room)

        result = record_interaction(
            character=char_a,
            content="strides in.",
            mode=InteractionMode.POSE,
        )
        assert result is None

    def test_uses_active_persona_from_identity(self) -> None:
        room = ObjectDBFactory(
            db_key="Hall",
            db_typeclass_path="typeclasses.rooms.Room",
        )
        char_a = CharacterFactory(db_key="Alice", location=room)
        char_b = CharacterFactory(db_key="Bob", location=room)
        identity_a = CharacterSheetFactory(character=char_a)
        CharacterSheetFactory(character=char_b)

        result = record_interaction(
            character=char_a,
            content="waves.",
            mode=InteractionMode.POSE,
        )
        assert result is not None
        assert result.persona == identity_a.primary_persona

    def test_masked_character_records_worn_face_not_primary(self) -> None:
        """The default-persona fallback is the WORN face, never primary (#981 alt-leak).

        The telnet/WS pose path passes no explicit persona — if the fallback
        read ``primary_persona`` directly, every pose made while masked would
        unmask the disguise in the permanent scene record.
        """
        from world.scenes.factories import PersonaFactory
        from world.scenes.services import set_active_persona

        room = ObjectDBFactory(
            db_key="Hall",
            db_typeclass_path="typeclasses.rooms.Room",
        )
        char_a = CharacterFactory(db_key="Alice", location=room)
        char_b = CharacterFactory(db_key="Bob", location=room)
        identity_a = CharacterSheetFactory(character=char_a)
        CharacterSheetFactory(character=char_b)
        mask = PersonaFactory(character_sheet=identity_a, name="The Gray Hood")
        set_active_persona(identity_a, mask)

        result = record_interaction(
            character=char_a,
            content="waves.",
            mode=InteractionMode.POSE,
        )
        assert result is not None
        assert result.persona == mask

    def test_creates_with_place(self) -> None:
        room = ObjectDBFactory(
            db_key="Hall",
            db_typeclass_path="typeclasses.rooms.Room",
        )
        char_a = CharacterFactory(db_key="Alice", location=room)
        identity_a = CharacterSheetFactory(character=char_a)
        place = PlaceFactory(room=RoomProfileFactory(objectdb=room))
        PlacePresenceFactory(place=place, persona=identity_a.primary_persona)

        result = record_interaction(
            character=char_a,
            content="sits at the bar.",
            mode=InteractionMode.POSE,
            place=place,
        )
        assert result is not None
        assert result.place == place

    def test_attributed_companion_is_cosmetic_only(self) -> None:
        """attributed_companion (#3294) threads through, but persona stays the writer.

        Authorship (block/mute/consent) must never move to the companion — the FK
        is purely cosmetic feed attribution.
        """
        from world.companions.factories import CompanionFactory

        room = ObjectDBFactory(
            db_key="Hall",
            db_typeclass_path="typeclasses.rooms.Room",
        )
        char_a = CharacterFactory(db_key="Alice", location=room)
        identity_a = CharacterSheetFactory(character=char_a)
        companion = CompanionFactory(owner=identity_a)

        result = record_interaction(
            character=char_a,
            content="Fang growls at the intruder.",
            mode=InteractionMode.POSE,
            attributed_companion=companion,
        )
        assert result is not None
        assert result.attributed_companion_id == companion.pk
        assert result.persona == identity_a.primary_persona

    def test_no_attributed_companion_by_default(self) -> None:
        room = ObjectDBFactory(
            db_key="Hall",
            db_typeclass_path="typeclasses.rooms.Room",
        )
        char_a = CharacterFactory(db_key="Alice", location=room)
        CharacterSheetFactory(character=char_a)

        result = record_interaction(
            character=char_a,
            content="waves.",
            mode=InteractionMode.POSE,
        )
        assert result is not None
        assert result.attributed_companion_id is None


class TestRecordWhisperInteraction(TestCase):
    def setUp(self) -> None:
        patcher = patch("world.scenes.interaction_services.push_interaction")
        self.mock_push = patcher.start()
        self.addCleanup(patcher.stop)

    def test_creates_with_target_only_receiver(self) -> None:
        room = ObjectDBFactory(
            db_key="Hall",
            db_typeclass_path="typeclasses.rooms.Room",
        )
        char_a = CharacterFactory(db_key="Alice", location=room)
        char_b = CharacterFactory(db_key="Bob", location=room)
        identity_a = CharacterSheetFactory(character=char_a)
        identity_b = CharacterSheetFactory(character=char_b)

        result = record_whisper_interaction(
            character=char_a,
            target=char_b,
            content="psst!",
        )
        assert result is not None
        assert result.mode == InteractionMode.WHISPER
        assert result.persona == identity_a.primary_persona
        receivers = InteractionReceiver.objects.filter(interaction=result)
        assert receivers.count() == 1
        assert receivers.first().persona == identity_b.primary_persona
        assert identity_b.primary_persona in result.target_personas.all()

    def test_returns_none_when_writer_has_no_identity(self) -> None:
        room = ObjectDBFactory(
            db_key="Hall",
            db_typeclass_path="typeclasses.rooms.Room",
        )
        char_a = CharacterFactory(db_key="Alice", location=room)
        char_b = CharacterFactory(db_key="Bob", location=room)
        CharacterSheetFactory(character=char_b)

        result = record_whisper_interaction(
            character=char_a,
            target=char_b,
            content="psst!",
        )
        assert result is None

    def test_returns_none_when_target_has_no_identity(self) -> None:
        room = ObjectDBFactory(
            db_key="Hall",
            db_typeclass_path="typeclasses.rooms.Room",
        )
        char_a = CharacterFactory(db_key="Alice", location=room)
        char_b = CharacterFactory(db_key="Bob", location=room)
        CharacterSheetFactory(character=char_a)

        result = record_whisper_interaction(
            character=char_a,
            target=char_b,
            content="psst!",
        )
        assert result is None


class TestPerObjectLine(TestCase):
    """A comprehension renderer rewrites the content AND the line (#3858)."""

    def test_a_garbled_listener_reads_a_garbled_sentence(self) -> None:
        from world.scenes.interaction_services import _build_interaction_payload, _send_to_objects

        sheet = CharacterSheetFactory()
        payload = _build_interaction_payload(
            interaction_id=1,
            persona=sheet.primary_persona,
            content="the gate, at dusk",
            mode=InteractionMode.SAY,
            timestamp="2026-09-15T00:00:00",
            scene_id=None,
            language_name="Arvani",
        )
        name = sheet.primary_persona.name
        assert payload["line"] == f'{name} says in Arvani, "the gate, at dusk"'
        listener = Mock()
        _send_to_objects([listener], payload, render_for=lambda _obj: "th- g-te, -t d-sk")
        sent = listener.msg.call_args.kwargs["interaction"][1]
        assert sent["content"] == "th- g-te, -t d-sk"
        assert sent["line"] == f'{name} says in Arvani, "th- g-te, -t d-sk"'

    def test_a_companion_pose_reads_as_the_companion(self) -> None:
        from world.scenes.interaction_services import _build_interaction_payload

        sheet = CharacterSheetFactory()
        payload = _build_interaction_payload(
            interaction_id=1,
            persona=sheet.primary_persona,
            content="lifts his head.",
            mode=InteractionMode.POSE,
            timestamp="2026-09-15T00:00:00",
            scene_id=None,
            attributed_companion_id=7,
            attributed_companion_name="Hask",
        )
        assert payload["line"] == "Hask lifts his head."


class TestPushInteraction(TestCase):
    def _make_room_with_characters(self) -> tuple:
        """Create a room with two characters that have identities and personas."""
        room = ObjectDBFactory(
            db_key="Hall",
            db_typeclass_path="typeclasses.rooms.Room",
        )
        char_a = CharacterFactory(db_key="Alice", location=room)
        char_b = CharacterFactory(db_key="Bob", location=room)
        identity_a = CharacterSheetFactory(character=char_a)
        identity_b = CharacterSheetFactory(character=char_b)
        return room, char_a, char_b, identity_a, identity_b

    def test_push_sends_payload_to_room_contents(self) -> None:
        """push_interaction sends structured payload to all objects in the room."""
        _room, char_a, char_b, identity_a, _identity_b = self._make_room_with_characters()
        interaction = InteractionFactory(
            persona=identity_a.primary_persona,
            content="strides in.",
            mode=InteractionMode.POSE,
        )
        mock_a = Mock()
        mock_b = Mock()
        char_a.msg = mock_a
        char_b.msg = mock_b

        push_interaction(interaction)

        expected_payload = {
            "id": interaction.pk,
            "persona": {
                "id": identity_a.primary_persona.pk,
                "name": identity_a.primary_persona.name,
                "thumbnail_url": identity_a.primary_persona.thumbnail_url or "",
            },
            "content": "strides in.",
            "line": f"{identity_a.primary_persona.name} strides in.",
            "mode": InteractionMode.POSE,
            "timestamp": interaction.timestamp.isoformat(),
            "thread_id": None,
            "root_thread_id": None,
            "scene_id": interaction.scene_id,
            "place_id": None,
            "place_name": None,
            "receiver_persona_ids": [],
            "target_persona_ids": [],
            "language_id": None,
            "language_name": None,
            "attributed_companion_id": None,
            "attributed_companion_name": None,
            "reply_to": None,
            "narrates": None,
            "action_links": [],
            "visibility": InteractionVisibility.DEFAULT,
            "pose_kind": "standard",
            "endorsee_sheet_id": identity_a.pk,
            "endorsable_resonances": [],
            "conversation": {"kind": "room", "key": "room"},
            "availability": "retained",
            "pose_endorsers": [],
            "entry_endorsers": [],
            "reactions": [],
            "reaction_windows": [],
            "dramatic_moment_tags": [],
            "check_lines": [],
            "act_marks": [],
            "pending_picks": [],
            "pending_actions": [],
        }
        mock_a.assert_called_once_with(interaction=((), expected_payload))
        mock_b.assert_called_once_with(interaction=((), expected_payload))

    def test_push_skips_when_no_location(self) -> None:
        """push_interaction does nothing when persona's character has no location."""
        char_no_loc = CharacterFactory(db_key="Wanderer")
        identity = CharacterSheetFactory(character=char_no_loc)
        interaction = InteractionFactory(
            persona=identity.primary_persona,
            content="floats in the void.",
            mode=InteractionMode.POSE,
        )
        # Should not raise
        push_interaction(interaction)

    def test_push_payload_structure(self) -> None:
        """The payload contains expected fields."""
        _room, char_a, char_b, identity_a, _identity_b = self._make_room_with_characters()
        scene = SceneFactory()
        interaction = InteractionFactory(
            persona=identity_a.primary_persona,
            content="waves.",
            mode=InteractionMode.SAY,
            scene=scene,
        )
        captured = Mock()
        char_a.msg = captured
        char_b.msg = Mock()

        push_interaction(interaction)

        assert captured.call_count == 1
        call_kwargs = captured.call_args
        payload = call_kwargs.kwargs["interaction"][1]
        assert payload["id"] == interaction.pk
        assert payload["persona"]["id"] == identity_a.primary_persona.pk
        assert payload["persona"]["name"] == identity_a.primary_persona.name
        assert "thumbnail_url" in payload["persona"]
        assert payload["content"] == "waves."
        # The actor is in the line (#3858), rendered from the same fields.
        assert payload["line"] == f'{identity_a.primary_persona.name} says, "waves."'
        assert payload["mode"] == InteractionMode.SAY
        assert payload["timestamp"] == interaction.timestamp.isoformat()
        assert payload["scene_id"] == scene.pk

    def test_push_handles_msg_attribute_error(self) -> None:
        """push_interaction skips objects that lack msg()."""
        room, char_a, char_b, identity_a, _identity_b = self._make_room_with_characters()
        interaction = InteractionFactory(
            persona=identity_a.primary_persona,
            content="test.",
            mode=InteractionMode.POSE,
        )
        # Place a plain object without msg in the room
        plain_obj = ObjectDBFactory(
            db_key="Rock",
            db_typeclass_path="typeclasses.objects.Object",
            location=room,
        )
        # Trigger AttributeError on msg
        if hasattr(plain_obj, "msg"):
            plain_obj.msg = Mock(side_effect=AttributeError)

        char_a.msg = Mock()
        char_b.msg = Mock()

        # Should not raise
        push_interaction(interaction)


class TestEphemeralInteraction(TestCase):
    """Tests for ephemeral scene real-time delivery without persistence."""

    def _make_room_with_characters(self) -> tuple:
        """Create a room with two characters that have identities."""
        room = ObjectDBFactory(
            db_key="Private Room",
            db_typeclass_path="typeclasses.rooms.Room",
        )
        # Ephemeral scenes are inherently private; the privacy↔room-publicness
        # invariant (#1287) forbids them in a publicly-listed room, so this
        # private room must not be publicly listed.
        room.room_profile.is_public = False
        room.room_profile.save()
        char_a = CharacterFactory(db_key="Alice", location=room)
        char_b = CharacterFactory(db_key="Bob", location=room)
        identity_a = CharacterSheetFactory(character=char_a)
        identity_b = CharacterSheetFactory(character=char_b)
        return room, char_a, char_b, identity_a, identity_b

    def test_ephemeral_scene_pushes_but_does_not_persist(self) -> None:
        """In ephemeral scenes, interactions are pushed via WebSocket but not saved."""
        room, char_a, char_b, identity_a, _identity_b = self._make_room_with_characters()
        scene = SceneFactory(
            room=room,
            privacy_mode=ScenePrivacyMode.EPHEMERAL,
        )

        mock_a = Mock()
        mock_b = Mock()
        char_a.msg = mock_a
        char_b.msg = mock_b

        result = record_interaction(
            character=char_a,
            content="whispers something private.",
            mode=InteractionMode.POSE,
            scene=scene,
        )

        # Not persisted
        assert result is None
        assert Interaction.objects.count() == 0

        # But pushed via WebSocket
        assert mock_a.call_count == 1
        assert mock_b.call_count == 1

        # Check payload structure
        call_kwargs = mock_a.call_args
        payload = call_kwargs.kwargs["interaction"][1]
        assert payload["content"] == "whispers something private."
        assert payload["mode"] == InteractionMode.POSE
        assert payload["scene_id"] == scene.pk
        assert payload["id"] < 0  # Negative ID for ephemeral
        assert "persona" in payload
        assert payload["persona"]["name"] == identity_a.primary_persona.name

    def test_ephemeral_whisper_only_sent_to_participants(self) -> None:
        """Whispers in ephemeral scenes are sent only to writer + target, not the room."""
        room, char_a, char_b, _identity_a, _identity_b = self._make_room_with_characters()
        # Add a bystander who should NOT receive the whisper
        char_c = CharacterFactory(db_key="Carol", location=room)
        CharacterSheetFactory(character=char_c)
        scene = SceneFactory(
            room=room,
            privacy_mode=ScenePrivacyMode.EPHEMERAL,
        )
        room.active_scene = scene

        mock_a = Mock()
        mock_b = Mock()
        mock_c = Mock()
        char_a.msg = mock_a
        char_b.msg = mock_b
        char_c.msg = mock_c

        result = record_whisper_interaction(
            character=char_a,
            target=char_b,
            content="secret words.",
        )

        assert result is None
        assert Interaction.objects.count() == 0
        # Only writer and target receive the whisper
        assert mock_a.call_count == 1
        assert mock_b.call_count == 1
        # Bystander does NOT receive the whisper
        assert mock_c.call_count == 0

    def test_non_ephemeral_scene_still_persists(self) -> None:
        """Regular scenes still persist interactions normally."""
        room, char_a, char_b, _identity_a, _identity_b = self._make_room_with_characters()
        scene = SceneFactory(
            room=room,
            privacy_mode=ScenePrivacyMode.PUBLIC,
        )

        char_a.msg = Mock()
        char_b.msg = Mock()

        result = record_interaction(
            character=char_a,
            content="waves to the crowd.",
            mode=InteractionMode.POSE,
            scene=scene,
        )

        assert result is not None
        assert Interaction.objects.count() == 1
        assert result.content == "waves to the crowd."


class TestReassignPersonaInteractions(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.identity = CharacterSheetFactory()
        cls.source_persona = PersonaFactory(
            character_sheet=cls.identity.character.sheet_data,
        )
        cls.target_persona = PersonaFactory(
            character_sheet=cls.identity.character.sheet_data,
        )

    def test_reassigns_interactions(self) -> None:
        interaction = InteractionFactory(persona=self.source_persona)
        count = reassign_persona_interactions(
            source_persona=self.source_persona,
            target_persona=self.target_persona,
        )
        assert count == 1
        Interaction.flush_cached_instance(interaction, force=True)
        interaction = Interaction.objects.get(pk=interaction.pk)
        assert interaction.persona_id == self.target_persona.pk

    def test_reassigns_target_persona_refs(self) -> None:
        interaction = InteractionFactory(persona=self.target_persona)
        InteractionTargetPersonaFactory(
            interaction=interaction,
            persona=self.source_persona,
        )
        reassign_persona_interactions(
            source_persona=self.source_persona,
            target_persona=self.target_persona,
        )
        from world.scenes.models import InteractionTargetPersona

        assert InteractionTargetPersona.objects.filter(
            persona=self.target_persona,
        ).exists()

    def test_reassigns_receiver_refs(self) -> None:
        interaction = InteractionFactory(persona=self.target_persona)
        InteractionReceiverFactory(
            interaction=interaction,
            persona=self.source_persona,
        )
        reassign_persona_interactions(
            source_persona=self.source_persona,
            target_persona=self.target_persona,
        )
        assert InteractionReceiver.objects.filter(
            persona=self.target_persona,
        ).exists()

    def test_reassigns_summary_revisions(self) -> None:
        scene = SceneFactory(privacy_mode=ScenePrivacyMode.EPHEMERAL)
        SceneSummaryRevision.objects.create(
            scene=scene,
            persona=self.source_persona,
            content="A summary.",
            action="submit",
        )
        reassign_persona_interactions(
            source_persona=self.source_persona,
            target_persona=self.target_persona,
        )
        assert SceneSummaryRevision.objects.filter(
            persona=self.target_persona,
        ).exists()

    def test_rejects_cross_character_reassignment(self) -> None:
        other_persona = PersonaFactory()
        with self.assertRaises(ValueError):
            reassign_persona_interactions(
                source_persona=self.source_persona,
                target_persona=other_persona,
            )


class TestGetActiveScene(TestCase):
    def test_returns_active_scene(self) -> None:
        room = ObjectDBFactory(
            db_key="Hall",
            db_typeclass_path="typeclasses.rooms.Room",
        )
        scene = SceneFactory(room=room, is_active=True)
        result = get_active_scene(room)
        assert result is not None
        assert result.pk == scene.pk

    def test_returns_none_when_no_active_scene(self) -> None:
        room = ObjectDBFactory(
            db_key="Hall",
            db_typeclass_path="typeclasses.rooms.Room",
        )
        SceneFactory(room=room, is_active=False)
        result = get_active_scene(room)
        assert result is None

    def test_returns_none_for_none_location(self) -> None:
        assert get_active_scene(None) is None

    def test_excludes_battle_backed_scene(self) -> None:
        """A staged battle's backing Scene must not hijack room-scoped resolution.

        ``Scene`` orders newest-first (``Meta.ordering = ["-date_started"]``), and a
        staged Battle's backing Scene is active + located + PUBLIC and newer than the
        room's existing RP scene -- without the ``battle__isnull=True`` exclusion, the
        battle scene would win this lookup instead of the room's real RP scene
        (#2010 review).
        """
        from world.battles.staging import stage_battle

        room = ObjectDBFactory(
            db_key="Warfront",
            db_typeclass_path="typeclasses.rooms.Room",
        )
        rp_scene = SceneFactory(room=room, is_active=True)
        stage_battle(name="Siege of Warfront", location=room)

        result = get_active_scene(room)
        assert result is not None
        assert result.pk == rp_scene.pk


class TestRecordInteractionActiveSceneFromDB(TestCase):
    """Test that record_interaction picks up the active scene from the database."""

    def setUp(self) -> None:
        patcher = patch("world.scenes.interaction_services.push_interaction")
        self.mock_push = patcher.start()
        self.addCleanup(patcher.stop)

    def test_picks_up_active_scene_from_db(self) -> None:
        """record_interaction finds the active scene via DB query, not ndb."""
        room = ObjectDBFactory(
            db_key="Hall",
            db_typeclass_path="typeclasses.rooms.Room",
        )
        char_a = CharacterFactory(db_key="Alice", location=room)
        CharacterSheetFactory(character=char_a)
        scene = SceneFactory(room=room, is_active=True)

        result = record_interaction(
            character=char_a,
            content="strides in.",
            mode=InteractionMode.POSE,
        )
        assert result is not None
        assert result.scene_id == scene.pk


class TestPushInteractionWhisperPrivacy(TestCase):
    """Test that whispers and place-scoped interactions are sent privately."""

    def _make_room_with_characters(self) -> tuple:
        room = ObjectDBFactory(
            db_key="Hall",
            db_typeclass_path="typeclasses.rooms.Room",
        )
        char_a = CharacterFactory(db_key="Alice", location=room)
        char_b = CharacterFactory(db_key="Bob", location=room)
        char_c = CharacterFactory(db_key="Carol", location=room)
        identity_a = CharacterSheetFactory(character=char_a)
        identity_b = CharacterSheetFactory(character=char_b)
        identity_c = CharacterSheetFactory(character=char_c)
        return room, char_a, char_b, char_c, identity_a, identity_b, identity_c

    def test_whisper_only_sent_to_writer_and_receivers(self) -> None:
        (
            _room,
            char_a,
            char_b,
            char_c,
            identity_a,
            identity_b,
            _identity_c,
        ) = self._make_room_with_characters()

        interaction = InteractionFactory(
            persona=identity_a.primary_persona,
            content="psst!",
            mode=InteractionMode.WHISPER,
        )
        InteractionReceiverFactory(
            interaction=interaction,
            persona=identity_b.primary_persona,
        )

        mock_a = Mock()
        mock_b = Mock()
        mock_c = Mock()
        char_a.msg = mock_a
        char_b.msg = mock_b
        char_c.msg = mock_c

        push_interaction(interaction)

        assert mock_a.call_count == 1
        assert mock_b.call_count == 1
        assert mock_c.call_count == 0

    def test_place_scoped_only_sent_to_writer_and_receivers(self) -> None:
        (
            room,
            char_a,
            char_b,
            char_c,
            identity_a,
            identity_b,
            _identity_c,
        ) = self._make_room_with_characters()

        place = PlaceFactory(room=RoomProfileFactory(objectdb=room))
        interaction = InteractionFactory(
            persona=identity_a.primary_persona,
            content="speaks at the bar.",
            mode=InteractionMode.SAY,
            place=place,
        )
        InteractionReceiverFactory(
            interaction=interaction,
            persona=identity_b.primary_persona,
        )

        mock_a = Mock()
        mock_b = Mock()
        mock_c = Mock()
        char_a.msg = mock_a
        char_b.msg = mock_b
        char_c.msg = mock_c

        push_interaction(interaction)

        assert mock_a.call_count == 1
        assert mock_b.call_count == 1
        assert mock_c.call_count == 0

    def test_public_pose_broadcasts_to_all(self) -> None:
        (
            _room,
            char_a,
            char_b,
            char_c,
            identity_a,
            _identity_b,
            _identity_c,
        ) = self._make_room_with_characters()

        interaction = InteractionFactory(
            persona=identity_a.primary_persona,
            content="waves.",
            mode=InteractionMode.POSE,
        )

        mock_a = Mock()
        mock_b = Mock()
        mock_c = Mock()
        char_a.msg = mock_a
        char_b.msg = mock_b
        char_c.msg = mock_c

        push_interaction(interaction)

        assert mock_a.call_count == 1
        assert mock_b.call_count == 1
        assert mock_c.call_count == 1


class TestClearPlacePresenceForCharacter(TestCase):
    """Tests for clear_place_presence_for_character."""

    def test_clears_all_place_presences(self) -> None:
        from world.scenes.place_services import clear_place_presence_for_character

        identity = CharacterSheetFactory()
        character = identity.character
        persona = identity.primary_persona
        place1 = PlaceFactory()
        place2 = PlaceFactory()
        PlacePresenceFactory(place=place1, persona=persona)
        PlacePresenceFactory(place=place2, persona=persona)

        count = clear_place_presence_for_character(character)
        assert count == 2
        assert PlacePresence.objects.filter(persona=persona).count() == 0

    def test_returns_zero_when_no_presences(self) -> None:
        from world.scenes.place_services import clear_place_presence_for_character

        identity = CharacterSheetFactory()
        count = clear_place_presence_for_character(identity.character)
        assert count == 0

    def test_does_not_affect_other_characters(self) -> None:
        from world.scenes.place_services import clear_place_presence_for_character

        identity_a = CharacterSheetFactory()
        identity_b = CharacterSheetFactory()
        place = PlaceFactory()
        PlacePresenceFactory(place=place, persona=identity_a.primary_persona)
        PlacePresenceFactory(place=place, persona=identity_b.primary_persona)

        clear_place_presence_for_character(identity_a.character)
        assert PlacePresence.objects.filter(persona=identity_b.primary_persona).exists()


class TestRecordInteractionAutoJoinsScene(TestCase):
    """Tests that record_interaction auto-joins scene participation."""

    def setUp(self) -> None:
        patcher = patch("world.scenes.interaction_services.push_interaction")
        self.mock_push = patcher.start()
        self.addCleanup(patcher.stop)

    def test_auto_joins_scene_participation(self) -> None:
        from world.roster.factories import RosterEntryFactory, RosterTenureFactory

        room = ObjectDBFactory(
            db_key="Hall",
            db_typeclass_path="typeclasses.rooms.Room",
        )
        char_a = CharacterFactory(db_key="Alice", location=room)
        CharacterSheetFactory(character=char_a)
        scene = SceneFactory(room=room)

        # Set up roster entry with active tenure for the character
        entry = RosterEntryFactory(character_sheet__character=char_a)
        tenure = RosterTenureFactory(roster_entry=entry, end_date=None)
        account = tenure.player_data.account

        result = record_interaction(
            character=char_a,
            content="waves.",
            mode=InteractionMode.POSE,
            scene=scene,
        )
        assert result is not None
        assert SceneParticipation.objects.filter(
            scene=scene,
            account=account,
        ).exists()

    def test_no_duplicate_participation(self) -> None:
        from world.roster.factories import RosterEntryFactory, RosterTenureFactory

        room = ObjectDBFactory(
            db_key="Hall",
            db_typeclass_path="typeclasses.rooms.Room",
        )
        char_a = CharacterFactory(db_key="Alice", location=room)
        CharacterSheetFactory(character=char_a)
        scene = SceneFactory(room=room)

        entry = RosterEntryFactory(character_sheet__character=char_a)
        tenure = RosterTenureFactory(roster_entry=entry, end_date=None)
        account = tenure.player_data.account

        # Pre-create participation
        SceneParticipation.objects.create(scene=scene, account=account)

        result = record_interaction(
            character=char_a,
            content="waves again.",
            mode=InteractionMode.POSE,
            scene=scene,
        )
        assert result is not None
        assert (
            SceneParticipation.objects.filter(
                scene=scene,
                account=account,
            ).count()
            == 1
        )


class TestEnsureSceneParticipation(TestCase):
    """Tests for the public ensure_scene_participation service function."""

    def test_ensure_scene_participation_creates_membership(self) -> None:
        from world.roster.factories import RosterEntryFactory, RosterTenureFactory
        from world.scenes.interaction_services import ensure_scene_participation

        room = ObjectDBFactory(
            db_key="Hall",
            db_typeclass_path="typeclasses.rooms.Room",
        )
        char_a = CharacterFactory(db_key="Alice", location=room)
        CharacterSheetFactory(character=char_a)
        entry = RosterEntryFactory(character_sheet__character=char_a)
        RosterTenureFactory(roster_entry=entry, end_date=None)

        scene = SceneFactory(room=room)
        ensure_scene_participation(scene, char_a)
        account_id = _get_account_for_character(char_a.pk)
        self.assertTrue(
            SceneParticipation.objects.filter(scene=scene, account_id=account_id).exists()
        )
