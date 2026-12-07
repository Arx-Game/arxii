"""Filters for the secret-tab API (#1334)."""

from django.db.models import QuerySet
import django_filters

from world.secrets.models import SecretKnowledge


class KnownSecretFilter(django_filters.FilterSet):
    """Filter a viewer's known secrets — by ``subject`` (a CharacterSheet pk) for one tab.

    A character's tab is its own face's (#5403): the secrets about its PRIMARY persona, never
    the ones about a mask it wore, so the tab cannot be used to learn who is under a mask.
    """

    subject = django_filters.NumberFilter(method="filter_subject")

    class Meta:
        model = SecretKnowledge
        fields = ["subject"]

    def filter_subject(
        self, queryset: QuerySet[SecretKnowledge], name: str, value: int
    ) -> QuerySet[SecretKnowledge]:
        from world.scenes.constants import PersonaType  # noqa: PLC0415
        from world.scenes.models import Persona  # noqa: PLC0415
        from world.secrets.services import about_face_q  # noqa: PLC0415

        face = Persona.objects.filter(
            character_sheet_id=value, persona_type=PersonaType.PRIMARY
        ).first()
        if face is None:
            return queryset.none()
        return queryset.filter(about_face_q(face, prefix="secret__"))
