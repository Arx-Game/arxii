"""Models for the location ambient stats cascade.

See ``docs/plans/2026-05-09-location-stats-design.md`` for the full design.
"""

from __future__ import annotations

from datetime import datetime
from typing import ClassVar

from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone

from core.mixins import DiscriminatorMixin
from core.models import ArxSharedMemoryModel as SharedMemoryModel
from core.table_cache import TableCachedModel
from evennia_extensions.cached_property import PopsParentRowsMixin
from world.locations.constants import (
    HolderType,
    KeyType,
    LocationParentType,
    LocationRole,
    StatKey,
)

# Lazy model references (Django app_label.ModelName), extracted to satisfy S1192.
AREA_MODEL = "arxii.Area"
ROOM_PROFILE_MODEL = "arxii.RoomProfile"


class LocationValueOverride(PopsParentRowsMixin, DiscriminatorMixin, SharedMemoryModel):
    """An absolute claim about a stat or resonance at a specific area or room.

    Most-specific override in the cascade chain wins. Overrides cut the
    cascade entirely: when any override exists at any level above (or
    equal to) the room, all modifiers are ignored.

    Used **rarely** — for warded sanctums, safehouses, magically
    stabilized chambers, or other deliberate "this is the value, period"
    claims. Most authored values should use ``LocationValueModifier``
    with ``change_per_day=0`` for a permanent additive instead.

    Each row carries one axis value: either ``stat_key`` (StatKey enum)
    or ``resonance`` (FK to magic.Resonance), gated by ``key_type``.
    """

    # The list its room or area keeps (``world.locations.row_lists``, #5557).
    parent_cached_rows: ClassVar[list[tuple[str, str]]] = [
        ("room_profile", "cached_location_overrides"),
        ("area", "cached_location_overrides"),
    ]

    DISCRIMINATOR_FIELD = "parent_type"
    DISCRIMINATOR_MAP = {
        LocationParentType.AREA: "area",
        LocationParentType.ROOM: "room_profile",
    }

    KEY_TYPE_DISCRIMINATOR_FIELD = "key_type"
    KEY_TYPE_DISCRIMINATOR_MAP = {
        KeyType.STAT: "stat_key",
        KeyType.RESONANCE: "resonance",
        KeyType.DAMAGE_TYPE: "damage_type",
    }

    parent_type = models.CharField(
        max_length=10,
        choices=LocationParentType.choices,
        help_text="Selects which FK (area or room_profile) is active.",
    )
    area = models.ForeignKey(
        AREA_MODEL,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="stat_overrides",
    )
    room_profile = models.ForeignKey(
        ROOM_PROFILE_MODEL,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="stat_overrides",
    )
    key_type = models.CharField(
        max_length=11,
        choices=KeyType.choices,
        default=KeyType.STAT,
        help_text="Selects which key field (stat_key, resonance, or damage_type) is active.",
    )
    stat_key = models.CharField(
        max_length=50,
        choices=StatKey.choices,
        db_index=True,
        blank=True,
        default="",
    )
    resonance = models.ForeignKey(
        "arxii.Resonance",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="cascade_overrides",
    )
    damage_type = models.ForeignKey(
        "arxii.DamageType",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="cascade_overrides",
    )
    value = models.IntegerField(
        help_text=(
            "The absolute value asserted at this level. Final read clamps to the stat's bounds row."
        ),
    )
    last_updated = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Location Value Override"
        verbose_name_plural = "Location Value Overrides"
        constraints = [
            # stat-axis uniqueness: one stat-keyed override per (area, stat_key)
            # or (room_profile, stat_key). Scoped to STAT rows via stat_key__gt=""
            # so RESONANCE rows (which have stat_key="") don't collide.
            models.UniqueConstraint(
                fields=["area", "stat_key"],
                condition=models.Q(area__isnull=False) & ~models.Q(stat_key=""),
                name="unique_override_per_area_stat",
            ),
            models.UniqueConstraint(
                fields=["room_profile", "stat_key"],
                condition=models.Q(room_profile__isnull=False) & ~models.Q(stat_key=""),
                name="unique_override_per_room_stat",
            ),
            # resonance-axis uniqueness: one resonance-keyed override per
            # (area, resonance) or (room_profile, resonance).
            models.UniqueConstraint(
                fields=["area", "resonance"],
                condition=models.Q(area__isnull=False) & models.Q(resonance__isnull=False),
                name="unique_override_per_area_resonance",
            ),
            models.UniqueConstraint(
                fields=["room_profile", "resonance"],
                condition=models.Q(room_profile__isnull=False) & models.Q(resonance__isnull=False),
                name="unique_override_per_room_resonance",
            ),
            # damage-type-axis uniqueness: one damage-type-keyed override per
            # (area, damage_type) or (room_profile, damage_type).
            models.UniqueConstraint(
                fields=["area", "damage_type"],
                condition=models.Q(area__isnull=False) & models.Q(damage_type__isnull=False),
                name="unique_override_per_area_damage_type",
            ),
            models.UniqueConstraint(
                fields=["room_profile", "damage_type"],
                condition=(
                    models.Q(room_profile__isnull=False) & models.Q(damage_type__isnull=False)
                ),
                name="unique_override_per_room_damage_type",
            ),
        ]

    def clean(self) -> None:
        """Validate BOTH discriminators (parent and key)."""
        parent_errors = self._validate_discriminator(
            self.DISCRIMINATOR_FIELD, self.DISCRIMINATOR_MAP
        )
        key_errors = self._validate_discriminator(
            self.KEY_TYPE_DISCRIMINATOR_FIELD, self.KEY_TYPE_DISCRIMINATOR_MAP
        )
        errors = {**parent_errors, **key_errors}
        if errors:
            raise ValidationError(errors)

    def __str__(self) -> str:
        target = self.get_active_target_name()
        key_label = self.stat_key if self.key_type == KeyType.STAT else f"res:{self.resonance_id}"
        return f"Override {key_label}={self.value} @ {target}"


