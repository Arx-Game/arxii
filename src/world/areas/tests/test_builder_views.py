"""Staff-only world-builder read API (#2449 Task 4).

The staff canvas's read surface: the area tree (``WorldBuilderViewSet.list``)
and the per-area manager payload (``.manager``) — all rooms in the area
(private included) plus their cross-area-visible exits. Gated by
``IsAdminUser`` alone (no ownership/tenancy standing — this is staff
tooling), unlike the player-facing ``AreaViewSet``/``BuildingManagerViewSet``.
"""

from django.test import tag
from rest_framework import status
from rest_framework.test import APITestCase

from evennia_extensions.factories import AccountFactory, CharacterFactory, ObjectDBFactory
from evennia_extensions.models import ObjectDisplayData, RoomProfile
from world.areas.constants import AreaLevel, GridOrigin
from world.areas.factories import AreaFactory
from world.areas.grid_services import create_exit_pair


def _room_in(area, *, name="A Room", **profile_kwargs):
    room = ObjectDBFactory(db_key=name, db_typeclass_path="typeclasses.rooms.Room")
    RoomProfile.objects.update_or_create(
        objectdb=room,
        defaults={"area": area, **profile_kwargs},
    )
    return room


@tag("postgres")  # Area.save() refreshes the areas_areaclosure materialized view
class WorldBuilderApiBase(APITestCase):
    # Fixtures live in setUp, NOT setUpTestData — Evennia typeclass objects
    # carry an un-deepcopyable DbHolder once their attribute handler attaches
    # (see world.buildings.tests.test_manager_api for the same note).
    def setUp(self) -> None:
        self.staff_account = AccountFactory(username="staff_one", is_staff=True)
        self.player_account = AccountFactory(username="player_one", is_staff=False)

        self.area = AreaFactory(
            level=AreaLevel.WARD, name="Golden Ward", origin=GridOrigin.AUTHORED, slug="golden-ward"
        )
        self.other_area = AreaFactory(level=AreaLevel.WARD, name="Ashen Row")

        self.public_room = _room_in(
            self.area,
            name="Market Square",
            is_public=True,
            is_social_hub=True,
            grid_x=0,
            grid_y=0,
            floor=0,
            fixture_key="golden-ward/market-square",
            origin=GridOrigin.AUTHORED,
        )
        self.private_room = _room_in(
            self.area,
            name="Backroom",
            is_public=False,
            grid_x=1,
            grid_y=0,
            floor=0,
        )
        self.foreign_room = _room_in(self.other_area, name="Ashen Gate")

        ObjectDisplayData.objects.create(
            object=self.public_room, permanent_description="A bustling market square."
        )

        # Intra-area exit pair.
        self.exit_out, self.exit_back = create_exit_pair(
            name="north",
            aliases=(),
            reverse_name="south",
            reverse_aliases=(),
            room_a=self.public_room,
            room_b=self.private_room,
        )
        # Cross-area exit, one-way (portal-style): public_room -> foreign_room.
        self.cross_exit = ObjectDBFactory(
            db_key="portal",
            db_typeclass_path="typeclasses.exits.Exit",
            location=self.public_room,
            destination=self.foreign_room,
        )
        # An exit whose *location* is the foreign area — must not leak into
        # this area's manager payload (exits_from_rooms only sees the
        # requested area's own rooms as a source).
        self.foreign_exit = ObjectDBFactory(
            db_key="return-portal",
            db_typeclass_path="typeclasses.exits.Exit",
            location=self.foreign_room,
            destination=self.public_room,
        )

        # An occupant in the private room.
        self.occupant = CharacterFactory(db_key="Lurker")
        self.occupant.move_to(self.private_room, quiet=True, move_type="teleport")

    def _get(self, url, account, **params):
        if account is not None:
            self.client.force_authenticate(user=account)
        return self.client.get(url, params)


