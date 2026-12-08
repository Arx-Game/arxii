"""FilterSet classes for covenants API."""

from django.db.models import QuerySet
import django_filters

from world.character_sheets.models import CharacterSheet
from world.covenants.models import (
    CharacterCovenantRole,
    Covenant,
    CovenantRank,
    CovenantRite,
    CovenantRole,
)
from world.covenants.serializers import member_sheet_id


class CovenantRoleFilter(django_filters.FilterSet):
    """Filter covenant roles by covenant type and parent role.

    ``parent_role`` lets the promotion UI fetch a role's sub-roles directly,
    e.g. ``?parent_role=<id>`` returns the woven-resonance sub-roles a member
    of that parent role may be promoted into.
    """

    class Meta:
        model = CovenantRole
        fields = ["covenant_type", "parent_role"]


class CharacterCovenantRoleFilter(django_filters.FilterSet):
    """Filter character covenant role assignments."""

    character_sheet = django_filters.ModelChoiceFilter(
        queryset=CharacterSheet.objects.all(), method="filter_character_sheet"
    )
    is_active = django_filters.BooleanFilter(
        field_name="left_at",
        lookup_expr="isnull",
        help_text="True returns active assignments only; False returns ended only.",
    )

    class Meta:
        model = CharacterCovenantRole
        fields = ["character_sheet", "covenant", "covenant_role", "is_active"]

    def filter_character_sheet(
        self,
        queryset: QuerySet[CharacterCovenantRole],
        name: str,
        value: CharacterSheet,
    ) -> QuerySet[CharacterCovenantRole]:
        """A sheet number finds the vows this viewer may link to it (#5403).

        The rows are the ones whose payload would carry that number: asking by number never
        gathers a vow sworn under a face the viewer has not tied to the character.
        """
        rows = queryset.filter(character_sheet=value)
        unlinked = [row.pk for row in rows if member_sheet_id(self.request, row) is None]
        return rows.exclude(pk__in=unlinked)


class CovenantFilter(django_filters.FilterSet):
    """Filter covenants by type and lifecycle state."""

    is_active = django_filters.BooleanFilter(method="filter_is_active")

    class Meta:
        model = Covenant
        fields = ["covenant_type", "is_active"]

    def filter_is_active(
        self, queryset: QuerySet[Covenant], name: str, value: bool
    ) -> QuerySet[Covenant]:
        if value is True:
            return queryset.filter(dissolved_at__isnull=True)
        if value is False:
            return queryset.filter(dissolved_at__isnull=False)
        return queryset


class CovenantRiteFilter(django_filters.FilterSet):
    """Filter covenant rites by covenant type."""

    class Meta:
        model = CovenantRite
        fields = ["covenant_type"]


class CovenantRankFilter(django_filters.FilterSet):
    """Filter covenant ranks by covenant and capability flags."""

    class Meta:
        model = CovenantRank
        fields = ["covenant", "can_invite", "can_kick", "can_manage_ranks"]
