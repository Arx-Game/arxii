"""prod_migration_check.sh reports the migration production last APPLIED, not the
highest name (#4422).

The helper's tip query is pulled out of the script and run on a sqlite table
shaped like django_migrations. The dump that exposed the bug holds rows from an
older squashed generation whose names sort above the real tip.
"""

from __future__ import annotations

from pathlib import Path
import re
import sqlite3
import subprocess

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "prod_migration_check.sh"


def _tip_sql() -> str:
    match = re.search(r'^applied_tip\(\) \{ q "(.+)"; \}$', SCRIPT.read_text(), re.MULTILINE)
    assert match, "applied_tip() query not found in prod_migration_check.sh"
    return match.group(1).replace("${APP_LABEL}", "arxii")


@pytest.fixture
def dump_db() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.execute(
        "create table django_migrations (id integer primary key, app text, name text, applied text)"
    )
    rows = [
        # Old generation: higher names, applied months earlier.
        (357, "arxii", "0228_codex_entry_filing", "2026-09-06 05:51:42"),
        (358, "arxii", "0227_family_templates_contract", "2026-09-05 17:39:36"),
        # Current generation: the real last apply.
        (592, "arxii", "0221_carry_desc_attribute_text", "2026-10-14 16:35:00"),
        (593, "arxii", "0222_drop_sheet_marital_status", "2026-10-14 16:35:01"),
        (594, "other_app", "0999_not_ours", "2026-10-15 00:00:00"),
    ]
    conn.executemany("insert into django_migrations values (?, ?, ?, ?)", rows)
    return conn


def test_tip_is_latest_applied_not_highest_name(dump_db: sqlite3.Connection):
    (tip,) = dump_db.execute(_tip_sql()).fetchone()
    assert tip == "0222_drop_sheet_marital_status"


def test_tip_breaks_same_timestamp_ties_by_id(dump_db: sqlite3.Connection):
    dump_db.execute(
        "insert into django_migrations values "
        "(595, 'arxii', '0223_same_second', '2026-10-14 16:35:01')"
    )
    (tip,) = dump_db.execute(_tip_sql()).fetchone()
    assert tip == "0223_same_second"


def _recorded_sql(name: str) -> str:
    match = re.search(r'^recorded_count\(\) \{ q "(.+)"; \}$', SCRIPT.read_text(), re.MULTILINE)
    assert match, "recorded_count() query not found in prod_migration_check.sh"
    return match.group(1).replace("${APP_LABEL}", "arxii").replace("$1", name)


def test_a_crossing_records_the_chain_tip_though_it_is_not_the_newest_row(
    dump_db: sqlite3.Connection,
):
    """Regression for #4881. Crossing to generation 3 recorded all 103 new names in one
    step and in no chain order, so the newest row was ``0094_g3_part_94``. The script
    compared that row with the chain's last file and printed FAIL for a crossing that
    had applied nothing and left nothing pending."""
    dump_db.executemany(
        "insert into django_migrations values (?, ?, ?, ?)",
        [
            (700, "arxii", "0103_g3_matviews", "2026-12-04 03:50:00"),
            (701, "arxii", "0001_g3_initial", "2026-12-04 03:50:00"),
            (702, "arxii", "0094_g3_part_94", "2026-12-04 03:50:00"),
        ],
    )

    (tip,) = dump_db.execute(_tip_sql()).fetchone()
    (recorded,) = dump_db.execute(_recorded_sql("0103_g3_matviews")).fetchone()
    (missing,) = dump_db.execute(_recorded_sql("0104_not_written")).fetchone()

    assert tip == "0094_g3_part_94"
    assert recorded == 1
    assert missing == 0


def _run_back_step(*, recorded: tuple[str, ...]) -> subprocess.CompletedProcess[str]:
    """Run the script's own migrate_step for 'back' with the database calls stubbed."""
    match = re.search(
        r"^migrate_step\(\) \{\n.*?^\}$", SCRIPT.read_text(), re.MULTILINE | re.DOTALL
    )
    assert match, "migrate_step() not found in prod_migration_check.sh"
    stubs = f"""
set -euo pipefail
WORK="$(mktemp -d)"
BRANCH_HEAD=0112_branch_head
evennia_scratch() {{ :; }}
applied_tip() {{ echo 0023_g3_part_23; }}
recorded_count() {{ case " {" ".join(recorded)} " in *" $1 "*) echo 1;; *) echo 0;; esac; }}
fail() {{ echo "FAILED: $*" >&2; exit 1; }}
"""
    script = stubs + match.group(0) + "\nmigrate_step back 0103_g3_matviews\n"
    return subprocess.run(["bash", "-c", script], capture_output=True, text=True, check=False)


def test_stepping_back_after_a_crossing_passes_when_the_target_is_the_chain_end():
    """Regression for #5405. After a generation crossing the newest recorded row stays
    ``0023_g3_part_23`` while the branch's migrations are unapplied, so the step back
    printed FAIL although it had reached its target."""
    result = _run_back_step(recorded=("0103_g3_matviews", "0023_g3_part_23"))

    assert result.returncode == 0, result.stderr


def test_stepping_back_fails_while_the_branch_head_is_still_recorded():
    result = _run_back_step(recorded=("0103_g3_matviews", "0112_branch_head"))

    assert result.returncode == 1
    assert "FAILED:" in result.stderr
