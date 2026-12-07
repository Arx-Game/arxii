"""The thread perk catalog (#4458).

A thread perk is something a thread can buy with the perk points its level earns. The catalog
is the table that held vow focus picks (#4759), renamed and widened: the rename kept every
primary key, so the vow rows that point at a pick (``VowAddedEffect``, ``VowSituationalPerk``
and ``VowStatScaling``) still point at the same perk. ``VowFocusPick`` stays in
``world.covenants.models`` as a proxy of ``ThreadPerk`` over the perks made for a covenant
role thread, and the vow builder and the vow readers keep using that name.

A perk says which threads are offered it through its ``target_*`` columns, ``target_kind``,
``resonance``, ``affinity``, ``min_thread_level`` and the rest of the fit fields. What the perk
does is whatever its effect rows name (a condition template, a cast payload, vow rows).
"""

from __future__ import annotations

from typing import ClassVar

from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import F, Q

from core.managers import ArxSharedMemoryManager, ArxSharedMemoryQuerySet
from core.models import ArxSharedMemoryModel as SharedMemoryModel
from core.natural_keys import NaturalKeyManager, NaturalKeyMixin
from evennia_extensions.cached_property import PopsParentRowsMixin, PrunedCachedProperty
from evennia_extensions.mixins import RelatedCacheClearingMixin
from world.achievements.models import DiscoverableContent
from world.contributors.models import CreditedContent
from world.covenants.constants import (
    FOCUS_PICK_FREQUENCY_LIMIT_KINDS,
    FOCUS_PICK_LIMIT_FREQUENCY_FULL,
    FOCUS_PICK_REDUCTION_LIMIT_KINDS,
    VOW_FOCUS_PICK_RESPEC_AP_COST_DEFAULT,
    VOW_FOCUS_PICK_VALUE_DEFAULT,
    FocusPickLimitKind,
)
from world.magic.constants import SoulTetherRole, TargetKind
from world.magic.models.techniques import AbstractAppliedCondition, AbstractDamageProfile
from world.traits.models import TraitType

ACCOUNT_DB_MODEL = "accounts.AccountDB"
THREAD_MODEL = "arxii.Thread"
THREAD_PERK_MODEL = "arxii.ThreadPerk"

#: Each target column of a perk and the thread kind it belongs to. A perk names at most one of
#: these columns, and the one it names must match its ``target_kind``.
PERK_TARGET_COLUMNS: tuple[tuple[str, str], ...] = (
    ("target_trait", TargetKind.TRAIT),
    ("target_technique", TargetKind.TECHNIQUE),
    ("target_gift", TargetKind.GIFT),
    ("target_facet", TargetKind.FACET),
    ("target_covenant_role", TargetKind.COVENANT_ROLE),
    ("target_mantle", TargetKind.MANTLE),
    ("target_organization", TargetKind.ORGANIZATION),
)

_RELATIONSHIP_KINDS = (TargetKind.RELATIONSHIP_TRACK, TargetKind.RELATIONSHIP_CAPSTONE)


def _at_most_one_target() -> Q:
    """Either no target column is set, or exactly one is."""
    names = [name for name, _ in PERK_TARGET_COLUMNS]
    none_set = Q(**{f"{name}__isnull": True for name in names})
    only_one = [
        Q(**{f"{name}__isnull": False})
        & Q(**{f"{other}__isnull": True for other in names if other != name})
        for name in names
    ]
    combined = none_set
    for clause in only_one:
        combined |= clause
    return combined


def _kind_is(*kinds: str) -> Q:
    """The perk's ``target_kind`` is set and is one of ``kinds``.

    ``target_kind`` is nullable (blank fits every kind), and a comparison with NULL is NULL,
    which a check constraint lets through. Naming ``isnull=False`` makes a blank kind fail.
    """
    return Q(target_kind__isnull=False) & Q(target_kind__in=kinds)


def _targets_match_kind() -> Q:
    """Every target column that is set belongs to the perk's ``target_kind``.

    A perk with a blank kind fits every kind, so it names no target at all.
    """
    combined = Q()
    for name, kind in PERK_TARGET_COLUMNS:
        combined &= Q(**{f"{name}__isnull": True}) | _kind_is(kind)
    return combined


class ThreadPerkManager(NaturalKeyManager):
    """Manager for ThreadPerk with natural key support."""


