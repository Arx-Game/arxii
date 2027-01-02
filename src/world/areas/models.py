from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator
from django.db import connection, models
from django.utils import timezone

from core.models import ArxSharedMemoryModel as SharedMemoryModel
from core.natural_keys import NaturalKeyManager, NaturalKeyMixin
from world.areas.constants import AreaLevel, GridOrigin
from world.buildings.constants import PermitEligibility
from world.forms.constants import HEX_COLOR_PATTERN
from world.game_clock.constants import Season, TimePhase
from world.locations.row_lists import LocationRowListsMixin


class Area(LocationRowListsMixin, NaturalKeyMixin, SharedMemoryModel):
    """A spatial hierarchy node representing a named area at a specific level."""

    location_parent_field = "area"

    name = models.CharField(max_length=200)
    level = models.IntegerField(choices=AreaLevel.choices, db_index=True)
    parent = models.ForeignKey(
        "self",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="children",
    )
    realm = models.ForeignKey(
        "arxii.Realm",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="areas",
    )
    climate = models.ForeignKey(
        "arxii.Climate",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="areas",
        help_text=(
            "Regional climate baseline (#1522). Resolves most-specific-wins down the "
            "hierarchy (see weather.services.get_effective_climate), like realm."
        ),
    )
    season = models.CharField(
        max_length=10,
        choices=Season.choices,
        blank=True,
        default="",
        help_text=(
            "Hold this area in one season all year (#6056): its temperature, the weather that "
            "may come and the lines shown. Areas inside inherit it. Blank: the calendar's season."
        ),
    )
    phase = models.CharField(
        "time of day",
        max_length=10,
        choices=TimePhase.choices,
        blank=True,
        default="",
        help_text=(
            "Hold this area at one time of day (#6267): its sun or moon, the weather that may "
            "come, the lines and room descriptions shown. Areas inside inherit it. The hour still "
            "passes. Blank: the clock's time of day."
        ),
    )
    art = models.ForeignKey(
        "arxii.Media",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
        help_text=(
            "Area art (#3477). Resolves most-specific-wins down the hierarchy for a room "
            "with no thumbnail of its own (see world.locations.services.resolve_area_art), "
            "like climate."
        ),
    )
    dominant_society = models.ForeignKey(
        "arxii.Society",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="dominant_areas",
        help_text=(
            "When set, only this society's fashion is perceived in this area; "
            "otherwise all societies sharing the area's realm are relevant."
        ),
    )
    description = models.TextField(blank=True)
    color = models.CharField(
        max_length=20,
        blank=True,
        help_text=(
            "Evennia colour tag for this area in the `where` hierarchy path (e.g. '|y', "
            "'|520'). Inherited by descendants that leave their own colour blank, so a "
            "colour set on a region/house cascades down. Author-set flavour (#1463)."
        ),
    )

    map_color = models.CharField(
        max_length=7,
        blank=True,
        default="",
        validators=[RegexValidator(HEX_COLOR_PATTERN, "Enter a color as #rrggbb.")],
        help_text=(
            "This area's own color on its city's map in the Atlas (#6002). Blank takes a shade "
            "of the owning house's main color, or a default shade."
        ),
    )

    drawn_with = models.ForeignKey(
        "self",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="drawn_here",
        verbose_name="drawn on the map of",
        help_text=(
            "A city whose map this place's outdoor rooms are drawn on, though it is no part of "
            "that city (#6062). Only the drawing follows it: laws, ownership, weather and the "
            "area path go by the parent."
        ),
    )

    # Ward-level permit configuration. Only meaningful at level WARD;
    # other levels keep the defaults and ignore them. The buildings app
    # reads these to gate construction.
    permit_eligibility = models.CharField(
        max_length=32,
        choices=PermitEligibility.choices,
        default=PermitEligibility.OPEN,
    )
    permit_cost_multiplier = models.DecimalField(
        max_digits=5,
        decimal_places=3,
        default=1,
    )
    allowed_building_kinds = models.ManyToManyField(
        "arxii.BuildingKind",
        related_name="allowed_in_wards",
        blank=True,
    )
    grid_x = models.IntegerField(
        null=True,
        blank=True,
        help_text=(
            "Position within the PARENT area's local grid (rendering/hint data only — "
            "never routing); units are parent-local cells, meaningful only among siblings."
        ),
    )
    grid_y = models.IntegerField(
        null=True,
        blank=True,
        help_text=(
            "Position within the PARENT area's local grid (rendering/hint data only — "
            "never routing); units are parent-local cells, meaningful only among siblings."
        ),
    )
    slug = models.SlugField(
        max_length=100,
        unique=True,
        null=True,
        blank=True,
        help_text=(
            "Permanent stable identifier for authored (exported) areas (#2448). "
            "Required when origin=AUTHORED; NULL for runtime areas."
        ),
    )
    origin = models.CharField(
        max_length=16,
        choices=GridOrigin.choices,
        default=GridOrigin.PLAYER,
        db_index=True,
        help_text="Who authored this area — only AUTHORED areas export (#2448).",
    )
    exile_destination = models.ForeignKey(
        "arxii.RoomProfile",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
        help_text="Room the banished are ejected to (outside the walls). Unset = no physical move.",
    )
    is_capital = models.BooleanField(
        default=False, help_text="The realm's capital city, one per realm (#3983)."
    )

    objects = NaturalKeyManager()

    class NaturalKeyConfig:
        fields = ["slug"]

    class Meta:
        verbose_name = "Area"
        verbose_name_plural = "Areas"
        constraints = [
            models.UniqueConstraint(
                fields=["realm"],
                condition=models.Q(is_capital=True),
                name="areas_one_capital_per_realm",
            )
        ]

    @property
    def has_own_weather(self) -> bool:
        """Whether weather is rolled for this area, so that no region above it lends its own."""
        return self.climate_id is not None or bool(self.season) or bool(self.phase)

    def __str__(self):
        return f"{self.name} ({self.get_level_display()})"

    def clean(self):
        self._clean_parent()
        if self.drawn_with is not None:
            self._clean_drawn_with()

    def _clean_drawn_with(self) -> None:
        """A whole place goes on a whole city's map, one step deep, so no link leads to another."""
        from world.areas.grid_services import city_of, has_city_map, map_areas  # noqa: PLC0415

        city = city_of(self.drawn_with)
        if not has_city_map(self) or not has_city_map(self.drawn_with):
            msg = "Only a barony, ward or neighborhood is drawn on a city's map."
        elif city_of(self) != self:
            msg = f"{self.name} is already on the map of {city_of(self).name}."
        elif city == self:
            msg = f"{self.name} is already on its own map."
        elif city.drawn_with_id is not None:
            msg = f"{city.name} is itself drawn on another city's map."
        elif self.pk and Area.objects.filter(drawn_with__in=map_areas(self)).exists():
            msg = f"Another place is drawn on the map of {self.name}."
        else:
            return
        raise ValidationError(msg)

    def _clean_parent(self) -> None:
        if self.parent is None:
            return

        if self.level >= self.parent.level:
            msg = (
                f"A {self.get_level_display()} (level {self.level}) "
                f"cannot be inside a {self.parent.get_level_display()} "
                f"(level {self.parent.level})."
            )
            raise ValidationError(msg)

        seen = {self.pk}
        node = self.parent
        while node is not None:
            if node.pk in seen:
                msg = "Circular parent chain detected."
                raise ValidationError(msg)
            seen.add(node.pk)
            node = node.parent
        self._refuse_a_city_drawn_on_this_map()

    def _refuse_a_city_drawn_on_this_map(self) -> None:
        """A city cannot go into a place drawn on its own map: each map would hold the other."""
        from world.areas.grid_services import city_of  # noqa: PLC0415

        city = city_of(self)
        if city != self and city.drawn_with is not None and city_of(city.drawn_with) == city:
            msg = f"{city.name} is drawn on the map of {city.drawn_with.name}."
            raise ValidationError(msg)

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)
        refresh_area_closure()

    def delete(self, *args, **kwargs):
        result = super().delete(*args, **kwargs)
        refresh_area_closure()
        return result


