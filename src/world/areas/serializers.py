from rest_framework import serializers

from world.areas.models import Area


class WherePersonSerializer(serializers.Serializer):
    """Somebody on the `where` list, by the face they wear (#6062)."""

    persona_id = serializers.IntegerField()
    name = serializers.CharField()
    first_name = serializers.CharField()
    is_friend = serializers.BooleanField()


class WhereAreaSerializer(serializers.Serializer):
    """An area a `where` room is in. The name carries its Evennia color codes."""

    id = serializers.IntegerField()
    name = serializers.CharField()


class WhereRoomSerializer(serializers.Serializer):
    """A public room with people in it (#1463, #6062). The name carries its color codes."""

    room_id = serializers.IntegerField()
    room_name = serializers.CharField()
    areas = WhereAreaSerializer(many=True)
    people = WherePersonSerializer(many=True)


class WhoEntrySerializer(serializers.Serializer):
    """A `who` row: a present character's active-persona name + coarse idle (#1463)."""

    name = serializers.CharField(read_only=True)
    idle = serializers.CharField(read_only=True, allow_blank=True)
    persona_id = serializers.IntegerField(read_only=True)


class AreaBreadcrumbSerializer(serializers.Serializer):
    """Lightweight serializer for area ancestry breadcrumbs."""

    id = serializers.IntegerField()
    name = serializers.CharField()
    level = serializers.SerializerMethodField()

    def get_level(self, obj: Area) -> str:
        return obj.get_level_display()


class AreaListSerializer(serializers.ModelSerializer):
    level_display = serializers.CharField(source="get_level_display", read_only=True)
    children_count = serializers.IntegerField(read_only=True)

    class Meta:
        model = Area
        fields = ["id", "name", "level", "level_display", "children_count", "grid_x", "grid_y"]
        read_only_fields = fields


class AreaRoomSerializer(serializers.Serializer):
    id = serializers.IntegerField(source="pk")
    name = serializers.CharField(source="objectdb.db_key")
    area_name = serializers.CharField(source="area.name", default="")


class WorldBuilderAreaSerializer(serializers.ModelSerializer):
    """Area-tree node for the staff world-builder canvas (#2449).

    Unlike ``AreaListSerializer`` (player-facing area browser), this exposes
    ``slug``/``origin``/``parent`` — staff-only bookkeeping fields the canvas
    needs to render the AUTHORED/STORY/PLAYER distinction and the fixture-key
    promotion flow.
    """

    level_display = serializers.CharField(source="get_level_display", read_only=True)
    children_count = serializers.IntegerField(read_only=True)
    parent = serializers.IntegerField(source="parent_id", read_only=True, allow_null=True)
    # Phase C metadata (#3269) — name-resolved reads for the edit-area dialog.
    realm = serializers.SerializerMethodField()
    climate = serializers.SerializerMethodField()
    season = serializers.CharField(source="get_season_display", read_only=True)
    phase = serializers.CharField(source="get_phase_display", read_only=True)
    dominant_society = serializers.SerializerMethodField()
    effective_climate = serializers.SerializerMethodField()
    art_url = serializers.SerializerMethodField()

    class Meta:
        model = Area
        fields = [
            "id",
            "name",
            "slug",
            "level",
            "level_display",
            "origin",
            "parent",
            "children_count",
            "grid_x",
            "grid_y",
            "realm",
            "climate",
            "season",
            "phase",
            "drawn_with",
            "dominant_society",
            "effective_climate",
            "art_url",
            "description",
            "color",
            "map_color",
            "permit_eligibility",
        ]
        read_only_fields = fields

    def get_realm(self, obj: Area) -> str | None:
        return obj.realm.name if obj.realm_id else None

    def get_climate(self, obj: Area) -> str | None:
        return obj.climate.name if obj.climate_id else None

    def get_dominant_society(self, obj: Area) -> str | None:
        return obj.dominant_society.name if obj.dominant_society_id else None

    def get_effective_climate(self, obj: Area) -> str | None:
        """The inherited climate + its source, e.g. "Temperate (from Arx Region)"."""
        node = obj
        while node is not None:
            if node.climate_id is not None:
                suffix = "" if node.pk == obj.pk else f" (from {node.name})"
                return f"{node.climate.name}{suffix}"
            node = node.parent
        return None

    def get_art_url(self, obj: Area) -> str | None:
        """The area's effective art (#3477): most-specific-wins up the hierarchy."""
        node = obj
        while node is not None:
            if node.art_id is not None:
                return node.art.cloudinary_url
            node = node.parent
        return None