class ThreadPerk(NaturalKeyMixin, DiscoverableContent, CreditedContent, SharedMemoryModel):
    """One perk in the catalog a thread buys from (#4458; was ``VowFocusPick``, #4759).

    ``value`` is a placeholder point score for what the perk adds, until the simulator sets it.
    The cost a thread pays is worked out from the value and the perk's limits by
    ``world.magic.services.perks.perk_cost`` and is never stored. ``min_thread_level`` is the
    lowest thread level that can buy the perk, and it can be any level.
    """

    name = models.CharField(
        max_length=80,
        unique=True,
        help_text="Name staff and players see for this perk. Unique across the catalog.",
    )
    description = models.TextField(
        blank=True,
        help_text="What the perk usually looks like, in the words players read.",
    )
    description_guidance = models.TextField(
        blank=True,
        help_text="What a player's own description of this perk should keep to.",
    )

    target_kind = models.CharField(
        max_length=32,
        choices=TargetKind.choices,
        null=True,
        blank=True,
        help_text=(
            "The kind of thread this perk fits. Leave empty to fit every kind. What the perk "
            "affects is whatever its effect rows name."
        ),
    )
    target_trait = models.ForeignKey(
        "arxii.Trait",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="thread_perks",
        help_text="Fits only threads on this trait. Set only with the Trait kind.",
    )
    target_technique = models.ForeignKey(
        "arxii.Technique",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="thread_perks",
        help_text="Fits only threads on this technique. Set only with the Technique kind.",
    )
    target_gift = models.ForeignKey(
        "arxii.Gift",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="thread_perks",
        help_text="Fits only threads on this gift. Set only with the Gift kind.",
    )
    target_facet = models.ForeignKey(
        "arxii.Facet",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="thread_perks",
        help_text="Fits only threads on this facet. Set only with the Facet kind.",
    )
    target_covenant_role = models.ForeignKey(
        "arxii.CovenantRole",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="focus_picks",
        help_text=(
            "The vow (covenant role) whose catalog this perk belongs to. Set only with the "
            "Covenant Role kind."
        ),
    )
    target_mantle = models.ForeignKey(
        "arxii.Mantle",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="thread_perks",
        help_text="Fits only threads on this mantle. Set only with the Mantle kind.",
    )
    target_organization = models.ForeignKey(
        "arxii.Organization",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="thread_perks",
        help_text="Fits only threads on this organization. Set only with the Organization kind.",
    )
    target_relationship_type = models.ForeignKey(
        "arxii.RelationshipType",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="thread_perks",
        help_text=(
            "Fits a relationship thread whose tie carries an open label of this type. Set only "
            "with a relationship kind."
        ),
    )
    former_relationship_type = models.ForeignKey(
        "arxii.RelationshipType",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="thread_perks_formerly",
        help_text=(
            "Narrows a relationship perk to a tie that carried a label of this type before. "
            "Set only with a relationship kind."
        ),
    )
    soul_tether_role = models.CharField(
        max_length=16,
        choices=SoulTetherRole.choices,
        blank=True,
        default="",
        help_text=(
            "Fits only the Soul Tether thread of a character in this role. Set only with the "
            "Relationship Capstone kind."
        ),
    )
    trait_type = models.CharField(
        max_length=16,
        choices=TraitType.choices,
        blank=True,
        default="",
        help_text="Stat or skill, when the perk fits every stat thread or every skill thread.",
    )
    resonance = models.ForeignKey(
        "arxii.Resonance",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="thread_perks",
        help_text="The resonance the perk is made for. Leave empty with no affinity for any.",
    )
    affinity = models.ForeignKey(
        "arxii.Affinity",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="thread_perks",
        help_text="Every resonance of this affinity. Set this or a resonance, not both.",
    )
    min_thread_level = models.PositiveSmallIntegerField(
        help_text="The lowest thread level that can buy this perk.",
    )
    required_resonance_points = models.PositiveIntegerField(
        default=0,
        help_text=(
            "Points of its resonance or affinity the thread must have for the perk to be "
            "bought and to stay active."
        ),
    )
    required_facet = models.ForeignKey(
        "arxii.Facet",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="thread_perks_requiring",
        help_text="The Motif must hold this facet before the perk can be bought.",
    )
    value = models.PositiveIntegerField(
        default=VOW_FOCUS_PICK_VALUE_DEFAULT,
        validators=[MinValueValidator(1)],
        help_text=(
            "Points this perk is worth before its limits. A placeholder until the "
            "simulator sets it. Its limits lower this to the cost."
        ),
    )
    requires = models.ForeignKey(
        "self",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="required_by",
        help_text="A perk the thread must already hold before this one can be bought.",
    )
    condition_template = models.OneToOneField(
        "arxii.ConditionTemplate",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="thread_perk",
        help_text="The condition put on the holder while the perk is active.",
    )
    flat_intensity_delta = models.SmallIntegerField(
        default=0,
        help_text="Flat modifier added to the technique's intensity on a cast.",
    )
    # What a viewer reads on a holder who has written nothing (#5403).
    look_text = models.TextField(blank=True, default="", db_default="")
    # Was ``narrative_snippet``; renamed, so the data stayed (#5403).
    sight_text = models.TextField(blank=True)
    creation_point_cost = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        help_text="Character-creation points to take this perk. Blank = not offered in creation.",
    )
    codex_entry = models.ForeignKey(
        "arxii.CodexEntry",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="thread_perks",
        help_text="The codex entry a holder learns of.",
    )

    objects = ThreadPerkManager()

    class Meta:
        ordering = ["target_covenant_role__slug", "min_thread_level", "name"]
        constraints = [
            models.CheckConstraint(
                check=_at_most_one_target(),
                name="thread_perk_at_most_one_target",
                violation_error_message="A perk names at most one target.",
            ),
            models.CheckConstraint(
                check=_targets_match_kind(),
                name="thread_perk_target_matches_kind",
                violation_error_message="A perk's target must match its thread kind.",
            ),
            models.CheckConstraint(
                check=(
                    (
                        Q(target_relationship_type__isnull=True)
                        & Q(former_relationship_type__isnull=True)
                    )
                    | _kind_is(*_RELATIONSHIP_KINDS)
                ),
                name="thread_perk_relationship_type_needs_relationship_kind",
                violation_error_message=(
                    "A relationship type fits only a relationship or capstone thread kind."
                ),
            ),
            models.CheckConstraint(
                check=Q(soul_tether_role="") | _kind_is(TargetKind.RELATIONSHIP_CAPSTONE),
                name="thread_perk_soul_tether_role_needs_capstone_kind",
                violation_error_message=(
                    "A Soul Tether role fits only the Relationship Capstone thread kind."
                ),
            ),
            models.CheckConstraint(
                check=Q(trait_type="") | _kind_is(TargetKind.TRAIT),
                name="thread_perk_trait_type_needs_trait_kind",
                violation_error_message="Stat or skill fits only the Trait thread kind.",
            ),
            models.CheckConstraint(
                check=Q(resonance__isnull=True) | Q(affinity__isnull=True),
                name="thread_perk_resonance_or_affinity",
                violation_error_message="A perk names a resonance or an affinity, not both.",
            ),
            models.CheckConstraint(
                check=Q(requires__isnull=True) | ~Q(requires=F("pk")),
                name="thread_perk_requires_not_self",
                violation_error_message="A perk cannot require itself.",
            ),
        ]

    class NaturalKeyConfig:
        fields = ["name"]

    def __str__(self) -> str:
        return f"{self.name} (level {self.min_thread_level})"

    @PrunedCachedProperty
    def cached_limits(self) -> list[ThreadPerkLimit]:
        """This perk's limits; a limit's save or delete clears it.

        Read with a query of its own and never through ``self.limits.all()``, which would
        hand back a list an earlier ``prefetch_related("limits")`` parked on this row.
        """
        return list(ThreadPerkLimit.objects.filter(perk_id=self.pk))


