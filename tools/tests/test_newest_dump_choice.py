"""Which dump ``restore.sh`` and ``prod_migration_check.sh`` take when none is named.

Both run here as the real scripts. Every program they call that would reach a bucket, a
database or a service is a stand-in on ``PATH`` that writes down how it was called.
"""

from __future__ import annotations

from collections.abc import Callable
import os
from pathlib import Path
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[2]
RESTORE = ROOT / "infra/scripts/restore.sh"
MIGRATION_CHECK = ROOT / "tools/prod_migration_check.sh"

MB = 1_000_000
FULL = 13 * MB
EMPTY_GAME = 400_000

# Answers a listing from the file $BUCKET_FILE ("<key> <size>" lines) as `--output text` does:
# "None" for an empty prefix, exit 254 for the prefix named in $LISTING_FAILS.
AWS = """#!/usr/bin/env bash
echo "aws $*" >> "$CALLS"
args=("$@"); prefix=""; query=""
for i in "${!args[@]}"; do
  case "${args[$i]}" in
    --prefix) prefix="${args[$((i + 1))]}" ;;
    --query) query="${args[$((i + 1))]}" ;;
    s3://*/) prefix="${args[$i]#s3://*/}" ;;
  esac
done
case " $* " in
  *" list-objects-v2 "*|*" s3 ls "*)
    if [[ -n "${LISTING_FAILS:-}" && "$prefix" == "$LISTING_FAILS"* ]]; then
      echo "Could not connect to the endpoint URL" >&2; exit 254
    fi
    if ! found="$(grep "^$prefix" "$BUCKET_FILE")"; then
      [[ " $* " != *" s3 ls "* ]] || exit 1
      echo None; exit 0
    fi
    while read -r key size; do
      if [[ " $* " == *" s3 ls "* ]]; then echo "2026-12-26 03:30:00 $size ${key#*/}"
      elif [[ "$query" == *Size* ]]; then printf '%s\\t%s\\n' "$key" "$size"
      else echo "$key"; fi
    done <<<"$found" ;;
  *" s3 cp "*)
    [[ -z "${DOWNLOAD_FAILS:-}" ]] || exit 1
    echo 'select 1;' | gzip > "${args[-1]}" ;;
esac
"""
RECORD = '#!/usr/bin/env bash\necho "$(basename "$0") $*" >> "$CALLS"\n'
STAND_INS = {
    "aws": AWS,
    # The last query of restore.sh wants two counts. The first of the migration check
    # asks whether the scratch database exists, and "1 " as a whole line would mean yes.
    # With no query it reads the whole dump, as the real one does: if it left early, the
    # program that writes the dump would be stopped (exit 141) and the restore with it.
    "psql": RECORD
    + 'case "$*" in\n'
    + '  *information_schema*) echo "900 800" ;;\n'
    + '  *" -c "*) ;;\n'
    + "  *) cat > /dev/null ;;\n"
    + "esac\n",
    "createdb": RECORD,
    "dropdb": RECORD,
    "systemctl": RECORD,
    "dpkg-query": "#!/usr/bin/env bash\necho 20260816ubuntu0.24.04.1\n",
    "dpkg": "#!/usr/bin/env bash\nexit 0\n",
    "git": '#!/usr/bin/env bash\ncase "$*" in *" show "*) echo 0001_initial ;; esac\n',
}


class Run:
    def __init__(self, result: subprocess.CompletedProcess[str], calls: list[str]) -> None:
        self.code = result.returncode
        self.out = result.stdout + result.stderr
        self.calls = calls

    def called(self, program: str, words: str = "") -> bool:
        return any(c.startswith(program + " ") and words in c for c in self.calls)


@pytest.fixture
def run(tmp_path: Path) -> Callable[..., Run]:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name, text in STAND_INS.items():
        (bin_dir / name).write_text(text)
        (bin_dir / name).chmod(0o755)
    (tmp_path / "env").write_text("")

    def _run(script: Path, bucket: dict[str, int], *args: str, **extra: str) -> Run:
        (tmp_path / "bucket").write_text("".join(f"{k} {v}\n" for k, v in bucket.items()))
        calls = tmp_path / "calls"
        calls.write_text("")
        env = {
            "PATH": f"{bin_dir}:{os.environ['PATH']}",
            "HOME": str(tmp_path),
            "BUCKET_FILE": str(tmp_path / "bucket"),
            "CALLS": str(calls),
            "RESTORE_DB": "game",
            "RESTORE_DB_USER": "someone",
            "ARX_ENV_FILE": str(tmp_path / "env"),
            "ARX_HEAVY_LOCK": str(tmp_path / "lock"),
            "DATABASE_URL": "postgres://someone:word@127.0.0.1:5432/nothing",
            "ARXII_DEV_READER_ACCESS_KEY": "reader",
            "ARXII_DEV_READER_SECRET_KEY": "reader",
            "ARXII_BACKUPS_BUCKET": "backups",
            "ARXII_BACKUPS_S3_ENDPOINT": "http://127.0.0.1:1",
            "ARXII_BACKUPS_REGION": "nowhere",
            **{
                f"RESTORE_{name}": "stand-in"
                for name in (
                    "S3_ENDPOINT",
                    "S3_REGION",
                    "BUCKET",
                    "S3_ACCESS_KEY",
                    "S3_SECRET_KEY",
                    "R2_ENDPOINT",
                    "R2_BUCKET",
                    "R2_ACCESS_KEY",
                    "R2_SECRET_KEY",
                )
            },
            **extra,
        }
        result = subprocess.run(
            ["bash", str(script), *args], env=env, capture_output=True, text=True, check=False
        )
        return Run(result, calls.read_text().splitlines())

    return _run


