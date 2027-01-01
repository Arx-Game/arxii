"""DRF serializers for the Almanach de Catenys API (#3983).

Mirrors ``world.societies.houses.almanach_reads``: ``LadderRow``/``LadderPayload``
are dataclasses so their fields are declared explicitly; ``HouseDocument``'s
sections are already plain dicts/lists of dicts (built once in the read layer)
so those ride ``DictField``/``ListField(child=DictField())`` rather than
re-declaring every key — except ``house``, which gets its own nested
serializer so the schema documents its keys (spec decision, #3983 Task 5).
"""

from __future__ import annotations

from rest_framework import serializers

from world.realms.models import Realm
from world.roster.models import Family, FamilyKind, Kinsperson, UnionKind
from world.societies.houses.almanach_reads import unclaimed_counts_by_realm
from world.societies.houses.constants import TitleTier
from world.societies.houses.models import (
    HoldingKind,
    HouseTemplate,
    LandShape,
    RegionalEvent,
    RegionalEventKind,
    Title,
)
from world.societies.models import Organization


def _full_unclaimed_by_tier(counts: dict[str, int]) -> dict[str, int]:
    """Zero-fill every ladder tier (``almanach_reads`` only emits a key for
    a tier with at least one unclaimed rung) — the API's per-tier summary
    always has all six columns, never a missing key for "none unclaimed"."""
    return {tier: counts.get(tier, 0) for tier in TitleTier.values}


class LadderRowSerializer(serializers.Serializer):
    """One rung of the realm ladder (mirrors ``almanach_reads.LadderRow``)."""

    title_id = serializers.IntegerField()
    name = serializers.SerializerMethodField()
    is_defined = serializers.BooleanField()
    tier = serializers.CharField()
    level = serializers.IntegerField()
    parent_title_id = serializers.IntegerField(allow_null=True)
    house_id = serializers.IntegerField(allow_null=True)
    house_name = serializers.CharField(allow_blank=True)
    state = serializers.CharField()
    is_seat_of = serializers.CharField(allow_blank=True)
    sworn_to = serializers.CharField(allow_blank=True)
    sworn_to_house_id = serializers.IntegerField(allow_null=True)
    sworn_to_title_id = serializers.IntegerField(allow_null=True)
    demesne = serializers.IntegerField()
    vassals = serializers.IntegerField()
    population = serializers.IntegerField()
    claimable = serializers.BooleanField()
    seat_domain_id = serializers.IntegerField(allow_null=True)
    comes_with = serializers.CharField(allow_blank=True)
    chain_top_id = serializers.IntegerField()
    claimant_name = serializers.CharField(allow_blank=True)
    family_id = serializers.IntegerField(
        allow_null=True, help_text="The holding house's family, null for none (#6163)."
    )
    land_line = serializers.CharField(
        allow_blank=True,
        help_text="The land's short line (its area's description); '' for none (#6163).",
    )
    land_text = serializers.CharField(
        allow_blank=True,
        help_text="The land's long text (its domain's description); '' for none (#6163).",
    )

    def get_name(self, obj) -> str:
        """The dataclass keeps the raw (possibly empty) name; the API
        renders an undefined rung's name as "Undefined" for display."""
        return obj.name if obj.is_defined else "Undefined"


class LadderPayloadSerializer(serializers.Serializer):
    """A realm's whole ladder (mirrors ``almanach_reads.LadderPayload``)."""

    rows = LadderRowSerializer(many=True)
    unclaimed_by_tier = serializers.SerializerMethodField()

    def get_unclaimed_by_tier(self, obj) -> dict[str, int]:
        return _full_unclaimed_by_tier(obj.unclaimed_by_tier)


class AlmanachRealmListSerializer(serializers.ListSerializer):
    """Load unclaimed counts for the realms on this page before serializing rows."""

    def to_representation(self, data):
        realms = list(data)
        self.context["unclaimed_by_realm"] = unclaimed_counts_by_realm(
            [realm.pk for realm in realms]
        )
        return super().to_representation(realms)


class AlmanachRealmSerializer(serializers.ModelSerializer):
    """A realm as the Almanach's realm picker lists it, plus its unclaimed counts."""

    unclaimed_by_tier = serializers.SerializerMethodField()

    class Meta:
        model = Realm
        fields = ["id", "name", "formal_name", "default_tithe_pct", "unclaimed_by_tier"]
        list_serializer_class = AlmanachRealmListSerializer

    def get_unclaimed_by_tier(self, obj: Realm) -> dict[str, int]:
        counts_by_realm = self.context.get("unclaimed_by_realm")
        if counts_by_realm is None:
            counts_by_realm = unclaimed_counts_by_realm([obj.pk])
        return _full_unclaimed_by_tier(counts_by_realm.get(obj.pk, {}))


