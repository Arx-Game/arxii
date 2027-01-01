"""Kinship serializers (#2062): Family + the viewer-aware tree payload.

The tree endpoint serializes ``family_tree_for``'s payload — nodes and typed
edges the requesting viewer is allowed to see (public record + truths they
know) — never raw graph rows.
"""

from django.core.exceptions import ObjectDoesNotExist
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from core.text import authored_text_or_blank
from world.roster.constants import RelationshipType
from world.roster.models import Family, FamilyKind, KinSlotPool, Kinsperson
from world.societies.serializers import OrganizationShopWindowSerializer


class FamilyKindSerializer(serializers.ModelSerializer):
    """Serializer for a family's authored kind (#3617)."""

    class Meta:
        model = FamilyKind
        fields = ["id", "name", "styles_as_house"]
        read_only_fields = fields


class FamilySerializer(serializers.ModelSerializer):
    # How the family is doing (#4060 slice 4): its domains' prosperity, else its
    # businesses' standing, else null; batched by the list view (``standing_by_family``).
    standing = serializers.SerializerMethodField()

    """Serializer for family selection and display."""

    kind = FamilyKindSerializer(read_only=True)
    born_particle = serializers.SerializerMethodField(
        help_text="Nobiliary particle a born member wears (#3261); '' when none."
    )
    taken_in_particle = serializers.SerializerMethodField(
        help_text="Particle a married/adopted/legitimized member wears; '' when none."
    )
    inherited = serializers.SerializerMethodField(
        help_text="Facets/features/liege a house materialized on this family carries (#3648)."
    )
    has_open_seat = serializers.SerializerMethodField(
        help_text=(
            "Whether a new character can still be seated here: an unclaimed open seat "
            "or a pool with openings left (#5130)."
        )
    )
    available_characters = serializers.SerializerMethodField(
        help_text=(
            "How many new characters can still be seated here: unclaimed open seats plus "
            "the places left in its pools, less what other applications hold (#6163)."
        )
    )
    house_description = serializers.SerializerMethodField(
        help_text=(
            "The long description of the house rooted in this family; '' when there is "
            "no house, no text, or a placeholder (#6163)."
        )
    )

    class Meta:
        model = Family
        fields = [
            "id",
            "name",
            "kind",
            "influence",
            "description",
            "is_playable",
            "origin_realm",
            "born_particle",
            "taken_in_particle",
            "inherited",
            "standing",
            "has_open_seat",
            "available_characters",
            "house_description",
        ]
        read_only_fields = ["id"]

    def get_born_particle(self, obj: Family) -> str:
        """The born form: the list view's batched pair, else a direct resolve.

        Same shape as ``get_inherited`` below. ``FamilyViewSet.list()`` puts
        ``particles_by_family`` (three flat queries for the whole response)
        in context; a family the grouping omits is housed nowhere, which is
        the blank particle. Nested single-object use (e.g.
        ``FamilyTreeSerializer.family``) never provides the key and falls
        back to ``resolve_particle``, a bounded handful of queries for one
        row rather than a loop.
        """
        grouping = self.context.get("particles_by_family")
        if grouping is not None:
            particles = grouping.get(obj.id)
            return particles.born if particles is not None else ""
        from world.societies.houses.services import resolve_particle  # noqa: PLC0415

        return resolve_particle(obj)

    def get_taken_in_particle(self, obj: Family) -> str:
        grouping = self.context.get("particles_by_family")
        if grouping is not None:
            particles = grouping.get(obj.id)
            return particles.taken_in if particles is not None else ""
        from world.societies.houses.services import resolve_particle  # noqa: PLC0415

        return resolve_particle(obj, taken_in=True)

    @extend_schema_field(serializers.DictField())
    def get_inherited(self, obj: Family) -> dict:
        """Prefer the list view's batched grouping; fall back to a direct query.

        ``FamilyViewSet.list()`` passes ``inherited_by_family`` (four flat
        queries for the whole response) into context. Nested usage (e.g.
        ``FamilyTreeSerializer.family``) never provides that key, since it is
        one object, not a list - a direct lookup there is a bounded handful of
        queries, not a loop.
        """
        grouping = self.context.get("inherited_by_family")
        if grouping is not None:
            return grouping.get(obj.id, {"facets": [], "features": [], "liege_name": ""})
        from world.societies.houses.almanach_reads import facet_payload  # noqa: PLC0415
        from world.societies.houses.services import house_for_family  # noqa: PLC0415

        org = house_for_family(obj)
        if org is None:
            return {"facets": [], "features": [], "liege_name": ""}
        try:
            liege = org.fealty
        except ObjectDoesNotExist:
            liege = None
        return {
            "facets": [
                facet_payload(facet)
                for facet in org.facets.select_related("definition", "option", "option__being")
            ],
            "features": [
                {
                    "name": s.feature.name,
                    "slug": s.feature.slug,
                    "description": s.feature.description,
                }
                for s in org.features.select_related("feature")
            ],
            "liege_name": liege.liege.name if liege is not None else "",
        }

    def get_has_open_seat(self, obj: Family) -> bool:
        """Whether the family's count of available characters is above zero."""
        return self.get_available_characters(obj) > 0

    def get_available_characters(self, obj: Family) -> int:
        """The list view's batched counts (``available_by_family``), else one lookup.

        The lookup leaves out what other live applications hold against the viewer
        (#6162) when there is a request to name one; with none it holds nothing back.
        """
        counts = self.context.get("available_by_family")
        if counts is None:
            from world.character_creation.holds import held_against  # noqa: PLC0415
            from world.roster.services.kinship import (  # noqa: PLC0415
                available_characters_by_family,
            )

            request = self.context.get("request")
            held = held_against(request.user) if request else None
            counts = available_characters_by_family([obj.id], held=held)
        return counts.get(obj.id, 0)

    def get_house_description(self, obj: Family) -> str:
        """The list view's batched texts (``house_description_by_family``), else one lookup."""
        texts = self.context.get("house_description_by_family")
        if texts is not None:
            return texts.get(obj.id, "")
        from world.societies.houses.services import house_for_family  # noqa: PLC0415

        house = house_for_family(obj)
        return authored_text_or_blank(house.description) if house is not None else ""

    def get_standing(self, obj) -> int | None:
        by_family = self.context.get("standing_by_family")
        if by_family is not None:
            return by_family.get(obj.pk)
        from world.societies.houses.services import family_standing  # noqa: PLC0415

        return family_standing(obj)


