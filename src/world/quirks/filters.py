"""FilterSet classes for the quirks API (#5381)."""

import django_filters

from world.goals.models import GoalJournal
from world.quirks.constants import QuirkKind, QuirkStatus
from world.quirks.models import Quirk, TaggedCheck


class QuirkFilterSet(django_filters.FilterSet):
    """Narrow a character's own quirks to one kind or one status."""

    kind = django_filters.ChoiceFilter(choices=QuirkKind.choices)
    status = django_filters.ChoiceFilter(choices=QuirkStatus.choices)

    class Meta:
        model = Quirk
        fields = ["kind", "status"]


class TaggedCheckFilterSet(django_filters.FilterSet):
    """Narrow a record to one entry: the uses of one goal, or of one like or struggle.

    ``character`` (a character sheet id) is for staff, who read any character's record; a
    player's list is their active character's whatever it says.
    """

    class Meta:
        model = TaggedCheck
        fields = ["goal", "quirk", "character"]


class QuirkJournalFilterSet(django_filters.FilterSet):
    """Narrow the journal entries about a character's quirks to one quirk or one kind."""

    quirk = django_filters.NumberFilter(field_name="quirk_link__quirk_id")
    kind = django_filters.ChoiceFilter(
        field_name="quirk_link__quirk__kind", choices=QuirkKind.choices
    )

    class Meta:
        model = GoalJournal
        fields = ["quirk", "kind"]
