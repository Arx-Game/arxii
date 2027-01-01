"""Production-callable seed orchestrator.

Composes the per-cluster ``seed_*_dev()`` masters into one idempotent call.
The cluster masters live in ``world.seeds.game_content`` (roadmap 3.2, #1220
— relocated from ``integration_tests.game_content``, which now keeps a thin
compatibility facade so existing test imports keep working unchanged).

On a database that has content, the content-repo load below is skipped and only
missing defaults are added (ADR-0238). The rest describes an empty database.

Content-repo load comes FIRST (#2474 Decision 5): the arx2-lore content
repo's fixtures + grid bundles are loaded via
``core_management.content_fixtures.load_world_content`` before any cluster
seeder runs, since content-dependent clusters (e.g. the CG magic
Path/Tradition/Gift/Technique catalog) assume that content already exists.
``CONTENT_REPO_PATH`` missing or not a real directory is a loud failure — no
silent skip, no synthetic in-repo fallback — surfaced via ``ContentError``
(the same error type ``load_world_content``/``build_all`` already raise for
every other content-validation failure, matched here rather than inventing a
parallel exception type). Path resolution reuses
``core_management.content_repo.resolve_content_root`` (the canonical env/
``.env`` lookup) rather than re-parsing the environment here.

Config prerequisites come before EVEN the content load (#2474 first-run gap
fix; generalised into a registry in #2724): rows the code names by string
literal — e.g. lore-repo ``Technique`` fixtures FK an ``ActionTemplate`` by
natural key (``["Technique Cast"]``) — are pure config, not authored content,
yet used to be seeded only later, inside the cluster-seeder loop below (or,
for ``fatigue_willpower``/the fury check/the spread skills, only lazily on
first gameplay use). On a fresh database ``load_world_content``'s
deferred-retry loop (which only retries against rows the content/grid load
itself creates) can never resolve a config FK, so a Technique row could be
silently skipped on the very first run, and an undeclared config row (e.g.
``fatigue_willpower``) could be tidied out of a fixture with nothing to
notice. The fix: every such row is declared in
``world.seeds.config_prerequisites.CONFIG_PREREQUISITES`` and run BEFORE the
content load, so a lore fixture always wins over the code default and the
rows land outside ``test_no_content_slop``'s measurement window; content
itself never lives here — only the narrow, idempotent config prerequisites.
See issue #2474 Decision 5 and #2724.
"""

from __future__ import annotations

from pathlib import Path

from django.db import transaction

from core_management.content_fixtures import (
    ContentError,
    WorldLoadResult,
    content_models_with_rows,
    load_world_content,
    refusal_to_load,
)
from core_management.content_repo import resolve_content_root
from world.seeds.clusters import CLUSTER_SEEDERS, seeded_models
from world.seeds.config_prerequisites import CONFIG_PREREQUISITES
from world.seeds.sample_content import assert_sampling_allowed
from world.seeds.types import SeedReport

_MISSING_CONTENT_ROOT_MSG = (
    "CONTENT_REPO_PATH is not set or does not exist. Set it in src/.env "
    "pointing at your local checkout of the private content repository — "
    "seed_dev_database() loads lore content first and refuses to seed "
    "content-dependent clusters without it (no silent skip, no synthetic "
    "fallback)."
)


def _run_config_prerequisites() -> None:
    """Create the rows the code names by string literal (#2474, generalised in #2724)."""
    for prerequisite in CONFIG_PREREQUISITES.values():
        prerequisite()


def load_content_into_empty_database(content_root: Path) -> WorldLoadResult:
    """Load the content repo, or raise ``ContentError`` if the database has content.

    Every way to start a load goes through here (#6203, ADR-0238): a load replaces each
    authored row that nobody is credited on. The config prerequisites run first, so content
    can link to them and an authored value wins over the code default. A load that fails
    writes nothing, so the database is still empty for the next try.
    """
    refusal = refusal_to_load()
    if refusal:
        raise ContentError(refusal)
    with transaction.atomic():
        _run_config_prerequisites()
        return load_world_content(content_root)


def load_content_first() -> int | None:
    """Run the config prerequisites, then load the content repo. Returns rows touched.

    On a database that has content the load is skipped and this returns None: a load
    replaces what staff wrote (ADR-0238).

    The pre-cluster half of :func:`seed_dev_database`, split out so the
    seeders-create-no-content guard (#2698,
    ``world.seeds.tests.test_no_content_slop``) can snapshot row counts
    *between* the content load and the cluster loop. Measuring across the
    whole call would score the content repo's own rows as seeder growth, so
    every model the stub content root carries would look like slop and the
    ratchet could never reach zero.

    Raises ``ContentError`` when ``CONTENT_REPO_PATH`` is unset or invalid.
    """
    # Fail loud BEFORE writing anything (Decision 5).
    content_root = resolve_content_root()
    if content_root is None:
        raise ContentError(_MISSING_CONTENT_ROOT_MSG)

    if content_models_with_rows():
        _run_config_prerequisites()
        return None
    content_result = load_content_into_empty_database(content_root)
    return content_result.created + content_result.updated


def seed_dev_database(*, verbose: bool = False) -> SeedReport:
    """Seed every cluster's sane defaults. Idempotent; never overwrites.

    Raises ``ContentError`` loudly when ``CONTENT_REPO_PATH`` is unset/invalid. On an
    empty database, loads the arx2-lore content repo before running any cluster seeder
    (see module docstring). On a database that has content the load is skipped, and the
    report has no ``content`` entry.
    """
    report = SeedReport()

    content_rows = load_content_first()
    if content_rows is not None:
        report.clusters["content"] = content_rows
    if verbose:
        print("  content: skipped" if content_rows is None else f"  content: +{content_rows} rows")

    # Sample content may only be invented into an empty content universe (#3017).
    assert_sampling_allowed()

    for name, seeder in CLUSTER_SEEDERS.items():
        before = _row_count()
        seeder()
        after = _row_count()
        report.clusters[name] = max(0, after - before)
        if verbose:
            print(f"  {name}: +{report.clusters[name]} rows")
    return report


def _row_count() -> int:
    """Coarse global row count across seeded content models (created-delta proxy)."""
    return sum(model.objects.count() for model in seeded_models())