class LocationValueModifier(PopsParentRowsMixin, DiscriminatorMixin, SharedMemoryModel):
    """An additive contribution to a stat or resonance at a specific area or room.

    Modifiers stack across the cascade chain. The effective value at a
    room is the sum of every modifier's :meth:`current_value` plus the
    per-stat default (or 0 for resonance), clamped to stat bounds —
    provided no override exists in the chain.

    Carries its own ``change_per_day`` so consuming systems can model
    decay or growth rates that depend on IC mechanics. Read-time math is
    lazy; rows are not mutated by time passing.

    Each row carries one axis value: either ``stat_key`` (StatKey enum)
    or ``resonance`` (FK to magic.Resonance), gated by ``key_type``.
    """

    # The list its room or area keeps (``world.locations.row_lists``, #5557).
    parent_cached_rows: ClassVar[list[tuple[str, str]]] = [
        ("room_profile", "cached_location_modifiers"),
        ("area", "cached_location_modifiers"),
    ]

    DISCRIMINATOR_FIELD = "parent_type"
    DISCRIMINATOR_MAP = {
        LocationParentType.AREA: "area",
        LocationParentType.ROOM: "room_profile",
    }

    KEY_TYPE_DISCRIMINATOR_FIELD = "key_type"
    KEY_TYPE_DISCRIMINATOR_MAP = {
        KeyType.STAT: "stat_key",
        KeyType.RESONANCE: "resonance",
        KeyType.DAMAGE_TYPE: "damage_type",
    }

    parent_type = models.CharField(
        max_length=10,
        choices=LocationParentType.choices,
        help_text="Selects which FK (area or room_profile) is active.",
    )
    area = models.ForeignKey(
        AREA_MODEL,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="stat_modifiers",
    )
    room_profile = models.ForeignKey(
        ROOM_PROFILE_MODEL,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="stat_modifiers",
    )
    key_type = models.CharField(
        max_length=11,
        choices=KeyType.choices,
        default=KeyType.STAT,
        help_text="Selects which key field (stat_key, resonance, or damage_type) is active.",
    )
    stat_key = models.CharField(
        max_length=50,
        choices=StatKey.choices,
        db_index=True,
        blank=True,
        default="",
    )
    resonance = models.ForeignKey(
        "arxii.Resonance",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="cascade_modifiers",
    )
    damage_type = models.ForeignKey(
        "arxii.DamageType",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="cascade_modifiers",
    )
    value = models.IntegerField(
        help_text=(
            "The magnitude at applied_at. Read-side computes the current "
            "value via change_per_day * days_elapsed."
        ),
    )
    change_per_day = models.IntegerField(
        default=0,
        help_text=(
            "Signed: negative decays toward zero, positive grows away from "
            "zero, zero is permanent. Per-row override of any per-stat "
            "default."
        ),
    )
    source = models.CharField(
        max_length=200,
        blank=True,
        help_text=(
            "Free-text label for the originating system or event. Use to "
            "bulk-clean rows when the source ends "
            "(e.g. ``LocationValueModifier.objects.filter("
            "source='rebellion_1234').delete()``)."
        ),
    )
    applied_at = models.DateTimeField(
        default=timezone.now,
        help_text="Decay anchor. Update this to 'refresh' the modifier.",
    )

    class Meta:
        verbose_name = "Location Value Modifier"
        verbose_name_plural = "Location Value Modifiers"
        indexes = [
            models.Index(fields=["area", "stat_key"]),
            models.Index(fields=["room_profile", "stat_key"]),
            models.Index(fields=["area", "resonance"]),
            models.Index(fields=["room_profile", "resonance"]),
            models.Index(fields=["area", "damage_type"]),
            models.Index(fields=["room_profile", "damage_type"]),
        ]

    def clean(self) -> None:
        """Validate BOTH discriminators (parent and key)."""
        parent_errors = self._validate_discriminator(
            self.DISCRIMINATOR_FIELD, self.DISCRIMINATOR_MAP
        )
        key_errors = self._validate_discriminator(
            self.KEY_TYPE_DISCRIMINATOR_FIELD, self.KEY_TYPE_DISCRIMINATOR_MAP
        )
        errors = {**parent_errors, **key_errors}
        if errors:
            raise ValidationError(errors)

    def current_value(self, *, now: datetime | None = None) -> int:
        """Return the lazy decay/growth-resolved value.

        Returns 0 once the modifier has crossed its original sign
        (a positive value decayed past zero, or a negative value grown
        past zero). Also returns 0 unconditionally when ``value`` is 0
        (you can't decay or grow from zero).

        Partial days truncate toward zero — a half-day with
        ``change_per_day=-1`` produces no decay. This is intentional:
        decay/growth advances in whole-day steps. Callers wanting finer
        resolution can use seconds-grained ``applied_at`` updates.
        """
        if self.value == 0 or self.change_per_day == 0:
            return self.value
        anchor = now if now is not None else timezone.now()
        elapsed = anchor - self.applied_at
        days = elapsed.total_seconds() / 86400.0
        new_value = self.value + int(self.change_per_day * days)
        if self.value > 0 and new_value <= 0:
            return 0
        if self.value < 0 and new_value >= 0:
            return 0
        return new_value

    def __str__(self) -> str:
        target = self.get_active_target_name()
        return f"Modifier {self.stat_key}+{self.value} @ {target}"