class WorldBuilderRoomClueSerializer(serializers.Serializer):
    """One RoomClue placement, nested in a WorldBuilderRoom payload (#2451)."""

    id = serializers.IntegerField()
    clue_name = serializers.CharField()
    clue_slug = serializers.CharField()
    detect_difficulty_level = serializers.IntegerField()
    fixture_key = serializers.CharField(allow_null=True)


class WorldBuilderClueTriggerSerializer(serializers.Serializer):
    """One ClueTrigger placement, nested in a WorldBuilderRoom payload (#2451)."""

    id = serializers.IntegerField()
    clue_name = serializers.CharField()
    clue_slug = serializers.CharField()
    fixture_key = serializers.CharField(allow_null=True)


class WorldBuilderPortalAnchorSerializer(serializers.Serializer):
    """One active PortalAnchor, nested in a WorldBuilderRoom payload (#2451)."""

    id = serializers.IntegerField()
    kind_name = serializers.CharField()
    name = serializers.CharField()
    fixture_key = serializers.CharField(allow_null=True)


class WorldBuilderRoomHitSerializer(serializers.Serializer):
    """One cross-area room-search hit (#3269): the where-did-I-put-it seam."""

    id = serializers.IntegerField()
    name = serializers.CharField()
    area_id = serializers.IntegerField(allow_null=True)
    area_name = serializers.CharField(allow_null=True)
    floor = serializers.IntegerField()
    fixture_key = serializers.CharField(allow_null=True)


class WorldBuilderRoomStatSerializer(serializers.Serializer):
    """One ambient-stat row in the staff room payload (#3269)."""

    key = serializers.CharField()
    label = serializers.CharField()
    default = serializers.IntegerField()
    effective = serializers.IntegerField()
    authored = serializers.IntegerField(allow_null=True)
    pinned = serializers.IntegerField(allow_null=True)


class WorldBuilderPlaceSerializer(serializers.Serializer):
    """One conversational sub-location in the staff room payload (#3269)."""

    id = serializers.IntegerField()
    name = serializers.CharField()
    description = serializers.CharField(allow_blank=True)


class WorldBuilderRoomFeatureSerializer(serializers.Serializer):
    """The room's active feature, if any (#3269)."""

    kind = serializers.CharField()
    level = serializers.IntegerField()


class WorldBuilderAmbientCountsSerializer(serializers.Serializer):
    """Entry-line/linger-emit counts for the Atmosphere section (#3269)."""

    lines = serializers.IntegerField()
    emits = serializers.IntegerField()


class WorldBuilderTravelHubSerializer(serializers.Serializer):
    """Travel-hub flag payload (#3269) — routes/methods are content-owned."""

    name = serializers.CharField()
    travel_modes = serializers.ListField(child=serializers.CharField())
    is_transit_stop = serializers.BooleanField()


class WorldBuilderExitDetailSerializer(serializers.Serializer):
    """One outgoing exit with its profile detail (#3269 room-detail endpoint)."""

    id = serializers.IntegerField()
    name = serializers.CharField()
    to_room_id = serializers.IntegerField(allow_null=True)
    to_room_name = serializers.CharField(allow_null=True)
    # #6097: False for a room outside a game master's grant, whose page they cannot read.
    can_open = serializers.BooleanField()
    kind = serializers.CharField()
    is_open = serializers.BooleanField()
    # #6300: blank for an ordinary exit; with a level, the exit is secret.
    search_level = serializers.IntegerField(allow_null=True)
    aliases = serializers.ListField(child=serializers.CharField())
    # #3860: no exit leads back; the document's chip carries a one-way tag.
    one_way = serializers.BooleanField()


class WorldBuilderComfortAxisSerializer(serializers.Serializer):
    key = serializers.CharField()
    pressure = serializers.IntegerField()
    mitigation = serializers.IntegerField()
    net = serializers.IntegerField()
    sheltered = serializers.BooleanField()


