"""Filters for the magic system API."""

from django.db.models import QuerySet
import django_filters
from rest_framework.exceptions import ValidationError

from actions.models import ConsequencePool
from world.magic.constants import (
    ConsequencePoolScope,
    GainSource,
    ParticipantState,
    ParticipationRule,
)
from world.magic.models import (
    AnimaRitualPerformance,
    CharacterAnima,
    CharacterAura,
    CharacterCrossingText,
    CharacterGift,
    CharacterResonance,
    CharacterSurgeText,
    ResonanceGrant,
    Thread,
    ThreadWeavingTeachingOffer,
)
from world.magic.models.dramatic_moment import DramaticMomentTag
from world.magic.models.sessions import RitualSession


class ConsequencePoolCatalogFilter(django_filters.FilterSet):
    """Filter for the consequence-pool flavor catalog listing (#1995, #3562).

    ``action_category=physical`` narrows to the combat offense catalog's flavors;
    any other valid ``ActionCategory`` value narrows to the magic technique-cast
    catalog's; absent keeps the flat union of both (the technique builder's
    category-agnostic picker default). A draft-context picker can pass the
    draft's derived category so players are only offered flavors their
    technique can legally keep at finalize time
    (``resolve_cast_action_template`` enforces the same split at
    submit/finalize).

    ``scope=beat`` (#3562) widens the listing to every authored
    ``ConsequencePool`` in the game, ordered by name; the beat-authoring
    picker isn't limited to the curated technique-cast catalog. ``scope=
    technique`` (also the default with no param) is a no-op: the viewset's
    ``get_queryset`` already narrowed to the two base pools' children for the
    list action.
    """

    action_category = django_filters.CharFilter(method="filter_by_action_category")
    scope = django_filters.ChoiceFilter(
        choices=ConsequencePoolScope.choices,
        method="filter_scope",
    )

    class Meta:
        model = ConsequencePool
        fields = ["action_category", "scope"]

    def filter_by_action_category(
        self, queryset: QuerySet[ConsequencePool], name: str, value: str
    ) -> QuerySet[ConsequencePool]:
        """Narrow the catalog to the category-matching base pool's children."""
        from actions.constants import ActionCategory  # noqa: PLC0415
        from world.combat.seeds_offense import get_melee_offense_pool  # noqa: PLC0415
        from world.magic.seeds_cast import get_standalone_cast_pool  # noqa: PLC0415

        valid = {c.value for c in ActionCategory}
        if value not in valid:
            raise ValidationError({"action_category": "Invalid action category."})
        if value == ActionCategory.PHYSICAL:
            # checks.CheckType is content-repo-owned (#2698) — the base pool is
            # None when the 'Melee Attack' CheckType isn't authored; nothing to
            # filter by, so the catalog is empty rather than crashing.
            pool = get_melee_offense_pool()
            if pool is None:
                return queryset.none()
            return queryset.filter(parent=pool)
        return queryset.filter(parent=get_standalone_cast_pool())

    def filter_scope(
        self, queryset: QuerySet[ConsequencePool], name: str, value: str
    ) -> QuerySet[ConsequencePool]:
        """``beat`` widens to every authored pool (#3562); ``technique`` is a
        no-op, since the viewset's ``get_queryset`` already narrowed to the two
        base pools' children for the list action. ``scope=beat`` replaces the
        queryset outright, so it ignores any ``action_category`` also passed
        on the same request."""
        if value == ConsequencePoolScope.BEAT:
            return ConsequencePool.objects.all().order_by("name")
        return queryset


class ThreadFilter(django_filters.FilterSet):
    """Filter for Thread list views (Spec A §4.5)."""

    resonance = django_filters.NumberFilter(field_name="resonance_id")
    target_kind = django_filters.CharFilter(field_name="target_kind")
    # #3898 — narrow to one owned character. The list is account-scoped, so an account
    # with alts otherwise reads every character's threads on whichever sheet it opens.
    # Same narrowing `CharacterResonanceFilter.character` already provides for the
    # sibling resonance list, and the same reason.
    owner = django_filters.NumberFilter(field_name="owner_id")

    class Meta:
        model = Thread
        fields = ["resonance", "target_kind", "owner"]


