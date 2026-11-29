"""What a scene remembers about a character and a place condition (#3771)."""

from __future__ import annotations

from django.db import models

from core.models import ArxSharedMemoryModel as SharedMemoryModel
from world.magic.constants import PlaceStage


class ScenePlaceStage(SharedMemoryModel):
    """The stage a character reached against one place condition during one scene.

    A character who leaves the place and comes back in the same scene gets this stage again.
    A new scene has no row, so the character starts at the first stage.
    """

    scene = models.ForeignKey(
        "arxii.Scene",
        on_delete=models.CASCADE,
        related_name="place_stages",
        help_text="The scene that remembers the stage.",
    )
    character_sheet = models.ForeignKey(
        "arxii.CharacterSheet",
        on_delete=models.CASCADE,
        related_name="scene_place_stages",
        help_text="The character the stage belongs to.",
    )
    place_condition = models.ForeignKey(
        "arxii.ConditionTemplate",
        on_delete=models.PROTECT,
        related_name="+",
        help_text="The place condition the stage is measured against.",
    )
    stage = models.CharField(
        max_length=16,
        choices=PlaceStage.choices,
        help_text="The stage the character reached.",
    )

    class Meta:
        ordering = ["scene", "character_sheet"]
        constraints = [
            models.UniqueConstraint(
                fields=["scene", "character_sheet", "place_condition"],
                name="magic_sceneplacestage_unique",
            ),
        ]

    def __str__(self) -> str:
        return (
            f"ScenePlaceStage(scene={self.scene_id}, sheet={self.character_sheet_id}, "
            f"condition={self.place_condition_id}, stage={self.stage})"
        )