class WorldBuilderComfortSerializer(serializers.Serializer):
    level = serializers.IntegerField()
    points = serializers.IntegerField()
    amenity = serializers.IntegerField()
    axes = WorldBuilderComfortAxisSerializer(many=True)


class WorldBuilderAmbientConditionSerializer(serializers.Serializer):
    """One AmbientEmoteCondition leaf, nested in a room-detail ambient line (#3477)."""

    id = serializers.IntegerField()
    condition_type = serializers.CharField()
    label = serializers.CharField()


class WorldBuilderAmbientLineSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    arriver_body = serializers.CharField(allow_blank=True)
    bystander_body = serializers.CharField(allow_blank=True)
    conditions = WorldBuilderAmbientConditionSerializer(many=True)


class WorldBuilderAmbientEmitSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    key = serializers.CharField(allow_blank=True)
    text = serializers.CharField()
    gate_stat_key = serializers.CharField(allow_blank=True)
    gate_min = serializers.IntegerField(allow_null=True)
    gate_max = serializers.IntegerField(allow_null=True)


class WorldBuilderIdNameSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    name = serializers.CharField()


class WorldBuilderChoiceSerializer(serializers.Serializer):
    """One TextChoices member as a pick-list row (#3534 — fame tiers)."""

    value = serializers.CharField()
    label = serializers.CharField()


class WorldBuilderResonanceReadingSerializer(serializers.Serializer):
    """One resolved cascade resonance at a room or area (#3534 — the Resonance panel)."""

    name = serializers.CharField()
    affinity = serializers.CharField(allow_null=True)
    magnitude = serializers.IntegerField()


class WorldBuilderGrantSerializer(serializers.Serializer):
    """One of the caller's own AreaBuildGrants, with its budget usage (#3534)."""

    area_id = serializers.IntegerField()
    area_name = serializers.CharField()
    area_level = serializers.IntegerField()
    max_level = serializers.IntegerField()
    room_budget = serializers.IntegerField(allow_null=True)
    rooms_used = serializers.IntegerField()


class WorldBuilderGrantsSerializer(serializers.Serializer):
    """The caller's warrant shape: staff (implicit world-wide) or their grants (#3534)."""

    is_staff = serializers.BooleanField()
    grants = WorldBuilderGrantSerializer(many=True)


class WorldBuilderCatalogsSerializer(serializers.Serializer):
    """Panel pick-lists (#3269; condition-editor refs #3534)."""

    species = WorldBuilderIdNameSerializer(many=True)
    resonances = WorldBuilderIdNameSerializer(many=True)
    distinctions = WorldBuilderIdNameSerializer(many=True)
    fame_tiers = WorldBuilderChoiceSerializer(many=True)
    realms = serializers.ListField(child=serializers.CharField())
    climates = serializers.ListField(child=serializers.CharField())
    seasons = serializers.ListField(child=serializers.CharField())
    phases = serializers.ListField(child=serializers.CharField())
    cities = WorldBuilderIdNameSerializer(many=True)
    societies = serializers.ListField(child=serializers.CharField())
    permit_options = serializers.ListField(child=serializers.CharField())
    feature_kinds = serializers.ListField(child=serializers.CharField())
    npc_roles = serializers.ListField(child=serializers.CharField())
    blueprints = serializers.ListField(child=serializers.CharField())
    size_tiers = serializers.ListField(child=serializers.CharField())
    starting_areas = WorldBuilderIdNameSerializer(many=True)
    beginnings = WorldBuilderIdNameSerializer(many=True)


class WorldBuilderBreadcrumbSerializer(serializers.Serializer):
    """One ancestor link in the area hierarchy chain (#3283)."""

    id = serializers.IntegerField()
    name = serializers.CharField()
    # The numeric AreaLevel travels with its label so the Atlas crumb can offer
    # "insert a level between these two" only where a level actually fits, and
    # the parent-local grid position so the inserted level can take this node's
    # place on its parent's map.
    level = serializers.IntegerField()
    level_display = serializers.CharField()
    grid_x = serializers.IntegerField(allow_null=True)
    grid_y = serializers.IntegerField(allow_null=True)


