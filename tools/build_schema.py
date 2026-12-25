"""Build the full Arx II schema from current model state — no migration replay.

Replaces `arx manage migrate` for test/CI database construction (see
ADR: ci-schema-from-models). Mirrors the SQLite fast tier's approach
(server/conf/sqlite_test_settings.py): disable every app's migrations and let
`migrate --run-syncdb` create tables straight from models, then apply the
standalone SQL files (range partition, composite FKs, materialized views) and
the idempotent seed functions that replace the former RunPython seed
migrations (ADR-0013 forbids data seeding in migrations).

The SQL files + seeds run inside a single `transaction.atomic()` block, so the
`_schema_already_built()` guard's skip/run semantics stay binary: idempotency
is whole-block (skip everything if the partition rewrite already landed, else
run everything), not a per-file resume — a failure partway through rolls the
whole block back rather than leaving some files applied and others not.

Usage (any checkout, any target DB):

    DATABASE_URL=postgres://... uv run python tools/build_schema.py

The target database must exist and should be empty (idempotent on re-run).
"""

import os
from pathlib import Path
import sys
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from django.db.backends.base.base import BaseDatabaseWrapper

SRC_DIR = Path(__file__).resolve().parent.parent / "src"

# tools/ isn't a package (no __init__.py), so make it importable for the
# sibling-module import below.
TOOLS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS_DIR))

from check_partition_sql_drift import POST_PARTITION_COLUMNS  # noqa: E402

# Ordered: the scenes partition rewrite must precede combat's composite FKs
# (they reference the partitioned table); matviews only need base tables.
#
# society_prestige_ranking.sql is deliberately excluded: the SocietyPrestigeRanking
# model was deleted pre-#2906 (societies/0012 dropped that matview before the
# single-app collapse squashed the per-app migration history away). No live
# caller references the view (verified via grep across src/); the file stays
# in-repo only as a frozen reference.
SQL_FILES = [
    "world/scenes/sql/partition_interaction_forward.sql",
    "world/scenes/sql/interaction_metadata_fk_forward.sql",
    "world/combat/sql/interaction_fk_composites_forward.sql",
    "world/scenes/sql/lookup_indexes_forward.sql",
    "world/areas/sql/areaclosure.sql",
    "world/codex/sql/subjectbreadcrumb.sql",
    "world/societies/sql/character_legend_summary.sql",
    "world/societies/sql/covenant_legend_summary.sql",
    "world/societies/sql/guise_legend_summary.sql",
]

# Columns on world.scenes.models.Interaction that real migration replay adds
# *after* the partition rewrite (originally scenes/0024, scenes/0026) via plain
# AddField — see POST_PARTITION_COLUMNS in tools/check_partition_sql_drift.py. The
# raw SQL in SQL_FILES rebuilds arxii_interaction from a frozen pre-partition
# snapshot that deliberately omits them; with every migration disabled here,
# the AddField migrations that would normally backfill them never run, so
# they must be added explicitly. Derived from check_partition_sql_drift's
# POST_PARTITION_COLUMNS (FK column names) so the two lists can't diverge.
#
# App label is "arxii" (single-app collapse, #2906) — Interaction now lives
# in that one collapsed app, not a standalone "scenes" app.
POST_PARTITION_FIELDS = [
    ("arxii", "Interaction", col.removesuffix("_id")) for col in sorted(POST_PARTITION_COLUMNS)
]


class _DisableMigrations:
    """Sentinel: tells Django every app has no migrations."""

    def __contains__(self, item: str) -> bool:
        return True

    def __getitem__(self, item: str) -> None:
        return None


def _schema_already_built(connection: "BaseDatabaseWrapper") -> bool:
    """True once the partitioned ``arxii_interaction`` table exists.

    The raw SQL files (partition rewrite, composite FKs, matviews) are
    one-shot DDL — e.g. the partition rewrite unconditionally does
    ``CREATE SEQUENCE`` and renames the Django-created table out of the way,
    so replaying it against its own output errors. Checking whether
    ``arxii_interaction`` is already partitioned (``relkind='p'``) tells us
    a prior run already applied the SQL files and seeds, so this run should
    skip straight past them — that's what makes the script idempotent.
    """
    with connection.cursor() as cursor:
        cursor.execute("SELECT relkind FROM pg_class WHERE relname = 'arxii_interaction'")
        row = cursor.fetchone()
    return row is not None and row[0] == "p"


def main() -> None:
    os.chdir(SRC_DIR)
    sys.path.insert(0, str(SRC_DIR))
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "server.conf.settings")

    import django  # noqa: PLC0415
    from django.conf import settings  # noqa: PLC0415

    settings.MIGRATION_MODULES = _DisableMigrations()
    django.setup()

    from django.apps import apps  # noqa: PLC0415
    from django.core.management import call_command  # noqa: PLC0415
    from django.db import connection, transaction  # noqa: PLC0415

    call_command("migrate", run_syncdb=True, interactive=False, verbosity=0)

    # The effort and stat bound rows (#5350): no test database replays the data migration that
    # fills them in production, and a check or a location stat read raises without its row.
    # Idempotent, so it runs on an already built schema too.
    from world.seeds.modifier_values import (  # noqa: PLC0415
        seed_effort_check_modifiers,
        seed_location_stat_bounds,
    )

    seed_effort_check_modifiers()
    seed_location_stat_bounds()
    print("seeded world.seeds.modifier_values effort modifiers and location stat bounds")

    if _schema_already_built(connection):
        print("schema already built (arxii_interaction is partitioned) — skipping SQL + seeds")
        return

    with transaction.atomic():
        with connection.cursor() as cursor:
            for rel_path in SQL_FILES:
                cursor.execute((SRC_DIR / rel_path).read_text())
                print(f"applied {rel_path}")

        with connection.schema_editor() as schema_editor:
            for app_label, model_name, field_name in POST_PARTITION_FIELDS:
                model = apps.get_model(app_label, model_name)
                field = model._meta.get_field(field_name)  # noqa: SLF001
                schema_editor.add_field(model, field)
                print(f"added post-partition column {model_name}.{field_name}")

        from world.magic.seeds_soul_tether import (  # noqa: PLC0415
            grant_accept_soul_tether_to_all_paths,
        )
        from world.progression.seeds import (  # noqa: PLC0415
            seed_social_engagement_kudos_category,
        )

        seed_social_engagement_kudos_category()
        print("seeded world.progression.seeds.seed_social_engagement_kudos_category")
        grant_accept_soul_tether_to_all_paths()
        print("seeded world.magic.seeds_soul_tether.grant_accept_soul_tether_to_all_paths")


if __name__ == "__main__":
    main()