class LocationStatBound(TableCachedModel, SharedMemoryModel):
    """The inclusive range a stat's final cascade-resolved value is held to (#5350).

    One row per stat. A stat with no row is a configuration error, not unbounded. Lighting is
    signed and symmetric around 0; the other stats are non-negative, and a minimum of 0 is
    what keeps a counter from ever harming (#1514). The numbers are placeholders that staff
    tune.
    """

    stat_key = models.CharField(
        max_length=20,
        choices=StatKey.choices,
        unique=True,
        help_text="The stat these bounds hold.",
    )
    minimum = models.IntegerField(help_text="The lowest value the stat can read (inclusive).")
    maximum = models.IntegerField(help_text="The highest value the stat can read (inclusive).")

    class Meta:
        ordering = ["stat_key"]
        constraints = [
            models.CheckConstraint(
                check=models.Q(minimum__lte=models.F("maximum")),
                name="locationstatbound_minimum_lte_maximum",
            ),
        ]
        verbose_name = "Location stat bound"
        verbose_name_plural = "Location stat bounds"

    def __str__(self) -> str:
        return f"{self.stat_key}: {self.minimum} to {self.maximum}"


class LightingCapabilityEffect(SharedMemoryModel):
    """How much one felt lighting level lowers or raises a capability (#5350).

    A room's felt lighting (the lighting stat, signed and symmetric around 0) moves each
    capability that has a row here by ``level_tenths`` of a level: dim light takes half a
    level off sight, pitch dark takes all of it, and a blinding glare can take it from a
    sense that has a row at that lighting. A capability or lighting with no row is not
    moved. Staff author the rows; the numbers are placeholders that staff tune.
    """

    lighting = models.SmallIntegerField(
        help_text="The felt lighting this row applies at (the lighting stat's value).",
    )
    capability = models.ForeignKey(
        "arxii.CapabilityType",
        on_delete=models.CASCADE,
        related_name="lighting_effects",
        help_text="The capability this lighting moves.",
    )
    level_tenths = models.SmallIntegerField(
        help_text=(
            "How far the lighting moves the capability, in tenths of a level on the check "
            "curve. Negative lowers it (-5 is half a level); positive raises it."
        ),
    )

    class Meta:
        ordering = ["lighting", "capability"]
        constraints = [
            models.UniqueConstraint(
                fields=["lighting", "capability"],
                name="lightingcapabilityeffect_unique_lighting_capability",
            ),
        ]
        verbose_name = "Lighting capability effect"
        verbose_name_plural = "Lighting capability effects"

    def __str__(self) -> str:
        return f"lighting {self.lighting}: {self.capability} {self.level_tenths:+d}"


