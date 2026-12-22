"""Kindled resonances (#5124): the situations that stir a resonance, and what a strength gives.

A resonance is *kindled* while a situation authored on it (or on its affinity) holds for the
character. Kindling is worked out on demand from the scene, the fight and the character, the
way vow perk situations are, so nothing is stored for it except the cases the scene cannot
supply: a Rally's naming of an ally's resonance, a GM's hand, and a roll at long odds read as
a moment (#5614) (``Kindling``).

Strength is a rank (1, 2, 3). Code knows only the rank; ``KindledStrengthTier`` carries the word
players read and what each rank gives (a higher thread level on a pull, how deep Fury may go,
a larger Dig deep surge, a larger earn). Players never see these numbers.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, ClassVar

from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Q

from core.managers import ArxSharedMemoryManager
from core.models import ArxSharedMemoryModel as SharedMemoryModel
from core.natural_keys import NaturalKeyManager, NaturalKeyMixin
from evennia_extensions.cached_property import PopsParentRowsMixin, pop_cached_rows
from world.checks.constants import ModifierSize
from world.checks.models import OutcomeTierAward
from world.covenants.models import SituationRequirementMixin
from world.covenants.perks.constants import Situation
from world.magic.constants import KindlingSource

if TYPE_CHECKING:
    from world.combat.models import CombatEncounter
    from world.scenes.models import Scene

#: The situations that can supply a strength themselves: a thread anchor or a thread tie in
#: danger through its bond tier, a feeling through its condition's severity, a charged place
#: through its charge step (#3771). Any other situation (a covenant in bad shape carries
#: neither) needs the row's ``strength``.
STRENGTH_FROM_SOURCE_SITUATIONS = frozenset(
    {
        Situation.THREAD_ANCHOR_PRESENT,
        Situation.THREAD_TIE_IN_DANGER,
        Situation.OWN_FEELING,
        Situation.SHARED_FEELING,
        Situation.TARGET_IN_STATE_THEY_CAUSED,
        Situation.PLACE_CHARGED,
    }
)

#: The situations that kindle the resonances of a thread she holds (#5347), so their rows name
#: neither a resonance nor an affinity. (Held here, beside the constraint that reads it:
#: ``world.covenants.perks.constants`` imports ``world.magic.constants``, so ``Situation``
#: cannot be imported there.)
THREAD_KINDLING_SITUATIONS: frozenset[str] = frozenset(
    {Situation.THREAD_TIE_IN_DANGER, Situation.COVENANT_IN_BAD_SHAPE}
)


class KindlingSituation(SituationRequirementMixin, SharedMemoryModel):
    """One situation that kindles a resonance, or every resonance of an affinity (#5124).

    Inherits the vow perk situation parameter columns, so the row is checked through the same
    ``SituationCheck``. ``strength`` null means "from the source": the bond tier or the
    condition severity the situation reads, or the strength of the place's charge step.
    """

    resonance = models.ForeignKey(
        "arxii.Resonance",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="kindling_situations",
        help_text=(
            "The resonance this situation kindles. Set exactly one of a resonance, an "
            "affinity, or a situation that kindles the resonances of her thread."
        ),
    )
    for_affinity = models.ForeignKey(
        "arxii.Affinity",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="kindling_situations",
        help_text=(
            "Kindles every resonance of this affinity. Set exactly one of a resonance, an "
            "affinity, or a situation that kindles the resonances of her thread."
        ),
    )
    situation = models.CharField(max_length=48, choices=Situation.choices)
    strength = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        validators=[MinValueValidator(1)],
        help_text=(
            "The strength rank this situation kindles at. Blank takes it from the source: "
            "here, the charge step. On a bond or feeling row, the bond tier or the condition "
            "severity."
        ),
    )
    is_active = models.BooleanField(
        default=True,
        help_text="Retire a row that has paid out by clearing this; a used row cannot be deleted.",
    )
    display_order = models.PositiveSmallIntegerField(default=0)
    reason_text = models.CharField(
        max_length=300,
        blank=True,
        help_text=(
            "The reason a player reads. Blank builds it from the row: the anchor's name, "
            "the condition's name, or the theme's player text. On a moment row, blank says what "
            "kindled the resonance, such as an insight or a spectacle."
        ),
    )

    class Meta:
        ordering = ["display_order", "id"]
        constraints = [
            models.CheckConstraint(
                name="kindling_situation_one_source",
                check=(
                    (Q(resonance__isnull=False) & Q(for_affinity__isnull=True))
                    | (Q(resonance__isnull=True) & Q(for_affinity__isnull=False))
                    | (
                        Q(resonance__isnull=True)
                        & Q(for_affinity__isnull=True)
                        & Q(situation__in=THREAD_KINDLING_SITUATIONS)
                    )
                ),
            ),
        ]

    def clean(self) -> None:
        super().clean()
        from_thread = self.situation in THREAD_KINDLING_SITUATIONS
        named = (self.resonance_id is not None) + (self.for_affinity_id is not None)
        if named != (0 if from_thread else 1):
            msg = (
                "Name no resonance and no affinity: this situation kindles the resonances "
                "of her thread."
                if from_thread
                else "Set exactly one of resonance and for_affinity."
            )
            raise ValidationError({"resonance": msg, "for_affinity": msg})
        if self.strength is None and self.situation not in STRENGTH_FROM_SOURCE_SITUATIONS:
            raise ValidationError(
                {
                    "strength": (
                        "This situation has no bond, severity or charge step to read: set a "
                        "strength."
                    )
                }
            )

    def __init__(self, *args: object, **kwargs: object) -> None:
        super().__init__(*args, **kwargs)
        self._moment_rows_scope = self._current_moment_rows_scope()

    def _current_moment_rows_scope(self) -> tuple[int | None, int | None]:
        return (self.resonance_id, self.for_affinity_id)

    def _pop_moment_rows(self, scope: tuple[int | None, int | None]) -> None:
        """Clear the moment rows list (#5614) of the resonance, or of every resonance of the
        affinity, a row of this scope reaches."""
        from world.magic.models.affinity import Resonance  # noqa: PLC0415

        resonance_id, affinity_id = scope
        if resonance_id is not None:
            pop_cached_rows(Resonance, resonance_id, "cached_moment_rows")
        if affinity_id is not None:
            for pk in Resonance.objects.filter(affinity_id=affinity_id).values_list(
                "pk", flat=True
            ):
                pop_cached_rows(Resonance, pk, "cached_moment_rows")

    def save(self, *args: object, **kwargs: object) -> None:
        super().save(*args, **kwargs)
        before, now = self._moment_rows_scope, self._current_moment_rows_scope()
        self._pop_moment_rows(now)
        if before != now:
            self._pop_moment_rows(before)
        self._moment_rows_scope = now

    def delete(self, *args: object, **kwargs: object) -> tuple[int, dict[str, int]]:
        scope = self._current_moment_rows_scope()
        result = super().delete(*args, **kwargs)
        self._pop_moment_rows(scope)
        return result

    def __str__(self) -> str:
        return self.get_situation_display()


class KindledStrengthTierManager(NaturalKeyManager):
    """Manager for KindledStrengthTier with natural key support."""


class KindledStrengthTier(NaturalKeyMixin, SharedMemoryModel):
    """What one strength rank is called, what reaches it and what it gives (#5124).

    Three rows (rank 1, 2, 3). Code compares only ``rank``; ``name`` is the word players read
    and staff can rename it. A missing row means that strength gives nothing. A reach column
    of 0 means the strength is not reached that way.
    """

    rank = models.PositiveSmallIntegerField(
        unique=True,
        validators=[MinValueValidator(1)],
        help_text="The order of the strength (1, 2, 3). Code knows only this.",
    )
    name = models.CharField(
        max_length=50, unique=True, help_text="The word players read for this strength."
    )
    min_bond_tier = models.PositiveSmallIntegerField(
        default=0,
        help_text="A thread-anchor bond at or above this tier reaches the strength; 0 = never.",
    )
    min_severity = models.PositiveSmallIntegerField(
        default=0,
        help_text="A feeling condition at or above this severity reaches the strength; 0 = never.",
    )
    pull_levels = models.PositiveSmallIntegerField(
        default=0, help_text="Levels a kindled payer's thread reads higher when it pays a pull."
    )
    give_in_max_depth = models.PositiveSmallIntegerField(
        default=0, help_text="The deepest Fury tier depth this strength lets a character give in."
    )
    give_in_bonus_percent = models.PositiveSmallIntegerField(
        default=0, help_text="Percent the intensity Fury buys grows at this strength."
    )
    give_in_ease_tenths = models.PositiveSmallIntegerField(
        default=0,
        help_text=(
            "Check difficulty reduction on the control roll at this strength, in tenths of "
            "one level's width at the Fury tier's base check level."
        ),
    )
    dig_deep_scale_percent = models.PositiveSmallIntegerField(
        default=0, help_text="Percent a Dig deep surge grows when the named resonance is kindled."
    )
    earn_percent = models.PositiveSmallIntegerField(
        default=0, help_text="Percent of a kindled deed's award this strength earns."
    )
    cast_power = models.PositiveSmallIntegerField(
        default=0,
        help_text="Power a cast gains when it is worked in a resonance kindled this strongly.",
    )
    size = models.PositiveSmallIntegerField(
        choices=ModifierSize.choices,
        null=True,
        blank=True,
        help_text=(
            "How big the lift this strength gives is, as a share of a level (#5424). "
            "Blank keeps the flat columns above."
        ),
    )

    objects = KindledStrengthTierManager()

    class NaturalKeyConfig:
        fields = ["rank"]

    class Meta:
        ordering = ["rank"]

    def __str__(self) -> str:
        return self.name


class KindlingConfig(SharedMemoryModel):
    """Singleton (pk=1) tuning for kindling: the harm property (#5124), how many days an
    unmarked act stays pointable (``recorded_act_days``, #5327) and the base fatigue one level
    of a declared mood costs (``mood_fatigue_cost``, #5614)."""

    objects = ArxSharedMemoryManager()

    harm_property = models.ForeignKey(
        "arxii.Property",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
        help_text=(
            "A condition carrying this property harms whoever bears it. A feeling the "
            "character spread that harms others is Abyssal, not a shared Primal feeling."
        ),
    )

    recorded_act_days = models.PositiveSmallIntegerField(
        default=90,
        db_default=90,
        help_text=(
            "How many days an act she took stays on her list to point at. After that it is "
            "removed, and a journal entry can no longer point at it."
        ),
    )

    mood_fatigue_cost = models.PositiveSmallIntegerField(
        default=1,
        db_default=1,
        help_text=(
            "Base fatigue one level of a declared mood costs. The fatigue pool's own "
            "reductions apply to it."
        ),
    )

    class Meta:
        verbose_name = "Kindling config"
        verbose_name_plural = "Kindling config"

    def __str__(self) -> str:
        return "Kindling config"


class KindledDeedAward(OutcomeTierAward):
    """How much a kindled deed earns at one roll result, before the strength's earn_percent.

    A tier with no row earns nothing.
    """

    amount = models.PositiveIntegerField(
        help_text="Resonance a kindled deed earns at this roll result."
    )

    class Meta(OutcomeTierAward.Meta):
        verbose_name = "Kindled deed award"

    def __str__(self) -> str:
        return f"{self.outcome_tier.name}: {self.amount}"


class AnimaRitualResonanceAward(OutcomeTierAward):
    """How much resonance an Anima ritual with a partner earns at one roll result (#5181).

    A tier with no row earns nothing. The kindled strength's earn_percent adds to it when the
    ritual's resonance is kindled at that moment.
    """

    amount = models.PositiveIntegerField(
        help_text="Resonance an Anima ritual with a partner earns at this roll result."
    )

    class Meta(OutcomeTierAward.Meta):
        verbose_name = "Anima ritual resonance award"

    def __str__(self) -> str:
        return f"{self.outcome_tier.name}: {self.amount}"


class RallyKindlingStrength(OutcomeTierAward):
    """The strength a roll's result kindles at.

    A Rally reads it for the ally it encourages, and a roll at long odds reads it for her own
    resonance (#5614). A Rally result with no row kindles nothing; a moment with no row kindles
    at the lowest strength.
    """

    strength = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(1)],
        help_text="The strength rank a roll kindles at for this result.",
    )

    class Meta(OutcomeTierAward.Meta):
        verbose_name = "Rally kindling strength"
        verbose_name_plural = "Rally kindling strengths"

    def __str__(self) -> str:
        return f"{self.outcome_tier.name}: kindles at strength {self.strength}"


class Kindling(PopsParentRowsMixin, SharedMemoryModel):
    """A kindling the scene cannot supply (#5124): a Rally, a GM or a clear moment (#5614).

    Ends with its fight or scene (CASCADE), and that fight or scene keeps its own
    (``cached_kindlings``, #5642).
    """

    parent_cached_rows: ClassVar[list[tuple[str, str]]] = [
        ("scene", "cached_kindlings"),
        ("encounter", "cached_kindlings"),
    ]

    character_sheet = models.ForeignKey(
        "arxii.CharacterSheet",
        on_delete=models.CASCADE,
        related_name="kindlings",
    )
    resonance = models.ForeignKey(
        "arxii.Resonance",
        on_delete=models.CASCADE,
        related_name="kindlings",
    )
    strength = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(1)], help_text="The strength rank."
    )
    source = models.CharField(max_length=8, choices=KindlingSource.choices)
    encounter = models.ForeignKey(
        "arxii.CombatEncounter",
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="kindlings",
    )
    scene = models.ForeignKey(
        "arxii.Scene",
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="kindlings",
    )
    kindled_by = models.ForeignKey(
        "arxii.CharacterSheet",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
        help_text="The ally whose Rally kindled it, or the GM's character.",
    )
    situation_row = models.ForeignKey(
        "arxii.KindlingSituation",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
        help_text="The moment row that kindled it, whose reason the player reads.",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                name="kindling_encounter_xor_scene",
                check=(
                    (Q(encounter__isnull=False) & Q(scene__isnull=True))
                    | (Q(encounter__isnull=True) & Q(scene__isnull=False))
                ),
            ),
        ]

    def __str__(self) -> str:
        return f"Kindling(sheet={self.character_sheet_id}, resonance={self.resonance_id})"


def read_kindlings_of(owner: Scene | CombatEncounter) -> list[Kindling]:
    """The kindlings of one scene or fight, read from the database: what its
    ``cached_kindlings`` keeps (#5642).

    An act writes a kindling inside its own transaction. The identity map would hand back the
    row as the act changed it even after the act was rolled back, so its copies are dropped
    first and every row is loaded as it is stored.
    """
    owner_id_field = owner.kindlings.field.attname
    for row in Kindling.get_all_cached_instances():
        if row.__dict__.get(owner_id_field) == owner.pk:
            row.flush_from_cache(force=True)
    return list(
        owner.kindlings.select_related("kindled_by", "resonance", "situation_row").order_by("pk")
    )


class MoodDeclaration(SharedMemoryModel):
    """One feeling a character's player declared with a reason, and that reason (#5614).

    The condition a declaration lays ends with the scene and its row is deleted, so the
    reason is kept here. Rows are written by ``declare_mood`` and never deleted by game code.
    A feeling with no reason writes no row: it is kept in the room's memory for the scene.
    """

    character_sheet = models.ForeignKey(
        "arxii.CharacterSheet",
        on_delete=models.CASCADE,
        related_name="mood_declarations",
    )
    mood = models.ForeignKey(
        "arxii.MoodOption",
        on_delete=models.PROTECT,
        related_name="declarations",
    )
    reason = models.TextField(help_text="What her player wrote as the reason.")
    depth_added = models.PositiveSmallIntegerField(
        help_text="The levels of the mood this declaration added.",
    )
    scene = models.ForeignKey(
        "arxii.Scene",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="mood_declarations",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [
            models.Index(fields=["character_sheet", "created_at"], name="mooddecl_sheet_created"),
        ]

    def __str__(self) -> str:
        return f"MoodDeclaration(sheet={self.character_sheet_id}, mood={self.mood_id})"
