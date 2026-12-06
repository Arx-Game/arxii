from django.db import models


class CommittingDeclaration(models.Model):
    """Player-declared commitments attached to an action declaration.

    Concrete declarations (clash + scene-action) inherit this mixin so the fury choice is
    defined in one place. List-shaped commitments (thread pulls) live on their own related
    models. The player's extra anima commitment was removed by #5424: a cast costs the
    technique's own cost at the multiplier its level gap picks.
    """

    fury_commitment = models.ForeignKey(
        "arxii.FuryTier",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
        help_text="Declared Fury tier for this action (null = no fury).",
    )
    fury_resonance = models.ForeignKey(
        "arxii.Resonance",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
        help_text="The kindled resonance the character gives in to; its strength caps the tier.",
    )

    class Meta:
        abstract = True
