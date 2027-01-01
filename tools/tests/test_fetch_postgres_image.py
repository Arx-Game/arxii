"""fetch_postgres_image.sh gets the CI database image past a refusal by Docker Hub."""

import os
from pathlib import Path
import subprocess

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "fetch_postgres_image.sh"
HUB = "docker.io/library/postgres:15"
FIRST_COPY = "mirror.gcr.io/library/postgres:15"
SECOND_COPY = "public.ecr.aws/docker/library/postgres:15"

# A stand-in for docker: logs each call, and refuses a pull whose line is in $REFUSED.
FAKE_DOCKER = """#!/usr/bin/env bash
echo "$*" >> "$CALLS"
if [ "$1" = pull ] && grep -qxF -- "${@: -1}" "$REFUSED"; then exit 1; fi
"""


def _fetch(tmp_path: Path, refused: list[str]) -> tuple[subprocess.CompletedProcess, list[str]]:
    """Run the script while ``refused`` sources refuse; return its result and docker's calls."""
    fake = tmp_path / "docker"
    fake.write_text(FAKE_DOCKER)
    fake.chmod(0o755)
    calls, refusals = tmp_path / "calls", tmp_path / "refused"
    refusals.write_text("".join(f"{source}\n" for source in refused))
    done = subprocess.run(
        ["bash", str(SCRIPT)],
        env={
            "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}",
            "CALLS": str(calls),
            "REFUSED": str(refusals),
            "FETCH_PAUSE": "0",
        },
        capture_output=True,
        text=True,
        check=False,
    )
    return done, calls.read_text().splitlines()


@pytest.mark.parametrize(
    ("refused", "used"),
    [([], HUB), ([HUB], FIRST_COPY), ([HUB, FIRST_COPY], SECOND_COPY)],
)
def test_the_first_source_that_answers_becomes_the_image_the_job_starts(
    tmp_path: Path, refused: list[str], used: str
) -> None:
    done, calls = _fetch(tmp_path, refused)

    assert done.returncode == 0, done.stderr
    assert calls[-2:] == [f"pull --quiet {used}", f"tag {used} postgres:15"]
    assert len(calls) == len(refused) + 2


def test_it_asks_each_source_three_times_and_then_fails(tmp_path: Path) -> None:
    sources = [HUB, FIRST_COPY, SECOND_COPY]
    done, calls = _fetch(tmp_path, sources)

    assert done.returncode == 1
    assert calls == [f"pull --quiet {source}" for source in sources] * 3
    assert "::error::postgres:15 could not be downloaded from any source" in done.stdout