CONFIRM = "--i-understand-this-overwrites"
BEFORE_THE_LOSS = "recent/arxii-20261225T213000Z.sql.gz"
AFTER_THE_REBUILD = "db/arxii-20261226T093000Z.sql.gz"
REBUILT = {
    "db/arxii-20261225T033000Z.sql.gz": FULL - 1000,
    BEFORE_THE_LOSS: FULL,
    AFTER_THE_REBUILD: EMPTY_GAME,
}


@pytest.mark.parametrize("source", ["linode", "r2"])
def test_a_restore_takes_the_newest_dump_when_its_size_is_ordinary(run, source: str):
    newest = "recent/arxii-20261226T093000Z.sql.gz"
    bucket = {
        "db/arxii-20261226T033000Z.sql.gz": FULL,
        newest: FULL - MB,
        "recent/arxii-20261225T213000Z.sql.gz": FULL,
    }

    done = run(RESTORE, bucket, CONFIRM, "--source", source)

    assert done.code == 0, done.out
    assert done.called("aws", f"/{newest} ")
    assert done.called("dropdb")
    assert "restore complete" in done.out


@pytest.mark.parametrize("source", ["linode", "r2"])
def test_a_rebuilt_servers_empty_game_is_not_restored_by_itself(run, source: str):
    """Regression for the review of #5931. A server built again over the same bucket dumps
    its new, empty game within six hours. ``restore.sh`` with no ``--key`` took that dump
    and reported a restore that had worked."""
    stopped = run(RESTORE, REBUILT, CONFIRM, "--source", source)

    assert stopped.code == 1
    for part in (AFTER_THE_REBUILD, str(EMPTY_GAME), BEFORE_THE_LOSS, str(FULL), "--key"):
        assert part in stopped.out
    # Nothing was downloaded, stopped or dropped.
    assert not stopped.called("aws", " s3 cp ")
    assert not stopped.called("systemctl", "stop")
    assert not stopped.called("psql")
    assert not stopped.called("dropdb")


def test_the_first_dump_ever_is_restored_however_small(run):
    done = run(RESTORE, {AFTER_THE_REBUILD: EMPTY_GAME}, CONFIRM)

    assert done.code == 0, done.out
    assert done.called("aws", f"/{AFTER_THE_REBUILD} ")


@pytest.mark.parametrize("key", [BEFORE_THE_LOSS, AFTER_THE_REBUILD])
def test_a_named_key_always_goes_through(run, key: str):
    done = run(RESTORE, REBUILT, CONFIRM, "--key", key)

    assert done.code == 0, done.out
    assert done.called("aws", f"/{key} ")
    assert not done.called("aws", "list-objects-v2")


@pytest.mark.parametrize(("size", "code"), [(FULL // 2, 0), (FULL // 2 - 1, 1)])
def test_the_line_is_half_of_the_largest_dump(run, size: int, code: int):
    bucket = {"db/arxii-20261225T033000Z.sql.gz": FULL, AFTER_THE_REBUILD: size}

    assert run(RESTORE, bucket, CONFIRM).code == code


def test_a_restore_stops_nothing_when_a_listing_fails(run):
    stopped = run(RESTORE, REBUILT, CONFIRM, LISTING_FAILS="recent/")

    assert stopped.code == 1
    assert "could not list" in stopped.out
    assert not stopped.called("systemctl", "stop")
    assert not stopped.called("dropdb")


@pytest.mark.parametrize("prefix", ["db/", "recent/"])
def test_the_migration_check_stops_when_a_listing_fails(run, prefix: str):
    """Regression for the review of #5931. A failed listing of ``recent/`` was read as an
    empty one, so an older dump was checked and the run could still print PASS."""
    stopped = run(MIGRATION_CHECK, REBUILT, LISTING_FAILS=prefix)

    assert stopped.code == 1
    assert f"could not list s3://backups/{prefix}" in stopped.out
    assert "RESULT: FAIL" in stopped.out
    assert not stopped.called("aws", " s3 cp ")
    assert not stopped.called("createdb")


@pytest.mark.parametrize(
    ("bucket", "newest"),
    [
        ({"db/arxii-20261226T033000Z.sql.gz": FULL}, "db/arxii-20261226T033000Z.sql.gz"),
        (
            {"db/arxii-20261226T033000Z.sql.gz": FULL, "recent/arxii-20261226T093000Z.sql.gz": 9},
            "recent/arxii-20261226T093000Z.sql.gz",
        ),
    ],
)
def test_the_migration_check_takes_the_newest_dump_and_an_empty_prefix_is_no_failure(
    run, bucket: dict[str, int], newest: str
):
    # The download is made to fail: what follows needs a real database.
    done = run(MIGRATION_CHECK, bucket, DOWNLOAD_FAILS="1")

    assert "could not list" not in done.out, done.out

    assert done.called("aws", f" s3 cp --only-show-errors s3://backups/{newest} ")