class WorldBuilderAreaListTests(WorldBuilderApiBase):
    def _url(self) -> str:
        return "/api/world-builder/areas/"

    def test_anonymous_rejected(self) -> None:
        response = self.client.get(self._url())
        self.assertIn(
            response.status_code, (status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN)
        )

    def test_non_staff_rejected(self) -> None:
        response = self._get(self._url(), self.player_account)
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_staff_sees_area_tree_with_pagination(self) -> None:
        response = self._get(self._url(), self.staff_account)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIn("results", response.data)
        self.assertIn("count", response.data)
        names = {row["name"] for row in response.data["results"]}
        self.assertIn(self.area.name, names)
        row = next(row for row in response.data["results"] if row["id"] == self.area.pk)
        self.assertEqual(row["slug"], "golden-ward")
        self.assertEqual(row["origin"], GridOrigin.AUTHORED)
        self.assertIsNone(row["parent"])
        self.assertEqual(row["children_count"], 0)

    def test_filter_by_parent(self) -> None:
        child = AreaFactory(level=AreaLevel.NEIGHBORHOOD, name="Child Row", parent=self.area)
        response = self._get(self._url(), self.staff_account, parent=self.area.pk)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        ids = {row["id"] for row in response.data["results"]}
        self.assertEqual(ids, {child.pk})

    def test_filter_has_parent(self) -> None:
        child = AreaFactory(level=AreaLevel.NEIGHBORHOOD, name="Child Row 2", parent=self.area)
        response = self._get(self._url(), self.staff_account, has_parent=True)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        ids = {row["id"] for row in response.data["results"]}
        self.assertIn(child.pk, ids)
        self.assertNotIn(self.area.pk, ids)

    def test_area_art_url_cascades_most_specific_wins(self) -> None:
        """#3477 — an area with no art of its own inherits the nearest ancestor's."""
        from evennia_extensions.factories import MediaFactory

        parent = AreaFactory(level=AreaLevel.BARONY, name="Parent City")
        child = AreaFactory(level=AreaLevel.WARD, name="Child Ward", parent=parent)
        media = MediaFactory(player_data=None, slug="city-art-test")
        parent.art = media
        parent.save(update_fields=["art"])

        response = self._get(self._url(), self.staff_account, parent=parent.pk)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        row = next(r for r in response.data["results"] if r["id"] == child.pk)
        self.assertEqual(row["art_url"], media.cloudinary_url)


