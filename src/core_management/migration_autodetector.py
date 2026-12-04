"""The autodetector ``makemigrations`` and ``migrate`` use (#5415, ADR-5415).

Django writes an ``AlterField`` whenever any part of a field's definition changes,
including the parts that only forms, the admin and validation read. Between the
generation cut of 2026-09-06 and #5415, 492 of the chain's 555 ``AlterField``
operations changed nothing in the database, and 27 whole migrations did nothing.
Each of those 27 still took a number in the single migration sequence, so a pull
request that only reworded help text collided in the merge queue like a schema change.

``SchemaAutodetector`` leaves ``IGNORED_FIELD_ATTRS`` out of the comparison between
the field the migrations recorded and the field the model has now. An edit confined
to those attributes produces no migration. The copy of them recorded in the migration
files goes stale until the field next changes for another reason, and nothing reads
that copy.

Django detects a renamed field with the same comparison, so a field renamed and
reworded in one edit is still offered as a rename. A stock autodetector writes a
``RemoveField`` and an ``AddField`` there, which drops the column's data.

Everything that asks "do the models match the migrations" must ask this class, or a
help text edit passes one check and fails another. ``makemigrations`` and ``migrate``
name it as their ``autodetector``; ``tools/check_migrations.py`` (the pre-commit hook)
takes it from the ``makemigrations`` command; ``tools/check_missing_migrations.py``
(CI) calls ``makemigrations --check``.
"""

from __future__ import annotations

from typing import Any

from django.db import models
from django.db.migrations.autodetector import MigrationAutodetector

#: Field attributes that neither the database nor a data migration reads: forms, the
#: admin and ``full_clean()`` read them from the live model. Django's own
#: ``Field.non_db_attrs`` is a longer list. ``related_name``, ``related_query_name``
#: and ``on_delete`` are kept out of this set on purpose, because the models a data
#: migration is handed use them for reverse lookups and cascading deletes. ``blank``
#: and ``editable`` are kept out because neither appeared among the measured
#: operations, so ignoring them would prevent nothing.
IGNORED_FIELD_ATTRS: frozenset[str] = frozenset(
    {
        "choices",
        "error_messages",
        "help_text",
        "limit_choices_to",
        "validators",
        "verbose_name",
    }
)


class SchemaAutodetector(MigrationAutodetector):
    """Compares fields without the attributes in ``IGNORED_FIELD_ATTRS``."""

    def deep_deconstruct(self, obj: Any) -> Any:
        deconstructed = super().deep_deconstruct(obj)
        if isinstance(obj, models.Field):
            path, args, kwargs = deconstructed
            kept = {key: value for key, value in kwargs.items() if key not in IGNORED_FIELD_ATTRS}
            return path, args, kept
        return deconstructed
