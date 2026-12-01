"""Filters for the checks API."""

from __future__ import annotations

from django.db.models import Exists, OuterRef, Q, QuerySet
import django_filters

from world.checks.models import CheckType
from world.checks.outcome_models import ConsequenceOutcome
from world.scenes.constants import ScenePrivacyMode


def ephemeral_fight_rolls(**encounter_lookup: object) -> Q:
    """The rolls of fights fought in ephemeral scenes, which hang on no stored line.

    A roll of an ephemeral scene's row keeps its time and no link, so it is found by its
    roller having fought in the encounter and the roll falling inside the fight.
    ``encounter_lookup`` narrows which participations count (``encounter_id=``, say).
    """
    from world.combat.constants import AFTERMATH_ATTRIBUTION_WINDOW  # noqa: PLC0415
    from world.combat.models import CombatParticipant  # noqa: PLC0415

    rolled_at = OuterRef("combat_interaction_timestamp")
    fought = CombatParticipant.objects.filter(
        Q(encounter__completed_at__isnull=True)
        | Q(encounter__completed_at__gte=rolled_at - AFTERMATH_ATTRIBUTION_WINDOW),
        character_sheet_id=OuterRef("character_id"),
        encounter__scene__privacy_mode=ScenePrivacyMode.EPHEMERAL,
        encounter__created_at__lte=rolled_at,
        **encounter_lookup,
    )
    return Q(combat_interaction__isnull=True) & Q(Exists(fought))


class ConsequenceOutcomeFilter(django_filters.FilterSet):
    """Filter ConsequenceOutcome rows by character, pool, date range, and encounter."""

    character = django_filters.NumberFilter(method="filter_character")
    pool = django_filters.NumberFilter(field_name="pool_id")
    created_after = django_filters.IsoDateTimeFilter(
        field_name="created_at",
        lookup_expr="gte",
    )
    created_before = django_filters.IsoDateTimeFilter(
        field_name="created_at",
        lookup_expr="lte",
    )
    encounter = django_filters.NumberFilter(method="filter_encounter")

    def filter_character(self, queryset: QuerySet, name: str, value: int) -> QuerySet:
        """Rolls of one character, for staff and for the account playing that character.

        A stored roll names its roller by the face it was made under. Letting any reader
        list the rolls of a character id would tie a masked face to its character, so
        anyone else asking for a character gets no rows.
        """
        del name
        user = self.request.user
        if user.is_staff or value in user.played_character_sheet_ids:
            return queryset.filter(character_id=value)
        return queryset.none()

    def filter_encounter(self, queryset, name, value):
        from world.combat.models import CombatEncounter  # noqa: PLC0415

        scene_id = (
            CombatEncounter.objects.filter(pk=value).values_list("scene_id", flat=True).first()
        )
        if scene_id is None:
            return queryset.none()
        return queryset.filter(
            Q(combat_interaction__scene_id=scene_id)
            | Q(action_interaction__scene_id=scene_id)
            | ephemeral_fight_rolls(encounter_id=value)
        )

    class Meta:
        model = ConsequenceOutcome
        fields = ["character", "pool", "created_after", "created_before", "encounter"]


class CheckTypeFilter(django_filters.FilterSet):
    """Filter for the CheckType catalog browse endpoint (#3070).

    ``search`` mirrors ``InvokeCatalogCheckAction._search_catalog``'s
    name/description/trait-name matching, so the web picker and telnet
    ``gm check find`` surface the same rows for the same query.
    """

    search = django_filters.CharFilter(method="filter_search")
    category = django_filters.CharFilter(field_name="category__name", lookup_expr="iexact")

    def filter_search(self, queryset: QuerySet[CheckType], name: str, value: str) -> QuerySet:
        del name
        value = value.strip()
        if not value:
            return queryset
        return queryset.filter(
            Q(name__icontains=value)
            | Q(description__icontains=value)
            | Q(traits__trait__name__icontains=value)
        ).distinct()

    class Meta:
        model = CheckType
        fields = ["category"]