class AlmanachHouseSummarySerializer(serializers.ModelSerializer):
    """A house row in the Almanach's house list/detail (not the document).

    ``family_id`` (nullable, read-only — the raw FK column,
    ``Organization.family_id``, needs no join) is what a "born into" picker
    needs for ``almanach_edit_kin``'s ``born_into_family_id`` kwarg — that
    kwarg takes a ``Family`` pk, never this row's own ``Organization`` id,
    and this is the only house-summary surface the Almanach exposes for a
    house pick (#3983 Task 10 fold-in).
    """

    family_id = serializers.IntegerField(read_only=True, allow_null=True)

    class Meta:
        model = Organization
        fields = ["id", "name", "house_state", "published_at", "family_id"]


class AlmanachSuccessionLawSerializer(serializers.Serializer):
    """``house.default_succession_law`` on the document (mirrors
    ``almanach_reads._house_payload``'s ``law_payload``)."""

    name = serializers.CharField()
    codex_entry_id = serializers.IntegerField(allow_null=True)


class AlmanachHouseFacetSerializer(serializers.Serializer):
    """One picked facet (mirrors ``almanach_reads.facet_payload``): ``being_name``
    is the god or totem the answer is (#4205), ``target_entry_id`` the one Codex
    entry it opens."""

    definition = serializers.CharField()
    definition_id = serializers.IntegerField()
    option = serializers.CharField()
    option_id = serializers.IntegerField()
    description = serializers.CharField(allow_blank=True)
    being_name = serializers.CharField(allow_blank=True)
    target_entry_id = serializers.IntegerField(allow_null=True)


class AlmanachCharterOptionSerializer(serializers.Serializer):
    """One answer a staff house may pick (#5064; mirrors
    ``almanach_reads.charter_questions_for_house``). On the patron question the
    answers are gods and ``id`` is the god's (#5110)."""

    id = serializers.IntegerField()
    name = serializers.CharField()
    description = serializers.CharField(allow_blank=True)
    target_entry_id = serializers.IntegerField(allow_null=True)


class AlmanachCharterQuestionSerializer(serializers.Serializer):
    """A charter question of the house's realm with its active options (#5064):
    what the House chapter's picker offers."""

    id = serializers.IntegerField()
    name = serializers.CharField()
    prompt = serializers.CharField(allow_blank=True)
    min_picks = serializers.IntegerField()
    max_picks = serializers.IntegerField()
    sets_patron = serializers.BooleanField()
    options = AlmanachCharterOptionSerializer(many=True)


class AlmanachHousePatronSerializer(serializers.Serializer):
    """The house's patron, the god by its own name (#4205, #5110; mirrors
    ``almanach_reads.patron_payload``)."""

    being_id = serializers.IntegerField()
    being_name = serializers.CharField()
    codex_entry_id = serializers.IntegerField(allow_null=True)


class AlmanachHouseFeatureSerializer(serializers.Serializer):
    name = serializers.CharField()
    slug = serializers.CharField()
    description = serializers.CharField(allow_blank=True)


class AlmanachHouseOfficeSerializer(serializers.Serializer):
    slug = serializers.CharField()
    title = serializers.CharField()
    holder_name = serializers.CharField(allow_blank=True)


class AlmanachHouseObservanceSerializer(serializers.Serializer):
    """A house's day of remembrance on the document (#4206). ``when`` is the
    game's one IC date spelling (``format_ic_month_day``); the month and day
    ride beside it so the chapter can edit the row."""

    ic_month = serializers.IntegerField()
    ic_day = serializers.IntegerField()
    name = serializers.CharField()
    lore = serializers.CharField(allow_blank=True)
    when = serializers.CharField()


class RealmCharterParticleSerializer(serializers.Serializer):
    """Mirrors ``almanach_reads.charter_for_realm``'s ``particle`` dict."""

    # the house document's ``particle`` (``_particle_payload``) has the same shape

    born = serializers.CharField(allow_blank=True)
    taken_in = serializers.CharField(allow_blank=True)


