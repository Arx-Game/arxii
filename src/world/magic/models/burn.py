"""PullBurnPart: one resonance's part of a burn declared with a thread pull (#5347).

A burn is a list of parts, one per resonance she burns into the cast. The parts hang off a
combat pull or a pending scene pull; the burn's totals are derived from them, so no total is
stored beside them.
"""

from __future__ import annotations

from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q

from core.models import ArxSharedMemoryModel as SharedMemoryModel


class PullBurnPart(SharedMemoryModel):
    """One resonance's part of a burn, frozen at declaration.

    Exactly one of ``combat_pull`` and ``scene_declaration`` is set, the way a
    ``KindlingSituation`` names exactly one source. ``requested`` is what the player asked
    for; ``reached`` is what the ceiling, her balance and the reach roll let her burn;
    ``valued_points`` is ``reached`` as valued at declaration (converted at the Fall rate on
    a hasty fall); ``strain_units`` is what the part adds to the action it was declared with.
    """

    combat_pull = models.ForeignKey(
        "arxii.CombatPull",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="burn_parts",
        help_text="The combat pull this part was declared with. Set this or a scene pull.",
    )
    scene_declaration = models.ForeignKey(
        "arxii.SceneActionPullDeclaration",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="burn_parts",
        help_text="The pending scene pull this part was declared with. Set this or a combat pull.",
    )
    resonance = models.ForeignKey(
        "arxii.Resonance",
        on_delete=models.PROTECT,
        related_name="pull_burn_parts",
        help_text="The resonance this part burns.",
    )
    requested = models.PositiveIntegerField(
        help_text="Points of this resonance the player asked to burn.",
    )
    reached = models.PositiveIntegerField(
        default=0,
        help_text="Points of this resonance actually burned after the ceiling and reach roll.",
    )
    valued_points = models.PositiveIntegerField(
        default=0,
        help_text=(
            "The reached points as valued at declaration: equal to reached, or converted at "
            "the Fall pair rate on a hasty fall."
        ),
    )
    strain_units = models.PositiveIntegerField(
        default=0,
        help_text="Strain units this part adds to the action it was declared with.",
    )
    hasty_fall = models.BooleanField(
        default=False,
        help_text="True when an Abyssal caster burned another affinity's resonance.",
    )
    forced = models.BooleanField(
        default=False,
        help_text="Set by a Compulsion's failed resist.",
    )

    class Meta:
        ordering = ["pk"]
        constraints = [
            models.CheckConstraint(
                name="pull_burn_part_one_parent",
                check=(
                    (Q(combat_pull__isnull=False) & Q(scene_declaration__isnull=True))
                    | (Q(combat_pull__isnull=True) & Q(scene_declaration__isnull=False))
                ),
            ),
            models.UniqueConstraint(
                fields=["combat_pull", "resonance"],
                name="uniq_pull_burn_part_combat_resonance",
            ),
            models.UniqueConstraint(
                fields=["scene_declaration", "resonance"],
                name="uniq_pull_burn_part_scene_resonance",
            ),
        ]

    def clean(self) -> None:
        super().clean()
        if (self.combat_pull_id is None) == (self.scene_declaration_id is None):
            msg = "Set exactly one of combat_pull and scene_declaration."
            raise ValidationError({"combat_pull": msg, "scene_declaration": msg})

    def __str__(self) -> str:
        return f"PullBurnPart(resonance={self.resonance_id}, reached={self.reached})"
