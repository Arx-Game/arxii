"""Gifts and Traditions — character magical portfolios and schools.

Gifts are thematic collections of magical techniques.
Traditions represent schools of practice or philosophy.
"""

from typing import ClassVar

from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q
from django.utils.functional import cached_property

from core.models import ArxSharedMemoryModel as SharedMemoryModel
from core.natural_keys import NaturalKeyManager, NaturalKeyMixin
from evennia_extensions.cached_property import PopsParentRowsMixin, PrunedCachedProperty
from world.contributors.models import CreditedContent
from world.items.constants import GearArchetype
from world.magic.constants import (
    AFFINITY_ABYSSAL,
    AFFINITY_CELESTIAL,
    AcquisitionOrigin,
    GiftKind,
)
from world.magic.models.affinity import Resonance

# Lazy model reference (Django app_label.ModelName), extracted to satisfy S1192.
CHARACTER_SHEET_MODEL = "arxii.CharacterSheet"


class GiftManager(NaturalKeyManager):
    """Manager for Gift with natural key support."""


class Gift(NaturalKeyMixin, CreditedContent, SharedMemoryModel):
    """
    A thematic collection of magical powers.

    Gifts represent a character's supernatural portfolio - like "Shadow Majesty"
    for dark regal influence. Each Gift contains multiple Powers that unlock
    as the character levels.

    Affinities and Resonances are proper domain models.
    """

    name = models.CharField(
        max_length=200,
        unique=True,
        help_text="Display name for this gift.",
    )
    description = models.TextField(
        blank=True,
        help_text="Player-facing description of this gift.",
    )
    kind = models.CharField(
        max_length=16,
        choices=GiftKind.choices,
        default=GiftKind.MAJOR,
        db_index=True,
        help_text=(
            "Major: the one CG-chosen gift. Minor: shared/acquirable gifts that "
            "species abilities and in-play powers are delivered as (ADR-0050)."
        ),
    )
    # on_delete=PROTECT, deliberately unlike Species.parent, which CASCADEs
    # (#2891, ADR-0192). Facet.parent used to be the second such precedent; #3776
    # flattened Facet and removed it. A child gift is not a taxonomy leaf
    # that is meaningless without its parent — it is a self-standing playable
    # gift that characters hold (CharacterGift) and thread (Thread.target_gift).
    # Cascading from the umbrella would delete gifts carrying live character
    # state; PROTECT forces the author to re-parent the kinds first.
    parent = models.ForeignKey(
        "self",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="children",
        help_text=(
            "Umbrella gift this gift hangs beneath. A character holding this gift "
            "also reaches the parent's techniques, on one thread "
            "(e.g. Vulpi.parent = Khati)."
        ),
    )
    resonances = models.ManyToManyField(
        Resonance,
        blank=True,
        related_name="gifts",
        help_text=(
            "Resonances this gift is associated with. Limits nothing: any resonance a "
            "character holds can feed the gift's thread. Used only as the default when a "
            "grant names no resonance: the thread takes the first of these the character "
            "holds, else the first."
        ),
    )
    creator = models.ForeignKey(
        CHARACTER_SHEET_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="created_gifts",
        help_text="Character who created this gift.",
    )
    codex_entry = models.ForeignKey(
        "arxii.CodexEntry",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="gifts",
        help_text="Lore entry this gift is bound to, if any.",
    )
    # A Minor Gift (species ability, in-play power) is magic the character never
    # chose, so tying its casting manner to whatever Path they DID choose gives the
    # gift itself no say — a Khati's species magic would be as loud as their Path
    # (#2905). This lets a gift impose its own casting style directly, overriding
    # the caster's Path style when set. Null = defer to the caster's Path, as before
    # (today's behavior, and every Major Gift's expected behavior).
    style = models.ForeignKey(
        "arxii.TechniqueStyle",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="gifts",
        help_text=(
            "Casting style this gift imposes, overriding the caster's Path style "
            "(#2905). Its skill is the one this gift's casts add (#5002). Null = defer "
            "to the caster's Path style and its skill."
        ),
    )
    # The gift points at the item primitive (ADR-0010). The weapon made from it carries
    # ItemInstance.natural_weapon_gift back to this gift, so a plain copy of the same
    # template stays ordinary gear (#4898).
    natural_weapon_template = models.ForeignKey(
        "arxii.ItemTemplate",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="natural_weapon_gifts",
        limit_choices_to={"gear_archetype": GearArchetype.UNARMED},
        help_text=(
            "Claws, a bite or horns this gift gives its holder: an Unarmed item template "
            "worn at the skin layer. Made and equipped once when the gift is gained; it "
            "comes off only if the gift is lost. Blank = no natural weapon."
        ),
    )
    ultimate_techniques = models.ManyToManyField(
        "arxii.Technique",
        blank=True,
        related_name="ultimate_for_gifts",
        limit_choices_to={"is_ultimate": True},
        help_text=(
            "#4118: this MINOR gift's ultimates, revealed at Audere to any character holding "
            "it (Path-agnostic). Minor gifts only: a major gift's ultimates hang on its "
            "Path Gift Grants. Empty is fine; a minor gift needs no ultimate."
        ),
    )

    substance = models.ForeignKey(
        "arxii.Substance",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="gifts",
        help_text=(
            "What this gift works through, such as fire or shadow (#5125). Every major gift "
            "has one; a minor gift has none. A caster of the gift is stronger where Primum of "
            "this substance is held."
        ),
    )

    objects = GiftManager()

    class NaturalKeyConfig:
        fields = ["name"]
        dependencies = ["arxii.Substance"]

    class Meta:
        constraints = [
            models.CheckConstraint(
                check=models.Q(substance__isnull=True) | models.Q(kind=GiftKind.MAJOR),
                name="magic_gift_substance_major_only",
            ),
        ]

    def __str__(self) -> str:
        return self.name

    def clean(self) -> None:
        super().clean()
        if self.kind == GiftKind.MINOR and self.substance_id is not None:
            raise ValidationError({"substance": "A minor gift has no substance; clear it."})
        if self.kind == GiftKind.MAJOR and self.pk and self.ultimate_techniques.exists():
            raise ValidationError(
                {
                    "kind": "A major gift's ultimates hang on its Path Gift Grants; clear "
                    "ultimate_techniques first."
                }
            )

    def get_affinity_breakdown(self) -> dict[str, int]:
        """Derive affinity from resonances' affinities."""
        counts: dict[str, int] = {}
        for resonance in self.resonances.select_related("affinity").all():
            aff_name = resonance.affinity.name
            counts[aff_name] = counts.get(aff_name, 0) + 1
        return counts

    @PrunedCachedProperty
    def cached_resonances(self) -> list:
        """Resonances for this gift. Supports Prefetch(to_attr=)."""
        return list(self.resonances.all())

    @cached_property
    def cached_techniques(self) -> list:
        """Techniques for this gift. Supports Prefetch(to_attr=).

        This gift's OWN techniques — deliberately not widened to the lineage,
        because it is the ``Prefetch(to_attr="cached_techniques")`` target for
        the gift API. Use ``inherited_techniques`` for "everything a holder of
        this gift reaches."
        """
        return list(self.techniques.all())

    @property
    def lineage(self) -> list["Gift"]:
        """This gift followed by every ancestor gift, nearest first (#2891).

        Mirrors ``Species.lineage``: the chain is one or two deep in practice (a
        Khati kind under Khati, an elf line under Elf) and every row is served by
        the idmapper cache after the first read, so the walk is cheap enough to
        do inline.

        A ``parent`` cycle would be a data defect rather than a modelled state;
        the seen-set keeps it from hanging whatever produced it.
        """
        chain: list[Gift] = []
        seen: set[int] = set()
        current: Gift | None = self
        while current is not None and current.pk not in seen:
            seen.add(current.pk)
            chain.append(current)
            current = current.parent
        return chain

    @property
    def lineage_ids(self) -> frozenset[int]:
        """pks of ``lineage`` — membership tests without re-walking the chain."""
        return frozenset(gift.pk for gift in self.lineage)

    @property
    def inherited_techniques(self) -> list:
        """Every ordinary technique a holder of this gift reaches (#2891).

        This gift's own techniques first, then each ancestor's, nearest ancestor
        first. De-duplicated by pk so a diamond (should a gift ever be reachable
        twice) yields each technique once. Excludes ``is_ultimate`` techniques
        (#4098 fix round 1): both callers (the organization gift-grant handler's
        ``acquired_techniques_for``, and the GIFT-thread crossing handler's
        variant-discovery parent list) mean "techniques holding this gift grants
        or lets you specialize" — an ultimate is reached only by discovering it
        at Audere/Audere Majora, never by holding a gift.

        This is the pool read; ``cached_techniques`` stays the own-techniques
        accessor the gift API prefetches into.
        """
        techniques: list = []
        seen: set[int] = set()
        for gift in self.lineage:
            for technique in gift.cached_techniques:
                if technique.pk in seen or technique.is_ultimate:
                    continue
                seen.add(technique.pk)
                techniques.append(technique)
        return techniques