class ThreadPerkFilter(django_filters.FilterSet):
    """Names the one thread whose perk screen is read (#4458).

    ``thread`` is required, so a request that names no thread is a 400 and never reads the
    first thread it finds.
    """

    thread = django_filters.NumberFilter(field_name="pk", required=True)

    class Meta:
        model = Thread
        fields = ["thread"]


class CharacterAuraFilter(django_filters.FilterSet):
    """Filter for CharacterAura. Allows narrowing to a specific character."""

    character = django_filters.NumberFilter(field_name="character_id")

    class Meta:
        model = CharacterAura
        fields = ["character"]


class CharacterResonanceFilter(django_filters.FilterSet):
    """Filter for CharacterResonance. Narrows to a specific character_sheet."""

    character_sheet = django_filters.NumberFilter(field_name="character_sheet_id")
    resonance = django_filters.NumberFilter(field_name="resonance_id")

    class Meta:
        model = CharacterResonance
        fields = ["character_sheet", "resonance"]


class CharacterGiftFilter(django_filters.FilterSet):
    """Filter for CharacterGift. Narrows to a specific character."""

    character = django_filters.NumberFilter(field_name="character_id")
    gift = django_filters.NumberFilter(field_name="gift_id")

    class Meta:
        model = CharacterGift
        fields = ["character", "gift"]


class CharacterAnimaFilter(django_filters.FilterSet):
    """Filter for CharacterAnima. Narrows to a specific character."""

    character = django_filters.NumberFilter(field_name="character_id")

    class Meta:
        model = CharacterAnima
        fields = ["character"]


class ThreadWeavingTeachingOfferFilter(django_filters.FilterSet):
    """Filter for ThreadWeavingTeachingOffer list views (Spec A §4.5)."""

    target_kind = django_filters.CharFilter(field_name="unlock__target_kind")

    class Meta:
        model = ThreadWeavingTeachingOffer
        fields = ["target_kind"]


class ResonanceGrantFilterSet(django_filters.FilterSet):
    """Filter for ResonanceGrant read-only ledger (Spec C Task 25)."""

    source = django_filters.ChoiceFilter(choices=GainSource.choices)
    resonance = django_filters.NumberFilter(field_name="resonance_id")
    granted_after = django_filters.IsoDateTimeFilter(field_name="granted_at", lookup_expr="gte")
    granted_before = django_filters.IsoDateTimeFilter(field_name="granted_at", lookup_expr="lte")
    nullified = django_filters.BooleanFilter(
        field_name="nullified_at", lookup_expr="isnull", exclude=True
    )
    nullified_after = django_filters.IsoDateTimeFilter(field_name="nullified_at", lookup_expr="gte")
    nullified_before = django_filters.IsoDateTimeFilter(
        field_name="nullified_at", lookup_expr="lte"
    )

    class Meta:
        model = ResonanceGrant
        fields = [
            "source",
            "resonance",
            "granted_after",
            "granted_before",
            "nullified",
            "nullified_after",
            "nullified_before",
        ]