class KinspersonNodeSerializer(serializers.Serializer):
    """One visible node in a family tree payload."""

    id = serializers.IntegerField()
    name = serializers.CharField()
    tier = serializers.CharField()
    family_id = serializers.IntegerField(allow_null=True)
    is_deceased = serializers.BooleanField()
    # The public record's two further facts (#4239): whereabouts unknown, and
    # what the record says of a death, true or not. Both are public by nature.
    is_missing = serializers.BooleanField()
    obituary = serializers.CharField(allow_blank=True)
    is_appable = serializers.BooleanField()
    # CharacterSheet pk this node is bound to, or null for an unplayed NPC
    # (#3003 Task 8): the tree's own ``id`` is a Kinsperson pk, a different id
    # space from the relationship endpoint's ``a``/``b`` — a viewer needs this
    # to query relatedness for a node without conflating the two spaces.
    sheet_id = serializers.IntegerField(allow_null=True)
    # RosterEntry pk for a sheet-bound node that has one, else null (#4210):
    # the id the sheet route ``/characters/:id`` takes, which is neither the
    # Kinsperson pk above nor ``sheet_id`` — a third id space, stamped by the
    # tree builders so a client links a kinsperson to their sheet without
    # guessing.
    roster_entry_id = serializers.IntegerField(allow_null=True)
    # The two names a kin surface prints (#4209, ADR-0218 grammar): the
    # full-formal composed name for the roll and the selected entry, and the
    # tree form (first name alone for a person of this family, plus the née
    # family when taken in; first + particle + own family for anyone else)
    # for the graphic. ``name`` stays the bare node name.
    full_name = serializers.CharField()
    short_name = serializers.CharField()
    gender = serializers.CharField(allow_blank=True)
    age = serializers.IntegerField(allow_null=True)
    description = serializers.CharField(allow_blank=True)


class ParentageEdgeSerializer(serializers.Serializer):
    """One visible parentage edge in a family tree payload."""

    child_id = serializers.IntegerField()
    parent_id = serializers.IntegerField()
    kind = serializers.CharField()
    is_true = serializers.BooleanField()
    via_secret = serializers.BooleanField()


