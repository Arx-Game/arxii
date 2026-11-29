"""What Evennia's help entry lacks: a mouse-over text, and earlier versions (#5346).

Evennia's ``HelpEntry`` stays the one store of help entries. It is on the staff admin
and telnet ``help`` reads it. It is dependency code and cannot take a column, so the
mouse-over text a web page shows on hover lives in a row of its own beside it, and the
texts an edit replaces are kept in a third table.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from django.db import models
from evennia.help.models import HelpEntry

from core.models import ArxSharedMemoryModel as SharedMemoryModel
from world.contributors.models import CreditedContent
from world.help.constants import HelpTextField

if TYPE_CHECKING:
    from evennia.accounts.models import AccountDB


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

    def save(self, *args: Any, **kwargs: Any) -> None:
        """Keep the text this save replaces, whoever is saving (#5346).

        The web editor and the admin page record the replaced text themselves, with the
        account that saved. This is the net under every other writer (the Authoring
        Workbench, a shell): a changed text is never written without its old words being
        kept. ``HelpTextVersion.keep`` records a text once, so the two never double up.
        """
        if self.pk is not None:
            old = type(self).objects.filter(pk=self.pk).values_list("text", flat=True).first()
            if old is not None and old != self.text:
                HelpTextVersion.keep(self.entry_id, HelpTextField.HOVER, old, saved_by=None)
        super().save(*args, **kwargs)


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
        verbose_name = "Help text version"
        verbose_name_plural = "Help text versions"

    def __str__(self) -> str:
        return f"{self.get_field_display()} of {self.entry.db_key} @ {self.created_at:%Y-%m-%d}"

    @classmethod
    def keep(cls, entry_id: int, field: str, old: str, *, saved_by: AccountDB | None) -> None:
        """Keep ``old`` as an earlier version of one of an entry's texts, once.

        Nothing is kept for an empty text, or when the newest version of that text is
        already these words (the caller that knows who is saving recorded it first).
        """
        if not old:
            return
        newest = (
            cls.objects.filter(entry_id=entry_id, field=field)
            .order_by("-id")
            .values_list("text", flat=True)
            .first()
        )
        if newest == old:
            return
        cls.objects.create(entry_id=entry_id, field=field, text=old, saved_by=saved_by)