class WorldBuilderAreaManagerTests(WorldBuilderApiBase):
    def _url(self, area=None) -> str:
        return f"/api/world-builder/areas/{(area or self.area).pk}/manager/"

    def test_anonymous_rejected(self) -> None:
        response = self.client.get(self._url())
        self.assertIn(
            response.status_code, (status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN)
        )

    def test_non_staff_rejected(self) -> None:
        response = self._get(self._url(), self.player_account)
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_missing_area_is_404(self) -> None:
        response = self._get("/api/world-builder/areas/999999/manager/", self.staff_account)
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_staff_sees_private_room_with_coords_and_fixture_key(self) -> None:
        response = self._get(self._url(), self.staff_account)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        data = response.data
        self.assertEqual(data["area"]["id"], self.area.pk)
        self.assertEqual(data["area"]["slug"], "golden-ward")

        rooms_by_id = {row["id"]: row for row in data["rooms"]}
        self.assertEqual(set(rooms_by_id), {self.public_room.pk, self.private_room.pk})

        public_row = rooms_by_id[self.public_room.pk]
        self.assertTrue(public_row["is_public"])
        self.assertTrue(public_row["is_social_hub"])
        self.assertEqual(public_row["fixture_key"], "golden-ward/market-square")
        self.assertEqual(public_row["origin"], GridOrigin.AUTHORED)
        self.assertEqual(public_row["description"], "A bustling market square.")
        self.assertEqual(public_row["grid_x"], 0)
        self.assertEqual(public_row["grid_y"], 0)

        private_row = rooms_by_id[self.private_room.pk]
        self.assertFalse(private_row["is_public"])
        self.assertIsNone(private_row["fixture_key"])
        self.assertEqual(private_row["grid_x"], 1)
        self.assertEqual(private_row["occupant_count"], 1)
        self.assertEqual(public_row["occupant_count"], 0)

    def test_breadcrumb_carries_the_numeric_level_beside_its_label(self) -> None:
        """The Atlas crumb offers "insert a level between" only where one fits,
        which needs the number, not just the display word."""
        response = self._get(self._url(), self.staff_account)
        self.assertEqual(
            response.data["breadcrumb"],
            [
                {
                    "id": self.area.pk,
                    "name": "Golden Ward",
                    "level": int(AreaLevel.WARD),
                    "level_display": "Ward",
                    "grid_x": None,
                    "grid_y": None,
                }
            ],
        )

    def test_cross_area_exit_has_to_area_id(self) -> None:
        response = self._get(self._url(), self.staff_account)
        exits_by_id = {row["id"]: row for row in response.data["exits"]}

        cross_row = exits_by_id[self.cross_exit.pk]
        self.assertEqual(cross_row["from_room_id"], self.public_room.pk)
        self.assertEqual(cross_row["to_room_id"], self.foreign_room.pk)
        self.assertEqual(cross_row["to_room_name"], "Ashen Gate")
        self.assertEqual(cross_row["to_area_id"], self.other_area.pk)

        intra_row = exits_by_id[self.exit_out.pk]
        self.assertEqual(intra_row["to_area_id"], self.area.pk)

    def test_exit_rows_say_whether_anything_leads_back(self) -> None:
        """#3860: a lone exit is one-way; a paired one is not.

        The fixture's portal is answered by the foreign area's return portal, so
        it counts as paired; the lone exit here drops into a room nothing leaves.
        """
        oubliette = _room_in(self.area, name="Oubliette")
        lone = ObjectDBFactory(
            db_key="hatch",
            db_typeclass_path="typeclasses.exits.Exit",
            location=self.public_room,
            destination=oubliette,
        )
        response = self._get(self._url(), self.staff_account)
        exits_by_id = {row["id"]: row for row in response.data["exits"]}
        self.assertTrue(exits_by_id[lone.pk]["one_way"])
        self.assertFalse(exits_by_id[self.cross_exit.pk]["one_way"])
        self.assertFalse(exits_by_id[self.exit_out.pk]["one_way"])

    def test_foreign_area_exit_not_included(self) -> None:
        """Exits whose *location* is outside the requested area are excluded."""
        response = self._get(self._url(), self.staff_account)
        exit_ids = {row["id"] for row in response.data["exits"]}
        self.assertIn(self.cross_exit.pk, exit_ids)  # location IS in this area — included
        self.assertNotIn(self.foreign_exit.pk, exit_ids)  # location is NOT in this area

    def test_manager_payload_includes_clues_triggers_and_anchors(self) -> None:
        """Each room's clue/trigger/anchor placements are nested in its payload row (#2451)."""
        from world.clues.constants import ClueTargetKind
        from world.clues.factories import ClueFactory, ClueTriggerFactory, RoomClueFactory
        from world.magic.factories import PortalAnchorFactory, PortalAnchorKindFactory

        room_profile = self.private_room.room_profile
        clue = ClueFactory(name="Torn Letter", slug="torn-letter", target_kind=ClueTargetKind.CODEX)
        room_clue = RoomClueFactory(room_profile=room_profile, clue=clue, detect_difficulty_level=3)
        trigger = ClueTriggerFactory(room_profile=room_profile, clue=clue)
        kind = PortalAnchorKindFactory(name="Mirror")
        anchor = PortalAnchorFactory(room_profile=room_profile, kind=kind, name="a mirror")

        response = self._get(self._url(), self.staff_account)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        room_payload = next(r for r in response.data["rooms"] if r["id"] == self.private_room.pk)
        self.assertEqual(
            room_payload["clues"],
            [
                {
                    "id": room_clue.pk,
                    "clue_name": "Torn Letter",
                    "clue_slug": "torn-letter",
                    "detect_difficulty_level": 3,
                    "fixture_key": room_clue.fixture_key,
                }
            ],
        )
        self.assertEqual(
            room_payload["clue_triggers"],
            [
                {
                    "id": trigger.pk,
                    "clue_name": "Torn Letter",
                    "clue_slug": "torn-letter",
                    "fixture_key": trigger.fixture_key,
                }
            ],
        )
        self.assertEqual(
            room_payload["portal_anchors"],
            [
                {
                    "id": anchor.pk,
                    "kind_name": "Mirror",
                    "name": "a mirror",
                    "fixture_key": anchor.fixture_key,
                }
            ],
        )
        # The other room in this area has none of these placements.
        other_row = next(r for r in response.data["rooms"] if r["id"] == self.public_room.pk)
        self.assertEqual(other_row["clues"], [])
        self.assertEqual(other_row["clue_triggers"], [])
        self.assertEqual(other_row["portal_anchors"], [])

    def test_room_art_url_cascades_room_thumbnail_wins(self) -> None:
        """#3477 — a room's own thumbnail wins over the area's art; otherwise it cascades."""
        from evennia_extensions.factories import MediaFactory

        area_media = MediaFactory(player_data=None, slug="ward-art-test")
        self.area.art = area_media
        self.area.save(update_fields=["art"])
        room_media = MediaFactory(player_data=None, slug="room-thumb-test")
        ObjectDisplayData.objects.create(object=self.private_room, thumbnail=room_media)

        response = self._get(self._url(), self.staff_account)
        rooms_by_id = {row["id"]: row for row in response.data["rooms"]}
        # public_room has no thumbnail of its own — inherits the area's art.
        self.assertEqual(rooms_by_id[self.public_room.pk]["art_url"], area_media.cloudinary_url)
        # private_room's own thumbnail wins over the area's art.
        self.assertEqual(rooms_by_id[self.private_room.pk]["art_url"], room_media.cloudinary_url)

    def test_room_rows_art_url_does_not_query_per_room(self) -> None:
        """#3477 fix round 1 — resolve_area_art must not run a query per room in the loop.

        ``_room_rows`` bulk-fetches ``ObjectDisplayData`` (with its thumbnail) once and
        passes each room's precomputed ``thumbnail_url`` into ``resolve_area_art``, so the
        total query count must not grow as more rooms are added to the same area.
        """
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        from evennia_extensions.factories import MediaFactory
        from world.areas.builder_views import _room_rows

        area_media = MediaFactory(player_data=None, slug="ward-art-query-test")
        self.area.art = area_media
        self.area.save(update_fields=["art"])
        room_media = MediaFactory(player_data=None, slug="room-thumb-query-test")
        ObjectDisplayData.objects.create(object=self.private_room, thumbnail=room_media)

        def _profiles():
            return list(
                RoomProfile.objects.filter(area=self.area).select_related(
                    "objectdb", "size", "default_blueprint"
                )
            )

        # Tables read once and served from memory (the catalogs) cost their query on the first
        # call only; warm them so the two counts below compare like with like.
        _room_rows(_profiles())

        with CaptureQueriesContext(connection) as before:
            rows = _room_rows(_profiles())
        baseline_query_count = len(before.captured_queries)

        for i in range(5):
            _room_in(self.area, name=f"Extra Room {i}")

        with CaptureQueriesContext(connection) as after:
            _room_rows(_profiles())
        scaled_query_count = len(after.captured_queries)

        self.assertEqual(
            baseline_query_count,
            scaled_query_count,
            "query count must not scale with room count (art_url N+1 regression)",
        )
        rows_by_id = {r["id"]: r for r in rows}
        self.assertEqual(rows_by_id[self.public_room.pk]["art_url"], area_media.cloudinary_url)
        self.assertEqual(rows_by_id[self.private_room.pk]["art_url"], room_media.cloudinary_url)