class AlmanachHouseDocumentHouseSerializer(serializers.Serializer):
    """The document's ``house`` section (mirrors ``_house_payload``) — the
    only section given its own nested serializer, per the #3983 Task 5
    decision, so the schema documents its keys instead of a bare dict."""

    id = serializers.IntegerField()
    name = serializers.CharField()
    description = serializers.CharField(allow_blank=True)
    words = serializers.CharField(allow_blank=True)
    colors = serializers.CharField(allow_blank=True)
    primary_color = serializers.CharField(allow_blank=True)
    secondary_color = serializers.CharField(allow_blank=True)
    sigil_description = serializers.CharField(allow_blank=True)
    house_state = serializers.CharField()
    published_at = serializers.DateTimeField(allow_null=True)
    particle = RealmCharterParticleSerializer()
    default_succession_law = AlmanachSuccessionLawSerializer(allow_null=True)
    patron = AlmanachHousePatronSerializer(allow_null=True)
    facets = AlmanachHouseFacetSerializer(many=True)
    charter_questions = AlmanachCharterQuestionSerializer(many=True)
    features = AlmanachHouseFeatureSerializer(many=True)
    offices = AlmanachHouseOfficeSerializer(many=True)
    observances = AlmanachHouseObservanceSerializer(many=True)


class HouseDocumentSerializer(serializers.Serializer):
    """The Almanach house document (mirrors ``almanach_reads.HouseDocument``).

    ``family``/``household``/``realm``/``lands``/``estate`` are already
    plain dicts/lists of dicts in the read layer, so they ride
    ``DictField``/``ListField(child=DictField())`` rather than re-declaring
    every key here.
    """

    house = AlmanachHouseDocumentHouseSerializer()
    family = serializers.DictField()
    household = serializers.ListField(child=serializers.DictField())
    realm = serializers.DictField()
    lands = serializers.DictField()
    estate = serializers.ListField(child=serializers.DictField())
    # #4239: the chapters every family page carries. ``turf`` is null for a
    # house that holds none.
    books = serializers.DictField()
    forces = serializers.ListField(child=serializers.DictField())
    openings = serializers.DictField()
    turf = serializers.DictField(allow_null=True)


class LandShapeSerializer(serializers.ModelSerializer):
    class Meta:
        model = LandShape
        fields = ["id", "name", "description", "sort_order"]


class RealmCharterSerializer(serializers.Serializer):
    """The realm's charter defaults for the definer ladder (mirrors
    ``almanach_reads.RealmCharter``, #3983 Plan B Task 3); ``succession_law``
    reuses ``AlmanachSuccessionLawSerializer``'s ``{name, codex_entry_id}``
    shape, the same one the house document already renders."""

    succession_law = AlmanachSuccessionLawSerializer(allow_null=True)
    particle = RealmCharterParticleSerializer()
    quiddity_prompt = serializers.CharField(allow_blank=True)
    capital_name = serializers.CharField(allow_blank=True)


# ---------------------------------------------------------------------------
# #4239: every family, every person. The summary rows the new viewsets list
# and the document payloads ``almanach_pages`` builds (plain dicts and lists,
# so they ride DictField/ListField like the house document's sections).
# ---------------------------------------------------------------------------


class AlmanachPersonSummarySerializer(serializers.ModelSerializer):
    """A person row in the people list; the document is ``/document/``."""

    family_id = serializers.IntegerField(read_only=True, allow_null=True)
    sheet_id = serializers.IntegerField(read_only=True, allow_null=True)

    class Meta:
        model = Kinsperson
        fields = ["id", "name", "definition_tier", "family_id", "sheet_id", "is_appable"]


class AlmanachTitleSummarySerializer(serializers.ModelSerializer):
    """A title row in the titles list; the document is ``/document/``."""

    realm_id = serializers.IntegerField(read_only=True)
    house_id = serializers.IntegerField(read_only=True, allow_null=True)
    holder_id = serializers.IntegerField(read_only=True, allow_null=True)

    class Meta:
        model = Title
        fields = ["id", "name", "tier", "realm_id", "house_id", "holder_id", "is_claimable"]


class AlmanachFamilySummarySerializer(serializers.ModelSerializer):
    """A family row in the families list; the document is ``/document/``."""

    kind_name = serializers.CharField(source="kind.name", read_only=True)
    origin_realm_id = serializers.IntegerField(read_only=True, allow_null=True)

    class Meta:
        model = Family
        fields = ["id", "name", "kind_name", "origin_realm_id", "is_playable"]


