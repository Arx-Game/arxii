from unittest.mock import MagicMock

from django.test import TestCase, tag
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from evennia_extensions.factories import AccountFactory, CharacterFactory, ObjectDBFactory
from evennia_extensions.models import RoomProfile
from flows.service_functions.serializers.room_state import RoomStatePayloadSerializer
from world.areas.constants import AreaLevel, GridOrigin
from world.areas.factories import AreaFactory
from world.areas.models import Area
from world.areas.positioning.constants import PositionKind
from world.areas.positioning.exceptions import PositionTransitionError
from world.areas.positioning.services import (
    connect_positions,
    create_position,
    move_to_position,
    place_in_position,
)
from world.areas.serializers import AreaBreadcrumbSerializer
from world.areas.services import (
    get_ancestry,
    get_room_profile,
)
from world.character_sheets.factories import CharacterSheetFactory
from world.conditions.constants import FoundationalCapability
from world.conditions.factories import (
    ConditionCapabilityEffectFactory,
    ConditionTemplateFactory,
)
from world.conditions.models import CapabilityType
from world.conditions.services import apply_condition
from world.realms.models import Realm


class AreaIdentityTest(TestCase):
    def test_area_slug_natural_key_and_origin_default(self):
        area = Area.objects.create(name="Arx City", level=AreaLevel.BARONY, slug="arx-city")
        self.assertEqual(area.origin, GridOrigin.PLAYER)
        self.assertEqual(Area.objects.get_by_natural_key("arx-city").pk, area.pk)
        self.assertEqual(area.natural_key(), ("arx-city",))


class RoomProfileTests(TestCase):
    def test_room_profile_auto_created(self):
        """Room typeclass auto-creates a RoomProfile via at_object_creation."""
        room_obj = ObjectDBFactory(db_key="Main Hall", db_typeclass_path="typeclasses.rooms.Room")
        profile = RoomProfile.objects.get(objectdb=room_obj)
        assert profile.pk == room_obj.pk
        assert profile.area is None


@tag("postgres")  # get_ancestry queries areas_areaclosure materialized view (PG-only)
class RoomStateAncestryTests(TestCase):
    """Test that ancestry data is available for room state serialization."""

    @classmethod
    def setUpTestData(cls):
        cls.realm = Realm.objects.create(name="Arx", theme="arx")
        cls.continent = AreaFactory(name="Arvum", level=AreaLevel.CONTINENT)
        cls.kingdom = AreaFactory(
            name="Compact",
            level=AreaLevel.KINGDOM,
            parent=cls.continent,
            realm=cls.realm,
        )
        cls.city = AreaFactory(name="Arx", level=AreaLevel.BARONY, parent=cls.kingdom)
        cls.building = AreaFactory(name="The Stag", level=AreaLevel.BUILDING, parent=cls.city)
        cls.room_obj = ObjectDBFactory(
            db_key="Main Hall",
            db_typeclass_path="typeclasses.rooms.Room",
        )
        cls.profile, _ = RoomProfile.objects.update_or_create(
            objectdb=cls.room_obj, defaults={"area": cls.building}
        )

    def test_serialize_ancestry(self):
        ancestry = get_ancestry(self.building)
        serializer = AreaBreadcrumbSerializer(ancestry, many=True)
        data = serializer.data
        assert len(data) == 4
        assert data[0]["name"] == "Arvum"
        assert data[0]["level"] == "Continent"
        assert data[-1]["name"] == "The Stag"
        assert data[-1]["level"] == "Building"

    def test_serialize_ancestry_includes_id(self):
        ancestry = get_ancestry(self.building)
        serializer = AreaBreadcrumbSerializer(ancestry, many=True)
        data = serializer.data
        assert data[0]["id"] == self.continent.pk
        assert data[-1]["id"] == self.building.pk


class GetRoomProfileTests(TestCase):
    def test_get_room_profile_creates_if_missing(self):
        """get_room_profile creates a RoomProfile for non-Room ObjectDB instances."""
        room_obj = ObjectDBFactory(
            db_key="New Room",
            db_typeclass_path="typeclasses.objects.Object",
        )
        assert not RoomProfile.objects.filter(objectdb=room_obj).exists()
        profile = get_room_profile(room_obj)
        assert profile.objectdb == room_obj
        assert profile.area is None

    def test_get_room_profile_returns_existing(self):
        building = AreaFactory(name="Building", level=AreaLevel.BUILDING)
        room_obj = ObjectDBFactory(
            db_key="Existing Room",
            db_typeclass_path="typeclasses.rooms.Room",
        )
        # at_object_creation auto-creates profile; update it with area
        existing, _ = RoomProfile.objects.update_or_create(
            objectdb=room_obj, defaults={"area": building}
        )
        profile = get_room_profile(room_obj)
        assert profile == existing
        assert profile.area == building