class ThreadPerkLimitManager(NaturalKeyManager):
    """Manager for ThreadPerkLimit with natural key support."""


class ThreadPerkLimit(
    RelatedCacheClearingMixin, NaturalKeyMixin, CreditedContent, SharedMemoryModel
):
    """One limit on a thread perk, which lowers the perk's cost (#4759, #4458).

    A SELF, TARGET, SETTING or TIMING limit multiplies the cost by how often it
    is met (``frequency_tenths / 10``). An EXPOSURE or COST limit costs something
    on every use, so it takes a flat ``reduction`` off instead. Each kind reads
    only its own column; ``clean()`` refuses the other. One limit of each kind
    per perk: fold two target conditions into one limit whose frequency covers
    both.
    """

    related_cache_fields: ClassVar[list[str]] = ["perk"]

    perk = models.ForeignKey(
        THREAD_PERK_MODEL,
        on_delete=models.CASCADE,
        related_name="limits",
        help_text="The perk this limit narrows.",
    )
    kind = models.CharField(
        max_length=20,
        choices=FocusPickLimitKind.choices,
        help_text=(
            "Self, Target, Setting or Timing: a condition on when the perk works, priced "
            "by how often it is met. Exposure or Cost: something the perk costs on every "
            "use, priced by a flat reduction."
        ),
    )
    frequency_tenths = models.PositiveSmallIntegerField(
        default=FOCUS_PICK_LIMIT_FREQUENCY_FULL,
        validators=[MinValueValidator(1), MaxValueValidator(FOCUS_PICK_LIMIT_FREQUENCY_FULL)],
        help_text=(
            "How often the limit is met, in tenths (1 to 10). Common 6, uncommon 5, "
            "rare 3. Self, Target, Setting and Timing limits only; leave at 10 otherwise."
        ),
    )
    reduction = models.PositiveSmallIntegerField(
        default=0,
        help_text=(
            "Points taken off the cost. Exposure and Cost limits only; leave at 0 otherwise."
        ),
    )
    description = models.TextField(
        blank=True,
        help_text="The limit in plain words, e.g. 'only against a target someone holds'.",
    )

    objects = ThreadPerkLimitManager()

    class Meta:
        ordering = ["perk", "kind"]
        constraints = [
            models.UniqueConstraint(
                fields=["perk", "kind"],
                name="vow_focus_pick_limit_one_per_kind",
            ),
        ]

    class NaturalKeyConfig:
        fields = ["perk", "kind"]
        dependencies = [THREAD_PERK_MODEL]

    def __str__(self) -> str:
        return f"{self.perk.name}: {self.get_kind_display()} limit"

    def clean(self) -> None:
        """Refuse a column the limit's kind does not read, so no limit is ignored."""
        super().clean()
        if self.kind in FOCUS_PICK_FREQUENCY_LIMIT_KINDS and self.reduction:
            raise ValidationError(
                {
                    "reduction": (
                        f"A {self.get_kind_display()} limit is priced by its frequency, "
                        "not a reduction. Leave the reduction at 0."
                    )
                }
            )
        if (
            self.kind in FOCUS_PICK_REDUCTION_LIMIT_KINDS
            and self.frequency_tenths is not None
            and self.frequency_tenths != FOCUS_PICK_LIMIT_FREQUENCY_FULL
        ):
            raise ValidationError(
                {
                    "frequency_tenths": (
                        f"A {self.get_kind_display()} limit is priced by its reduction, "
                        f"not a frequency. Leave the frequency at "
                        f"{FOCUS_PICK_LIMIT_FREQUENCY_FULL}."
                    )
                }
            )


