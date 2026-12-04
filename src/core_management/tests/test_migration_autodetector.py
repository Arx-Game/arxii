"""Properties of the autodetector ``makemigrations`` and ``migrate`` run (#5415, ADR-5415).

The rule, from ``core_management.migration_autodetector``: "An edit confined to those
attributes produces no migration." Its other half keeps the first honest: an edit that
touches anything else still produces one, whatever wording changed beside it. The
third property is the docstring's rule about renames: "a field renamed and reworded
in one edit is still offered as a rename."

Each example builds one model with one foreign key, edits the key, and asks the class
a resolved command names what changed. ``makemigrations`` writes migrations with that
class and ``migrate`` warns about unrecorded model changes with it, so both commands
are drawn: a command that stopped naming the class fails here.
"""

from __future__ import annotations

from typing import Any

from django.core.management import load_command_class
from django.core.validators import MinValueValidator
from django.db import models
from django.db.migrations.questioner import MigrationQuestioner
from django.db.migrations.state import ModelState, ProjectState
from django.test import SimpleTestCase
from hypothesis import given, settings, strategies as st

from core_management.migration_autodetector import IGNORED_FIELD_ATTRS

#: One edit for every ignored attribute. The strategy draws names from the set itself,
#: so an attribute added to the set without an edit here fails with a ``KeyError``.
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

commands = st.sampled_from(["makemigrations", "migrate"])
wording = st.sets(st.sampled_from(sorted(IGNORED_FIELD_ATTRS)))
other = st.sampled_from(sorted(OTHER_EDITS))


def project_with(field_name: str = "owner", **owner_kwargs: Any) -> ProjectState:
    """A project of two models, where ``Thing``'s foreign key takes the given arguments."""
    owner = models.ForeignKey("demo.Owner", **{"on_delete": models.CASCADE, **owner_kwargs})
    state = ProjectState()
    state.add_model(ModelState("demo", "Owner", [("id", models.AutoField(primary_key=True))]))
    state.add_model(
        ModelState(
            "demo", "Thing", [("id", models.AutoField(primary_key=True)), (field_name, owner)]
        )
    )
    return state


def operations_for(command: str, field_name: str = "owner", **edits: Any) -> list[str]:
    """The operations ``command`` finds unrecorded after ``Thing.owner`` took ``edits``.

    ``field_name`` other than ``owner`` renames the key as well. The questioner answers
    yes when Django asks whether a dropped and an added field are one renamed field, as
    a developer at the prompt would.
    """
    autodetector = load_command_class("core_management", command).autodetector
    renames_confirmed = MigrationQuestioner(defaults={"ask_rename": True})
    # ``changes()`` drops every app that has no migrations package, which is all of
    # them here, so it would report nothing for any edit at all.
    changes = autodetector(
        project_with(), project_with(field_name, **edits), renames_confirmed
    )._detect_changes()
    return [
        type(op).__name__ for migration in changes.get("demo", []) for op in migration.operations
    ]


class WordingEditsWriteNoMigration(SimpleTestCase):
    @settings(deadline=None)
    @given(commands, wording.filter(bool))
    def test_an_edit_confined_to_ignored_attributes_writes_no_migration(
        self, command: str, names: set[str]
    ) -> None:
        edits = {name: WORDING_EDITS[name] for name in names}

        self.assertEqual(operations_for(command, **edits), [])

    @settings(deadline=None)
    @given(commands, wording, other)
    def test_any_other_edit_still_writes_one_alter_field(
        self, command: str, names: set[str], name: str
    ) -> None:
        edits = {name: OTHER_EDITS[name], **{n: WORDING_EDITS[n] for n in names}}

        self.assertEqual(operations_for(command, **edits), ["AlterField"])

    @settings(deadline=None)
    @given(commands, wording)
    def test_a_renamed_field_stays_a_rename_whatever_wording_changed_beside_it(
        self, command: str, names: set[str]
    ) -> None:
        """A stock autodetector drops the column and adds a new one here, losing its data."""
        edits = {name: WORDING_EDITS[name] for name in names}

        self.assertEqual(operations_for(command, "holder", **edits), ["RenameField"])