@tag("postgres")  # ancestry lookup queries areas_areaclosure materialized view (PG-only)
class PayloadIntegrationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.realm = Realm.objects.create(name="Arx", theme="arx")
        cls.kingdom = AreaFactory(name="Compact", level=AreaLevel.KINGDOM, realm=cls.realm)
        cls.city = AreaFactory(name="Arx", level=AreaLevel.BARONY, parent=cls.kingdom)
        cls.room_obj = ObjectDBFactory(
            db_key="Hall",
            db_typeclass_path="typeclasses.rooms.Room",
        )
        RoomProfile.objects.update_or_create(objectdb=cls.room_obj, defaults={"area": cls.city})

    def test_payload_includes_ancestry_and_realm(self):
        mock_room = MagicMock()
        mock_room.obj = self.room_obj

        serializer = RoomStatePayloadSerializer(
            None,
            context={"caller": MagicMock(), "room": mock_room},
        )
        ancestry = serializer._get_ancestry(mock_room)
        realm = serializer._get_realm(mock_room)

        assert len(ancestry) == 2  # kingdom + city
        assert ancestry[0]["name"] == "Compact"
        assert ancestry[1]["name"] == "Arx"
        assert realm["name"] == "Arx"
        assert realm["theme"] == "arx"


class MoveToPositionTests(TestCase):
    """A character who cannot move takes no step, even along an open way."""

    def setUp(self):
        from evennia import create_object

        from world.traits.factories import ensure_level_ladder

        # A condition's capability effect is read as points on the check ladder (#5350).
        ensure_level_ladder()
        self.room = create_object("typeclasses.rooms.Room", key="MoveRoom", nohome=True)
        self.ground = create_position(self.room, "ground", kind=PositionKind.PRIMARY)
        self.balcony = create_position(self.room, "balcony")
        connect_positions(self.ground, self.balcony, is_passable=True)
        self.char = CharacterFactory(location=self.room)
        place_in_position(self.char, self.ground)

    def test_move_fails_immobilized(self):
        """A character with MOVEMENT = 0 cannot move voluntarily.

        Sets up a CapabilityType named MOVEMENT (FoundationalCapability.MOVEMENT),
        then zeroes it via a condition capability effect that applies -100.
        """
        # Ensure the MOVEMENT CapabilityType exists with innate_level_tenths=10
        cap, _ = CapabilityType.objects.get_or_create(
            name=FoundationalCapability.MOVEMENT,
            defaults={"innate_level_tenths": 10, "description": "Locomotion capability"},
        )
        # Create a CharacterSheet for self.char (needed by conditions system)
        CharacterSheetFactory(character=self.char)

        # Condition that zeroes MOVEMENT
        template = ConditionTemplateFactory(name="immobilized_test")
        ConditionCapabilityEffectFactory(condition=template, capability=cap, level_tenths=-100)
        apply_condition(target=self.char, condition=template)

        with self.assertRaises(PositionTransitionError) as ctx:
            move_to_position(self.char, self.balcony)
        assert "cannot move" in ctx.exception.user_message