class CharacterGift(PopsParentRowsMixin, SharedMemoryModel):
    """
    Links a character to a Gift they know.

    Characters start with one Gift at creation and may learn more
    through play, training, or transformation. Every write drops the sheet's
    ``cached_character_gifts`` list (#5557).
    """

    parent_cached_rows: ClassVar[list[tuple[str, str]]] = [("character", "cached_character_gifts")]

    character = models.ForeignKey(
        CHARACTER_SHEET_MODEL,
        on_delete=models.CASCADE,
        related_name="character_gifts",
        help_text="The character who knows this gift.",
    )
    gift = models.ForeignKey(
        Gift,
        on_delete=models.PROTECT,
        related_name="character_grants",
        help_text="The gift known.",
    )
    acquired_at = models.DateTimeField(
        auto_now_add=True,
        help_text="When this gift was acquired.",
    )
    origin = models.CharField(
        max_length=30,
        choices=AcquisitionOrigin.choices,
        default=AcquisitionOrigin.CHARACTER_CREATION,
        help_text="How this gift was acquired (#3055). Default covers pre-existing rows "
        "minted before this field existed, which were overwhelmingly CG gift-stage picks; "
        "every creation site now sets this explicitly.",
    )

    class Meta:
        unique_together = ["character", "gift"]
        verbose_name = "Character Gift"
        verbose_name_plural = "Character Gifts"

    def __str__(self) -> str:
        return f"{self.gift} on {self.character}"