class WorldBuilderRoomDetailTests(WorldBuilderApiBase):
    """The selection-time room-detail endpoint (#3269); ambient-line conditions (#3477)."""

    def _url(self) -> str:
        return "/api/world-builder/areas/room-detail/"

    def test_ambient_line_conditions_are_serialized(self) -> None:
        from world.narrative.factories import AmbientEmoteConditionFactory, AmbientEmoteLineFactory
        from world.species.factories import SpeciesFactory

        species = SpeciesFactory(name="Feline")
        line = AmbientEmoteLineFactory(room_profile=self.public_room.room_profile)
        condition = AmbientEmoteConditionFactory(line=line, species=species)

        response = self._get(self._url(), self.staff_account, room_id=self.public_room.pk)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        line_row = next(row for row in response.data["ambient_lines"] if row["id"] == line.pk)
        self.assertEqual(
            line_row["conditions"],
            [{"id": condition.pk, "condition_type": "species", "label": "Species: Feline"}],
        )

    def test_ambient_line_without_conditions_has_empty_list(self) -> None:
        from world.narrative.factories import AmbientEmoteLineFactory

        line = AmbientEmoteLineFactory(room_profile=self.public_room.room_profile)
        response = self._get(self._url(), self.staff_account, room_id=self.public_room.pk)
        line_row = next(row for row in response.data["ambient_lines"] if row["id"] == line.pk)
        self.assertEqual(line_row["conditions"], [])