class WorldBuilderRoomDescVariantSerializer(serializers.Serializer):
    """One authored season/phase description variant (#3291)."""

    id = serializers.IntegerField()
    season = serializers.CharField(allow_null=True)
    phase = serializers.CharField(allow_null=True)
    description = serializers.CharField()


class WorldBuilderRoomSerializer(serializers.Serializer):
    """One RoomProfile in the staff area-manager payload (#2449).

    Unlike the owner-facing ``buildings.ManagerRoomSerializer``, this has no
    ownership gate (staff-only read) and includes private rooms plus
    staff-only bookkeeping (``fixture_key``, ``origin``, ``occupant_count``).
    """

    id = serializers.IntegerField()
    name = serializers.CharField()
    description = serializers.CharField(allow_blank=True)
    is_public = serializers.BooleanField()
    is_social_hub = serializers.BooleanField()
    is_outdoor = serializers.BooleanField()
    enclosure = serializers.CharField()
    size_name = serializers.CharField(allow_null=True)
    grid_x = serializers.IntegerField(allow_null=True)
    grid_y = serializers.IntegerField(allow_null=True)
    floor = serializers.IntegerField()
    fixture_key = serializers.CharField(allow_null=True)
    origin = serializers.CharField()
    exported_at = serializers.DateTimeField(allow_null=True)
    # #3477 — null means unpublished/WIP: not enterable, exits hidden from
    # non-story-runners, until staff_publish_room stamps it.
    published_at = serializers.DateTimeField(allow_null=True)
    needs_prose = serializers.BooleanField()
    # #3477 — most-specific-wins art cascade (room thumbnail, else area chain);
    # see world.locations.services.resolve_area_art.
    art_url = serializers.CharField(allow_null=True)
    stats = WorldBuilderRoomStatSerializer(many=True)
    area_id = serializers.IntegerField(allow_null=True)
    size_units = serializers.IntegerField(allow_null=True)
    default_blueprint = serializers.CharField(allow_null=True)
    places = WorldBuilderPlaceSerializer(many=True)
    feature = WorldBuilderRoomFeatureSerializer(allow_null=True)
    functionaries = serializers.ListField(child=serializers.CharField())
    ambient_counts = WorldBuilderAmbientCountsSerializer()
    travel_hub = WorldBuilderTravelHubSerializer(allow_null=True)
    starting_bindings = serializers.ListField(child=serializers.CharField())
    occupant_count = serializers.IntegerField()
    clues = WorldBuilderRoomClueSerializer(many=True)
    clue_triggers = WorldBuilderClueTriggerSerializer(many=True)
    portal_anchors = WorldBuilderPortalAnchorSerializer(many=True)
    desc_variants = WorldBuilderRoomDescVariantSerializer(many=True)


class WorldBuilderExitSerializer(serializers.Serializer):
    """One directed exit in the staff area-manager payload (#2449).

    ``to_area_id`` is null when the destination has no RoomProfile (or no
    destination at all) — a cross-area exit is otherwise a normal row here,
    the canvas renders the far end as an edge-of-view marker.
    """

    id = serializers.IntegerField()
    name = serializers.CharField()
    from_room_id = serializers.IntegerField()
    to_room_id = serializers.IntegerField(allow_null=True)
    to_room_name = serializers.CharField(allow_null=True)
    # #3860: no exit leads back from the destination; a staff-minted one-way link.
    one_way = serializers.BooleanField()
    to_area_id = serializers.IntegerField(allow_null=True)


class WorldBuilderRoomDetailSerializer(serializers.Serializer):
    """Selection-time room detail (#3269): exit profiles + comfort breakdown."""

    id = serializers.IntegerField()
    room = WorldBuilderRoomSerializer()
    catalogs = WorldBuilderCatalogsSerializer()
    breadcrumb = WorldBuilderBreadcrumbSerializer(many=True)
    exits = WorldBuilderExitDetailSerializer(many=True)
    comfort = WorldBuilderComfortSerializer()
    ambient_lines = WorldBuilderAmbientLineSerializer(many=True)
    ambient_emits = WorldBuilderAmbientEmitSerializer(many=True)
    resonances = WorldBuilderResonanceReadingSerializer(many=True)
    dominant_affinity = serializers.CharField(allow_null=True)


