from django.db.models import QuerySet
from django.utils import timezone
import django_filters

from world.scenes.constants import PersonaType, SceneStatus
from world.scenes.known_faces import browsable_by
from world.scenes.models import Persona, Scene, SceneSummaryRevision

_LIST_ACTION = "list"


class SceneFilter(django_filters.FilterSet):
    is_active = django_filters.BooleanFilter()
    privacy_mode = django_filters.CharFilter(field_name="privacy_mode")
    location = django_filters.NumberFilter(field_name="location_id")
    participant = django_filters.NumberFilter(method="filter_participant")
    status = django_filters.CharFilter(method="filter_status")
    gm = django_filters.NumberFilter(method="filter_gm")
    player = django_filters.NumberFilter(method="filter_player")
    finished_after = django_filters.IsoDateTimeFilter(field_name="date_finished", lookup_expr="gte")

    class Meta:
        model = Scene
        fields = [
            "is_active",
            "privacy_mode",
            "location",
            "participant",
            "status",
            "gm",
            "player",
            "finished_after",
        ]

    def filter_status(self, queryset: QuerySet[Scene], name: str, value: str) -> QuerySet[Scene]:
        now = timezone.now()
        if value == SceneStatus.ACTIVE:
            return queryset.filter(
                is_active=True,
                date_started__lte=now,
                date_finished__isnull=True,
            )
        if value == SceneStatus.COMPLETED:
            return queryset.filter(is_active=False, date_finished__isnull=False)
        if value == SceneStatus.UPCOMING:
            return queryset.filter(is_active=False, date_started__gt=now)
        return queryset

    def _may_ask_about(self, account_number: int) -> bool:
        """Only an account itself, and staff, search scenes by an account number (#5403).

        A scene shows who spoke in it, so the search would say which player was behind which
        face. Anybody else's number finds nothing, as a number nobody has does.
        """
        user = self.request.user
        return user.is_staff or user.pk == account_number

    def filter_participant(
        self, queryset: QuerySet[Scene], name: str, value: int
    ) -> QuerySet[Scene]:
        if not self._may_ask_about(value):
            return queryset.none()
        return queryset.filter(participants__id=value)

    def filter_gm(self, queryset: QuerySet[Scene], name: str, value: int) -> QuerySet[Scene]:
        if not self._may_ask_about(value):
            return queryset.none()
        return queryset.filter(
            participations__account__id=value,
            participations__is_gm=True,
        ).distinct()

    def filter_player(self, queryset: QuerySet[Scene], name: str, value: int) -> QuerySet[Scene]:
        if not self._may_ask_about(value):
            return queryset.none()
        return queryset.filter(
            participations__account__id=value,
            participations__is_gm=False,
        ).distinct()


class PersonaFilter(django_filters.FilterSet):
    scene = django_filters.NumberFilter(method="filter_scene")
    # Both filter the FK's own column. NOT ``character_sheet__id``: CharacterSheet's pk IS
    # its ``character`` OneToOne (``primary_key=True``), so the model has no ``id`` field
    # and Django parses the ``id`` segment as a *lookup* on the ForeignKey - "Unsupported
    # lookup 'id__exact' for ForeignKey", a 500 on every ``GET
    # /api/personas/?character_sheet=N``. That is the request the in-game PersonaSwitcher,
    # SelectedCharacterChip and PersonaTiles all make (frontend/src/game/personaQueries.ts).
    # By that same pk-sharing the column holds the character's ObjectDB pk, so
    # ``character`` filters it too.
    character = django_filters.NumberFilter(method="filter_character_sheet")
    character_sheet = django_filters.NumberFilter(method="filter_character_sheet")
    persona_type = django_filters.CharFilter(field_name="persona_type")

    class Meta:
        model = Persona
        fields = ["scene", "character", "character_sheet", "persona_type"]

    def filter_queryset(self, queryset: QuerySet[Persona]) -> QuerySet[Persona]:
        """A list that is not one scene's own shows no temporary mask (#5403).

        The list is the type-ahead behind the web's person pickers. A scene's list shows who
        spoke in it, masks included, as the scene's log does.
        """
        queryset = super().filter_queryset(queryset)
        if self.request is None or self.form.cleaned_data.get("scene") is not None:
            return queryset
        if self.request.parser_context["view"].action != _LIST_ACTION:
            return queryset
        return browsable_by(queryset, self.request.user)

    def filter_scene(self, queryset: QuerySet[Persona], name: str, value: int) -> QuerySet[Persona]:
        """Who spoke in a scene, told only to those who may read the scene (#5034).

        A scene the viewer may not read lists nobody, as a number no scene has does.
        """
        user = self.request.user if self.request is not None else None
        if not Scene.objects.viewable_by(user).filter(pk=value).exists():
            return queryset.none()
        return queryset.filter(interactions_written__scene_id=value).distinct()

    def filter_character_sheet(
        self, queryset: QuerySet[Persona], name: str, value: int
    ) -> QuerySet[Persona]:
        """One character's faces; its other faces only to the player and staff (#4888).

        Listing a character's personas is itself a link between a face and the character
        behind it, so anyone else gets only the face that hides nothing: the PRIMARY one
        (``identity_revealed_to_viewer``, #5403).
        """
        queryset = queryset.filter(character_sheet_id=value)
        user = self.request.user if self.request is not None else None
        if user is not None and user.is_authenticated:
            if user.is_staff:
                return queryset
            try:
                if value in user.played_character_sheet_ids:
                    return queryset
            except AttributeError:
                pass
        return queryset.filter(persona_type=PersonaType.PRIMARY, is_fake_name=False)


class SceneSummaryRevisionFilter(django_filters.FilterSet):
    scene = django_filters.NumberFilter(field_name="scene_id")

    class Meta:
        model = SceneSummaryRevision
        fields = ["scene"]
