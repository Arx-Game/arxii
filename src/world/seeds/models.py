"""What the default-rows page has already done (#5640)."""

from __future__ import annotations

from django.db import models

from core.models import ArxSharedMemoryModel as SharedMemoryModel


class DefaultRowRecord(SharedMemoryModel):
    """One write of the default-rows list that is done, and the row it was done to.

    ``key`` is the list's own key for the write (``world.seeds.default_rows.specs``): the
    kind of row and the natural key it was made under. ``row_id`` is the primary key of the
    row. The page reads these before it looks for a row by name, so a row staff renamed is
    still the listed one, and a write staff undid (a row deleted, a link removed, a value set
    back) is not done a second time.

    The id is a plain number and not a foreign key: the list covers dozens of tables, and a
    record has to outlive the row staff deleted.
    """

    key = models.CharField(
        max_length=255,
        unique=True,
        help_text="The list's key for the write. It is written in code and never shown to players.",
    )
    row_id = models.PositiveBigIntegerField(
        help_text="The id of the row the write was done to. The row may have been deleted since."
    )

    class Meta:
        ordering = ["key"]
        verbose_name = "Default row record"

    def __str__(self) -> str:
        return self.key