class CityMapAreaSerializer(serializers.Serializer):
    """One area drawn on a city's map, and what its color comes from (#6002).

    ``map_color`` is set by hand and wins. ``owner_color`` is the owning organization's main
    color, blank when it has none or nobody owns the land.
    """

    id = serializers.IntegerField()
    name = serializers.CharField()
    level = serializers.IntegerField()
    parent_id = serializers.IntegerField(allow_null=True)
    map_color = serializers.CharField(allow_blank=True)
    owner_color = serializers.CharField(allow_blank=True)


class CityMapRoomSerializer(serializers.Serializer):
    """One room on a city's map. ``x``/``y`` are null until it is placed; north is +y.

    ``leads_off`` names the directions whose exits leave the map: into a building, or beyond.
    ``inside_id`` is the square a room with none of its own is inside (#6095).
    """

    id = serializers.IntegerField()
    name = serializers.CharField()
    area_id = serializers.IntegerField()
    x = serializers.IntegerField(allow_null=True)
    y = serializers.IntegerField(allow_null=True)
    floor = serializers.IntegerField()
    published = serializers.BooleanField()
    leads_off = serializers.ListField(child=serializers.CharField())
    inside_id = serializers.IntegerField(allow_null=True)


class CityMapExitSerializer(serializers.Serializer):
    """One exit between two rooms of the same city's map."""

    id = serializers.IntegerField()
    name = serializers.CharField()
    from_room_id = serializers.IntegerField()
    to_room_id = serializers.IntegerField()


class CityMapDoorSerializer(serializers.Serializer):
    """A building off a square, or off a room inside it; it takes no square of its own."""

    room_id = serializers.IntegerField()
    area_id = serializers.IntegerField()
    name = serializers.CharField()


class CityMapBuildingSerializer(serializers.Serializer):
    """A building no street room opens into yet."""

    id = serializers.IntegerField()
    name = serializers.CharField()


class CityMapSerializer(serializers.Serializer):
    """A whole city as one map (#6002): ``world.areas.city_map.city_map_payload``."""

    areas = CityMapAreaSerializer(many=True)
    rooms = CityMapRoomSerializer(many=True)
    exits = CityMapExitSerializer(many=True)
    doors = CityMapDoorSerializer(many=True)
    loose_buildings = CityMapBuildingSerializer(many=True)


class PlayerMapRoomSerializer(serializers.Serializer):
    """A street room as players see it on the map: its name and its square, no description."""

    id = serializers.IntegerField()
    name = serializers.CharField()
    area_id = serializers.IntegerField()
    x = serializers.IntegerField()
    y = serializers.IntegerField()
    floor = serializers.IntegerField()


class PlayerMapInsideSerializer(serializers.Serializer):
    """A public room inside a street's square (#6095); ``room_id`` is the street."""

    room_id = serializers.IntegerField()
    id = serializers.IntegerField()
    name = serializers.CharField()


class PlayerMapBuildingSerializer(serializers.Serializer):
    """A public building off a street room, and the rooms in it that are open to all."""

    room_id = serializers.IntegerField()
    area_id = serializers.IntegerField()
    name = serializers.CharField()
    rooms = WorldBuilderIdNameSerializer(many=True)


class PlayerMapSerializer(serializers.Serializer):
    """A city's map for players (#6062): ``world.areas.city_map.player_map_payload``."""

    areas = CityMapAreaSerializer(many=True)
    rooms = PlayerMapRoomSerializer(many=True)
    exits = CityMapExitSerializer(many=True)
    inside = PlayerMapInsideSerializer(many=True)
    buildings = PlayerMapBuildingSerializer(many=True)


class WorldBuilderAreaManagerSerializer(serializers.Serializer):
    """The full staff-only area-manager payload: area header + rooms + exits."""

    area = WorldBuilderAreaSerializer()
    catalogs = WorldBuilderCatalogsSerializer()
    breadcrumb = WorldBuilderBreadcrumbSerializer(many=True)
    rooms = WorldBuilderRoomSerializer(many=True)
    resonances = WorldBuilderResonanceReadingSerializer(many=True)
    exits = WorldBuilderExitSerializer(many=True)