class AreaClosure(SharedMemoryModel):
    """Read-only model backed by a Postgres materialized view.

    Stores the transitive closure of the area hierarchy: every
    ancestor-descendant pair with depth.  Refreshed automatically
    when an Area is saved or deleted.
    """

    ancestor = models.ForeignKey(Area, on_delete=models.DO_NOTHING, related_name="+")
    descendant = models.ForeignKey(Area, on_delete=models.DO_NOTHING, related_name="+")
    depth = models.IntegerField()

    class Meta:
        managed = False
        db_table = "areas_areaclosure"

    def __str__(self):
        return f"{self.ancestor_id} -> {self.descendant_id} (depth {self.depth})"


class AreaQuality(SharedMemoryModel):
    """Per-Area quality stat (sidecar, ADR-0010 — Area stays dependency-free).

    Quality 0-5 (3 = Ordinary). Raised by CLEANUP projects, eroded by crime
    and combat, decays/regains via weekly sweep.
    """

    area = models.OneToOneField(
        Area,
        on_delete=models.CASCADE,
        primary_key=True,
        related_name="quality",
    )
    quality = models.PositiveSmallIntegerField(default=3)
    condition_since = models.DateTimeField(default=timezone.now)

    def __str__(self) -> str:
        return f"{self.area}: quality {self.quality}"