class TraditionManager(NaturalKeyManager):
    """Manager for Tradition with natural key support."""


class Tradition(NaturalKeyMixin, CreditedContent, SharedMemoryModel):
    """
    A magical tradition representing a school of practice or philosophy.

    Traditions group practitioners who share techniques, beliefs, or methods.
    """

    @cached_property
    def cached_codex_grants(self) -> list:
        """Codex grants — the Prefetch/query shared interface (#2386).

        Authored content: negligible staleness on the identity-mapped row.
        """
        return list(self.codex_grants.all())

    name = models.CharField(
        max_length=200,
        unique=True,
        help_text="Display name for this tradition.",
    )
    description = models.TextField(
        blank=True,
        help_text=(
            "The pitch a new player reads on this Tradition's card in character creation: "
            "why someone would want to join, in the Tradition's own voice. Do not copy the "
            "codex entry here; a member learns that after joining."
        ),
    )
    is_active = models.BooleanField(
        default=True,
        help_text="Whether this tradition is currently available for selection.",
    )
    sort_order = models.PositiveIntegerField(
        default=0,
        help_text="Display ordering within lists (lower numbers appear first).",
    )

    favored_affinities = models.ManyToManyField(
        "arxii.Affinity",
        blank=True,
        related_name="favoring_traditions",
        help_text=(
            "A student whose Gift resonance belongs to an affinity checked here gets "
            "extra magical training and finds this Tradition's courses easier. None "
            "checked: affinity never helps."
        ),
    )

    taught_skills = models.ManyToManyField(
        "arxii.Skill",
        blank=True,
        related_name="teaching_traditions",
        limit_choices_to=Q(affinity__name__in=(AFFINITY_CELESTIAL, AFFINITY_ABYSSAL)),
        help_text=(
            "The affinity skills this Tradition's teachers teach. Choose Heroism for a "
            "clearly Good Tradition and Villainy for a clearly Evil one; a neutral Tradition "
            "may choose both. Reflection is taught by every Tradition and is not listed here."
        ),
    )

    objects = TraditionManager()

    class NaturalKeyConfig:
        fields = ["name"]

    class Meta:
        ordering = ["sort_order", "name"]
        verbose_name = "Tradition"
        verbose_name_plural = "Traditions"

    def __str__(self) -> str:
        return self.name


class CharacterTradition(SharedMemoryModel):
    """
    Links a character to a tradition they belong to.

    Characters may join traditions during creation or through play. History is
    preserved (#2441 ruling 2): switching or leaving a tradition sets ``left_at``
    on the old row rather than deleting it — the record of having been Unbound,
    or a member of a since-abandoned tradition, persists. A character has at
    most one ACTIVE (``left_at IS NULL``) row at a time, enforced by
    ``unique_active_tradition_per_character`` below — mirrors
    ``OrganizationMembership.left_at`` + its active-row constraint
    (``world.societies.models``). ``unique_together`` on (character, tradition)
    was deliberately dropped: rejoining a tradition after having left it must be
    able to create a second historical row for the same pair, which a
    character+tradition unique key would forbid. ``world.magic.services.
    tradition_membership.join_tradition``/``leave_tradition`` are the only
    writers of this row outside CG finalization (which creates the character's
    first, unconditionally-active row) and Django admin.
    """

    character = models.ForeignKey(
        CHARACTER_SHEET_MODEL,
        on_delete=models.CASCADE,
        related_name="character_traditions",
        help_text="The character who belongs to this tradition.",
    )
    tradition = models.ForeignKey(
        Tradition,
        on_delete=models.PROTECT,
        related_name="character_traditions",
        help_text="The tradition the character belongs to.",
    )
    acquired_at = models.DateTimeField(
        auto_now_add=True,
        help_text="When the character joined this tradition.",
    )
    left_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text=(
            "When the character left this tradition, voluntarily or via a switch "
            "to another tradition (#2441). Null = this is the character's "
            "currently active tradition."
        ),
    )

    class Meta:
        verbose_name = "Character Tradition"
        verbose_name_plural = "Character Traditions"
        constraints = [
            models.UniqueConstraint(
                fields=["character"],
                condition=models.Q(left_at__isnull=True),
                name="unique_active_tradition_per_character",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.tradition} on {self.character}"
