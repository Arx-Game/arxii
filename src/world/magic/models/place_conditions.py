"""What a scene remembers about a character and a condition (#3771, #5347)."""

from __future__ import annotations

from django.db import models

from core.models import ArxSharedMemoryModel as SharedMemoryModel
from world.magic.constants import PlaceStage


class SceneConditionStage(SharedMemoryModel):
    """The stage a character reached against one condition during one scene.

    The one record that she shook an effect off for the rest of the scene (Fortified,
    #5347). For a place condition it holds the stage she reached: a character who leaves the
    place and comes back in the same scene gets this stage again, with the Break Free and
    Rally waits still running. For a Compulsion she broke free of, it is a Fortified row, and
    corruption does not lay that Compulsion again this scene. The row is deleted when the
    scene finishes, so a new scene starts over.
    """

    scene = models.ForeignKey(
        "arxii.Scene",
        on_delete=models.CASCADE,
        related_name="condition_stages",
        help_text="The scene that remembers the stage.",
    )
    character_sheet = models.ForeignKey(
        "arxii.CharacterSheet",
        on_delete=models.CASCADE,
        related_name="scene_condition_stages",
        help_text="The character the stage belongs to.",
    )
    condition = models.ForeignKey(
        "arxii.ConditionTemplate",
        on_delete=models.PROTECT,
        related_name="+",
        help_text=(
            "The condition the stage is measured against: a place condition, or a "
            "Compulsion she shook off."
        ),
    )
    stage = models.CharField(
        max_length=16,
        choices=PlaceStage.choices,
        help_text="The stage the character reached.",
    )
    last_resist_attempt_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text=(
            "The last Break Free against this condition, kept while the character is away so "
            "that coming back does not reset the wait."
        ),
    )
    last_rally_attempt_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text=(
            "The last Rally against this condition, kept while the character is away so that "
            "coming back does not reset the wait."
        ),
    )

    class Meta:
        ordering = ["scene", "character_sheet"]
        constraints = [
            models.UniqueConstraint(
                fields=["scene", "character_sheet", "condition"],
                name="magic_sceneconditionstage_unique",
            ),
        ]

    def __str__(self) -> str:
        return (
            f"SceneConditionStage(scene={self.scene_id}, sheet={self.character_sheet_id}, "
            f"condition={self.condition_id}, stage={self.stage})"
        )
