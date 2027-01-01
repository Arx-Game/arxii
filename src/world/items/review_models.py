"""The yearly Fashion Review: who was nominated, who voted, and what each outfit gained (#6166).

The rules are in ``services/fashion_review.py``. All models set ``Meta.app_label = "arxii"``
(the single collapsed app, #2906).
"""

from __future__ import annotations

from django.db import models
from evennia.utils.idmapper.models import SharedMemoryModel

from core.managers import ArxSharedMemoryManager


class FashionReviewSettings(SharedMemoryModel):
    """The one row that says where the Fashion Review is held. Staff fill it in."""

    objects = ArxSharedMemoryManager()

    room = models.ForeignKey(
        "arxii.RoomProfile",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text="The room where players nominate and vote. While it is empty, nobody can.",
    )
    organization = models.ForeignKey(
        "arxii.Organization",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text="The organization whose treasury receives the donations. While it is empty, "
        "the donated coin leaves the game.",
    )

    class Meta:
        app_label = "arxii"
        verbose_name = "Fashion Review settings"
        verbose_name_plural = "Fashion Review settings"

    def __str__(self) -> str:
        return "Fashion Review settings"


class FashionReview(SharedMemoryModel):
    """One in-game year's Review. The first nomination of the year creates it."""

    ic_year = models.PositiveIntegerField(
        unique=True, help_text="The in-game year whose last two months it runs through."
    )
    tallied_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text="The real time its votes were counted. Empty until its New Year's Day.",
    )

    class Meta:
        app_label = "arxii"
        ordering = ["-ic_year"]

    def __str__(self) -> str:
        return f"Fashion Review of {self.ic_year}"


class FashionNomination(SharedMemoryModel):
    """An outfit its owner put up for the vote."""

    review = models.ForeignKey(FashionReview, on_delete=models.CASCADE, related_name="nominations")
    outfit = models.ForeignKey("arxii.Outfit", on_delete=models.CASCADE, related_name="nominations")
    persona = models.ForeignKey(
        "arxii.Persona",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text="The face its owner wore to nominate it. The only name the public sees.",
    )
    acclaim_gained = models.PositiveIntegerField(
        default=0, help_text="What the votes and the final places gave it, set at the count."
    )

    class Meta:
        app_label = "arxii"
        constraints = [
            models.UniqueConstraint(
                fields=["review", "outfit"], name="items_one_nomination_per_outfit_and_review"
            )
        ]

    def __str__(self) -> str:
        return f"{self.outfit} in the {self.review}"


class FashionVote(SharedMemoryModel):
    """One character's written vote. It is never listed: only its writer may see it."""

    # The nomination names the review too. It is here so that the database can hold a
    # character to one vote in each.
    review = models.ForeignKey(FashionReview, on_delete=models.CASCADE, related_name="votes")
    nomination = models.ForeignKey(
        FashionNomination, on_delete=models.CASCADE, related_name="votes"
    )
    voter = models.ForeignKey(
        "arxii.CharacterSheet", on_delete=models.CASCADE, related_name="fashion_votes"
    )
    acclaim = models.PositiveIntegerField(
        default=0, help_text="What the vote is worth to the outfit. 0 when the roll failed."
    )

    class Meta:
        app_label = "arxii"
        constraints = [
            models.UniqueConstraint(
                fields=["review", "voter"], name="items_one_vote_per_voter_and_review"
            )
        ]

    def __str__(self) -> str:
        return f"A vote in the {self.review}"