class ThreadPerkConfig(SharedMemoryModel):
    """Singleton (pk=1): the perk tuning that is not per perk (#4458; was #4759's config).

    ``refund_ap_cost`` is what refunding a perk takes from the weekly action points (#4940).
    Lazy-created through ``world.magic.services.perks.thread_perk_config()`` with the default,
    like ``SecondaryVowConfig``. Updated in the Django admin.
    """

    objects = ArxSharedMemoryManager()

    refund_ap_cost = models.PositiveSmallIntegerField(
        default=VOW_FOCUS_PICK_RESPEC_AP_COST_DEFAULT,
        verbose_name="Refund AP cost",
        help_text=("A player spends this many action points to refund a perk. Zero makes it free."),
    )
    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(
        ACCOUNT_DB_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="thread_perk_config_updates",
        help_text="The staff account that last changed this config.",
    )

    class Meta:
        ordering = ["pk"]

    def __str__(self) -> str:
        return "Thread perk settings"


class ThreadPerkHoldingQuerySet(ArxSharedMemoryQuerySet):
    """Queryset for ThreadPerkHolding. ``held()`` is the one way to tell held from refunded."""

    def held(self) -> ThreadPerkHoldingQuerySet:
        """Rows that are still held: a refund sets ``refunded_at`` and the row stays."""
        return self.filter(refunded_at__isnull=True)


