"""The visibility fields of a like, a struggle or a goal on the API (#5381).

Two mixins, so the goal and the quirk serializers spell the four fields one way. The
rules live in ``world.secrets.entry_visibility``; these only describe the wire shape.
"""

from rest_framework import serializers

from world.secrets.constants import EntryVisibility, PublicReach, SecretLevel
from world.secrets.entry_visibility import VisibleEntry

#: The four field names, for a serializer's ``Meta.fields``.
VISIBILITY_FIELDS: list[str] = ["visibility", "is_shareable", "public_reach", "secret_level"]


class EntryVisibilityInputMixin(serializers.Serializer):
    """Who can see the entry, as a player sends it.

    Every field is optional. A request that sends none keeps the visibility the entry
    has (private for a new entry). A request that sends any is read as the whole choice
    by ``clean_visibility_choice``: ``public`` names its ``public_reach``, and a rumor
    may name its ``secret_level`` (1 to 4, Uncommon Knowledge when absent).
    """

    visibility = serializers.ChoiceField(choices=EntryVisibility.choices, required=False)
    is_shareable = serializers.BooleanField(required=False)
    public_reach = serializers.ChoiceField(
        choices=PublicReach.choices, required=False, allow_blank=True
    )
    secret_level = serializers.ChoiceField(
        choices=SecretLevel.choices, required=False, allow_null=True
    )


class EntryVisibilityOutputMixin(serializers.Serializer):
    """Who can see the entry, as its own player reads it.

    ``secret_level`` is the rumor's ``SecretLevel`` value, read from
    ``context["rumor_levels"]`` (``entry_visibility.rumor_levels`` of the list being
    serialized), and null for anything but a rumor that has its secret.
    """

    secret_level = serializers.SerializerMethodField()

    def get_secret_level(self, obj: VisibleEntry) -> int | None:
        if not obj.is_rumor:
            return None
        return self.context.get("rumor_levels", {}).get(obj.rumor_secret_id)
