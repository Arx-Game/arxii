"""
Character-related serializers for the roster system.
"""

from django.core.exceptions import ObjectDoesNotExist
from evennia.objects.models import ObjectDB
from rest_framework import serializers

from world.covenants.constants import CovenantType
from world.covenants.models import CharacterCovenantRole
from world.roster.services.roster_page import ROSTER_PAGE_PERSONA_TYPE


class CharacterSerializer(serializers.ModelSerializer):
    """Serialize character data for roster entry views."""

    name = serializers.CharField(source="db_key")
    age = serializers.IntegerField(
        source="item_data.age",
        read_only=True,
        allow_null=True,
    )
    # Celebrated birthday, rendered "March 15" by the item_data handler (#2756).
    birthday = serializers.CharField(
        source="item_data.birthday",
        read_only=True,
        default="",
    )
    gender = serializers.CharField(
        source="item_data.gender",
        read_only=True,
        allow_null=True,
        allow_blank=True,
    )
    race = serializers.SerializerMethodField()
    char_class = serializers.SerializerMethodField()
    level = serializers.SerializerMethodField()
    concept = serializers.CharField(
        source="item_data.concept",
        read_only=True,
        default="",
    )
    family = serializers.CharField(
        source="item_data.family",
        read_only=True,
        default="",
    )
    vocation = serializers.CharField(
        source="item_data.vocation",
        read_only=True,
        default="",
    )
    social_rank = serializers.IntegerField(
        source="item_data.social_rank",
        read_only=True,
        allow_null=True,
    )
    background = serializers.CharField(
        source="item_data.background",
        read_only=True,
        default="",
    )
    relationships = serializers.ListField(child=serializers.CharField(), default=list)
    covenant = serializers.SerializerMethodField()

    class Meta:
        model = ObjectDB
        fields = (
            "id",
            "name",
            "age",
            "birthday",
            "gender",
            "race",
            "char_class",
            "level",
            "concept",
            "family",
            "vocation",
            "social_rank",
            "background",
            "relationships",
            "covenant",
        )
        read_only_fields = fields

    def get_race(self, obj):
        """Return species information from character data.

        Species can have a parent for subspecies hierarchy (e.g., Rex'alfar.parent = Elven).
        """
        try:
            item_data = obj.item_data
            if item_data is None:
                return {"species": None}
        except (AttributeError, ObjectDoesNotExist):
            return {"species": None}

        race_data = {"species": None}

        species = item_data.species
        if species:
            species_data = {
                "id": species.id,
                "name": item_data.species_name,
                "description": species.description,
            }
            # Include parent info if this is a subspecies
            if species.parent:
                species_data["parent"] = {
                    "id": species.parent.id,
                    "name": species.parent.name,
                }
            race_data["species"] = species_data

        return race_data

    def get_covenant(self, obj) -> dict | None:
        """Core-identity covenant: the active DURANCE-type covenant role, if any (#1446).

        Only one sworn under the face that has the roster page: a vow another face swore
        would tie that face to this page (#5403). Which vow is engaged is what the body is
        doing now, so only for the owner and staff does it decide which one is shown.

        One indexed query per character; bounded by roster pagination in list context.
        """
        role = (
            CharacterCovenantRole.objects.filter(
                character_sheet_id=obj.pk,
                sworn_as__persona_type=ROSTER_PAGE_PERSONA_TYPE,
                left_at__isnull=True,
                covenant__covenant_type=CovenantType.DURANCE,
            )
            .select_related("covenant", "covenant_role")
            .order_by(*self._covenant_order(obj))
            .first()
        )
        if role is None:
            return None
        return {
            "id": role.covenant.pk,
            "name": role.covenant.name,
            "role": role.covenant_role.name,
        }

    def _covenant_order(self, obj) -> tuple[str, ...]:
        request = self.context.get("request")
        user = request.user if request is not None else None
        owns = (
            user is not None
            and user.is_authenticated
            and (user.is_staff or obj.pk in user.played_character_sheet_ids)
        )
        return ("-engaged", "joined_at") if owns else ("joined_at", "pk")

    def get_char_class(self, _obj):
        # Placeholder until class system is implemented
        return None

    def get_level(self, _obj):
        # Placeholder until leveling is implemented
        return None
