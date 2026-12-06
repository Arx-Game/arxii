"""Custom makemigrations command that avoids phantom Evennia migrations.

This command automatically specifies our custom apps when running makemigrations
to avoid the issue where Django tries to create migrations in Evennia's library
for proxy models (typeclasses) that reference Evennia models via ForeignKey.
"""

from __future__ import annotations

import logging
from pathlib import Path
import sys
import threading
from typing import Any, ClassVar

from django.db import connection
from django.db.migrations.loader import MigrationLoader

# Inherit from django-linear-migrations' makemigrations (NOT Django's base) so
# this command keeps both behaviors: our phantom-Evennia-migration filtering
# (write_migration_files, below) AND linear-migrations' max_migration.txt
# sentinel update (#991). Both core_management and django_linear_migrations
# register a `makemigrations` command, and only one can win.
#
# Which one wins is decided ENTIRELY by INSTALLED_APPS order, and the rule is
# the counter-intuitive direction: Django's get_commands() iterates
# `reversed(apps.get_app_configs())` and dict.update()s as it goes, so the app
# listed EARLIEST in INSTALLED_APPS is applied LAST and wins. This comment used
# to assert the opposite ("the app listed last"), and the settings order matched
# that mistaken reading — so from the day django_linear_migrations was added
# until #2885, this command was never the one Django ran. The filter below was
# dead code, and every migration generated in that window depended on a phantom
# Evennia migration that exists only in the venv that produced it.
#
# linear-migrations overrides handle() and spies on the migrations actually
# written, so our filtering (which drops excluded apps before they're written)
# composes correctly: only the first-party migrations we keep get a sentinel.
from django_linear_migrations.management.commands.makemigrations import (
    Command as BaseCommand,
)

from core_management.migration_autodetector import SchemaAutodetector

logger = logging.getLogger(__name__)


def _regenerate_model_map() -> None:
    try:
        tools_dir = str(Path(__file__).resolve().parents[4] / "tools")
        if tools_dir not in sys.path:
            sys.path.insert(0, tools_dir)
        from introspect_models import write_model_map  # noqa: PLC0415

        write_model_map()
    except Exception:
        logger.exception("MODEL_MAP.md regeneration failed")


def _resolved_dependency(
    loader: MigrationLoader,
    ignored_migrations: dict[str, set[str]],
    dep_app: str,
    dep_name: str,
) -> str:
    """Repoint a dependency that names a migration we are about to throw away.

    A phantom Evennia migration we refuse to write cannot be depended on, so the
    dependency moves to that app's current leaf instead. Anything else — and the
    case where the excluded app has no migrations at all — keeps the name it had.
    """
    if dep_name not in ignored_migrations.get(dep_app, frozenset()):
        return dep_name
    leaves = loader.graph.leaf_nodes(dep_app)
    return leaves[0][1] if leaves else dep_name


class Command(BaseCommand):
    """Override makemigrations to default to our custom apps only."""

    # A help text or choices edit writes no migration (ADR-5415). ``migrate`` and
    # ``tools/check_migrations.py`` use this same class, so the three cannot disagree.
    autodetector = SchemaAutodetector

    # Apps that we should exclude from migrations (Evennia + common third-party)
    EXCLUDED_APPS: ClassVar[set[str]] = {
        # Evennia core apps
        "accounts",
        "objects",
        "scripts",
        "comms",
        "help",
        "typeclasses",
        "server",
        "sessions",
        "web",
        "idmapper",
    }

    def write_migration_files(
        self,
        changes: dict[str, Any],
        update_previous_migration_paths: dict[str, str] | None = None,
    ) -> None:
        """Override to filter out Evennia migrations and fix dependencies.

        Args:
            changes: Mapping of app labels to lists of migrations.
            update_previous_migration_paths: Previous migration path updates.
        """

        loader = MigrationLoader(connection, ignore_no_migrations=True)

        ignored_migrations = {
            app: {migration.name for migration in migrations}
            for app, migrations in changes.items()
            if app in self.EXCLUDED_APPS
        }

        filtered_changes: dict[str, Any] = {}
        for app_label, migrations in changes.items():
            if app_label in self.EXCLUDED_APPS:
                self.stdout.write(
                    self.style.WARNING(
                        f"Ignoring proxy model migration for excluded app: {app_label}",
                    ),
                )
                continue

            for migration in migrations:
                migration.dependencies = [
                    (dep_app, _resolved_dependency(loader, ignored_migrations, dep_app, dep_name))
                    for dep_app, dep_name in migration.dependencies
                ]
            filtered_changes[app_label] = migrations

        result = super().write_migration_files(
            filtered_changes,
            update_previous_migration_paths,
        )

        if filtered_changes:
            thread = threading.Thread(target=_regenerate_model_map, daemon=True)
            thread.start()
            self.stdout.write(
                self.style.SUCCESS("MODEL_MAP.md regeneration started in background.")
            )

        return result
