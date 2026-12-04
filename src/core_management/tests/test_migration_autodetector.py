"""Properties of the autodetector ``makemigrations`` runs (#5415, ADR-5415).

The rule, from ``core_management.migration_autodetector``: "An edit confined to those
attributes produces no migration." Its other half keeps the first honest: an edit that
touches anything else still produces one, whatever wording changed beside it.

Each example builds one model with one foreign key, edits the key, and asks the class
the resolved ``makemigrations`` command names what changed. Going through the resolved
command means a command that stopped naming the class fails here too.
"""

from __future__ import annotations

from typing import Any

from django.core.management import load_command_class
from django.core.validators import MinValueValidator
from django.db import models
from django.db.migrations.state import ModelState, ProjectState
from django.test import SimpleTestCase
from hypothesis import given, settings, strategies as st

from core_management.migration_autodetector import IGNORED_FIELD_ATTRS, SchemaAutodetector

#: One edit for every ignored attribute.
WORDING_EDITS: dict[str, Any] = {
    "choices": [(1, "One"), (2, "Two")],
    "error_messages": {"invalid": "Pick an owner that exists."},
    "help_text": "Who holds this thing.",
    "limit_choices_to": {"pk__gt": 0},
    "validators": [MinValueValidator(1)],
    "verbose_name": "holder",
}

#: Edits the database stores, and the two a data migration's models read.
OTHER_EDITS: dict[str, Any] = {
    "db_column": "holder_id",
    "db_index": False,
    "null": True,
    "on_delete": models.PROTECT,
    "related_name": "things",
    "unique": True,
}

wording = st.sets(st.sampled_from(sorted(WORDING_EDITS)))
other = st.sampled_from(sorted(OTHER_EDITS))


def project_with(**owner_kwargs: Any) -> ProjectState:
    """A project of two models, where ``Thing.owner`` takes the given keyword arguments."""
    owner = models.ForeignKey("demo.Owner", **{"on_delete": models.CASCADE, **owner_kwargs})
    state = ProjectState()
    state.add_model(ModelState("demo", "Owner", [("id", models.AutoField(primary_key=True))]))
    state.add_model(
        ModelState("demo", "Thing", [("id", models.AutoField(primary_key=True)), ("owner", owner)])
    )
    return state


def operations_for(**edits: Any) -> list[str]:
    """The operations ``makemigrations`` would write after ``Thing.owner`` took ``edits``."""
    autodetector = load_command_class("core_management", "makemigrations").autodetector
    # ``changes()`` drops every app that has no migrations package, which is all of
    # them here, so it would report nothing for any edit at all.
    changes = autodetector(project_with(), project_with(**edits))._detect_changes()
    return [
        type(op).__name__ for migration in changes.get("demo", []) for op in migration.operations
    ]


class WordingEditsWriteNoMigration(SimpleTestCase):
    def test_every_ignored_attribute_has_an_edit_here(self) -> None:
        """An attribute added to the set is exercised by the properties below."""
        self.assertEqual(set(WORDING_EDITS), IGNORED_FIELD_ATTRS)

    @settings(deadline=None)
    @given(wording.filter(bool))
    def test_an_edit_confined_to_ignored_attributes_writes_no_migration(
        self, names: set[str]
    ) -> None:
        self.assertEqual(operations_for(**{name: WORDING_EDITS[name] for name in names}), [])

    @settings(deadline=None)
    @given(wording, other)
    def test_any_other_edit_still_writes_one_alter_field(self, names: set[str], name: str) -> None:
        edits = {name: OTHER_EDITS[name], **{n: WORDING_EDITS[n] for n in names}}

        self.assertEqual(operations_for(**edits), ["AlterField"])


class TheCommandsNameTheAutodetector(SimpleTestCase):
    """``migrate`` warns about unrecorded model changes with the class it names."""

    def test_makemigrations_and_migrate_name_the_same_class(self) -> None:
        for name in ("makemigrations", "migrate"):
            with self.subTest(command=name):
                command = load_command_class("core_management", name)
                self.assertIs(command.autodetector, SchemaAutodetector)
