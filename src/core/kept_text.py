"""Texts a save replaced, kept so staff can put them back (#5654).

Staff reword authored rows from the web (owner ruling 2026-11-29: every text a save
replaces is kept, with a restore). ``KeptTextVersion`` is the table shape for a model that
keeps several of its text columns; ``keep_replaced_texts`` is the rule its ``save`` runs,
so the admin page, a builder and a shell keep the old words as the web editor does.
"""

from collections.abc import Collection, Sequence
from typing import TYPE_CHECKING, ClassVar

from django.db import models

if TYPE_CHECKING:
    from evennia.accounts.models import AccountDB


class KeptTextVersion(models.Model):
    """A text one of a row's columns held before a save replaced it. Full text per row.

    A subclass adds the foreign key to the row (named by ``PARENT``) and a ``field`` column
    whose choices are that row's kept column names. ``saved_by`` is the account whose save
    replaced the text, null when the writer did not say (the admin page, a shell).
    """

    #: The name of the subclass's foreign key to the row whose text this was.
    PARENT: ClassVar[str]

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
        abstract = True
        ordering = ["-created_at", "-id"]

    @classmethod
    def keep(cls, parent_id: int, field: str, old: str, *, saved_by: "AccountDB | None") -> None:
        """Keep ``old`` as an earlier version of one of a row's texts, once.

        Nothing is kept for an empty text, or when the newest version of that text is
        already these words (the caller that knows who is saving recorded it first).
        """
        if not old:
            return
        row = {f"{cls.PARENT}_id": parent_id, "field": field}
        newest = cls._default_manager.filter(**row).order_by("-id").values_list("text", flat=True)
        if newest.first() == old:
            return
        cls._default_manager.create(**row, text=old, saved_by=saved_by)


def keep_replaced_texts(
    row: models.Model,
    versions: type[KeptTextVersion],
    fields: Sequence[str],
    update_fields: object,
) -> None:
    """Keep each of ``fields`` whose stored text ``row``'s coming save replaces.

    Called first thing in the row's ``save``. ``update_fields`` is the save's own argument,
    as it came: a save that names its columns keeps only the ones it writes.
    """
    if row.pk is None:
        return
    named = update_fields if isinstance(update_fields, Collection) else None
    written = [name for name in fields if named is None or name in named]
    if not written:
        return
    # Django's own name for a model's manager when the caller does not know the model.
    manager = type(row)._default_manager  # noqa: SLF001
    stored = manager.filter(pk=row.pk).values(*written).first()
    if stored is None:
        return
    for name in written:
        if stored[name] != getattr(row, name):
            versions.keep(row.pk, name, stored[name], saved_by=None)