class LocationOwnership(PopsParentRowsMixin, DiscriminatorMixin, SharedMemoryModel):
    """Who holds the deed/title/claim of right to a location.

    Cascades through the area hierarchy via ``AreaClosure``: the
    most-specific active row in the chain wins. Liege/vassal nesting
    is multiple rows at different tiers; the cascade resolver picks
    the deepest naturally.

    Historical rows (``ended_at IS NOT NULL``) are kept as audit trail.
    The partial-unique constraint enforces at most one *active* owner
    per location.

    Note: ``acquired_at`` defaults to ``timezone.now`` at instance
    construction time, not save time. For most flows this is invisible
    (you call ``objects.create()``), but for backfill/import scenarios
    pass ``acquired_at`` explicitly to control the audit timestamp.
    """

    # The holding organization's ``cached_ownership_rows`` list (#2731), and the list
    # its room or area keeps (``world.locations.row_lists``, #5557).
    parent_cached_rows: ClassVar[list[tuple[str, str]]] = [
        ("holder_organization", "cached_ownership_rows"),
        ("room_profile", "cached_location_ownerships"),
        ("area", "cached_location_ownerships"),
    ]

    DISCRIMINATOR_FIELD = "parent_type"
    DISCRIMINATOR_MAP = {
        LocationParentType.AREA: "area",
        LocationParentType.ROOM: "room_profile",
    }

    parent_type = models.CharField(
        max_length=10,
        choices=LocationParentType.choices,
        help_text="Selects which parent FK (area or room_profile) is active.",
    )
    area = models.ForeignKey(
        AREA_MODEL,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="ownership_records",
    )
    room_profile = models.ForeignKey(
        ROOM_PROFILE_MODEL,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="ownership_records",
    )

    holder_type = models.CharField(
        max_length=20,
        choices=HolderType.choices,
        help_text="Selects which holder FK (persona or organization) is active.",
    )
    holder_persona = models.ForeignKey(
        "arxii.Persona",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="ownership_records",
    )
    holder_organization = models.ForeignKey(
        "arxii.Organization",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="ownership_records",
    )

    acquired_at = models.DateTimeField(default=timezone.now)
    ended_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text="When this party ceased to be the owner. NULL = currently active.",
    )
    notes = models.CharField(
        max_length=200,
        blank=True,
        help_text="Free-text provenance: 'via inheritance from House X', 'purchased 1234'.",
    )

    HOLDER_DISCRIMINATOR_FIELD = "holder_type"
    HOLDER_DISCRIMINATOR_MAP = {
        HolderType.PERSONA: "holder_persona",
        HolderType.ORGANIZATION: "holder_organization",
    }

    class Meta:
        verbose_name = "Location Ownership"
        verbose_name_plural = "Location Ownerships"
        constraints = [
            models.UniqueConstraint(
                fields=["area"],
                condition=models.Q(area__isnull=False) & models.Q(ended_at__isnull=True),
                name="unique_active_ownership_per_area",
            ),
            models.UniqueConstraint(
                fields=["room_profile"],
                condition=models.Q(room_profile__isnull=False) & models.Q(ended_at__isnull=True),
                name="unique_active_ownership_per_room",
            ),
        ]

    def clean(self) -> None:
        """Validate BOTH discriminators (parent and holder), collecting all errors."""
        parent_errors = self._validate_discriminator(
            self.DISCRIMINATOR_FIELD, self.DISCRIMINATOR_MAP
        )
        holder_errors = self._validate_discriminator(
            self.HOLDER_DISCRIMINATOR_FIELD, self.HOLDER_DISCRIMINATOR_MAP
        )
        errors = {**parent_errors, **holder_errors}
        if errors:
            raise ValidationError(errors)

    def __str__(self) -> str:
        target = self.get_active_target_name()
        holder_field = self.HOLDER_DISCRIMINATOR_MAP.get(self.holder_type)
        holder = getattr(self, holder_field, None) if holder_field else None
        holder_name = str(holder) if holder is not None else "(deleted)"
        active = "active" if self.ended_at is None else "historical"
        return f"Ownership of {target} by {holder_name} ({active})"