class UnionEdgeSerializer(serializers.Serializer):
    """One visible union in a family tree payload."""

    id = serializers.IntegerField()
    kind = serializers.CharField()
    member_ids = serializers.ListField(child=serializers.IntegerField())
    ended = serializers.BooleanField()
    confers_wedlock = serializers.BooleanField()


class FamilyTreeSerializer(serializers.Serializer):
    """Viewer-aware graph payload for GET /api/roster/families/{id}/tree/.

    ``family`` is null for an ego-centric payload (``kin_tree_for_sheet``'s
    familyless branch) — a character with no house can still have kin.
    """

    family = FamilySerializer(allow_null=True)
    # The house rooted in the family as a gate shows it (#4209): the realm hub's
    # shape, so nothing members-only can ride along; null for a family with no
    # organization and for the ego-centric payload.
    house = OrganizationShopWindowSerializer(allow_null=True)
    # The realm the page reads under: the house's realm, else the family's
    # origin realm, else blank.
    realm_name = serializers.CharField(allow_blank=True)
    nodes = KinspersonNodeSerializer(many=True)
    parentage = ParentageEdgeSerializer(many=True)
    unions = UnionEdgeSerializer(many=True)


class KinRelationshipQuerySerializer(serializers.Serializer):
    """Query params for GET /api/roster/kin/relationship/ (#3003).

    ``a``/``b`` are character ids (``CharacterSheet`` pks) — validated here,
    never read off ``request.query_params`` directly in the view.
    """

    a = serializers.IntegerField(required=True)
    b = serializers.IntegerField(required=True)


class KinRelationshipSerializer(serializers.Serializer):
    """Response for GET /api/roster/kin/relationship/ (#3003).

    ``label`` is a viewer-derived ``RelationshipType`` value, or null when
    the two people have no visible relationship (including a hidden one the
    viewer has not learned).
    """

    label = serializers.ChoiceField(choices=RelationshipType.choices, allow_null=True)


class KinSlotSerializer(serializers.ModelSerializer):
    """An open appable position (CG slot browser)."""

    allowed_genders = serializers.SlugRelatedField(
        many=True, read_only=True, slug_field="display_name"
    )

    class Meta:
        model = Kinsperson
        fields = [
            "id",
            "name",
            "name_locked",
            "description",
            "age_min",
            "age_max",
            "allowed_genders",
            "family",
        ]
        read_only_fields = fields


class OpenSeatSerializer(KinSlotSerializer):
    """An open seat as the seat browser lists it: the slot plus what it is to
    the head of the house (#5130).

    ``head_relation`` is read from the view's ``head_relations`` context (person
    pk to a ``RelationshipType`` value or ``KIN_AT_A_REMOVE``, public record
    only); null when the house has no head on record or the seat is no known
    relation of theirs.
    """

    head_relation = serializers.SerializerMethodField()

    class Meta(KinSlotSerializer.Meta):
        fields = [*KinSlotSerializer.Meta.fields, "head_relation"]
        read_only_fields = fields

    @extend_schema_field(serializers.CharField(allow_null=True))
    def get_head_relation(self, obj: Kinsperson) -> str | None:
        return self.context.get("head_relations", {}).get(obj.pk)


class KinSlotPoolSerializer(serializers.ModelSerializer):
    """An open slot pool (CG slot browser)."""

    allowed_genders = serializers.SlugRelatedField(
        many=True, read_only=True, slug_field="display_name"
    )
    parent_names = serializers.SerializerMethodField()
    # The places left for the viewer: other live applications' picks are taken off
    # when the view passes their hold set as ``held`` (#6162).
    count_remaining = serializers.SerializerMethodField()

    class Meta:
        model = KinSlotPool
        fields = [
            "id",
            "family",
            "description",
            "count_remaining",
            "age_min",
            "age_max",
            "allowed_genders",
            "parent_names",
        ]
        read_only_fields = fields

    def get_parent_names(self, obj: KinSlotPool) -> list[str]:
        return [p.display_name for p in obj.parents.all()]

    def get_count_remaining(self, obj: KinSlotPool) -> int:
        held = self.context.get("held")
        return held.pool_room(obj) if held is not None else obj.count_remaining