class CleanupProjectDetails(SharedMemoryModel):
    """Per-(CLEANUP Project) details payload (#1889).

    A TIERED_PERIOD project targeting a neighborhood Area. Players contribute
    over a period; at the deadline progress is graded into a CheckOutcome tier
    via CleanupTierThreshold rows, and the tier's quality_delta bumps
    AreaQuality.
    """

    project = models.OneToOneField(
        "arxii.Project",
        on_delete=models.CASCADE,
        primary_key=True,
        related_name="cleanup_details",
    )
    target_area = models.ForeignKey(
        Area,
        on_delete=models.PROTECT,
        related_name="cleanup_projects",
    )
    applied_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text="When the quality bump was applied; NULL until the handler runs.",
    )

    def __str__(self) -> str:
        return f"Cleanup#{self.project_id}: {self.target_area}"


class CleanupTierThreshold(SharedMemoryModel):
    """A progress band on a CleanupProjectDetails that grants a CheckOutcome tier.

    Tier reached at deadline = highest min_progress row whose
    min_progress <= project.current_progress. The quality_delta field
    determines how much AreaQuality rises for this tier.
    """

    details = models.ForeignKey(
        CleanupProjectDetails,
        on_delete=models.CASCADE,
        related_name="tier_thresholds",
    )
    outcome_tier = models.ForeignKey(
        "arxii.CheckOutcome",
        on_delete=models.PROTECT,
        related_name="cleanup_thresholds",
    )
    min_progress = models.PositiveIntegerField()
    quality_delta = models.PositiveSmallIntegerField(
        help_text="How much quality rises if this tier is reached.",
    )

    class Meta:
        ordering = ["-min_progress"]
        constraints = [
            models.UniqueConstraint(
                fields=["details", "outcome_tier"],
                name="uniq_cleanup_tier",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.outcome_tier} @ {self.min_progress} (+{self.quality_delta})"


class AreaElevationRequirement(SharedMemoryModel):
    """Authored config: what a declarer must hold/pay to elevate an area (#696 gap 3).

    One row per destination ``AreaLevel``. ``elevation_services.next_level`` finds an
    area's next level up; ``elevation_services.elevation_eligibility`` looks up the row
    keyed on that target and checks the declarer's held BUILDING-level descendants (via
    ``locations.services.effective_owner_for_area``) plus the area's summed ORDER stat
    (``locations.services.area_stat_total``) against these thresholds. This is the
    earned, player-declared path; ``EditAreaAction`` (``actions/definitions/
    world_builder.py``) stays the separate warrant-gated staff/GM override that can set
    ``area.level`` directly regardless of these thresholds.
    """

    to_level = models.IntegerField(
        choices=AreaLevel.choices,
        unique=True,
        help_text="The AreaLevel a declaration against this row elevates an area into.",
    )
    min_held_buildings = models.PositiveSmallIntegerField(
        default=0,  # PLACEHOLDER - staff-tunable per level
        help_text=(
            "BUILDING-level descendants of the area the declarer must effectively hold "
            "(own persona, or an organization they can administer)."
        ),
    )
    min_order_stat = models.SmallIntegerField(
        default=0,  # PLACEHOLDER - staff-tunable per level
        help_text="Minimum area_stat_total(area, StatKey.ORDER) required to declare.",
    )
    cost_coppers = models.PositiveBigIntegerField(
        default=0,  # PLACEHOLDER - staff-tunable per level
        help_text="Coin sunk (no destination) on a successful declaration.",
    )

    class Meta:
        ordering = ("to_level",)

    def __str__(self) -> str:
        return (
            f"Elevate to {self.get_to_level_display()} "
            f"({self.min_held_buildings} buildings, order >= {self.min_order_stat}, "
            f"{self.cost_coppers}c)"
        )


def refresh_area_closure() -> None:
    """Refresh the areas_areaclosure materialized view.

    ``CONCURRENTLY`` (#3269) so live readers never block behind a rebuild
    while staff author areas in bulk — the unique index it requires already
    exists (``areas/sql/areaclosure.sql``); mirrors
    ``societies.refresh_legend_views``'s established pattern.
    """
    with connection.cursor() as cursor:
        cursor.execute("REFRESH MATERIALIZED VIEW CONCURRENTLY areas_areaclosure")


from world.areas.positioning.models import (  # noqa: E402,F401
    ObjectPosition,
    Position,
    PositionEdge,
)
from world.areas.worldmap.models import (  # noqa: E402,F401
    AreaFootprintPip,
    RegionMap,
    RegionMapUpload,
    TerrainPip,
)