class FrontRollsSerializer(serializers.Serializer):
    """Mirrors ``almanach_pages.FrontRolls``."""

    noble = serializers.ListField(child=serializers.DictField())
    crime = serializers.ListField(child=serializers.DictField())
    commoner = serializers.ListField(child=serializers.DictField())


class SearchHitSerializer(serializers.Serializer):
    """Mirrors ``almanach_pages.SearchHit``."""

    kind = serializers.CharField()
    id = serializers.IntegerField()
    name = serializers.CharField()
    sub = serializers.CharField(allow_blank=True)


class PersonDocumentSerializer(serializers.Serializer):
    """Mirrors ``almanach_pages.PersonDocument``."""

    person = serializers.DictField()
    family = serializers.DictField(allow_null=True)
    kin = serializers.ListField(child=serializers.DictField())
    house = serializers.DictField(allow_null=True)
    titles = serializers.ListField(child=serializers.DictField())
    sheet = serializers.DictField()
    memberships = serializers.ListField(child=serializers.DictField())
    record = serializers.DictField()


class RungDocumentSerializer(serializers.Serializer):
    """Mirrors ``almanach_pages.RungDocument``."""

    title = serializers.DictField()
    demesne = serializers.DictField(allow_null=True)
    holdings = serializers.ListField(child=serializers.DictField())
    books = serializers.DictField()
    forces = serializers.ListField(child=serializers.DictField())
    vassals = serializers.ListField(child=serializers.DictField())
    # #4983: Historical Charter (what it holds, who holds it), the claims, the way up.
    chartered_fiefs = serializers.ListField(child=serializers.DictField())
    chartered_by = serializers.ListField(child=serializers.DictField())
    claims = serializers.ListField(child=serializers.DictField())
    chain = serializers.ListField(child=serializers.DictField())
    # #5080: the open regional events over this rung's land.
    events = serializers.ListField(child=serializers.DictField())


class FamilyDocumentSerializer(serializers.Serializer):
    """Mirrors ``almanach_pages.FamilyDocument``."""

    family = serializers.DictField()
    organization_id = serializers.IntegerField(allow_null=True)
    tree = serializers.DictField()
    openings = serializers.DictField()


class AlmanachFamilyKindSerializer(serializers.ModelSerializer):
    """The family types Create Family offers (``FamilyKind`` rows, ADR-0268)."""

    class Meta:
        model = FamilyKind
        fields = ["id", "name", "styles_as_house", "sort_order"]


class AlmanachTemplateSerializer(serializers.ModelSerializer):
    """A Family Template (``HouseTemplate``): the recipe an organization is built from."""

    realm_id = serializers.IntegerField(read_only=True, allow_null=True)
    kind_id = serializers.IntegerField(read_only=True, allow_null=True)

    class Meta:
        model = HouseTemplate
        fields = ["id", "name", "realm_id", "kind_id", "tier", "founds_a_crew"]


class AlmanachUnionKindSerializer(serializers.ModelSerializer):
    """A union kind, for Add spouse."""

    realm_id = serializers.IntegerField(read_only=True, allow_null=True)

    class Meta:
        model = UnionKind
        fields = ["id", "name", "realm_id", "confers_wedlock"]


class AlmanachHoldingKindSerializer(serializers.ModelSerializer):
    """The holding catalog, for Add holding on a domain's page."""

    class Meta:
        model = HoldingKind
        fields = ["id", "name", "description", "site_kind", "requires_field"]


class AlmanachRegionalEventKindSerializer(serializers.ModelSerializer):
    """The authored disasters staff can open (#5080)."""

    class Meta:
        model = RegionalEventKind
        fields = [
            "id",
            "name",
            "description",
            "capacity_cut_pct",
            "prosperity_delta",
            "unrest_delta",
            "crisis_type_id",
        ]


class AlmanachRegionalEventSerializer(serializers.ModelSerializer):
    """One regional event (#5080): what the Atlas shades and the title page lists. The
    GM's ``note`` rides along because the whole viewset is staff-only."""

    kind = serializers.CharField(source="kind.name", read_only=True)
    kind_id = serializers.IntegerField(read_only=True)
    area_id = serializers.IntegerField(read_only=True)
    area = serializers.CharField(source="area.name", read_only=True)
    realm_id = serializers.IntegerField(source="area.realm_id", read_only=True, allow_null=True)

    class Meta:
        model = RegionalEvent
        fields = [
            "id",
            "kind",
            "kind_id",
            "area_id",
            "area",
            "realm_id",
            "severity_pct",
            "started_at",
            "ended_at",
            "note",
        ]