class WorldBuilderGrantScopedReadTests(WorldBuilderApiBase):
    """#3534 — reads open to AreaBuildGrant holders, scoped to their subtrees;
    the grants endpoint carries the warrant shape the atlas renders honestly.
    Direct-grant shapes only (SQLite-safe); closure descent is CI's PG parity.
    """

    def setUp(self) -> None:
        super().setUp()
        from world.gm.factories import AreaBuildGrantFactory, GMProfileFactory

        self.gm_account = AccountFactory(username="granted_gm", is_staff=False)
        GMProfileFactory(account=self.gm_account)
        self.grant = AreaBuildGrantFactory(
            account=self.gm_account,
            area=self.area,
            max_level=AreaLevel.BUILDING,
            room_budget=8,
        )

    def test_grantless_player_still_rejected(self) -> None:
        response = self._get("/api/world-builder/areas/", self.player_account)
        assert response.status_code == 403

    def test_grant_holder_reads_only_their_subtree_areas(self) -> None:
        response = self._get("/api/world-builder/areas/", self.gm_account)
        assert response.status_code == 200
        names = {row["name"] for row in response.data["results"]}
        assert "Golden Ward" in names
        assert "Ashen Row" not in names

    def test_unfiled_rooms_lists_area_less_rooms_for_staff_only(self) -> None:
        """#3860: Limbo and its kind are reachable from the rail; a warrant covers none."""
        limbo = _room_in(None, name="Limbo")
        response = self._get("/api/world-builder/areas/unfiled-rooms/", self.staff_account)
        assert response.status_code == 200
        rows = {hit["name"]: hit for hit in response.data}
        assert "Limbo" in rows
        assert rows["Limbo"]["id"] == limbo.pk
        assert rows["Limbo"]["area_id"] is None
        assert "Market Square" not in rows
        scoped = self._get("/api/world-builder/areas/unfiled-rooms/", self.gm_account)
        assert scoped.status_code == 200
        assert scoped.data == []

    def test_grant_holder_room_search_scoped(self) -> None:
        response = self._get("/api/world-builder/areas/room-search/", self.gm_account, search="a")
        assert response.status_code == 200
        names = {hit["name"] for hit in response.data}
        assert "Market Square" in names
        assert "Ashen Gate" not in names

    def test_room_detail_exits_say_whether_anything_leads_back(self) -> None:
        """#3860: the document's chips can tag a one-way exit (the portal is paired)."""
        oubliette = _room_in(self.area, name="Oubliette")
        lone = ObjectDBFactory(
            db_key="hatch",
            db_typeclass_path="typeclasses.exits.Exit",
            location=self.public_room,
            destination=oubliette,
        )
        response = self._get(
            "/api/world-builder/areas/room-detail/",
            self.staff_account,
            room_id=self.public_room.pk,
        )
        assert response.status_code == 200
        flags = {row["id"]: row["one_way"] for row in response.data["exits"]}
        assert flags[lone.pk] is True
        assert flags[self.cross_exit.pk] is False
        assert flags[self.exit_out.pk] is False

    def test_grant_holder_room_detail_outside_subtree_reads_absent(self) -> None:
        response = self._get(
            "/api/world-builder/areas/room-detail/",
            self.gm_account,
            room_id=self.foreign_room.pk,
        )
        assert response.status_code == 404
        inside = self._get(
            "/api/world-builder/areas/room-detail/",
            self.gm_account,
            room_id=self.public_room.pk,
        )
        assert inside.status_code == 200

    def test_grants_endpoint_reports_shape_and_usage(self) -> None:
        response = self._get("/api/world-builder/areas/grants/", self.gm_account)
        assert response.status_code == 200
        assert response.data["is_staff"] is False
        [row] = response.data["grants"]
        assert row["area_id"] == self.area.pk
        assert row["max_level"] == int(AreaLevel.BUILDING)
        assert row["room_budget"] == 8
        assert row["rooms_used"] == 2  # Market Square + Backroom, not Ashen Gate

    def test_grants_endpoint_staff_shape(self) -> None:
        response = self._get("/api/world-builder/areas/grants/", self.staff_account)
        assert response.status_code == 200
        assert response.data["is_staff"] is True
        assert response.data["grants"] == []

    def test_room_detail_carries_resonance_panel_fields(self) -> None:
        response = self._get(
            "/api/world-builder/areas/room-detail/",
            self.staff_account,
            room_id=self.public_room.pk,
        )
        assert response.status_code == 200
        assert "resonances" in response.data
        assert "dominant_affinity" in response.data

    def test_manager_carries_area_resonances_and_condition_catalogs(self) -> None:
        response = self._get(
            f"/api/world-builder/areas/{self.area.pk}/manager/", self.staff_account
        )
        assert response.status_code == 200
        assert "resonances" in response.data
        catalogs = response.data["catalogs"]
        assert "species" in catalogs
        assert "resonances" in catalogs
        assert "distinctions" in catalogs
        assert len(catalogs["fame_tiers"]) > 0
