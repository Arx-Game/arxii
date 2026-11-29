"""What Evennia's help entry lacks: a mouse-over text, and earlier versions (#5346).

Evennia's ``HelpEntry`` stays the one store of help entries. It is on the staff admin
and telnet ``help`` reads it. It is dependency code and cannot take a column, so the
mouse-over text a web page shows on hover lives in a row of its own beside it, and the
texts an edit replaces are kept in a third table.
"""

from django.db import models
from evennia.help.models import HelpEntry
from evennia.utils.idmapper.models import SharedMemoryModel

from world.contributors.models import CreditedContent
from world.help.constants import HelpTextField


class HelpHoverText(CreditedContent, SharedMemoryModel):
    """The text a page shows while the mouse rests on a word that has a help entry.

    One row per entry at most, sharing the entry's primary key. Telnet ``help`` never
    prints it (owner ruling 2026-11-29: the main text is what ``help`` returns). The
    credit columns say who wrote the entry's prose, since Evennia's table has none.
    """

    entry = models.OneToOneField(
        HelpEntry,
        on_delete=models.CASCADE,
        primary_key=True,
        related_name="hover",
    )
    text = models.TextField(
        blank=True,
        help_text="Shown while the mouse rests on the word. Any length. Never printed by telnet.",
    )

    class Meta:
        verbose_name = "Help mouse-over text"
        verbose_name_plural = "Help mouse-over texts"

    def __str__(self) -> str:
        return f"Mouse-over text of {self.entry.db_key}"


class HelpTextVersion(SharedMemoryModel):
    """A text a help entry held before a save replaced it (#5346).

    Written by ``world.help.services.save_help_entry`` before it overwrites the main
    text or the mouse-over text, so no edit loses the words that were there. Full text
    per row, like ``ProfileTextVersion``. ``saved_by`` is the account whose save
    replaced it.
    """

    entry = models.ForeignKey(
        HelpEntry,
        on_delete=models.CASCADE,
        related_name="text_versions",
    )
    field = models.CharField(
        max_length=10,
        choices=HelpTextField.choices,
        help_text="Which of the entry's two texts this was.",
    )
    text = models.TextField(blank=True, help_text="The full text as it stood.")
    created_at = models.DateTimeField(auto_now_add=True)
    saved_by = models.ForeignKey(
        "accounts.AccountDB",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
        help_text="The account whose save replaced this text.",
    )

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [models.Index(fields=["entry", "field"])]
        verbose_name = "Help text version"
        verbose_name_plural = "Help text versions"

    def __str__(self) -> str:
        return f"{self.get_field_display()} of {self.entry.db_key} @ {self.created_at:%Y-%m-%d}"