class ThreadPerkHolding(PopsParentRowsMixin, SharedMemoryModel):
    """One perk a thread holds (#4458): a purchase, the owner's own text and a refund date.

    ``points_spent`` is what the thread paid on the day it bought the perk, while the perk is
    held. Staff can change a perk's value later, so the amount cannot be worked out again. A
    creation pick is paid in creation points, so its ``points_spent`` is 0. A refund sets
    ``refunded_at``, sets ``points_spent`` to 0 and keeps the row, so the game never deletes
    the name and description the player wrote. A refunded row is
    not a held perk: it spends no points, applies nothing and does not meet another perk's
    ``requires``. Every reader of held perks goes through ``ThreadPerkHolding.objects.held()``
    (or ``.held()`` on a filtered queryset). Whether the perk is active is not stored: the
    perk's condition is the one stored consequence, and ``sync_thread_perks`` is its only
    writer.
    """

    # The thread's ``cached_perk_holdings`` list (#5403).
    parent_cached_rows: ClassVar[list[tuple[str, str]]] = [("thread", "cached_perk_holdings")]

    thread = models.ForeignKey(
        THREAD_MODEL,
        on_delete=models.CASCADE,
        related_name="perk_holdings",
        help_text="The thread that holds the perk.",
    )
    perk = models.ForeignKey(
        THREAD_PERK_MODEL,
        on_delete=models.PROTECT,
        related_name="holdings",
        help_text="The perk held.",
    )
    custom_name = models.CharField(
        max_length=80,
        blank=True,
        help_text="The name the player gave this perk. Blank shows the perk's own name.",
    )
    custom_description = models.TextField(
        blank=True,
        help_text="The description the player wrote. Blank shows the perk's own description.",
    )
    # The player's own lines for the eye and for magical sight (#5403). Blank shows the
    # staff text. Never cleared by a refund.
    custom_look_text = models.TextField(blank=True, default="", db_default="")
    custom_sight_text = models.TextField(blank=True, default="", db_default="")
    points_spent = models.PositiveIntegerField(
        default=0,
        help_text="Perk points the thread paid when it bought this perk. 0 for a creation pick.",
    )
    acquired_at = models.DateTimeField(auto_now_add=True)
    refunded_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text="When the perk was refunded. Empty while the perk is held.",
    )

    objects = ThreadPerkHoldingQuerySet.as_manager()

    class Meta:
        ordering = ["thread_id", "acquired_at", "pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["thread", "perk"],
                name="thread_perk_holding_one_per_thread_and_perk",
            ),
        ]

    def __str__(self) -> str:
        state = "refunded" if self.refunded_at is not None else "held"
        return f"{self.custom_name or self.perk.name} ({state})"


class ThreadPerkShown(PopsParentRowsMixin, SharedMemoryModel):
    """One held perk its player switched on for one persona (#5403).

    A perk shows on a persona only where this row exists. A refund keeps the row, and
    readers ignore it because they go through ``ThreadPerkHolding.objects.held()``.
    """

    # The persona's ``cached_shown_perks`` list (#5403).
    parent_cached_rows: ClassVar[list[tuple[str, str]]] = [("persona", "cached_shown_perks")]

    holding = models.ForeignKey(
        "arxii.ThreadPerkHolding",
        on_delete=models.CASCADE,
        related_name="shown_on",
    )
    persona = models.ForeignKey(
        "arxii.Persona",
        on_delete=models.CASCADE,
        related_name="shown_perks",
    )

    class Meta:
        ordering = ["holding", "persona"]
        verbose_name = "shown perk"
        constraints = [
            models.UniqueConstraint(
                fields=["holding", "persona"],
                name="thread_perk_shown_once_per_persona",
            ),
        ]

    def __str__(self) -> str:
        return f"holding {self.holding_id} on persona {self.persona_id}"


class ThreadPerkDamageProfile(NaturalKeyMixin, AbstractDamageProfile):
    """Damage a thread perk adds to a cast (the cast payload signatures once carried)."""

    perk = models.ForeignKey(
        THREAD_PERK_MODEL,
        on_delete=models.CASCADE,
        related_name="damage_profiles",
    )

    objects = NaturalKeyManager()

    class NaturalKeyConfig:
        fields = ["perk", "damage_type"]
        dependencies = [THREAD_PERK_MODEL, "arxii.DamageType"]

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["perk", "damage_type"],
                condition=models.Q(damage_type__isnull=False),
                name="thread_perk_damage_profile_per_type",
            ),
            models.UniqueConstraint(
                fields=["perk"],
                condition=models.Q(damage_type__isnull=True),
                name="thread_perk_untyped_damage_profile",
            ),
        ]


class ThreadPerkAppliedCondition(NaturalKeyMixin, AbstractAppliedCondition):
    """A condition a thread perk applies on a cast (mirrors the signature bonus's)."""

    perk = models.ForeignKey(
        THREAD_PERK_MODEL,
        on_delete=models.CASCADE,
        related_name="condition_applications",
    )

    objects = NaturalKeyManager()

    class NaturalKeyConfig:
        fields = ["perk", "condition", "target_kind"]
        dependencies = [THREAD_PERK_MODEL, "arxii.ConditionTemplate"]

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["perk", "condition", "target_kind"],
                name="thread_perk_applied_condition_unique",
            ),
        ]


__all__ = [
    "PERK_TARGET_COLUMNS",
    "ThreadPerk",
    "ThreadPerkAppliedCondition",
    "ThreadPerkConfig",
    "ThreadPerkDamageProfile",
    "ThreadPerkHolding",
    "ThreadPerkHoldingQuerySet",
    "ThreadPerkLimit",
    "ThreadPerkShown",
]
