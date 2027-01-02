"""The patch notes players read, taken from the repository's GitHub releases (#6241)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import logging
import re
import time

from django.conf import settings
from django.core.cache import cache
from django.utils.dateparse import parse_datetime

from core_management.github_rest import GitHubRestError, github_request

logger = logging.getLogger(__name__)

_CACHE_KEY = "patch_notes"
_REFRESH_SECONDS = 300

# GitHub's "Generate release notes" button writes a list of pull requests under this
# heading, or only the "Full Changelog" line when there are none. Both are for the
# team, so the players' text is whatever stands above them.
_GENERATED_PART = re.compile(
    r"^(#+ *What['\u2019]s Changed|\*\*Full Changelog\*\*)", re.IGNORECASE | re.MULTILINE
)


@dataclass(frozen=True)
class PatchNote:
    """One released version and what its author wrote for players."""

    version: str
    published_at: datetime
    text: str


def patch_notes() -> list[PatchNote] | None:
    """Every release that has text for players, newest first. None when GitHub never answered.

    GitHub is asked at most once per ``_REFRESH_SECONDS``, and the last answer is kept
    while it cannot be reached.
    """
    checked_at, notes = cache.get(_CACHE_KEY, (None, None))
    now = time.time()
    if checked_at is not None and now - checked_at < _REFRESH_SECONDS:
        return notes
    # Written before asking, so visitors who arrive while GitHub is slow do not ask too.
    cache.set(_CACHE_KEY, (now, notes), timeout=None)
    try:
        notes = _read_releases()
    except GitHubRestError as exc:
        logger.warning("Patch notes not refreshed: %s", exc)
        return notes
    cache.set(_CACHE_KEY, (now, notes), timeout=None)
    return notes


def _read_releases() -> list[PatchNote]:
    releases = github_request(
        "GET", f"/repos/{settings.GITHUB_ISSUE_REPO}/releases?per_page=100", public=True
    )
    notes = []
    for release in releases:
        if release["draft"] or release["prerelease"]:
            continue
        text = _GENERATED_PART.split(release["body"] or "", maxsplit=1)[0].strip()
        if text:
            notes.append(
                PatchNote(
                    version=release["tag_name"],
                    published_at=parse_datetime(release["published_at"]),
                    text=text,
                )
            )
    return sorted(notes, key=lambda note: note.published_at, reverse=True)