class LocationTenancy(PopsParentRowsMixin, DiscriminatorMixin, SharedMemoryModel):
    """A granted, time-bound right to use a specific location.

    Does NOT cascade most-specific-wins. The ``current_tenants`` read
    collects ALL applicable rows: room-level tenancies plus
    ancestor-area-level tenancies (a noble with tenancy of "the west
    wing" is a tenant of every Room within it). Multiple concurrent
    tenancies are allowed (married couple, lease holder + roommate,
    communal bunkroom).

    Historical rows are kept (``ends_at < now`` or set to the moment of
    eviction). Active filter is ``ends_at IS NULL OR ends_at > now()``.

    Note: ``started_at`` defaults to ``timezone.now`` at instance
    construction time, not save time. Pass it explicitly for backfill /
    historical import.
    """

    # The renting organization's ``cached_tenancy_rows`` list (#2731), and the list
    # its room or area keeps (``world.locations.row_lists``, #5557).
    parent_cached_rows: ClassVar[list[tuple[str, str]]] = [
        ("tenant_organization", "cached_tenancy_rows"),
        ("room_profile", "cached_location_tenancies"),
        ("area", "cached_location_tenancies"),
    ]

    DISCRIMINATOR_FIELD = "parent_type"
    DISCRIMINATOR_MAP = {
        LocationParentType.AREA: "area",
        LocationParentType.ROOM: "room_profile",
    }

    parent_type = models.CharField(
        max_length=10,
        choices=LocationParentType.choices,
        help_text="Selects which parent FK (area or room_profile) is active.",
    )
    area = models.ForeignKey(
        AREA_MODEL,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="tenancy_records",
    )
    room_profile = models.ForeignKey(
        ROOM_PROFILE_MODEL,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="tenancy_records",
    )

    tenant_type = models.CharField(
        max_length=20,
        choices=HolderType.choices,
        help_text="Selects which tenant FK (persona or organization) is active.",
    )
    tenant_persona = models.ForeignKey(
        "arxii.Persona",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="tenancies",
    )
    tenant_organization = models.ForeignKey(
        "arxii.Organization",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="tenancies",
    )

    # #3902 — which rung of the access ladder this grant confers. A key is not a
    # tenancy: a trusted guest may come and go and nothing else, while a trustee may
    # act for the owner.
    #
    # This is the AUTHORITY axis. ``is_primary_home`` below is the RESIDENCE axis and
    # they are independent: a trustee (a seneschal, say) may hold real authority over
    # a keep they have never slept in, and residence is what the sheet's Tenanted
    # Rooms card and prestige actually want. (Stables capacity still reads TENANT as
    # a proxy for residence; the model has no multi-place residence fact yet.)
    #
    # The default is GUEST, the LOWEST rung, deliberately. #3923's lesson is that the
    # dangerous default is the permissive one: a writer who forgets this kwarg and
    # mints a Guest produces "my key does not work", which someone reports; one who
    # forgets and mints a Tenant produces a silent over-grant nobody sees. Existing
    # rows are a separate question and the migration answers it — they were all
    # written meaning TENANT, so 0147 fills them with that via preserve_default=False
    # and the model default reverts to GUEST for everything after.
    kind = models.CharField(
        max_length=10,
        choices=LocationRole.choices,
        default=LocationRole.GUEST,
        help_text=(
            "What this grant lets the holder do. Guest: visitation only. Tenant: live "
            "here, furnish it, hand out guest keys. Trustee: also structural work and "
            "granting tenancy."
        ),
    )
    # #3902 — who handed this grant over. Nullable and deliberately so: a system grant
    # has no granting persona (character generation's starting residence, admin, seeds,
    # and every row that predates this field). NULL means "the world granted this",
    # never "unknown".
    granted_by = models.ForeignKey(
        "arxii.Persona",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="tenancies_granted",
        help_text="The persona who granted this. NULL for system/staff grants.",
    )

    started_at = models.DateTimeField(default=timezone.now)
    ends_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text="When the tenancy ends. NULL = indefinite, revocable.",
    )
    is_primary_home = models.BooleanField(
        default=False,
        help_text=(
            "This room tenancy is the persona's designated home (#670) — the "
            "Arx-1 addhome. One per persona (partial unique below; the "
            "constraint covers ends_at IS NULL, the service layer the "
            "future-dated rest). Drives prestige_from_dwellings; persona "
            "tenancies on rooms only."
        ),
    )
    notes = models.CharField(
        max_length=200,
        blank=True,
        help_text=("Free-text terms. Rent and structured lease fields live in the economy system."),
    )

    TENANT_DISCRIMINATOR_FIELD = "tenant_type"
    TENANT_DISCRIMINATOR_MAP = {
        HolderType.PERSONA: "tenant_persona",
        HolderType.ORGANIZATION: "tenant_organization",
    }

    class Meta:
        verbose_name = "Location Tenancy"
        verbose_name_plural = "Location Tenancies"
        indexes = [
            models.Index(fields=["area", "ends_at"]),
            models.Index(fields=["room_profile", "ends_at"]),
        ]
        constraints = [
            # Partial unique IS the index — no duplicate Meta.indexes entry.
            models.UniqueConstraint(
                fields=["tenant_persona"],
                condition=models.Q(is_primary_home=True, ends_at__isnull=True),
                name="one_active_primary_home_per_persona",
            ),
        ]

    def clean(self) -> None:
        """Validate BOTH discriminators (parent and tenant), collecting all errors."""
        parent_errors = self._validate_discriminator(
            self.DISCRIMINATOR_FIELD, self.DISCRIMINATOR_MAP
        )
        tenant_errors = self._validate_discriminator(
            self.TENANT_DISCRIMINATOR_FIELD, self.TENANT_DISCRIMINATOR_MAP
        )
        errors = {**parent_errors, **tenant_errors}
        if errors:
            raise ValidationError(errors)

    def __str__(self) -> str:
        target = self.get_active_target_name()
        tenant_field = self.TENANT_DISCRIMINATOR_MAP.get(self.tenant_type)
        tenant = getattr(self, tenant_field, None) if tenant_field else None
        tenant_name = str(tenant) if tenant is not None else "(deleted)"
        if self.ends_at is None or self.ends_at > timezone.now():
            state = "active"
        else:
            state = "expired"
        return f"Tenancy of {target} by {tenant_name} ({state})"