class RitualSessionFilterSet(django_filters.FilterSet):
    """FilterSet for RitualSession list endpoint (Covenants Slice B §4.12).

    as_invitee=me — sessions where the requesting user is an INVITED participant.
    as_initiator=me — sessions where the requesting user is the initiator.
    ritual — filter by Ritual PK.
    participation_rule — filter by ParticipationRule enum value.
    scene — filter by the session's captured origin Scene PK (#2159).
    character — sessions this character of yours leads or is invited to, by sheet PK.

    The as_invitee / as_initiator filters accept the literal value "me" (case-insensitive).
    Any other value is ignored (no-op filter).
    """

    as_invitee = django_filters.CharFilter(method="filter_as_invitee")
    as_initiator = django_filters.CharFilter(method="filter_as_initiator")
    ritual = django_filters.NumberFilter(field_name="ritual_id")
    participation_rule = django_filters.ChoiceFilter(
        field_name="ritual__participation_rule",
        choices=ParticipationRule.choices,
    )
    scene = django_filters.NumberFilter(field_name="scene_id")
    character = django_filters.NumberFilter(method="filter_character")

    class Meta:
        model = RitualSession
        fields = [
            "as_invitee",
            "as_initiator",
            "ritual",
            "participation_rule",
            "scene",
            "character",
        ]

    def _my_sheet_ids(self) -> "list[int]":
        """The character sheets whose rituals the requesting user may read."""
        from web.api.permissions import readable_sheet_ids  # noqa: PLC0415

        request = self.request
        if request is None or not request.user.is_authenticated:
            return []
        return list(readable_sheet_ids(request.user))

    def filter_as_invitee(
        self, queryset: QuerySet[RitualSession], name: str, value: str
    ) -> QuerySet[RitualSession]:
        """Filter to sessions where the requesting user is an invited participant."""
        if value.lower() != "me":  # noqa: STRING_LITERAL
            return queryset
        sheet_ids = self._my_sheet_ids()
        if not sheet_ids:
            return queryset.none()
        return queryset.filter(participants__character_sheet_id__in=sheet_ids).distinct()

    def filter_as_initiator(
        self, queryset: QuerySet[RitualSession], name: str, value: str
    ) -> QuerySet[RitualSession]:
        """Filter to sessions where the requesting user is the initiator."""
        if value.lower() != "me":  # noqa: STRING_LITERAL
            return queryset
        sheet_ids = self._my_sheet_ids()
        if not sheet_ids:
            return queryset.none()
        return queryset.filter(initiator_id__in=sheet_ids)

    def filter_character(
        self, queryset: QuerySet[RitualSession], name: str, value: int
    ) -> QuerySet[RitualSession]:
        """Only a character of the reader's own, or trying ids would name who is masked."""
        if value not in self._my_sheet_ids():
            return queryset.none()
        # The initiator holds a participant row too, so this covers both.
        return queryset.filter(
            participants__character_sheet_id=value,
            participants__state__in=[ParticipantState.INVITED, ParticipantState.ACCEPTED],
        ).distinct()


class PreparedCrossingTextFilter(django_filters.FilterSet):
    """Filter for CharacterCrossingText. Narrows to a character and/or unused rows (#4101).

    ``unused=true`` narrows to rows with no ``crossing`` set yet (Task 11's picker:
    "does this character already have prepared text waiting?"); ``unused=false``
    narrows to already-fired (consumed) rows.
    """

    character_sheet = django_filters.NumberFilter(field_name="character_sheet_id")
    unused = django_filters.BooleanFilter(field_name="crossing", lookup_expr="isnull")

    class Meta:
        model = CharacterCrossingText
        fields = ["character_sheet", "unused"]


class PreparedSurgeTextFilter(django_filters.FilterSet):
    """Filter for CharacterSurgeText. Narrows to a specific character_sheet (#4101)."""

    character_sheet = django_filters.NumberFilter(field_name="character_sheet_id")

    class Meta:
        model = CharacterSurgeText
        fields = ["character_sheet"]


class AnimaRitualEndorsementFilterSet(django_filters.FilterSet):
    """FilterSet for the rituals waiting on a partner's answer (#5280): ``scene`` narrows to
    one scene's rituals."""

    scene = django_filters.NumberFilter(field_name="scene_id")

    class Meta:
        model = AnimaRitualPerformance
        fields = ["scene"]


class DramaticMomentTagFilter(django_filters.FilterSet):
    """Filter for the dramatic-moment tag list (#5327).

    ``scene`` narrows to one scene. ``character_sheet`` narrows to one character's tags and is
    staff's alone: a scene's GM or owner who could filter by sheet id would learn which real
    character stands behind a persona, so for anyone else it matches nothing.
    """

    character_sheet = django_filters.NumberFilter(method="filter_character_sheet")

    class Meta:
        model = DramaticMomentTag
        fields = ["character_sheet", "scene"]

    def filter_character_sheet(
        self, queryset: QuerySet[DramaticMomentTag], name: str, value: int
    ) -> QuerySet[DramaticMomentTag]:
        """Staff narrow by character; everyone else gets no rows."""
        if self.request is not None and self.request.user.is_staff:
            return queryset.filter(character_sheet_id=value)
        return queryset.none()