class PositioningIntegrationTests(TestCase):
    """A fight reads where its people stand: ``current_position`` on both of its row types."""

    def setUp(self) -> None:
        from evennia import create_object

        from world.combat.constants import OpponentTier
        from world.combat.factories import CombatEncounterFactory, CombatParticipantFactory
        from world.combat.models import CombatOpponent
        from world.combat.typeclasses.combat_npc import CombatNPC

        # --- room + positions ---
        self.room = create_object("typeclasses.rooms.Room", key="Test Arena", nohome=True)
        self.ground = create_position(self.room, "ground", kind=PositionKind.PRIMARY)
        self.balcony = create_position(self.room, "balcony", kind=PositionKind.FEATURE)

        # --- combat: encounter in the same room ---
        self.encounter = CombatEncounterFactory(room=self.room)

        # Participant: a character in the room
        self.sheet_b = CharacterSheetFactory()
        self.sheet_b.character.location = self.room
        self.sheet_b.character.save()
        self.participant = CombatParticipantFactory(
            encounter=self.encounter, character_sheet=self.sheet_b
        )

        # Opponent: a CombatNPC in the same room
        self.npc = create_object(CombatNPC, key="Arena Guard", location=self.room, nohome=True)
        self.opponent = CombatOpponent.objects.create(
            encounter=self.encounter,
            tier=OpponentTier.MOOK,
            name="Arena Guard",
            health=50,
            max_health=50,
            objectdb=self.npc,
            objectdb_is_ephemeral=True,
        )

    def test_combat_participant_current_position(self):
        """CombatParticipant.current_position resolves to the placed Position."""
        from world.combat.models import CombatParticipant

        place_in_position(self.sheet_b.character, self.ground)
        # Fresh instance so cached_property isn't inherited from setUp.
        fresh = CombatParticipant.objects.get(pk=self.participant.pk)
        assert fresh.current_position == self.ground

    def test_combat_opponent_current_position(self):
        """CombatOpponent.current_position resolves to the placed Position."""
        from world.combat.models import CombatOpponent

        place_in_position(self.npc, self.balcony)
        fresh = CombatOpponent.objects.get(pk=self.opponent.pk)
        assert fresh.current_position == self.balcony

    def test_participant_and_opponent_same_position_rows(self):
        """Participant at ground and opponent at balcony resolve to the correct distinct rows."""
        from world.combat.models import CombatOpponent, CombatParticipant

        place_in_position(self.sheet_b.character, self.ground)
        place_in_position(self.npc, self.balcony)
        fresh_participant = CombatParticipant.objects.get(pk=self.participant.pk)
        fresh_opponent = CombatOpponent.objects.get(pk=self.opponent.pk)
        assert fresh_participant.current_position == self.ground
        assert fresh_opponent.current_position == self.balcony
        assert fresh_participant.current_position != fresh_opponent.current_position


# ---------------------------------------------------------------------------
# #2450 — STORY-origin areas/rooms excluded from the canonical player listings
# ---------------------------------------------------------------------------


class StoryOriginExcludedFromCanonicalListingsTests(APITestCase):
    """A GM's STORY-origin area/rooms must never leak into the player-facing browser.

    ``AreaViewSet``/``RoomProfileViewSet`` (world.areas.views) back the
    canonical `/api/areas/` room-selection UI every player uses — STORY areas
    are a GM's own scratch space (world.gm.story_views.StoryBuilderViewSet is
    the dedicated read surface for those). A STORY room with ``is_public=True``
    must still be excluded (defense in depth): a room's own flag says nothing
    about its area's origin.
    """

    def setUp(self) -> None:
        self.player_account = AccountFactory(username="story_excl_player")

        self.authored_area = AreaFactory(
            name="Authored Ward", level=AreaLevel.WARD, origin=GridOrigin.AUTHORED
        )
        self.story_area = AreaFactory(
            name="GM Scratch Ward", level=AreaLevel.WARD, origin=GridOrigin.STORY
        )

        self.authored_room = ObjectDBFactory(
            db_key="Authored Hall", db_typeclass_path="typeclasses.rooms.Room"
        )
        RoomProfile.objects.update_or_create(
            objectdb=self.authored_room, defaults={"area": self.authored_area, "is_public": True}
        )
        self.story_room = ObjectDBFactory(
            db_key="Story Hall", db_typeclass_path="typeclasses.rooms.Room"
        )
        # Public flag set True deliberately — the exclusion must hold anyway.
        RoomProfile.objects.update_or_create(
            objectdb=self.story_room, defaults={"area": self.story_area, "is_public": True}
        )

        self.client.force_authenticate(user=self.player_account)

    def test_story_area_absent_from_area_list(self) -> None:
        response = self.client.get(reverse("areas:area-list"))
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        ids = {row["id"] for row in response.data["results"]}
        self.assertIn(self.authored_area.pk, ids)
        self.assertNotIn(self.story_area.pk, ids)

    def test_story_room_absent_from_room_list_even_when_public(self) -> None:
        response = self.client.get(reverse("areas:room-list"))
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        ids = {row["id"] for row in response.data["results"]}
        self.assertIn(self.authored_room.pk, ids)
        self.assertNotIn(self.story_room.pk, ids)

    @tag("regression")
    def test_an_unpublished_room_is_absent_from_the_room_list(self) -> None:
        """Regression for #5866. Anyone could list the names of rooms staff had not opened."""
        profile = RoomProfile.objects.get(pk=self.authored_room.pk)
        profile.published_at = None
        profile.save(update_fields=["published_at"])
        response = self.client.get(reverse("areas:room-list"))
        self.assertNotIn(self.authored_room.pk, {row["id"] for row in response.data["results"]})
